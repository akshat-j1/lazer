from __future__ import annotations

import base64
import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import date
from time import monotonic
from typing import Generic, TypeVar

from .diagnostics import signal
from .parsing import Block, Shape, Snapshot, sentence_spans
from .planner import extract_exclusions, plan_strategy
from .retrieval import PHRASE, STOP_WORDS, estimate_tokens, rank, terms
from .schemas import OpenResponse, OutlineEntry, Warning
from .temporal import extract_as_of, temporal_block_score

Item = TypeVar("Item")


class ExpiringStore(Generic[Item]):
    def __init__(self, capacity: int, ttl: float):
        self.capacity = capacity
        self.ttl = ttl
        self.entries: OrderedDict[object, tuple[float, Item]] = OrderedDict()

    def get(self, key: object) -> Item | None:
        entry = self.entries.get(key)
        if entry is None:
            return None
        expires, item = entry
        if expires <= monotonic():
            del self.entries[key]
            return None
        self.entries.move_to_end(key)
        return item

    def put(self, key: object, item: Item):
        self.entries[key] = (monotonic() + self.ttl, item)
        self.entries.move_to_end(key)
        if len(self.entries) > self.capacity:
            self.entries.popitem(last=False)


@dataclass(frozen=True, slots=True)
class Evidence:
    date: date | None
    final_url: str
    version: str
    block: Block
    warnings: tuple[Warning, ...]
    outline_index: int = 0


class SliceStore:
    def __init__(self, capacity=4096, ttl=900):
        self.items = ExpiringStore[Evidence](capacity, ttl)

    def register(
        self, url: str, snapshot: Snapshot, selected: list[Block], warnings: list[Warning],
        *, scope: str = "",
    ) -> list[OutlineEntry]:
        outline = []
        for position, block in enumerate(selected):
            identity = f"{scope}\n{url}\n{snapshot.version}\n{block.locator}".encode()
            digest = base64.urlsafe_b64encode(hashlib.sha256(identity).digest()[:16]).decode().rstrip("=")
            self.items.put((scope, url, digest), Evidence(
                snapshot.date, snapshot.final_url, snapshot.version, block, tuple(warnings), position,
            ))
            outline.append(OutlineEntry(
                slice_id=digest, kind=block.kind, title=outline_title(block), tokens=estimate_tokens(block.content),
            ))
        return outline

    def open(self, url: str, slice_id: str, *, scope: str = "") -> tuple[OpenResponse, int] | None:
        item = self.items.get((scope, url, slice_id))
        if item is None:
            return None
        return (
            OpenResponse(
                slice_id=slice_id, kind=item.block.kind, content=item.block.content,
                date=item.date, warnings=list(item.warnings),
            ),
            item.outline_index,
        )


MAX_OUTLINE_TITLE = 85
MAX_CONTEXT_BYTES = 2800
MULTI_FACT_MAX_BYTES = 3400
MULTI_FACT_CUE = re.compile(r"\b(?:and|both|compare|also|as well as|along with|give)\b", re.I)


def outline_title(block: Block) -> str:
    """Compact, informative preview so callers can pick the right slice without bloat."""
    base = " ".join(block.title.split())
    if len(base) > 72:
        # Preserve page prefix (if PDF) and the most specific leaf heading/row label.
        prefix = ""
        if base.startswith("p. "):
            parts = base.split(" · ", 1)
            if len(parts) == 2:
                prefix, base = parts[0] + " · ", parts[1]
        if " › " in base:
            base = base.rsplit(" › ", 1)[-1]
        base = (prefix + base)[:72].rstrip()
    preview = " ".join(block.text.split())
    if block.kind == "table":
        # Strip repeated unit preamble when previewing the row itself.
        lines = [line.strip() for line in block.text.splitlines() if line.strip()]
        row_line = next((line for line in lines if "|" in line or ":" in line), lines[0] if lines else "")
        preview = " ".join(row_line.split())
    if preview and preview.casefold() not in base.casefold():
        remaining = MAX_OUTLINE_TITLE - len(base) - 3
        if remaining >= 24:
            snippet = preview[:remaining].rstrip()
            if len(preview) > remaining:
                snippet = snippet.rsplit(" ", 1)[0] or snippet
                snippet = snippet.rstrip(" ,;:") + "…"
            return f"{base} — {snippet}"
    return base[:MAX_OUTLINE_TITLE]


