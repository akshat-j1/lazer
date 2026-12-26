"""Architecture B: simplified section-first retrieval pipeline (experimental comparison).

Key differences from the current Lazer pipeline (Architecture A):
1. Discovery keeps raw upstream provider ranking (no 4s verify race or rerank reordering).
2. Documents are represented as coherent heading-grouped sections with inline Markdown tables
   instead of fragmented 1-line blocks or cross-section Frankenstein bundles.
3. No SENTENCE_REQUEST trap, no complementary cross-section stitching, no aggressive
   temporal/exclusion heuristics that demote primary evidence.
4. Every /open response includes a compact `[Document Title — Section Heading]` provenance
   header because OpenResponse has no title field on the wire.
5. Minimal outline (up to 3 distinct sections, <= ~3,200 bytes / ~800 tokens per slice).
"""

from __future__ import annotations

import base64
import hashlib
import math
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Iterable

from lxml import etree, html

from .acquisition import Download
from .discovery import Candidate, Search
from .evidence import ExpiringStore
from .parsing import document_date, element_text, parse_json, Extractor, table_text
from .retrieval import STOP_WORDS, estimate_tokens, terms
from .schemas import Kind, OpenResponse, OutlineEntry, Warning
from .security import HIDDEN_STYLE, INVISIBLE, is_suspicious_text, safe_text
from .tables import NOTE_START, UNIT_NOTE, html_grid

HEADING = re.compile(r"^h([1-4])$")
HIDDEN_TAGS = {"script", "style", "noscript", "template", "nav", "footer", "form", "svg", "iframe"}
BACKMATTER_HEADING = re.compile(
    r"(?:^|›\s*)(?:references|external links|see also|further reading|bibliography|"
    r"notes and references|citations|status of this memo|copyright notice|table of contents|"
    r"author'?s? address(?:es)?|acknowledg(?:e)?ments)\s*$",
    re.I,
)
SHORT_SKIP = re.compile(r"^\s*(?:RFC:?\s*\d+|\d+|page\s+\d+)\s*$", re.I)
MAX_SECTIONS = 1200
MAX_SLICE_BYTES = 3200
DEFAULT_OUTLINE = 3
WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
COMPOUND_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]+(?:[_.-][A-Za-z0-9]+)+(?![A-Za-z0-9])")


@dataclass(frozen=True, slots=True)
class Section:
    kind: Kind
    heading: str
    doc_title: str
    body: str
    locator: str
    preamble: str = ""
    page: int | None = None

    def render(self, body_override: str | None = None) -> str:
        header_parts = [p for p in (self.doc_title, self.heading) if p]
        header = " — ".join(dict.fromkeys(header_parts))
        if self.page is not None:
            header = f"p. {self.page} — {header}" if header else f"p. {self.page}"
        text = body_override if body_override is not None else self.body
        prefix = f"[{header[:180]}]\n" if header else ""
        if self.preamble and self.preamble.casefold() not in text.casefold():
            prefix += f"{self.preamble}\n"
        return f"{prefix}{text}".strip()


@dataclass(frozen=True, slots=True)
class SimpleDocument:
    final_url: str
    version: str
    date: date | None
    doc_title: str
    sections: tuple[Section, ...]
    partial: bool = False
    injection: bool = False
    quoted_preserved: bool = False
    etag: str | None = None
    last_modified: str | None = None
    pdf_coverage: object = None
    table_rows: tuple[Section, ...] = ()


@dataclass(frozen=True, slots=True)
class HybridPool:
    items: list[tuple[Section, str]]
    scores: list[float]
    top_coverage: float
    has_table_competition: bool


TABLE_ROW_QUERY = re.compile(
    r"\b(?:balance\s+sheets?|income\s+statements?|10-k|annual\s+report|total\s+(?:assets|current\s+assets|"
    r"revenue|medals?|population)|goodwill|property,?\s+plant|director|inventor(?:y|ies)|deferred\s+tax|"
    r"cash\s+and\s+cash|short-term\s+investments?|standings|medal\s+table|bronze|silver|gold|"
    r"goals\s+(?:for|against)|census|in\s+millions|in\s+thousands|mibenum|registry|table|ranking)\b",
    re.I,
)


