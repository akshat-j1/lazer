from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Protocol, TYPE_CHECKING

import httpx

from .acquisition import DestinationPolicy
from .parsing import safe_text
from .retrieval import rank, terms
from .schemas import EngineError

if TYPE_CHECKING:
    from .parsing import Snapshot

EXPLICIT_URL = re.compile(r"https?://[^\s<>\"“”]+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Candidate:
    url: str
    title: str
    description: str = ""
    date: date | None = None
    prior: float = 0.0


@dataclass(frozen=True, slots=True)
class Search:
    query: str
    role: str | None
    max_age_days: int | None


class DiscoveryProvider(Protocol):
    async def search(self, search: Search) -> list[Candidate]: ...


class ScopedDiscoveryProvider(Protocol):
    async def search_site(self, search_url: str, search: Search) -> list[Candidate]: ...


@dataclass(frozen=True, slots=True)
class CatalogProvider:
    entries: tuple[Candidate, ...] = ()

    @classmethod
    def load(cls, path: Path) -> "CatalogProvider":
        with path.open("rb") as file:
            data = file.read(2 * 1024 * 1024 + 1)
        if len(data) > 2 * 1024 * 1024:
            raise ValueError("Source catalog exceeds its size limit")
        entries = json.loads(data)
        if not isinstance(entries, list) or len(entries) > 2000:
            raise ValueError("Expected a source catalog with at most 2000 entries")
        candidates = []
        for entry in entries:
            timestamp = entry.get("date")
            url, title, description = entry["url"], entry["title"], entry.get("description", "")
            if not all(isinstance(value, str) for value in (url, title, description)):
                raise ValueError("Catalog URL, title and description must be strings")
            candidates.append(Candidate(url, title[:300], description[:1600], date.fromisoformat(timestamp) if timestamp else None))
        return cls(tuple(candidates))

    async def search(self, search: Search) -> list[Candidate]:
        return list(self.entries)


def select_candidates(
    search: Search,
    entries: list[Candidate],
    policy: DestinationPolicy,
    *,
    scoped: bool,
    limit: int = 10,
) -> list[tuple[Candidate, str]]:
    seen = set()
    today = datetime.now(UTC).date()

    def admit(entry: Candidate) -> Candidate | None:
        try:
            key = destination_key(entry.url, policy)
        except EngineError:
            return None
        if key in seen:
            return None
        seen.add(key)
        return Candidate(entry.url, safe_text(entry.title)[:300] or "Source", safe_text(entry.description)[:1600], entry.date, entry.prior)

    explicit = []
    if not scoped:
        for match in EXPLICIT_URL.finditer(search.query):
            address = match.group()
            candidate = admit(Candidate(address, "Requested source"))
            if candidate:
                explicit.append((candidate, "Explicit source URL."))
            if len(explicit) == 10:
                return explicit

    options = []
    for entry in entries[:2000]:
        if (
            search.max_age_days is not None
            and entry.date is not None
            and (today - entry.date).days > search.max_age_days
        ):
            continue
        candidate = admit(entry)
        if candidate:
            options.append(candidate)

    query = EXPLICIT_URL.sub(" ", search.query)
    records = tuple((entry.title, entry.description) for entry in options)
    ranked = rank(query, records, role=search.role, strong_year=True)
    lexical = {index: 1 / (1 + 0.19 * position) for position, index in enumerate(ranked)}
    provider_hits = [index for index, item in enumerate(options) if index not in lexical and item.prior > 0]
    has_priors = any(item.prior > 0 for item in options)
    if has_priors:
        # Preserve upstream search ranking as the primary signal; use lexical
        # matching as a bounded tie-break so empty/short titles do not scramble it.
        ranked = sorted(
            ranked + provider_hits,
            key=lambda index: -(0.70 * options[index].prior + 0.35 * lexical.get(index, 0)),
        )
    else:
        ranked = ranked + provider_hits
    return (explicit + [(options[index], "Matches source metadata or an index result.") for index in ranked])[:limit]


@dataclass(frozen=True, slots=True)
class RankedSource:
    candidate: Candidate
    reason: str
    trust: float
    coverage: float = 0.0


def destination_key(url: str, policy: DestinationPolicy) -> str:
    target = policy.validate(url)
    public_tracking = {"gclid", "fbclid", "msclkid", "mc_cid", "mc_eid"}
    for name in target.params:
        if name.lower().startswith("utm_") or name.lower() in public_tracking:
            target = target.copy_remove_param(name)
    return str(target)


RFC_INFO_STUB = re.compile(r"^https?://(?:www\.)?rfc-editor\.org/info/rfc(\d+)/?$", re.I)
LOW_VALUE_ATTACHMENT = re.compile(
    r"(?:/message-id/attachment/|/pipermail/|/mail-archive/|/archive/attachments/|/listarchive/attachment)",
    re.I,
)
PRIMARY_DOC_PATH = re.compile(r"(?:/docs/|/doc/|/rfc/rfc\d+|/manual/|/assignments/|/pep-\d+|/archives/edgar/data/)", re.I)
CURRENT_ALIAS_PATH = re.compile(r"/(?:current|latest|stable)(?:/|$)", re.I)
VERSION_TOKEN = re.compile(
    r"\b(?:(?:go|python|pg|postgresql|django|ruby|sqlite|v)\s*v?(\d+(?:\.\d+)*)|((?:19|20)\d{2})|(\d+)\s+manual)\b",
    re.I,
)


def _query_version_tokens(query: str) -> set[str]:
    """Extract explicit version/year numbers requested by the user (e.g. '18', '1.24', '2023')."""
    out: set[str] = set()
    for m in VERSION_TOKEN.finditer(query):
        tok = next((g for g in m.groups() if g), "")
        if tok:
            out.add(tok.casefold())
    return out


def normalize_source_url(url: str) -> tuple[str, bool]:
    """Promote known metadata-stub URL patterns to their canonical full-text specification URL.

    Never replaces an explicit version or reporting period with a 'current'/'latest' alias:
    e.g. /info/rfc9113/ maps strictly to /rfc/rfc9113.html (same RFC number).
    """
    m = RFC_INFO_STUB.match(url.strip())
    if m:
        return f"https://www.rfc-editor.org/rfc/rfc{m.group(1)}.html", True
    return url, False


def source_quality_tier(url: str) -> float:
    """General URL-shape quality signal favoring full-text primary docs over attachments/stubs."""
    if LOW_VALUE_ATTACHMENT.search(url):
        return -1.0
    if RFC_INFO_STUB.match(url):
        return -0.6
    score = 0.0
    if is_authoritative_host(url):
        score += 0.35
    if PRIMARY_DOC_PATH.search(url):
        score += 0.25
    return score


def apply_source_quality(candidates: list[Candidate], query: str = "") -> tuple[list[Candidate], int]:
    """Normalize metadata-stub URLs to their exact-version full-text specs, demote
    mailing-list attachments, and when the query specifies an explicit version/year,
    keep matching version-pinned URLs ahead of generic /current/ or /latest/ aliases.
    """
    req_versions = _query_version_tokens(query) if query else set()
    # Only demote /current/ aliases if the query asked for a specific version AND
    # at least one candidate already carries that version in its URL or title.
    has_versioned_match = False
    if req_versions:
        for cand in candidates:
            hay = f"{cand.url} {cand.title}".casefold()
            if not CURRENT_ALIAS_PATH.search(cand.url) and any(
                re.search(rf"(?<![0-9.]){re.escape(v)}(?![0-9.])", hay) for v in req_versions
            ):
                has_versioned_match = True
                break

    normalized_count = 0
    seen: set[str] = set()
    items: list[tuple[int, int, Candidate]] = []
    for pos, cand in enumerate(candidates):
        new_url, changed = normalize_source_url(cand.url)
        if changed:
            normalized_count += 1
        if new_url in seen:
            continue
        seen.add(new_url)
        if LOW_VALUE_ATTACHMENT.search(new_url):
            bucket = 2
        elif has_versioned_match and CURRENT_ALIAS_PATH.search(new_url):
            bucket = 1
        else:
            bucket = 0
        updated = Candidate(new_url, cand.title, cand.description, cand.date, cand.prior) if changed else cand
        items.append((bucket, pos, updated))
    items.sort(key=lambda t: (t[0], t[1]))
    return [c for _, _, c in items], normalized_count


def subject_match(normalized_query: str, title: str) -> float:
    normalized = " ".join(terms(title))
    if not normalized:
        return 0.0
    offset = normalized_query.find(f" {normalized} ")
    if offset < 0:
        return 0.0
    if " " in normalized:
        return 1.05 if offset < 18 else 0.67
    if len(normalized) >= 5 and title[:1].isupper():
        return 0.56 if offset < 12 else 0.09
    return 0.0


AUTHORITATIVE_SUFFIXES = (
    ".gov", ".edu", ".int", ".mil", ".gov.uk", ".ac.uk", ".gc.ca", ".gov.au", ".gov.in", ".europa.eu",
)


def is_authoritative_host(url: str) -> bool:
    try:
        host = (httpx.URL(url).host or "").rstrip(".").casefold()
    except httpx.InvalidURL:
        return False
    return host.endswith(AUTHORITATIVE_SUFFIXES)


def rerank_observed(
    search: Search, selected: list[tuple[Candidate, str]], observed: dict[str, "Snapshot"],
    policy: DestinationPolicy, *, failed_urls: set[str] | frozenset[str] = frozenset(),
    transient_failed_urls: set[str] | frozenset[str] = frozenset(),
) -> tuple[list[RankedSource], int]:
    from hashlib import sha256

    from .query import analyze, role_terms
    from .retrieval import STOP_WORDS, YEAR, terms

    plan = analyze(search.query)
    sought = set(terms(EXPLICIT_URL.sub(" ", search.query))) - STOP_WORDS
    roles = role_terms(search.role)
    features = {}
    records, indices = [], []
    for index, (candidate, _) in enumerate(selected):
        snap = observed.get(candidate.url)
        if snap is None or not snap.blocks:
            continue
        paragraphs = []
        role_score = 0.0
        covered: set[str] = set()
        for block in snap.blocks:
            words = set(terms(block.text))
            common = words & sought
            if not common:
                continue
            paragraphs.append((len(common), len(words & roles), block.text))
            covered.update(common)
            role_score = max(role_score, min(1.0, len(words & roles) / 3))
        paragraphs.sort(key=lambda item: (-item[0], -item[1]))
        body = " ".join(item[2] for item in paragraphs[:3])[:4500]
        title = snap.document_title or candidate.title
        covered |= sought & set(terms(title))
        canonical = None
        if snap.canonical:
            try:
                canonical = destination_key(str(httpx.URL(snap.final_url).join(snap.canonical)), policy)
            except (EngineError, httpx.InvalidURL):
                pass
        final = destination_key(snap.final_url, policy)
        own_url = destination_key(candidate.url, policy)
        normalized = " ".join(terms(" ".join(block.text for block in snap.blocks[:16])[:5600]))
        signature = sha256(normalized.encode()).hexdigest() if len(normalized) >= 180 else ""
        explicit_original = canonical is not None and canonical == final and own_url == final
        institutional = is_authoritative_host(final)
        corpus = " " + " ".join(terms(f"{title} {body}")) + " "
        entity_hits = sum(f" {' '.join(terms(entity))} " in corpus for entity in plan.entities)
        identifiers = identifiers_in_text(title)
        requested_ids = {value.casefold() for value in plan.identifiers}
        mismatch = bool(requested_ids and identifiers and not (requested_ids & identifiers))
        title_years = set(YEAR.findall(title))
        wrong_year = bool(plan.years and title_years and not (plan.years & title_years))
        features[index] = (
            len(covered) / max(1, len(sought)), role_score, explicit_original, institutional, canonical,
            final, signature, entity_hits, mismatch, wrong_year, snap,
        )
        records.append((title, body))
        indices.append(index)

    from statistics import median

    body_rank = {
        indices[index]: position
        for position, index in enumerate(rank(search.query, records, role=search.role, strong_year=True))
    }
    observed_boosts = {}
    for index, (content_coverage, _role_score, _original, institution, _canonical, _final, _signature,
                entity_hits, _mismatch, _wrong_year, _snap) in features.items():
        observed_boosts[index] = (
            0.32 * content_coverage
            + min(0.16, 0.08 * entity_hits)
            + (0.22 / (1 + 0.35 * body_rank[index]) if index in body_rank else 0.0)
            + content_coverage * (0.05 * institution)
        )
    # Unverified candidates (slow, oversized, or access-denied during shortlist
    # fetching) keep a neutral baseline instead of being penalized as 0% coverage.
    neutral_boost = median(observed_boosts.values()) if observed_boosts else 0.0
    requested_ids = {value.casefold() for value in plan.identifiers}
    normalized_query = " " + " ".join(terms(search.query)) + " "
    entries = []
    winner_features = {}
    for index, (candidate, note) in enumerate(selected):
        prior_anchor = 0.80 * candidate.prior if candidate.prior > 0 else 0.55 / (1 + 0.25 * index)
        trust = 0.50
        content_coverage = 0.0
        if index in features:
            (content_coverage, role_score, original, institution, canonical, final, signature,
             _entity_hits, mismatch, wrong_year, snap) = features[index]
            score = prior_anchor + observed_boosts[index]
            score += 0.90 * role_score * min(1, content_coverage * 2)
            score -= 0.55 * mismatch + 0.55 * wrong_year
            if content_coverage:
                note = "Matches evidence in the source."
                trust = min(0.85, 0.52 + 0.14 * content_coverage + 0.11 * original + 0.06 * institution)
            elif note != "Explicit source URL.":
                note = "Metadata match with limited source evidence."
            winner_features[index] = final, signature, snap.content_digest, canonical
            if snap.document_title and content_coverage:
                candidate = Candidate(candidate.url, snap.document_title, candidate.description, candidate.date, candidate.prior)
        else:
            title_ids = identifiers_in_text(candidate.title)
            title_mismatch = bool(requested_ids and title_ids and not (requested_ids & title_ids))
            title_years = set(YEAR.findall(candidate.title))
            title_wrong_year = bool(plan.years and title_years and not (plan.years & title_years))
            auth_host = is_authoritative_host(candidate.url)
            auth_bonus = 0.12 if auth_host else 0.0
            if candidate.url in failed_urls:
                # Preserve authoritative institutional hosts on transient timeouts so
                # unofficial mirrors/blogs do not overtake them purely for speed.
                if auth_host and candidate.url in transient_failed_urls:
                    penalty = 0.18
                    note = "Authoritative source timed out during verification."
                    trust = 0.62
                else:
                    penalty = 0.45
                    note = "Metadata match; origin access was unavailable."
                score = prior_anchor + auth_bonus - penalty - 0.55 * title_mismatch - 0.55 * title_wrong_year
            else:
                score = prior_anchor + auth_bonus + neutral_boost - 0.55 * title_mismatch - 0.55 * title_wrong_year
                if auth_host:
                    trust = 0.65
        score += 0.45 * subject_match(normalized_query, selected[index][0].title)
        if note == "Explicit source URL." or selected[index][1] == "Explicit source URL.":
            score += 3
        entries.append((score, index, RankedSource(candidate, note, trust, content_coverage)))

    # A mirror's canonical mention has weight only when the named source was
    # independently fetched and corroborated by the same document evidence.
    for position, (score, index, choice) in enumerate(entries):
        mark = winner_features.get(index)
        if mark is None:
            continue
        final, signature, digest, _ = mark
        if any(
            other != index and hinted == final and (
                (bool(digest) and digest == other_digest) or (bool(signature) and signature == other_sig)
            )
            for other, (_, other_sig, other_digest, hinted) in winner_features.items()
        ):
            entries[position] = score + 1.0, index, choice

    seen_urls, seen_content = set(), set()
    output = []
    duplicates = 0
    for _, index, item in sorted(entries, key=lambda pair: (-pair[0], pair[1])):
        fallback = destination_key(item.candidate.url, policy)
        final, signature, digest, _ = winner_features.get(index, (fallback, "", "", None))
        fingerprints = {value for value in (signature, digest) if value}
        if final in seen_urls or fingerprints & seen_content:
            duplicates += 1
            continue
        seen_urls.add(final)
        seen_content.update(fingerprints)
        output.append(item)
    return output, duplicates


def identifiers_in_text(value: str) -> set[str]:
    from .query import IDENTIFIER
    return {identifier.casefold() for identifier in IDENTIFIER.findall(value)}