SENTENCE_REQUEST = re.compile(r"\b(?:sentence|verbatim|quote|quotation|exact wording)\b", re.I)
PARAGRAPH_REQUEST = re.compile(r"\b(?:paragraph|full passage|surrounding context)\b", re.I)
DEPENDENT = re.compile(
    r"^(?:however|except|unless|provided|subject to|this|that|these|those|it|they|such|therefore|"
    r"the (?:same|latter|former|exception|condition)|notwithstanding|in all other cases)\b", re.I,
)
CARRY_CONTEXT = re.compile(r"\b(?:exception|subject to|condition|qualification|following)\b", re.I)


def sentence_evidence(
    block: Block, query_terms: set[str], phrases: list[tuple[str, ...]],
) -> Block:
    spans = sentence_spans(block.text)
    if len(spans) < 2:
        return block
    required_phrase_terms = {term for phrase in phrases for term in phrase}
    is_auto_title = block.text.startswith(block.title[:40])
    heading_terms = set() if is_auto_title else {
        term for term in terms(block.title) if not any(character.isdigit() for character in term)
    }
    heading_terms -= required_phrase_terms
    request_meta = {"sentence", "verbatim", "quote", "quotation", "exact", "wording"}
    relevant = (query_terms - heading_terms - request_meta) & set(terms(block.text))
    if not relevant and not phrases:
        return block
    for index, (start, end) in enumerate(spans):
        piece = block.text[start:end]
        piece_terms = terms(piece)
        if not relevant <= set(piece_terms) or DEPENDENT.match(piece.lstrip('"“')):
            continue
        if phrases and not all(
            any(tuple(piece_terms[i:i + len(phrase)]) == phrase for i in range(len(piece_terms) - len(phrase) + 1))
            for phrase in phrases
        ):
            continue
        previous = block.text[spans[index - 1][0]:start].strip() if index else ""
        adjacent = block.text[spans[index + 1][0]:spans[index + 1][1]] if index + 1 < len(spans) else ""
        if CARRY_CONTEXT.search(previous):
            continue
        if DEPENDENT.match(adjacent.lstrip('"“')):
            # Preserve an immediately following exception/qualifier sentence.
            combined_end = spans[index + 1][1]
            return replace(block, text=block.text[start:combined_end], locator=f"{block.locator}#{start}:{combined_end}")
        return replace(block, text=piece, locator=f"{block.locator}#{start}:{end}")
    return block


DISTANCE = re.compile(r"\b\d[\d.,]*\s*(?:m|km|metres?|meters?|feet|ft|yards?|yd|mi|miles?)\b", re.I)
YEAR_VALUE = re.compile(r"\b(?:1[0-9]{3}|20[0-9]{2})\b")


@dataclass(frozen=True, slots=True)
class FactIntent:
    request: re.Pattern[str]
    cue: re.Pattern[str]
    value: re.Pattern[str]
    project_start: bool = False


def intent(
    request: str, cue: str, value: re.Pattern[str] = YEAR_VALUE, *, project_start: bool = False,
) -> FactIntent:
    return FactIntent(re.compile(request, re.I), re.compile(cue, re.I), value, project_start)


# Specific measurements and event stages take precedence over broader themes.
FACT_CUES = (
    intent(r"\b(?:span|spans)\b", r"\b(?:span|spans|spanned)\b", DISTANCE),
    intent(r"\b(?:height|how tall)\b", r"\b(?:height|tall|high)\b", DISTANCE),
    intent(r"\b(?:width|how wide)\b", r"\b(?:width|wide)\b", DISTANCE),
    intent(r"\b(?:length|how long)\b", r"\b(?:long|length)\b", DISTANCE),
    intent(r"\b(?:began|begun|start(?:ed)?|groundbreaking|commenc(?:ed|ement))\b",
           r"\b(?:began|begun|start(?:ed)?|groundbreaking|broke ground|commenc(?:ed|ement))\b", project_start=True),
    intent(r"\b(?:founded|founding|established|establishment|chartered)\b",
           r"\b(?:founded|established|chartered|founds|founding)\b"),
    intent(r"\b(?:launch(?:ed|ing)?|christened)\b", r"\b(?:launch(?:ed|ing)?|christened)\b"),
    intent(r"\b(?:complet(?:ed|ion)|finished)\b", r"\b(?:completed|completion|finished|built)\b"),
    intent(r"\b(?:opened|opening)\b", r"\b(?:opened|opening|inaugurat(?:ed|ion))\b"),
    intent(r"\b(?:built|construction|construct(?:ed|ion))\b",
           r"\b(?:built|construction|constructed|completed|finished|began|begun)\b"),
    intent(r"\b(?:born|birth|died|death)\b", r"\b(?:born|birth|died|death)\b"),
)