def _clean_line(text: str) -> str:
    return " ".join(INVISIBLE.sub("", text).split())


def _table_to_markdown(table, *, nearby_notes: list[str]) -> tuple[str, str, bool]:
    """Render an HTML table cleanly as compact rows preserving headers, units, and spans."""
    rows = table.xpath("./thead/tr | ./tbody/tr | ./tr | ./tfoot/tr")
    if not rows:
        return "", "", False
    partial = False
    if len(rows) > 400:
        rows = rows[:400]
        partial = True

    caption = _clean_line(" ".join(table_text(c) for c in table.xpath("./caption")))
    preamble_parts = [p for p in [caption, *nearby_notes] if p]

    # Expand colspan/rowspan into a simple text matrix (capped at 48 columns).
    max_cols = 48
    grid: list[dict[int, str]] = [{} for _ in rows]
    for r_idx, tr in enumerate(rows):
        cells = tr.xpath("./th | ./td")
        col = 0
        for cell in cells:
            while col in grid[r_idx]:
                col += 1
            if col >= max_cols:
                partial = True
                break
            try:
                cs = max(1, min(int(cell.get("colspan", "1")), max_cols - col))
                rs = max(1, min(int(cell.get("rowspan", "1")), len(rows) - r_idx))
            except ValueError:
                cs, rs = 1, 1
            txt = _clean_line(table_text(cell, exclude_nested_tables=True))
            if cell.xpath(".//table"):
                partial = True
            for y in range(r_idx, r_idx + rs):
                for x in range(col, col + cs):
                    grid[y][x] = txt
            col += cs

    width = max((max(r.keys(), default=-1) + 1 for r in grid), default=0)
    if width == 0:
        return "", "", partial

    rendered_rows: list[str] = []
    for r_idx, row in enumerate(grid):
        vals = [row.get(c, "") for c in range(width)]
        # Deduplicate adjacent repeated colspan filler values for compactness.
        compact: list[str] = []
        for v in vals:
            if not v:
                continue
            if compact and compact[-1] == v:
                continue
            compact.append(v)
        if not compact:
            continue
        rendered_rows.append(" | ".join(compact))

    if not rendered_rows:
        return "", "", partial
    preamble = " | ".join(dict.fromkeys(preamble_parts))
    return "\n".join(rendered_rows), preamble[:360], partial


def _nearby_table_notes(table) -> list[str]:
    notes: list[str] = []
    for direction in (table.itersiblings(preceding=True), table.itersiblings()):
        count = 0
        for sib in direction:
            if count >= 2:
                break
            if not isinstance(sib.tag, str) or sib.tag not in {"p", "small", "figcaption", "div"}:
                break
            if sib.find(".//table") is not None:
                break
            txt = _clean_line(element_text(sib))
            if 0 < len(txt) <= 240 and (UNIT_NOTE.search(txt) or NOTE_START.match(txt)):
                if safe_text(txt):
                    notes.append(txt)
            count += 1
    return list(dict.fromkeys(notes))


