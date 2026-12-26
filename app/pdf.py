from collections.abc import Iterable
from dataclasses import dataclass
from io import BytesIO
from statistics import median
from time import monotonic
from typing import TYPE_CHECKING
import re
import zlib

import pdfplumber
from pdfminer.pdfexceptions import PDFException
from pdfminer.pdfpage import PDFPage
from pdfminer.psparser import PSException
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from .tables import Cell, NOTE_START, UNIT_NOTE, rows_from_grid

if TYPE_CHECKING:
    from .parsing import Extractor

MAX_PAGES = 40
MAX_PAGE_CHARS = 60000
MAX_PAGE_EDGES = 1600
PARSE_SECONDS = 8
YEAR = re.compile(r"(?:FY)?(?:19|20)\d{2}", re.I)
NUMBER = re.compile(r"[+−–-]?(?:[€£$]\s*)?\(?[\d,.]+\)?%?|[–—-]")
BBox = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Line:
    words: tuple[dict, ...]

    @property
    def text(self):
        return " ".join(word["text"] for word in self.words)

    @property
    def box(self) -> BBox:
        return (
            self.words[0]["x0"], min(word["top"] for word in self.words),
            self.words[-1]["x1"], max(word["bottom"] for word in self.words),
        )

    @property
    def size(self):
        return median(word["size"] for word in self.words)


def line_groups(words: Iterable[dict]) -> list[Line]:
    lines: list[list[dict]] = []
    for word in sorted(words, key=lambda word: (word["top"], word["x0"])):
        if not lines or abs(word["top"] - lines[-1][0]["top"]) > 3:
            lines.append([])
        lines[-1].append(word)
    return [Line(tuple(sorted(line, key=lambda word: word["x0"]))) for line in lines]


def split_runs(line: Line) -> list[Line]:
    runs: list[list[dict]] = [[]]
    for word in line.words:
        if runs[-1] and word["x0"] - runs[-1][-1]["x1"] >= 30:
            runs.append([])
        runs[-1].append(word)
    return [Line(tuple(run)) for run in runs]


def in_box(word: dict, box: BBox) -> bool:
    x = (word["x0"] + word["x1"]) / 2
    y = (word["top"] + word["bottom"]) / 2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def union_box(boxes: Iterable[BBox]) -> BBox:
    values = list(boxes)
    return (
        min(box[0] for box in values), min(box[1] for box in values),
        max(box[2] for box in values), max(box[3] for box in values),
    )


def position(box: BBox) -> str:
    return ",".join(f"{point:.1f}" for point in box)


def reading_order(lines: list[Line], width: float) -> list[Line]:
    if len(lines) < 4:
        return lines
    runs_by_line = [split_runs(line) for line in lines]
    boxes = [run.box for runs in runs_by_line for run in runs]
    options = []
    for index in range(33, 68, 2):
        gutter = width * index / 100
        left = [box for box in boxes if box[0] < width * .33 and box[2] <= gutter]
        right = [
            box for box in boxes if box[0] >= max(gutter, width * .42) and box[2] - box[0] >= 26
        ]
        if len(left) < 2 or len(right) < 2:
            continue
        lo = max(left[0][1], right[0][1])
        hi = min(left[-1][3], right[-1][3])
        if hi - lo < 16:
            continue
        left_count = sum(lo - 12 <= box[1] <= hi + 12 for box in left)
        right_count = sum(lo - 12 <= box[1] <= hi + 12 for box in right)
        crosses = sum(box[0] < gutter < box[2] and lo <= box[1] <= hi for box in boxes)
        support = min(left_count, right_count) - crosses
        options.append((support, -abs(gutter - width / 2), gutter))
    support, _, gutter = max(options, default=(0, 0, 0))
    if support < 2:
        return lines
    ordered, left, right = [], [], []

    def flush():
        ordered.extend(left)
        ordered.extend(right)
        left.clear()
        right.clear()

    for line, runs in zip(lines, runs_by_line, strict=True):
        if any(run.box[0] < gutter < run.box[2] for run in runs):
            flush()
            ordered.append(line)
        else:
            for run in runs:
                (left if run.box[2] <= gutter else right).append(run)
    flush()
    return ordered