def fact_priority(block: Block, fact: FactIntent, query: str) -> float:
    root = re.split(r" › | · ", block.title, maxsplit=1)[0]
    subject = " ".join(terms(root))
    has_subject = len(subject.split()) >= 2 and f" {subject} " in query
    # A table row with an explicit matching property belongs to the titled subject.
    label = block.text.split(":", 1)[0] if block.kind == "table" else ""
    bound_property = len(label) <= 72 and bool(fact.cue.search(label))
    project = None
    if has_subject and fact.project_start:
        name = re.escape(subject)
        project = re.compile(
            rf"\b(?:(?:construction|building|work) (?:of|on) (?:the )?{name}|{name} (?:s )?(?:construction|building|works?))\b"
        )
    best = 0.0
    for start, end in sentence_spans(block.text):
        piece = block.text[start:end]
        normalized = f" {' '.join(terms(piece))} " if has_subject else ""
        attached = has_subject and f" {subject} " in normalized
        direct_project = bool(project and project.search(normalized))
        confidence = 0.24 * attached + 0.64 * bool(bound_property) + 0.84 * direct_project
        for keyword in fact.cue.finditer(piece):
            following = piece[keyword.end():keyword.end() + 84]
            preceding = piece[max(0, keyword.start() - 84):keyword.start()]
            if fact.value.search(following):
                best = max(best, 0.88 + confidence)
            if fact.value.search(preceding):
                best = max(best, 0.77 + confidence)
    return best


def _table_prefix(locator: str) -> str | None:
    if "/row[" in locator:
        return locator.rsplit("/row[", 1)[0]
    return None


def _expand_prose(
    index: int, blocks: tuple[Block, ...], query_terms: set[str],
) -> tuple[Block, set[int]]:
    anchor = blocks[index]
    if anchor.shape is not Shape.PROSE:
        return anchor, {index}
    included = [index]
    anchor_words = anchor.text.split()
    anchor_text_size = len(anchor.text.encode("utf-8"))
    if anchor_text_size >= MAX_CONTEXT_BYTES:
        return anchor, {index}

    def same_scope(other_idx: int) -> bool:
        other = blocks[other_idx]
        return other.shape is Shape.PROSE and other.page == anchor.page and other.title == anchor.title

    def related(other_text: str) -> bool:
        return bool(query_terms & set(terms(other_text)))

    total_bytes = anchor_text_size
    # Pull preceding block if the anchor depends on it or follows a lead-in.
    if index > 0 and same_scope(index - 1):
        prev = blocks[index - 1]
        prev_trim = prev.text.rstrip()
        needs_prev = (
            bool(DEPENDENT.match(anchor.text.lstrip('"“')))
            or prev_trim.endswith(":")
            or bool(CARRY_CONTEXT.search(prev_trim))
        )
        prev_bytes = len(prev.text.encode("utf-8")) + 1
        if needs_prev and total_bytes + prev_bytes <= MAX_CONTEXT_BYTES:
            included.insert(0, index - 1)
            total_bytes += prev_bytes

    # Pull up to two immediately following blocks when semantically linked.
    for offset in (1, 2):
        nxt_idx = index + offset
        if nxt_idx >= len(blocks) or not same_scope(nxt_idx):
            break
        nxt = blocks[nxt_idx]
        prev_text = blocks[included[-1]].text.rstrip()
        is_linked = (
            prev_text.endswith(":")
            or len(anchor_words) < 12
            or bool(DEPENDENT.match(nxt.text.lstrip('"“')))
            or bool(CARRY_CONTEXT.search(nxt.text))
            or (total_bytes < 700 and related(nxt.text))
        )
        nxt_bytes = len(nxt.text.encode("utf-8")) + 1
        if not is_linked or total_bytes + nxt_bytes > MAX_CONTEXT_BYTES:
            break
        included.append(nxt_idx)
        total_bytes += nxt_bytes

    if len(included) == 1:
        return anchor, {index}
    signal("context_expanded")
    joined = "\n".join(blocks[i].text for i in included)
    return replace(anchor, text=joined, locator=f"{anchor.locator}+ctx[{included[0]}:{included[-1]}]"), set(included)