def parse_simple(download: Download, query: str = "", pdf_index=None) -> SimpleDocument:
    """Parse HTML, text, JSON, or PDF into coherent heading-grouped sections."""
    sections: list[Section] = []
    table_rows: list[Section] = []
    partial = False
    injection = False
    quoted_preserved = False
    doc_title = ""
    timestamp: date | None = None
    pdf_coverage = None

    if download.media_type == "application/json":
        ext = Extractor()
        doc_title = parse_json(download.body, download.charset, ext)
        partial = ext.partial
        injection = ext.injection
        # Group JSON blocks into compact ~2.4KB chunks instead of tiny fragments.
        buf: list[str] = []
        size = 0
        chunk_i = 0
        for b in ext.blocks:
            line = f"{b.title}: {b.text}" if b.title else b.text
            if buf and size + len(line) + 1 > 2400:
                chunk_i += 1
                sections.append(Section("table", doc_title or "JSON", doc_title, "\n".join(buf), f"json[{chunk_i}]"))
                buf, size = [], 0
            buf.append(line)
            size += len(line) + 1
        if buf:
            chunk_i += 1
            sections.append(Section("table", doc_title or "JSON", doc_title, "\n".join(buf), f"json[{chunk_i}]"))
    elif download.media_type == "application/pdf":
        from .pdf import parse_pdf
        ext = Extractor()
        if pdf_index is not None:
            from .pdf_index import PdfCoverage, select_pages
            chosen_pages, matched = select_pages(pdf_index, query)
            laid_out = parse_pdf(download.body, ext, chosen_pages)
            pdf_coverage = PdfCoverage(pdf_index.total, pdf_index.scanned, laid_out, pdf_index.text_limited, matched)
            partial = ext.partial or laid_out < pdf_index.total
        else:
            parse_pdf(download.body, ext)
            partial = ext.partial
        injection = ext.injection
        quoted_preserved = ext.quoted_preserved
        by_page: dict[int | None, list[str]] = {}
        for b in ext.blocks:
            by_page.setdefault(b.page, []).append(b.text)
        for pg, parts in by_page.items():
            joined = "\n\n".join(parts)
            label = f"p. {pg}" if pg else "Document"
            if len(joined) <= MAX_SLICE_BYTES:
                sections.append(Section("section", label, "", joined, f"pdf/p{pg or 0}", page=pg))
            else:
                for chunk_i, start in enumerate(range(0, len(joined), 2400), start=1):
                    sections.append(Section(
                        "section", f"{label} (part {chunk_i})" if pg else f"Part {chunk_i}",
                        "", joined[start:start + 2600], f"pdf/p{pg or 0}/c{chunk_i}", page=pg,
                    ))
    elif download.media_type == "text/plain":
        try:
            raw = download.body.decode(download.charset or "utf-8", errors="replace")
        except LookupError:
            raw = download.body.decode("utf-8", errors="replace")
        paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
        buf, size, idx = [], 0, 0
        for p in paras:
            drop, pres = is_suspicious_text(p, quoted_node=False)
            if drop:
                injection = True
                continue
            quoted_preserved |= pres
            if buf and size + len(p) + 2 > 2400:
                idx += 1
                sections.append(Section("section", f"Part {idx}", "", "\n\n".join(buf), f"txt[{idx}]"))
                buf, size = [], 0
            buf.append(p)
            size += len(p) + 2
        if buf:
            idx += 1
            sections.append(Section("section", f"Part {idx}", "", "\n\n".join(buf), f"txt[{idx}]"))
    elif download.body:
        try:
            parser = html.HTMLParser(encoding=download.charset, no_network=True, recover=True)
        except LookupError:
            parser = html.HTMLParser(no_network=True, recover=True)
        try:
            root = html.document_fromstring(download.body, parser=parser)
        except (etree.ParserError, etree.XMLSyntaxError, ValueError):
            root = None
            partial = True
        if root is not None:
            timestamp = document_date(root)
            titles = root.xpath("//head/title/text()")
            doc_title = safe_text(titles[0])[:180] if titles else ""
            for node in list(root.iter()):
                if not isinstance(node.tag, str) or node.getparent() is None:
                    continue
                if (
                    node.tag in HIDDEN_TAGS or "hidden" in node.attrib
                    or node.get("role") == "navigation"
                    or node.get("aria-hidden", "").strip().lower() == "true"
                    or HIDDEN_STYLE.search(node.get("style", ""))
                ):
                    node.drop_tree()
            body_node = root.find("body")
            target = body_node if body_node is not None else root

            headings: list[tuple[int, str]] = []
            current_parts: list[str] = []
            current_heading = ""
            current_kind: Kind = "section"
            current_preamble = ""
            sec_counter = 0

            def current_crumb() -> str:
                return " › ".join(h for _, h in headings[-3:])[:160]

            def flush_section():
                nonlocal sec_counter, current_parts, current_kind, current_preamble
                text = "\n\n".join(p for p in current_parts if p.strip()).strip()
                current_parts = []
                if not text or len(sections) >= MAX_SECTIONS:
                    current_kind = "section"
                    current_preamble = ""
                    return
                if SHORT_SKIP.fullmatch(text):
                    current_kind = "section"
                    current_preamble = ""
                    return
                sec_counter += 1
                sections.append(Section(
                    current_kind, current_heading, doc_title, text,
                    f"sec[{sec_counter}]", preamble=current_preamble,
                ))
                current_kind = "section"
                current_preamble = ""

            def walk(node, *, quoted: bool = False):
                nonlocal current_heading, current_kind, current_preamble, partial, injection, quoted_preserved
                if not isinstance(node.tag, str) or len(sections) >= MAX_SECTIONS:
                    return
                tag = node.tag.lower()
                quoted_here = quoted or tag in {"blockquote", "q", "code", "pre"}
                m = HEADING.match(tag)
                if m:
                    h_text = safe_text(_clean_line(element_text(node)))
                    if h_text:
                        flush_section()
                        level = int(m.group(1))
                        headings[:] = [(lv, txt) for lv, txt in headings if lv < level]
                        headings.append((level, h_text[:140]))
                        current_heading = current_crumb()
                    return
                if tag == "table":
                    notes_here = _nearby_table_notes(node)
                    # Capture structured html_grid row-level evidence (Architecture A strength)
                    # alongside coherent sections for hybrid table/financial retrieval.
                    if len(table_rows) < 2400:
                        grid_rows, _grid_partial = html_grid(node, table_text, notes_here)
                        tbl_id = len(table_rows) + 1
                        tbl_prefix = f"hgrid/{sec_counter + 1}.{tbl_id}"
                        for gr in grid_rows[:240]:
                            if len(table_rows) >= 2400:
                                break
                            drop_r, pres_r = is_suspicious_text(gr.text, quoted_node=quoted_here)
                            if drop_r:
                                injection = True
                                continue
                            quoted_preserved |= pres_r
                            row_heading = current_heading or gr.title[:120]
                            table_rows.append(Section(
                                "table", row_heading, doc_title, gr.text,
                                f"{tbl_prefix}/row[{gr.index + 1}]",
                            ))
                    md, preamble, tbl_partial = _table_to_markdown(node, nearby_notes=notes_here)
                    partial |= tbl_partial
                    if md:
                        drop, pres = is_suspicious_text(md, quoted_node=quoted_here)
                        if drop:
                            injection = True
                            return
                        quoted_preserved |= pres
                        # Emit large tables as their own section(s) so row headers stay attached.
                        if len(md) > 600:
                            flush_section()
                            lines = md.splitlines()
                            # Keep top 1-2 header lines repeating on chunk splits.
                            head_lines = lines[:2] if len(lines) >= 2 and re.search(r"[A-Za-z]", lines[0]) else lines[:1]
                            hdr_text = "\n".join(head_lines)
                            buf: list[str] = list(head_lines)
                            buf_len = len(hdr_text)
                            chunk_n = 0
                            for ln in lines[len(head_lines):]:
                                if len(buf) > len(head_lines) and buf_len + len(ln) + 1 > MAX_SLICE_BYTES - 320:
                                    chunk_n += 1
                                    sections.append(Section(
                                        "table", current_heading, doc_title, "\n".join(buf),
                                        f"tbl[{sec_counter + 1}.{chunk_n}]", preamble=preamble,
                                    ))
                                    buf = list(head_lines)
                                    buf_len = len(hdr_text)
                                buf.append(ln)
                                buf_len += len(ln) + 1
                            if len(buf) > 0:
                                chunk_n += 1
                                sections.append(Section(
                                    "table", current_heading, doc_title, "\n".join(buf),
                                    f"tbl[{sec_counter + 1}.{chunk_n}]", preamble=preamble,
                                ))
                        else:
                            current_parts.append((f"{preamble}\n" if preamble else "") + md)
                            if current_kind == "section" and len(md) > 120:
                                current_kind = "table"
                    return
                if tag in {"p", "li", "dd", "blockquote", "pre", "figcaption"}:
                    raw_t = element_text(node)
                    txt = raw_t.strip("\r\n") if tag == "pre" else _clean_line(raw_t)
                    if not txt:
                        return
                    drop, pres = is_suspicious_text(txt, quoted_node=quoted_here)
                    if drop:
                        injection = True
                        return
                    quoted_preserved |= pres
                    if len(txt.encode("utf-8")) > MAX_SLICE_BYTES:
                        partial = True
                    if tag == "dt":
                        current_parts.append(txt + ":")
                    else:
                        current_parts.append(txt)
                    return
                # Generic container: recurse into children (also flush any direct bare text).
                lead = _clean_line(node.text or "")
                if lead and len(lead) >= 15:
                    drop, pres = is_suspicious_text(lead, quoted_node=quoted_here)
                    if drop:
                        injection = True
                    else:
                        quoted_preserved |= pres
                        current_parts.append(lead)
                for child in node:
                    walk(child, quoted=quoted_here)
                    tail = _clean_line(child.tail or "")
                    if tail and len(tail) >= 15:
                        drop, pres = is_suspicious_text(tail, quoted_node=quoted_here)
                        if drop:
                            injection = True
                        else:
                            quoted_preserved |= pres
                            current_parts.append(tail)

            walk(target)
            flush_section()

    key = f"{download.final_url}\n{download.media_type}\n{download.charset}\n".encode()
    version = hashlib.sha256(key + download.body).hexdigest()
    return SimpleDocument(
        download.final_url, version, timestamp, doc_title,
        tuple(sections), partial, injection, quoted_preserved,
        etag=download.etag, last_modified=download.last_modified, pdf_coverage=pdf_coverage,
        table_rows=tuple(table_rows),
    )


