import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING
from enum import Enum
from itertools import islice

from lxml import etree, html

from .acquisition import Download
from .schemas import Kind
from .security import HIDDEN_STYLE, INVISIBLE, is_suspicious_text, safe_text as _safe_text
from .tables import NOTE_START, UNIT_NOTE, html_grid

if TYPE_CHECKING:
    from .pdf_index import PdfCoverage, PdfIndex

MAX_BLOCKS = 4800
MAX_EVIDENCE_BYTES = 4096
HEADING = re.compile(r"h([1-6])$")
HIDDEN_TAGS = {"script", "style", "noscript", "template", "nav", "footer", "form", "svg", "iframe"}
INLINE_TAGS = {
    "a", "abbr", "b", "bdi", "bdo", "br", "cite", "code", "del", "em", "i", "img", "ins",
    "kbd", "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var", "wbr",
}
SUSPICIOUS = None  # Deprecated alias; detection lives in app/security.py.
PARAGRAPHS = re.compile(r"\n\s*\n")
BREAK = re.compile(r"(?<=[.!?])[\"”’)]*\s+(?=[A-Z0-9“\"])", re.UNICODE)
ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|etc|fig|art|sec|no|vs|mr|ms|dr|prof|inc|ltd|cf)\.|(?:\b[A-Z]\.)+)$", re.I)


class Shape(Enum):
    PROSE = "prose"
    ATOMIC = "atomic"


@dataclass(frozen=True, slots=True)
class Block:
    kind: Kind
    title: str
    text: str
    locator: str
    shape: Shape
    page: int | None = None

    @property
    def content(self) -> str:
        return f"Page {self.page}\n{self.text}" if self.page is not None else self.text


@dataclass(frozen=True, slots=True)
class Snapshot:
    final_url: str
    version: str
    date: date | None
    blocks: tuple[Block, ...]
    partial: bool = False
    injection: bool = False
    pdf_coverage: "PdfCoverage | None" = None
    canonical: str | None = None
    document_title: str = ""
    content_digest: str = ""
    etag: str | None = None
    last_modified: str | None = None
    quoted_preserved: bool = False


def safe_text(text: str) -> str:
    return _safe_text(text)


def sentence_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    start = 0
    for match in BREAK.finditer(text):
        end = match.end()
        last = match.start() + len(match.group().rstrip())
        if ABBREVIATION.search(text[max(start, last - 20):last]):
            continue
        spans.append((start, last))
        start = end
    if start < len(text):
        spans.append((start, len(text)))
    return spans


def element_text(node, *, exclude_nested_tables=False, note_markers=False) -> str:
    parts = [node.text or ""]
    for child in node:
        if isinstance(child.tag, str) and not (exclude_nested_tables and child.tag == "table"):
            if child.tag == "br":
                parts.append("\n")
            elif child.tag == "sup" and note_markers:
                note = "".join(child.itertext()).strip()
                parts.append(f" [{note}]" if re.fullmatch(r"\w{1,3}", note) else note)
            else:
                parts.append(element_text(child, exclude_nested_tables=exclude_nested_tables, note_markers=note_markers))
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def table_text(node, *, exclude_nested_tables=False) -> str:
    return element_text(node, exclude_nested_tables=exclude_nested_tables, note_markers=True)


def document_date(root) -> date | None:
    for raw in root.xpath(
        "//meta[@property='article:published_time']/@content | "
        "//meta[@name='date']/@content | //meta[@itemprop='datePublished']/@content"
    ):
        try:
            return date.fromisoformat(raw[:10])
        except ValueError:
            continue
    return None