def _expand_table(
    index: int, blocks: tuple[Block, ...], ranked_set: list[int], query_terms: set[str],
    *, multi_fact: bool = False,
) -> tuple[Block, set[int]]:
    anchor = blocks[index]
    prefix = _table_prefix(anchor.locator)
    if anchor.kind != "table" or prefix is None:
        return anchor, {index}
    anchor_lines = [line.strip() for line in anchor.text.splitlines() if line.strip()]
    common: list[str] = []
    body_lines: list[str] = []
    for line in anchor_lines:
        if "|" in line or ":" in line:
            body_lines.append(line)
        else:
            common.append(line)
    # Exclude shared preamble/year tokens when deciding if a sibling row actually
    # matches a distinct requested metric (prevents unrelated rows joining).
    anchor_row_text = " ".join(body_lines)
    common_terms = set(terms(" ".join(common)))
    specific_query = query_terms - common_terms - set(terms(anchor_row_text))
    max_rows = 4 if multi_fact else 3
    byte_cap = MULTI_FACT_MAX_BYTES if multi_fact else MAX_CONTEXT_BYTES
    # Merge additional matching sibling rows from the exact same table,
    # keeping shared header/unit/footnote context once.
    siblings = [index]
    for other_idx in ranked_set:
        if other_idx == index or len(siblings) >= max_rows:
            continue
        other = blocks[other_idx]
        if other.kind != "table" or other.page != anchor.page or _table_prefix(other.locator) != prefix:
            continue
        other_rows = " ".join(
            line.strip() for line in other.text.splitlines()
            if line.strip() and ("|" in line or ":" in line)
        )
        other_label = other_rows.split("|", 1)[0].split(":", 1)[0]
        if specific_query and (specific_query & set(terms(other_label))):
            siblings.append(other_idx)
    if len(siblings) == 1:
        return anchor, {index}
    # Keep anchor's row(s) first, append sibling rows preserving table order.
    extra_lines: list[str] = []
    used = [index]
    seen_lines = set(common) | set(body_lines)
    size = len("\n".join(common + body_lines).encode("utf-8"))
    for other_idx in siblings[1:]:
        new_lines = [
            line.strip() for line in blocks[other_idx].text.splitlines()
            if line.strip() and line.strip() not in seen_lines
        ]
        if not new_lines:
            continue
        add_size = len("\n".join(new_lines).encode("utf-8")) + 1
        if size + add_size > byte_cap:
            continue
        extra_lines.extend(new_lines)
        seen_lines.update(new_lines)
        size += add_size
        used.append(other_idx)
    if len(used) == 1:
        return anchor, {index}
    signal("context_expanded")
    joined = "\n".join(common + body_lines + extra_lines)
    loc_ids = ",".join(str(i) for i in used)
    return replace(anchor, text=joined, locator=f"{anchor.locator}+rows[{loc_ids}]"), set(used)


def _build_section_bundle(
    index: int, blocks: tuple[Block, ...], budget_bytes: int,
) -> tuple[Block, set[int]]:
    """Strategy B: merge contiguous same-section/page blocks up to `budget_bytes`."""
    anchor = blocks[index]
    leaf = anchor.title.rsplit(" › ", 1)[-1]
    lo = hi = index
    total = len(anchor.content.encode("utf-8"))

    def same_section(idx: int) -> bool:
        other = blocks[idx]
        if other.page != anchor.page:
            return False
        other_leaf = other.title.rsplit(" › ", 1)[-1]
        return other.title == anchor.title or (bool(leaf) and other_leaf == leaf)

    while hi + 1 < len(blocks) and same_section(hi + 1):
        add = len(blocks[hi + 1].text.encode("utf-8")) + 2
        if total + add > budget_bytes:
            break
        hi += 1
        total += add
    while lo > 0 and same_section(lo - 1):
        add = len(blocks[lo - 1].text.encode("utf-8")) + 2
        if total + add > budget_bytes:
            break
        lo -= 1
        total += add

    if lo == hi:
        return anchor, {index}
    used = set(range(lo, hi + 1))
    joined = "\n\n".join(blocks[i].text for i in range(lo, hi + 1))
    return replace(anchor, text=joined, locator=f"{anchor.locator}+sec[{lo}:{hi}]"), used