def _best_window(body: str, query_terms: set[str], max_bytes: int, *, is_table: bool = False) -> str:
    """When a single section exceeds max_bytes, pick a contiguous window centered on
    the highest-scoring paragraph/row region inside that SAME section (never mixing sections).
    """
    if len(body.encode("utf-8")) <= max_bytes:
        return body
    sep = "\n" if is_table else "\n\n"
    units = [u for u in body.split(sep) if u.strip()]
    if len(units) <= 1:
        return body[:max_bytes]

    # Always keep the first 1-2 header lines of a table so column labels stay bound.
    prefix_units = units[:2] if is_table and len(units) >= 2 else []
    prefix_text = sep.join(prefix_units)
    body_units = units[len(prefix_units):]
    if not body_units:
        return body[:max_bytes]

    scores = []
    for u in body_units:
        ut = set(WORD_RE.findall(u.casefold()))
        hits = len(ut & query_terms)
        scores.append(hits + 0.05 * (hits > 0))
    best_i = max(range(len(scores)), key=lambda i: scores[i])

    lo = hi = best_i
    budget = max_bytes - (len(prefix_text.encode("utf-8")) + 2 if prefix_text else 0)
    used = len(body_units[best_i].encode("utf-8"))
    if used > budget:
        return (prefix_text + sep if prefix_text else "") + body_units[best_i][:budget]

    # Expand symmetrically outward from the best-matching paragraph/row.
    while True:
        expanded = False
        if hi + 1 < len(body_units):
            add = len(body_units[hi + 1].encode("utf-8")) + len(sep)
            if used + add <= budget:
                hi += 1
                used += add
                expanded = True
        if lo > 0:
            add = len(body_units[lo - 1].encode("utf-8")) + len(sep)
            if used + add <= budget:
                lo -= 1
                used += add
                expanded = True
        if not expanded:
            break
    core = sep.join(body_units[lo:hi + 1])
    return f"{prefix_text}{sep}{core}" if prefix_text else core


