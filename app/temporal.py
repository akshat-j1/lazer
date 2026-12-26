"""Deterministic temporal parsing, effective-date applicability, supersession and version helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
MONTH_PAT = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"

ISO_DATE = re.compile(r"\b((?:19|20)\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")
MDY_DATE = re.compile(rf"\b({MONTH_PAT})\.?\s+(\d{{1,2}}),?\s+((?:19|20)\d{{2}})\b", re.I)
DMY_DATE = re.compile(rf"\b(\d{{1,2}})\s+({MONTH_PAT})\.?,?\s+((?:19|20)\d{{2}})\b", re.I)

AS_OF_CUE = re.compile(
    rf"\b(?:as of|in effect on|effective(?: on| as of)?|applicable on|on)\s+((?:{MONTH_PAT}\.?\s+\d{{1,2}},?\s+(?:19|20)\d{{2}})|(?:\d{{1,2}}\s+{MONTH_PAT}\.?,?\s+(?:19|20)\d{{2}})|(?:(?:19|20)\d{{2}}-\d{{2}}-\d{{2}}))\b",
    re.I,
)
EFFECTIVE_CUE = re.compile(
    rf"\b(?:takes?\s+effect|effective|commenc(?:es|ed|ing)|in\s+force|applies?)\s+(?:on|from|starting)?\s*([^.;\n]{{4,40}})",
    re.I,
)
SUPERSEDED_CUE = re.compile(
    r"\b(?:supersed(?:ed|es)\s+by|repeal(?:ed|s)\s+(?:by|on)?|withdrawn|revoked\s+by|"
    r"no\s+longer\s+in\s+effect|obsoleted\s+by|replaced\s+by|deprecated\s+in\s+favor\s+of)\b",
    re.I,
)
AMENDMENT_CUE = re.compile(
    r"\b(?:amend(?:ed|ment|s)|suspend(?:ed|s|ed\s+until)|suspension|modified\s+by|interim\s+rule|temporary\s+limit|future\s+change|transitional)\b",
    re.I,
)
SEMVER = re.compile(r"\bv?(\d+)(?:\.(\d+))?(?:\.(\d+))?\b", re.I)


def parse_date(raw: str) -> date | None:
    """Parse ISO, 'Month DD, YYYY', or 'DD Month YYYY' dates safely."""
    if not raw:
        return None
    m = ISO_DATE.search(raw)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    m = MDY_DATE.search(raw)
    if m:
        month = MONTHS.get(m.group(1).casefold().rstrip("."))
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(2)))
            except ValueError:
                pass
    m = DMY_DATE.search(raw)
    if m:
        month = MONTHS.get(m.group(2).casefold().rstrip("."))
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(1)))
            except ValueError:
                pass
    return None


def extract_all_dates(text: str) -> tuple[date, ...]:
    found: list[date] = []
    for regex in (ISO_DATE, MDY_DATE, DMY_DATE):
        for match in regex.finditer(text):
            parsed = parse_date(match.group(0))
            if parsed is not None:
                found.append(parsed)
    return tuple(sorted(set(found)))


def extract_as_of(query: str) -> date | None:
    """Extract an explicit 'as of' / 'on <date>' temporal target from a query."""
    m = AS_OF_CUE.search(query)
    if m:
        return parse_date(m.group(1))
    return None


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = SEMVER.search(text)
    if not m:
        return None
    major = int(m.group(1))
    # Exclude 4-digit years masquerading as major versions.
    if 1900 <= major <= 2100 and m.group(2) is None:
        return None
    return (major, int(m.group(2) or 0), int(m.group(3) or 0))


def compare_versions(a: str, b: str) -> int:
    va, vb = parse_version(a), parse_version(b)
    if va is None or vb is None:
        return 0
    return (va > vb) - (va < vb)


@dataclass(frozen=True, slots=True)
class TemporalAssessment:
    status: str  # "effective" | "superseded" | "future" | "outdated" | "unknown"
    warning: str | None
    effective_dates: tuple[date, ...]
    has_amendment: bool


def assess_document(
    text: str, title: str, *, published: date | None = None, as_of: date | None = None,
    max_age_days: int | None = None, today: date | None = None,
) -> TemporalAssessment:
    """Evaluate document applicability without applying a blind recency boost."""
    sample = f"{title}\n{text[:12000]}"
    superseded = bool(SUPERSEDED_CUE.search(sample))
    has_amendment = bool(AMENDMENT_CUE.search(sample))
    eff_dates: list[date] = []
    for match in EFFECTIVE_CUE.finditer(sample):
        d = parse_date(match.group(1))
        if d is not None:
            eff_dates.append(d)
    eff_tuple = tuple(sorted(set(eff_dates)))
    ref = as_of or today

    if superseded:
        return TemporalAssessment(
            "superseded",
            "Source indicates this edition has been superseded, repealed, or deprecated.",
            eff_tuple,
            has_amendment,
        )
    if ref is not None and eff_tuple:
        if all(d > ref for d in eff_tuple):
            return TemporalAssessment(
                "future",
                f"Source effective date ({eff_tuple[0].isoformat()}) is after {ref.isoformat()}.",
                eff_tuple,
                has_amendment,
            )
    if max_age_days is not None and published is not None and ref is not None:
        if (ref - published).days > max_age_days:
            return TemporalAssessment(
                "outdated",
                f"Source publication date ({published.isoformat()}) exceeds freshness window.",
                eff_tuple,
                has_amendment,
            )
    if eff_tuple:
        return TemporalAssessment("effective", None, eff_tuple, has_amendment)
    return TemporalAssessment("unknown", None, (), has_amendment)


def temporal_block_score(text: str, as_of: date | None, query: str) -> float:
    """Score blocks describing amendments, suspensions, or effective rules active on `as_of`."""
    score = 0.0
    wants_temporal = bool(as_of is not None or AMENDMENT_CUE.search(query) or SUPERSEDED_CUE.search(query))
    if not wants_temporal:
        return 0.0
    if AMENDMENT_CUE.search(text):
        score += 0.30
    if SUPERSEDED_CUE.search(text):
        score += 0.18
    eff_dates = [
        d for m in EFFECTIVE_CUE.finditer(text) if (d := parse_date(m.group(1))) is not None
    ]
    if as_of is not None and eff_dates:
        # Reward rules whose effective date is on or before `as_of` (most recent applicable).
        active = [d for d in eff_dates if d <= as_of]
        if active:
            score += 0.45
        elif all(d > as_of for d in eff_dates):
            # Still include future-change clauses slightly so callers see upcoming limits,
            # but strictly below rules already in effect on `as_of`.
            score += 0.10
    elif as_of is not None:
        doc_dates = extract_all_dates(text)
        if any(d <= as_of for d in doc_dates):
            score += 0.22
    return score