class Extractor:
    def __init__(self):
        self.blocks: list[Block] = []
        self.headings: list[tuple[int, str]] = []
        self.partial = False
        self.injection = False
        self.quoted_preserved = False

    def heading(self, level: int, raw: str):
        self.headings = [(depth, label) for depth, label in self.headings if depth < level]
        text = safe_text(raw)
        if text:
            self.headings.append((level, text[:200]))
        elif raw.strip():
            self.injection = True

    def add(
        self, kind: Kind, title: str, text: str, locator: str, *,
        layout: bool = False, page: int | None = None, quoted: bool = False,
    ):
        text = INVISIBLE.sub("", text).strip("\r\n" if layout else None)
        if not text.strip():
            return
        drop, preserved = is_suspicious_text(text, quoted_node=quoted)
        if drop:
            self.injection = True
            return
        if preserved:
            self.quoted_preserved = True
        label = safe_text(title)
        if title and not label:
            self.injection = True
            return
        if not layout:
            text = " ".join(text.split())
        cap = MAX_EVIDENCE_BYTES - (24 if page is not None else 0)
        atomic = layout or kind != "section"
        if len(text.encode("utf-8")) <= cap:
            self.append(kind, label, text, locator, page, atomic)
        elif atomic:
            self.partial = True
        else:
            first, last, size = None, 0, 0
            for start, end in sentence_spans(text):
                length = len(text[start:end].encode("utf-8"))
                if first is not None and size + length + 1 > cap:
                    self.append(kind, label, text[first:last], f"{locator}@{first}:{last}", page, False)
                    first, size = None, 0
                if length > cap:
                    self.partial = True
                    continue
                if first is None:
                    first = start
                else:
                    size += 1
                size += length
                last = end
            if first is not None:
                self.append(kind, label, text[first:last], f"{locator}@{first}:{last}", page, False)

    def append(self, kind, label, text, locator, page, atomic):
        if len(self.blocks) >= MAX_BLOCKS:
            self.partial = True
            return
        headings = [value for _, value in self.headings]
        context = " › ".join(headings)
        # Preserve the most specific context and reserve room for a table's row label.
        if label:
            title = f"{context[-96:]} · {label[:140]}" if context else label[:140]
        else:
            title = context[-180:] or safe_text(text)[:96]
        if page is not None:
            title = f"p. {page} · {title}"
        self.blocks.append(Block(kind, title, text, locator, Shape.ATOMIC if atomic else Shape.PROSE, page))

    def nearby_notes(self, table) -> list[str]:
        notes = []
        for item in (table, table.getparent()):
            if item is None:
                break
            for direction in (item.itersiblings(preceding=True), item.itersiblings()):
                for nearest in islice(direction, 2):
                    if nearest.tag not in {"p", "small", "figcaption", "div"} or nearest.find(".//table") is not None:
                        break
                    text = " ".join(element_text(nearest).split())
                    if len(text) <= 320 and (UNIT_NOTE.search(text) or NOTE_START.match(text)):
                        if safe_text(text):
                            notes.append(text)
                        else:
                            self.injection = True
        if self.headings and UNIT_NOTE.search(self.headings[-1][1]):
            notes.insert(0, self.headings[-1][1])
        return list(dict.fromkeys(notes))

    def walk(self, node, locator: str, *, label: str = "", quoted: bool = False):
        if len(self.blocks) >= MAX_BLOCKS:
            self.partial = True
            return
        quoted_here = quoted or (isinstance(node.tag, str) and node.tag in {"blockquote", "q", "code", "pre"})
        heading = HEADING.fullmatch(node.tag) if isinstance(node.tag, str) else None
        if heading:
            self.heading(int(heading[1]), element_text(node))
            return
        if node.tag == "table":
            rows, partial = html_grid(node, table_text, self.nearby_notes(node))
            self.partial |= partial
            for row in rows:
                self.add("table", row.title, row.text, f"{locator}/row[{row.index + 1}]", layout=True, quoted=quoted_here)
            # Nested tables are separate evidence sources, with no cells borrowed from a parent.
            for index, nested in enumerate(node.xpath(".//table[count(ancestor::table) = $depth]",
                                                    depth=len(node.xpath("ancestor::table")) + 1), start=1):
                self.walk(nested, f"{locator}/nested-table[{index}]", quoted=quoted_here)
            return
        if node.tag in {"pre", "figcaption"}:
            raw = element_text(node)
            if node.tag == "pre" and len(raw.encode("utf-8")) > MAX_EVIDENCE_BYTES:
                # Split large preformatted blocks (e.g. specs/code) instead of dropping them.
                chunks = [part for part in PARAGRAPHS.split(raw) if part.strip()]
                part_index = 0
                for chunk in chunks:
                    if len(chunk.encode("utf-8")) <= MAX_EVIDENCE_BYTES:
                        part_index += 1
                        self.add("section", label, chunk, f"{locator}/part[{part_index}]", layout=True, quoted=quoted_here)
                    else:
                        lines: list[str] = []
                        size = 0
                        for line in chunk.splitlines():
                            line_size = len(line.encode("utf-8")) + 1
                            if lines and size + line_size > MAX_EVIDENCE_BYTES:
                                part_index += 1
                                self.add("section", label, "\n".join(lines), f"{locator}/part[{part_index}]", layout=True, quoted=quoted_here)
                                lines, size = [], 0
                            if line_size > MAX_EVIDENCE_BYTES:
                                self.partial = True
                                continue
                            lines.append(line)
                            size += line_size
                        if lines:
                            part_index += 1
                            self.add("section", label, "\n".join(lines), f"{locator}/part[{part_index}]", layout=True, quoted=quoted_here)
            else:
                self.add("chart" if node.tag == "figcaption" else "section", label, raw, locator,
                         layout=node.tag == "pre", quoted=quoted_here)
            return

        pending = [node.text or ""]
        counts: Counter[str] = Counter()
        run = 0
        definition = ""
        for child in node:
            tag = child.tag
            if isinstance(tag, str):
                counts[tag] += 1
                if tag in INLINE_TAGS:
                    pending.append("\n" if tag == "br" else element_text(child))
                else:
                    if any(part.strip() for part in pending):
                        run += 1
                        self.add("section", label, "".join(pending), f"{locator}/text()[{run}]", quoted=quoted_here)
                    pending = []
                    child_locator = f"{locator}/{tag}[{counts[tag]}]"
                    outer_headings = self.headings.copy() if tag in {"article", "section", "aside"} else None
                    self.walk(child, child_locator, label=definition if tag == "dd" else "", quoted=quoted_here)
                    if outer_headings is not None:
                        self.headings = outer_headings
                    if tag == "dt":
                        definition = safe_text(element_text(child))
                    elif tag != "dd":
                        definition = ""
            if child.tail:
                pending.append(child.tail)
        if pending:
            self.add("section", label, "".join(pending), f"{locator}/text()[{run + 1}]", quoted=quoted_here)