def _build_complementary_bundle(
    positions: list[int], blocks: tuple[Block, ...], query_terms: set[str],
    *, budget_bytes: int, max_blocks: int = 4,
) -> tuple[Block, set[int]]:
    """Strategy C: greedily pair top-ranked evidence with complementary blocks
    covering genuinely uncovered query terms, ordered in original reading order.
    """
    anchor_idx = positions[0]
    anchor = blocks[anchor_idx]
    if anchor.shape is Shape.PROSE:
        base_block, used = _expand_prose(anchor_idx, blocks, query_terms)
    elif anchor.kind == "table":
        base_block, used = _expand_table(anchor_idx, blocks, positions[:16], query_terms, multi_fact=True)
    else:
        base_block, used = anchor, {anchor_idx}

    covered_terms = set(terms(f"{base_block.title} {base_block.text}"))
    uncovered = query_terms - covered_terms
    total_bytes = len(base_block.content.encode("utf-8"))
    if total_bytes >= budget_bytes:
        return base_block, used

    # Also allow adding 1 complementary continuation from the same section when the
    # bundle is still compact (<1400 B) and the top block mentions a multi-fact pointer
    # (e.g. a sibling table row or immediately following explanatory paragraph).
    pool = [i for i in positions[1:18] if i not in used]
    chosen: list[tuple[int, Block]] = [(min(used), base_block)]
    seen_texts = {" ".join(base_block.text.split()).casefold()}

    while uncovered and len(chosen) < max_blocks:
        best_choice = None
        best_score = 0.0
        for rank_offset, idx in enumerate(pool):
            if idx in used:
                continue
            cand = blocks[idx]
            norm_text = " ".join(cand.text.split()).casefold()
            if not norm_text or norm_text in seen_texts:
                continue
            cand_bytes = len(cand.text.encode("utf-8")) + 2
            if total_bytes + cand_bytes > budget_bytes:
                continue
            cand_terms = set(terms(f"{cand.title} {cand.text}"))
            gain = cand_terms & uncovered
            if not gain:
                continue
            same_page = 1.0 if cand.page == anchor.page else 0.0
            gain_score = len(gain) * 1.0 + 0.35 / (1 + 0.25 * rank_offset) + 0.20 * same_page
            density = len(gain) / max(1, len(cand.text.split()))
            gain_score += min(0.4, density * 4.0)
            if gain_score > best_score:
                best_score = gain_score
                best_choice = (idx, cand, gain, cand_bytes, norm_text)
        if best_choice is None or best_score < 1.05:
            break
        idx, cand, gain, cand_bytes, norm_text = best_choice
        # Never separate a pulled-in prose rule from its immediately following exception/qualifier.
        if cand.shape is Shape.PROSE and idx + 1 < len(blocks) and idx + 1 not in used:
            nxt = blocks[idx + 1]
            if (
                nxt.shape is Shape.PROSE and nxt.page == cand.page and nxt.title == cand.title
                and DEPENDENT.match(nxt.text.lstrip('"“'))
            ):
                ext_b = len(nxt.text.encode("utf-8")) + 1
                if total_bytes + cand_bytes + ext_b <= budget_bytes:
                    cand = replace(cand, text=f"{cand.text}\n{nxt.text}")
                    used.add(idx + 1)
                    cand_bytes += ext_b
        chosen.append((idx, cand))
        used.add(idx)
        seen_texts.add(norm_text)
        uncovered -= gain
        total_bytes += cand_bytes

    # If the top prose block is still compact and an immediately following same-section
    # prose continuation shares query terms, include it so multi-part specs stay whole.
    if anchor.shape is Shape.PROSE and len(chosen) < max_blocks and total_bytes < min(1600, budget_bytes):
        next_idx = max(used) + 1
        if next_idx < len(blocks) and next_idx not in used:
            nxt = blocks[next_idx]
            norm_nxt = " ".join(nxt.text.split()).casefold()
            add_b = len(nxt.text.encode("utf-8")) + 2
            same_leaf = (
                nxt.shape is Shape.PROSE and nxt.page == anchor.page
                and nxt.title.rsplit(" › ", 1)[-1] == anchor.title.rsplit(" › ", 1)[-1]
            )
            nxt_hits = set(terms(nxt.text)) & query_terms
            if same_leaf and norm_nxt not in seen_texts and nxt_hits and total_bytes + add_b <= budget_bytes:
                chosen.append((next_idx, nxt))
                used.add(next_idx)
                seen_texts.add(norm_nxt)
                total_bytes += add_b

    if len(chosen) == 1:
        return base_block, used
    signal("context_expanded")
    chosen.sort(key=lambda pair: pair[0])
    parts = []
    for idx, blk in chosen:
        if blk is base_block:
            parts.append(blk.text)
        else:
            # Preserve section heading when combining distinct subsections.
            leaf = blk.title.rsplit(" › ", 1)[-1][:80]
            if leaf and leaf.casefold() not in blk.text.casefold() and leaf.casefold() not in anchor.title.casefold():
                parts.append(f"[{leaf}]\n{blk.text}")
            else:
                parts.append(blk.text)
    merged = "\n\n".join(parts)
    if len(merged.encode("utf-8")) > min(budget_bytes + 180, 4000):
        return base_block, {i for i in used if i == anchor_idx or blocks[i].text in base_block.text}
    loc_ids = ",".join(str(i) for i, _ in chosen)
    return replace(anchor, kind=anchor.kind, text=merged, locator=f"{anchor.locator}+grp[{loc_ids}]"), used