def header_depth(grid: list[list[Cell | None]]) -> int:
    for index, row in enumerate(grid[:5]):
        entries = list(dict.fromkeys(cell for cell in row[1:] if cell and cell.text))
        non_year_numbers = [cell for cell in entries if NUMBER.fullmatch(cell.text) and not YEAR.fullmatch(cell.text)]
        if index and non_year_numbers:
            return index
        if index and len(entries) >= 2 and any(YEAR.fullmatch(cell.text) for cell in grid[index - 1][1:] if cell):
            return index
    return 1 if len(grid) > 1 else 0


def table_context(lines: list[Line], box: BBox) -> list[str]:
    notes = []
    for line in lines:
        left, top, right, bottom = line.box
        aligned = right >= box[0] and left <= box[2]
        adjacent = 0 <= box[1] - bottom <= 42 or 0 <= top - box[3] <= 32
        if aligned and adjacent and (UNIT_NOTE.search(line.text) or NOTE_START.match(line.text)):
            notes.append(line.text)
    return notes


def ruled_grid(table) -> list[list[Cell | None]]:
    boxes = [tuple(round(point, 2) for point in box) for box in table.cells]
    xs = sorted({point for x0, _, x1, _ in boxes for point in (x0, x1)})
    ys = sorted({point for _, top, _, bottom in boxes for point in (top, bottom)})
    if not (2 < len(xs) <= 65 and 2 < len(ys) <= 401):
        return []
    values = {}
    for row, strings in zip(table.rows, table.extract(), strict=True):
        for box, value in zip(row.cells, strings, strict=True):
            if box is not None:
                values[tuple(round(point, 2) for point in box)] = Cell(" ".join((value or "").split()))
    x_index, y_index = {x: i for i, x in enumerate(xs)}, {y: i for i, y in enumerate(ys)}
    grid: list[list[Cell | None]] = [[None] * (len(xs) - 1) for _ in range(len(ys) - 1)]
    for box, cell in values.items():
        x0, top, x1, bottom = box
        for i in range(y_index[top], y_index[bottom]):
            for j in range(x_index[x0], x_index[x1]):
                if grid[i][j] is not None:
                    return []
                grid[i][j] = cell
    return grid


def numeric_alignment(lines: list[Line], start: int) -> tuple[list[list[Cell | None]], BBox] | None:
    header = lines[start]
    years = [word for word in header.words if YEAR.fullmatch(word["text"])]
    if not 2 <= len(years) <= 10:
        return None
    centers = [(word["x0"] + word["x1"]) / 2 for word in years]
    gutter = min(b - a for a, b in zip(centers, centers[1:]))
    if gutter < 30 or any(word["x0"] > centers[0] for word in header.words if word not in years):
        return None
    grid = [[Cell(""), *(Cell(year["text"]) for year in years)]]
    boxes = [header.box]
    for line in lines[start + 1:start + 60]:
        if line.box[1] - boxes[-1][3] > 23:
            break
        label = [word["text"] for word in line.words if word["x1"] < centers[0] - gutter * .37]
        if not label:
            break
        values: list[Cell | None] = [None] * len(centers)
        invalid = False
        for word in line.words[len(label):]:
            factor = (word["x0"] + word["x1"]) / 2
            slot = min(range(len(centers)), key=lambda index: abs(centers[index] - factor))
            if abs(centers[slot] - factor) > min(39, gutter * .40) or values[slot] or not NUMBER.fullmatch(word["text"]):
                invalid = True
                break
            values[slot] = Cell(word["text"])
        if invalid or sum(value is not None for value in values) < 2:
            break
        grid.append([Cell(" ".join(label)), *values])
        boxes.append(line.box)
    return (grid, union_box(boxes)) if len(grid) >= 3 else None