def parse_html(body: bytes, charset: str | None, extractor: Extractor) -> tuple[date | None, str, str | None]:
    try:
        parser = html.HTMLParser(encoding=charset, no_network=True, recover=True)
    except LookupError:
        parser = html.HTMLParser(no_network=True, recover=True)
    try:
        root = html.document_fromstring(body, parser=parser)
    except (etree.ParserError, etree.XMLSyntaxError, ValueError):
        extractor.partial = bool(body)
        return None, "", None
    timestamp = document_date(root)
    titles = root.xpath("//head/title/text()")
    canonical_links = root.xpath("//head/link[contains(concat(' ', normalize-space(@rel), ' '), ' canonical ')]/@href")
    canonical = canonical_links[0][:4096] if len(set(canonical_links)) == 1 else None
    for node in list(root.iter()):
        if not isinstance(node.tag, str) or node.getparent() is None:
            continue
        if (
            node.tag in HIDDEN_TAGS or "hidden" in node.attrib or node.get("role") == "navigation"
            or node.get("aria-hidden", "").strip().lower() == "true"
            or HIDDEN_STYLE.search(node.get("style", ""))
        ):
            node.drop_tree()
    body_node = root.find("body")
    extractor.walk(body_node if body_node is not None else root, "/html/body" if body_node is not None else "/html")
    return timestamp, safe_text(titles[0])[:300] if titles else "", canonical