def select_blocks(
    query: str, blocks: tuple[Block, ...], limit: int,
    *, bundle_mode: str = "complementary", budget_tokens: int = 600,
) -> list[Block]:
    strategy = plan_strategy(query)
    records = tuple((block.title, block.text) for block in blocks)
    positions = rank(query, records)
    fact = next((item for item in FACT_CUES if item.request.search(query)), None)
    as_of = extract_as_of(query)
    exclusions = extract_exclusions(query)
    if fact or strategy.temporal_mode or exclusions:
        normalized_query = f" {' '.join(terms(query))} "
        scored = []
        for pos, index in enumerate(positions):
            block = blocks[index]
            base = 0.68 / (1 + 0.16 * pos)
            if fact:
                base += fact_priority(block, fact, normalized_query)
            if strategy.temporal_mode:
                base += temporal_block_score(block.text, as_of, query)
            if exclusions:
                low_text = f"{block.title} {block.text}".casefold()
                if any(ex in low_text for ex in exclusions):
                    base -= 0.45
            scored.append((base, index))
        scored.sort(key=lambda item: -item[0])
        positions = [index for _, index in scored]
    if not positions and blocks:
        signal("evidence_no_lexical_match")
        positions = list(range(min(len(blocks), 4)))
    query_terms = set(terms(query)) - STOP_WORDS
    exact_sentence = bool(SENTENCE_REQUEST.search(query)) and not bool(PARAGRAPH_REQUEST.search(query))
    if exact_sentence:
        phrases = [tuple(terms(phrase)) for phrase in PHRASE.findall(query) if terms(phrase)]
        return [
            sentence_evidence(blocks[index], query_terms, phrases)
            if blocks[index].shape is Shape.PROSE else blocks[index]
            for index in positions[:limit]
        ]

    budget_bytes = min(max(400, budget_tokens * 4), 3800)
    selected: list[Block] = []
    covered: set[int] = set()
    deduped = 0
    multi_fact = strategy.multi_fact or (bool(MULTI_FACT_CUE.search(query)) and len(query_terms) >= 6)
    for pos_i, index in enumerate(positions):
        if len(selected) >= limit:
            break
        if index in covered:
            deduped += 1
            continue
        block = blocks[index]
        if pos_i == 0 and bundle_mode == "complementary":
            expanded, used = _build_complementary_bundle(
                positions, blocks, query_terms, budget_bytes=budget_bytes,
            )
        elif pos_i == 0 and bundle_mode == "section":
            expanded, used = _build_section_bundle(index, blocks, budget_bytes)
        elif block.shape is Shape.PROSE:
            expanded, used = _expand_prose(index, blocks, query_terms)
        elif block.kind == "table":
            expanded, used = _expand_table(index, blocks, positions[:limit * 2], query_terms, multi_fact=multi_fact)
        else:
            expanded, used = block, {index}
        selected.append(expanded)
        covered.update(used)
    if deduped:
        signal("outline_deduped")
    return selected