def page_tables(page, words: list[dict], extractor: "Extractor") -> list[BBox]:
    boxes = []
    lines = line_groups(words)
    if len(page.edges) <= MAX_PAGE_EDGES:
        for table in page.find_tables({"snap_tolerance": 2, "join_tolerance": 2})[:24]:
            box = table.bbox
            grid = ruled_grid(table)
            if not grid:
                extractor.partial = True
                continue
            headers = header_depth(grid)
            rows, partial = rows_from_grid(grid, headers, table_context(lines, box))
            extractor.partial |= partial
            # Preserve prose if a rule-based table hypothesis has no identifiable rows.
            if rows:
                boxes.append(box)
                for row in rows:
                    extractor.add("table", row.title, row.text,
                                  f"pdf/{page.page_number}/{position(box)}/row[{row.index + 1}]",
                                  layout=True, page=page.page_number)
    else:
        extractor.partial = True

    lines = line_groups(word for word in words if not any(in_box(word, box) for box in boxes))
    for index, line in enumerate(lines):
        if any(in_box(line.words[0], box) for box in boxes):
            continue
        candidate = numeric_alignment(lines, index)
        if candidate is None:
            continue
        grid, box = candidate
        rows, partial = rows_from_grid(grid, 1, table_context(lines, box))
        extractor.partial |= partial or len(grid) == 60
        if rows:
            boxes.append(box)
            for row in rows:
                extractor.add("table", row.title, row.text,
                              f"pdf/{page.page_number}/{position(box)}/row[{row.index + 1}]",
                              layout=True, page=page.page_number)
    return boxes


def page_prose(page, words: list[dict], boxes: list[BBox], extractor: "Extractor"):
    lines = line_groups(word for word in words if not any(in_box(word, box) for box in boxes))
    if not lines:
        return
    normal = median(line.size for line in lines)
    paragraph: list[Line] = []

    def flush():
        if paragraph:
            box = union_box(line.box for line in paragraph)
            extractor.add(
                "section", "", " ".join(line.text for line in paragraph),
                f"pdf/{page.page_number}/{position(box)}", page=page.page_number,
            )
            paragraph.clear()

    for line in reading_order(lines, page.width):
        x0, top, _, bottom = line.box
        if re.fullmatch(r"(?:Page\s+)?\d+", line.text, re.I) and (top < 32 or bottom > page.height - 35):
            continue
        if line.size >= max(normal + 1.8, normal * 1.2) and len(line.text) <= 160:
            flush()
            extractor.heading(1 if line.size >= normal * 1.5 else 2, line.text)
            continue
        if paragraph:
            prev_x, prev_top, _, prev_bottom = paragraph[-1].box
            if top <= prev_top or top - prev_bottom > 8 or abs(x0 - prev_x) > 18:
                flush()
        paragraph.append(line)
    flush()


def parse_pdf(body: bytes, extractor: "Extractor", selected: frozenset[int] | None = None) -> int:
    if b"%PDF-" not in body[:1024]:
        extractor.partial = True
        return 0
    laid_out = 0
    last = max(selected, default=0) if selected is not None else MAX_PAGES
    until = monotonic() + PARSE_SECONDS
    try:
        # pdfplumber's PDF.pages materializes the whole page tree. Own the input stream
        # and build one Page at a time so an early stop does not enumerate the rest.
        with BytesIO(body) as stream:
            pdf = pdfplumber.open(stream, unicode_norm="NFC")
            for number, raw_page in enumerate(PDFPage.create_pages(pdf.doc), start=1):
                if number > last:
                    extractor.partial |= selected is None
                    break
                if monotonic() >= until:
                    extractor.partial = True
                    break
                if selected is not None and number not in selected:
                    continue
                page = Page(pdf, raw_page, page_number=number)
                try:
                    if len(page.chars) > MAX_PAGE_CHARS:
                        extractor.partial = True
                        continue
                    words = page.extract_words(x_tolerance=2, y_tolerance=3, extra_attrs=["size"])
                    if not words:
                        extractor.partial = True
                        continue
                    laid_out += 1
                    extractor.headings.clear()
                    boxes = page_tables(page, words, extractor)
                    page_prose(page, words, boxes, extractor)
                finally:
                    page.close()
    except (PdfminerException, PDFException, PSException, ValueError, TypeError, KeyError, IndexError, OverflowError,
            NotImplementedError, RecursionError, zlib.error):
        extractor.partial = True
    return laid_out