def _score_sections(query: str, sections: tuple[Section, ...]) -> tuple[list[tuple[float, int]], set[str]]:
    """Score sections with transparent BM25 + IDF coverage + heading/bigram/compound/year signals."""
    q_words = list(dict.fromkeys(w for w in terms(query) if w not in STOP_WORDS))[:48]
    if not q_words or not sections:
        return [], set()

    q_set = set(q_words)
    wanted_years = set(YEAR_RE.findall(query))
    compounds = list(dict.fromkeys(c.casefold() for c in COMPOUND_RE.findall(query) if len(c) >= 4))[:8]
    bigrams = list(dict.fromkeys(
        (q_words[i], q_words[i + 1]) for i in range(len(q_words) - 1) if q_words[i] != q_words[i + 1]
    ))[:20]

    records = [(s.heading, s.body) for s in sections]
    match_expr = " OR ".join(f'"{w}"' for w in q_words)
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE VIRTUAL TABLE docs USING fts5(title, body)")
        conn.executemany("INSERT INTO docs VALUES (?, ?)", records)
        raw_hits = conn.execute(
            "SELECT rowid - 1, -bm25(docs, 2.0, 1.0) FROM docs WHERE docs MATCH ?",
            (match_expr,),
        ).fetchall()
    finally:
        conn.close()

    if not raw_hits:
        return [], q_set

    best_bm25 = max((sc for _, sc in raw_hits), default=1.0) or 1.0
    total_docs = max(len(sections), len(raw_hits))
    df: Counter[str] = Counter()
    cached = []
    for idx, bm25_s in raw_hits:
        sec = sections[idx]
        h_toks = terms(sec.heading)
        b_toks = terms(sec.body)
        all_set = set(h_toks) | set(b_toks)
        for w in q_words:
            if w in all_set:
                df[w] += 1
        cached.append((idx, bm25_s, sec, h_toks, b_toks, all_set))

    idfs = {w: math.log1p((total_docs + 1) / (df[w] + 1)) for w in q_words}
    total_idf = sum(idfs.values()) or 1.0

    table_intent = bool(TABLE_ROW_QUERY.search(query))
    scored = []
    for idx, bm25_s, sec, h_toks, b_toks, all_set in cached:
        idf_cov = sum(idfs[w] for w in q_words if w in all_set) / total_idf
        bm_norm = bm25_s / best_bm25
        heading_cov = len(set(h_toks) & q_set) / max(1, len(q_set))
        doc_bigrams = {(t[i], t[i + 1]) for t in (h_toks, b_toks) for i in range(len(t) - 1)}
        bigram_bonus = 0.0
        if bigrams:
            bg_hits = sum(bg in doc_bigrams for bg in bigrams)
            bigram_bonus = min(0.35, 0.30 * bg_hits / len(bigrams) + (0.08 if bg_hits else 0.0))
        comp_bonus = 0.0
        if compounds:
            low_all = f"{sec.heading} {sec.body}".casefold()
            c_hits = sum(c in low_all for c in compounds)
            if c_hits:
                comp_bonus = min(0.75, 0.55 * c_hits / len(compounds) + 0.20 * (c_hits == len(compounds)))
        year_bonus = 0.0
        if wanted_years:
            sec_years = set(YEAR_RE.findall(sec.heading)) | set(YEAR_RE.findall(sec.body[:600]))
            if wanted_years & sec_years:
                year_bonus = 0.20

        total = 0.90 * idf_cov + 0.55 * bm_norm + 0.25 * heading_cov + bigram_bonus + comp_bonus + year_bonus
        if BACKMATTER_HEADING.search(sec.heading):
            total *= 0.35
        if len(sec.body) < 40 and comp_bonus == 0:
            total *= 0.40
        if not sec.heading and sec.kind == "section" and len(sec.body) < 500:
            lines = [ln for ln in sec.body.splitlines() if ln.strip()]
            avg_len = len(sec.body) / max(1, len(lines))
            if len(lines) >= 6 and avg_len < 28:
                total *= 0.35
        if sec.kind == "table" and table_intent:
            total += 0.30
        scored.append((total, idx))

    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return scored, q_set