def parse_json(body: bytes, charset: str | None, extractor: Extractor) -> str:
    """Flatten bounded JSON metadata/records into searchable exact key-value blocks."""
    try:
        text = body.decode(charset or "utf-8", errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        extractor.partial = bool(body)
        return ""

    def emit(obj, path: str, depth: int):
        if len(extractor.blocks) >= MAX_BLOCKS:
            extractor.partial = True
            return
        if depth > 6:
            extractor.partial = True
            return
        if isinstance(obj, dict):
            scalars = []
            nested = []
            for key, value in obj.items():
                key_s = str(key)[:120]
                if isinstance(value, (dict, list)):
                    nested.append((key_s, value))
                else:
                    val_s = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
                    scalars.append(f"{key_s}: {val_s[:800]}")
            if scalars:
                joined = " | ".join(scalars)
                label = path or "JSON"
                extractor.add("table", label, joined, f"json/{path or 'root'}", layout=len(joined) <= MAX_EVIDENCE_BYTES)
            for key_s, value in nested[:200]:
                child_path = f"{path}.{key_s}" if path else key_s
                emit(value, child_path, depth + 1)
        elif isinstance(obj, list):
            if obj and all(not isinstance(item, (dict, list)) for item in obj[:20]):
                preview = ", ".join(str(item)[:200] for item in obj[:50])
                extractor.add("section", path or "JSON", preview, f"json/{path or 'root'}")
                if len(obj) > 50:
                    extractor.partial = True
            else:
                for idx, item in enumerate(obj[:200]):
                    emit(item, f"{path}[{idx}]", depth + 1)
                if len(obj) > 200:
                    extractor.partial = True
        else:
            extractor.add("section", path or "JSON", str(obj), f"json/{path or 'root'}")

    emit(data, "", 0)
    if isinstance(data, dict):
        for candidate_key in ("title", "label", "name"):
            val = data.get(candidate_key)
            if isinstance(val, str) and safe_text(val):
                return safe_text(val)[:300]
    return ""


REPEATED_NUMBER = re.compile(r"\b\d+\b")


def filter_running_chrome(blocks: list[Block]) -> tuple[Block, ...]:
    """Suppress short prose blocks repeated >= 5 times modulo page numbers (running headers/footers)."""
    if len(blocks) < 12:
        return tuple(blocks)
    templates: Counter[str] = Counter()
    keys: list[str | None] = []
    for block in blocks:
        if block.shape is Shape.PROSE and len(block.text) <= 120:
            key = REPEATED_NUMBER.sub("#", " ".join(block.text.split()).casefold())
            templates[key] += 1
            keys.append(key)
        else:
            keys.append(None)
    repeated = {key for key, count in templates.items() if count >= 5}
    if not repeated:
        return tuple(blocks)
    return tuple(block for block, key in zip(blocks, keys, strict=True) if key not in repeated)


def parse(download: Download, query: str = "", pdf_index: "PdfIndex | None" = None) -> Snapshot:
    extractor = Extractor()
    timestamp, title, canonical, coverage = None, "", None, None
    if download.media_type == "application/pdf":
        from .pdf import parse_pdf
        if pdf_index is None:
            parse_pdf(download.body, extractor)
        else:
            from .pdf_index import PdfCoverage, select_pages
            selected, matched = select_pages(pdf_index, query)
            laid_out = parse_pdf(download.body, extractor, selected)
            coverage = PdfCoverage(pdf_index.total, pdf_index.scanned, laid_out, pdf_index.text_limited, matched)
            extractor.partial |= laid_out < pdf_index.total
    elif download.media_type == "application/json":
        title = parse_json(download.body, download.charset, extractor)
    elif download.media_type == "text/plain":
        try:
            raw = download.body.decode(download.charset or "utf-8", errors="replace")
        except LookupError:
            raw = download.body.decode("utf-8", errors="replace")
        for index, paragraph in enumerate(PARAGRAPHS.split(raw), start=1):
            extractor.add("section", "", paragraph, f"paragraph[{index}]")
    elif download.body:
        timestamp, title, canonical = parse_html(download.body, download.charset, extractor)
    key = f"{download.final_url}\n{download.media_type}\n{download.charset}\n".encode()
    version = hashlib.sha256(key + download.body).hexdigest()
    return Snapshot(
        download.final_url, version, timestamp, filter_running_chrome(extractor.blocks),
        extractor.partial, extractor.injection,
        coverage, canonical, title, hashlib.sha256(download.body).hexdigest(),
        download.etag, download.last_modified, extractor.quoted_preserved,
    )