def _token_jaccard(a: str, b: str) -> float:
    sa = set(WORD_RE.findall(a.casefold()))
    sb = set(WORD_RE.findall(b.casefold()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _merge_same_table_rows(
    ranked_rows: list[tuple[float, int]], table_rows: tuple[Section, ...], q_set: set[str],
    *, max_groups: int = 4, max_rows_per_group: int = 5, max_bytes: int = 2600,
) -> list[tuple[float, Section]]:
    """Group top-matching structured html_grid rows from the same table so multi-line
    financial or registry answers stay intact with shared unit/period context once.
    """
    if not ranked_rows:
        return []
    groups: list[tuple[float, str, list[int]]] = []
    by_prefix: dict[str, int] = {}
    for score, idx in ranked_rows[:24]:
        loc = table_rows[idx].locator
        prefix = loc.rsplit("/row[", 1)[0] if "/row[" in loc else loc
        if prefix in by_prefix:
            gi = by_prefix[prefix]
            if len(groups[gi][2]) < max_rows_per_group:
                groups[gi][2].append(idx)
        elif len(groups) < max_groups:
            by_prefix[prefix] = len(groups)
            groups.append((score, prefix, [idx]))

    merged: list[tuple[float, Section]] = []
    for base_score, prefix, idxs in groups:
        # Preserve table row order inside the group.
        idxs.sort(key=lambda i: table_rows[i].locator)
        anchor = table_rows[idxs[0]]
        common: list[str] = []
        body_lines: list[str] = []
        seen_lines: set[str] = set()
        total_b = 0
        for row_i in idxs:
            for ln in table_rows[row_i].body.splitlines():
                clean = ln.strip()
                if not clean or clean in seen_lines:
                    continue
                add_b = len(clean.encode("utf-8")) + 1
                if total_b + add_b > max_bytes and body_lines:
                    continue
                seen_lines.add(clean)
                if "|" in clean or ":" in clean:
                    body_lines.append(clean)
                else:
                    common.append(clean)
                total_b += add_b
        text = "\n".join(common + body_lines).strip()
        if not text:
            continue
        merged.append((
            base_score,
            Section("table", anchor.heading, anchor.doc_title, text, f"{prefix}/grp[{len(idxs)}]"),
        ))
    return merged


def select_simple_sections(
    query: str,
    sections: tuple[Section, ...],
    *,
    limit: int = DEFAULT_OUTLINE,
    max_slice_bytes: int = MAX_SLICE_BYTES,
) -> list[tuple[Section, str]]:
    """Rank coherent sections using straightforward BM25 + IDF coverage + heading bonus.

    Returns list of (Section, rendered_open_content).
    """
    if not sections:
        return []
    scored, q_set = _score_sections(query, sections)
    if not scored:
        return [(s, s.render(_best_window(s.body, q_set, max_slice_bytes - 240, is_table=s.kind == "table"))) for s in sections[:limit]]

    results: list[tuple[Section, str]] = []
    seen_texts: set[str] = set()
    for _, idx in scored:
        if len(results) >= limit:
            break
        sec = sections[idx]
        overhead = min(400, len(sec.render("").encode("utf-8")) + 4)
        window = _best_window(sec.body, q_set, max(600, max_slice_bytes - overhead), is_table=sec.kind == "table")
        rendered = sec.render(window)
        sig = " ".join(rendered.split()).casefold()
        if sig in seen_texts:
            continue
        seen_texts.add(sig)
        results.append((sec, rendered))
    return results


def select_hybrid_pool(
    query: str,
    doc: SimpleDocument,
    *,
    limit: int = 8,
    max_slice_bytes: int = MAX_SLICE_BYTES,
) -> HybridPool:
    """Combine Architecture B's coherent sections with Architecture A's precise
    html_grid financial/structured table rows, deduplicating overlapping candidates.
    """
    q_set = set(terms(query)) - STOP_WORDS
    sec_scored, _ = _score_sections(query, doc.sections)
    row_scored: list[tuple[float, int]] = []
    if doc.table_rows:
        row_scored, _ = _score_sections(query, doc.table_rows)

    table_intent = bool(TABLE_ROW_QUERY.search(query))
    combined: list[tuple[float, Section, str]] = []

    # Stream 1: top-6 coherent Architecture B sections.
    for score, idx in sec_scored[:6]:
        sec = doc.sections[idx]
        overhead = min(400, len(sec.render("").encode("utf-8")) + 4)
        window = _best_window(sec.body, q_set, max(600, max_slice_bytes - overhead), is_table=sec.kind == "table")
        combined.append((score, sec, sec.render(window)))

    # Stream 2: top-4 grouped structured html_grid table rows (exact period/unit binding).
    row_groups = _merge_same_table_rows(row_scored, doc.table_rows, q_set, max_groups=4)
    for score, grp_sec in row_groups:
        # Mildly favor crisp header-bound table rows when query asks for tabular/financial facts.
        adj = score + (0.28 if table_intent else 0.05)
        combined.append((adj, grp_sec, grp_sec.render()))

    if not combined and doc.sections:
        fallback_sec = doc.sections[0]
        return HybridPool([(fallback_sec, fallback_sec.render(_best_window(fallback_sec.body, q_set, max_slice_bytes - 240)))], [0.0], 0.0, False)

    combined.sort(key=lambda t: (-t[0], 0 if t[1].locator.startswith("hgrid/") else 1))
    items: list[tuple[Section, str]] = []
    scores: list[float] = []
    seen_sigs: list[str] = []
    for score, sec, rendered in combined:
        if len(items) >= limit:
            break
        norm = " ".join(rendered.split()).casefold()
        if any(norm == prev or _token_jaccard(norm, prev) >= 0.80 for prev in seen_sigs):
            continue
        seen_sigs.append(norm)
        items.append((sec, rendered))
        scores.append(score)

    top_cov = 0.0
    if items and q_set:
        top_terms = set(terms(items[0][1]))
        top_cov = len(top_terms & q_set) / len(q_set)
    has_table_comp = sum(1 for s, _ in items[:4] if s.kind == "table") >= 2
    return HybridPool(items=items, scores=scores, top_coverage=top_cov, has_table_competition=has_table_comp)


def simple_find_order(candidates: Iterable[Candidate], *, limit: int = 10) -> list[Candidate]:
    """Preserve raw upstream provider order (deduplicating URLs only)."""
    seen: set[str] = set()
    out: list[Candidate] = []
    for c in candidates:
        if c.url in seen:
            continue
        seen.add(c.url)
        out.append(c)
        if len(out) >= limit:
            break
    return out


class SimpleSliceStore:
    def __init__(self, capacity: int = 4096, ttl: float = 900.0):
        self.items = ExpiringStore[tuple[OpenResponse, int]](capacity, ttl)

    def register(
        self, url: str, doc: SimpleDocument, selected: list[tuple[Section, str]], warnings: list[Warning],
        *, scope: str = "",
    ) -> list[OutlineEntry]:
        outline: list[OutlineEntry] = []
        for pos, (sec, content) in enumerate(selected):
            ident = f"{scope}\n{url}\n{doc.version}\n{sec.locator}\n{pos}\n{hashlib.sha256(content.encode('utf-8')).hexdigest()[:16]}".encode()
            sid = base64.urlsafe_b64encode(hashlib.sha256(ident).digest()[:16]).decode().rstrip("=")
            self.items.put(
                (scope, url, sid),
                (
                    OpenResponse(slice_id=sid, kind=sec.kind, content=content, date=doc.date, warnings=list(warnings)),
                    pos,
                ),
            )
            title = (sec.heading or sec.doc_title or sec.body[:70]).strip()[:85]
            outline.append(OutlineEntry(slice_id=sid, kind=sec.kind, title=title, tokens=estimate_tokens(content)))
        return outline

    def open(self, url: str, slice_id: str, *, scope: str = "") -> tuple[OpenResponse, int] | None:
        return self.items.get((scope, url, slice_id))
