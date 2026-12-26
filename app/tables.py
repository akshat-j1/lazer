from collections.abc import Callable, Iterable
from dataclasses import dataclass
import re

MAX_ROWS = 400
MAX_COLUMNS = 64
UNIT_NOTE = re.compile(
    r"\b(?:unaudited|units?\s*:|(?:amounts?|figures?|values?)\s+(?:are\s+)?(?:reported\s+|shown\s+|stated\s+|expressed\s+)?in\b"
    r"|(?:in|of)\s+(?:thousands|millions|billions)\b"
    r"|(?:USD|EUR|GBP|CAD|AUD|JPY|CHF|INR)\s+(?:thousands|millions|billions)\b"
    r"|(?:thousands|millions|billions)\s+of\b|except per share\b)"
    r"|[($€£]\s?(?:000s?|m|mn|bn)\b",
    re.I,
)
PERIOD_YEAR = re.compile(
    r"(?:(?:FY\s*)?(?:19|20)\d{2}"
    r"|(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z.]*\s+\d{1,2},?\s+(?:19|20)\d{2})"
    r"|(?:\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z.]*,?\s+(?:19|20)\d{2})"
    r"|(?:(?:19|20)\d{2}-\d{2}-\d{2})"
    r"|(?:Q[1-4]\s+(?:FY\s*)?(?:19|20)\d{2}))",
    re.I,
)
VALUE_LIKE = re.compile(r"^[+−–-]?[€£$¥]?\s*\(?[\d,]+(?:\.\d+)?\)?%?$")
SECTION_ROW_MAX = 80
CURRENCY_OR_PAREN = {"$", "£", "€", "¥", "(", "$(", "£(", "€(", "¥(", "($", "(£", "(€", "(¥"}
AXIS_TITLE = re.compile(r"^(?:item|line item|metric|category|asset|account|description|segment|region|class)s?$", re.I)
NOTE_START = re.compile(r"^\s*(?:\[(\w{1,3})\]|\((\w{1,3})\)|([*†‡]))\s*")
NOTE_REF = re.compile(r"\[(\w{1,3})\]|(?<=\S)\s*([*†‡])|(?<=\S)\s+\((\w{1,3})\)$")


@dataclass(eq=False, slots=True)
class Cell:
    text: str
    header: bool = False
    scope: str = ""
    identifier: str = ""
    references: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TableRow:
    title: str
    text: str
    index: int


def normalize(text: str) -> str:
    return " ".join(text.split())


def unique_text(parts: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(part for part in parts if part))


def row_spans(node, rows_left: int) -> tuple[int, int] | None:
    try:
        colspan = int(node.get("colspan", "1"))
        rowspan = int(node.get("rowspan", "1"))
    except ValueError:
        return None
    if not (1 <= colspan <= MAX_COLUMNS and 0 <= rowspan <= MAX_ROWS):
        return None
    return min(rowspan or rows_left, rows_left), colspan


def html_grid(table, text_of: Callable, prior_notes: list[str]) -> tuple[list[TableRow], bool]:
    rows = table.xpath("./thead/tr | ./tbody/tr | ./tr | ./tfoot/tr")
    if not rows or len(rows) > MAX_ROWS:
        return [], True
    # Row spans stop at the boundary of a row group. Direct children are one implicit group.
    group_end = [len(rows)] * len(rows)
    for index in range(len(rows) - 2, -1, -1):
        group_end[index] = group_end[index + 1] if rows[index].getparent() == rows[index + 1].getparent() else index + 1
    grid: list[dict[int, Cell]] = [{} for _ in rows]
    id_map: dict[str, Cell] = {}
    head_count = 0
    footer_notes: list[str] = []
    data_started = False
    partial = False
    year_header = next((
        index for index, row in enumerate(rows[:10])
        if sum(
            bool(PERIOD_YEAR.fullmatch(txt := normalize(text_of(cell))))
            for cell in row.xpath("./th | ./td")
        ) >= 2
    ), -1)
    preamble_notes: list[str] = []
    for i, row in enumerate(rows):
        group = row.getparent().tag
        nodes = row.xpath("./th | ./td")
        if group == "tfoot" and len(nodes) == 1:
            footer_notes.append(normalize(text_of(nodes[0])))
            continue
        row_texts = [normalize(text_of(n)) for n in nodes]
        non_empty = [t for t in row_texts if t]
        # Skip completely empty layout spacer rows before data begins.
        if not data_started and not non_empty:
            continue
        # Capture unit/date context notes embedded in top preamble rows (e.g. "(In millions)").
        if year_header >= 0 and i <= year_header:
            for txt in non_empty:
                if len(txt) <= 120 and (UNIT_NOTE.search(txt) or (i == year_header and txt.endswith(","))):
                    preamble_notes.append(txt)
        inferred_header = bool(
            len(nodes) >= 2 and all(n.tag == "th" and n.get("scope") not in {"row", "rowgroup"} for n in nodes[1:])
            and nodes[0].get("scope") not in {"row", "rowgroup"}
        )
        if not data_started and (group == "thead" or inferred_header or i <= year_header):
            head_count = i + 1
        elif non_empty:
            data_started = True
        column = 0
        for node in nodes:
            spans = row_spans(node, group_end[i] - i)
            if spans is None:
                return [], True
            height, width = spans
            while column in grid[i]:
                column += 1
            if column + width > MAX_COLUMNS:
                return [], True
            if any(x in grid[y] for y in range(i, i + height) for x in range(column, column + width)):
                return [], True
            if node.xpath(".//table"):
                raw = text_of(node, exclude_nested_tables=True)
                partial = True
            else:
                raw = text_of(node)
            cell = Cell(
                normalize(raw), node.tag == "th", node.get("scope", "").lower(),
                node.get("id", ""), tuple(node.get("headers", "").split()),
            )
            if cell.identifier:
                id_map[cell.identifier] = cell
            for y in range(i, i + height):
                for x in range(column, column + width):
                    grid[y][x] = cell
            column += width
    width = max((max(row, default=-1) + 1 for row in grid), default=0)
    if width < 2:
        return [], True
    matrix = [[row.get(column) for column in range(width)] for row in grid]
    caption = normalize(" ".join(text_of(node) for node in table.xpath("./caption")))
    if not head_count and (
        "infobox" in table.get("class", "").lower().split()
        or any(row[0] is not None and row[0].scope == "row" for row in matrix)
    ):
        key_values = []
        for index, row in enumerate(matrix):
            entries = list(dict.fromkeys(cell for cell in row if cell is not None))
            if len(entries) == 2 and entries[0].header and entries[1].text:
                label, value = entries
                text = "\n".join(unique_text([caption, *prior_notes, f"{label.text}: {value.text}"]))
                key_values.append(TableRow(label.text, text, index))
            elif len(entries) > 1:
                partial = True
        if key_values:
            return key_values, partial
    return rows_from_grid(
        matrix, head_count, [caption, *prior_notes, *preamble_notes, *footer_notes], id_map, partial=partial,
    )


def rows_from_grid(
    grid: list[list[Cell | None]],
    head_count: int,
    notes: list[str],
    id_map: dict[str, Cell] | None = None,
    *,
    partial: bool = False,
) -> tuple[list[TableRow], bool]:
    if not grid or not grid[0] or head_count >= len(grid):
        return [], True
    references = id_map or {}
    by_column = [
        unique_text(
            cell.text for row in grid[:head_count]
            if (cell := row[column]) is not None and cell.scope not in {"row", "rowgroup"}
        )
        for column in range(len(grid[0]))
    ]
    axis_columns = {
        i for i, path in enumerate(by_column[:4])
        if i == 0 or (path and AXIS_TITLE.fullmatch(path[-1]))
    }
    common_notes = []
    footnotes = {}
    for note in unique_text(notes):
        marker = NOTE_START.match(note)
        if marker:
            key = next(part for part in marker.groups() if part)
            footnotes[key] = note
        else:
            common_notes.append(note)

    result = []
    section_label = ""
    for index, row in enumerate(grid[head_count:], start=head_count):
        entries = list(dict.fromkeys(cell for cell in row if cell is not None))
        non_empty_entries = [cell for cell in entries if cell.text]
        if not non_empty_entries:
            continue
        if all(cell.header and cell.scope in {"", "col", "colgroup"} for cell in entries):
            if all(not cell.text or cell.text in by_column[column] for column, cell in enumerate(row) if cell):
                continue
            partial = True  # A new header group needs its own table context.
            break
        if len(non_empty_entries) == 1:
            solo = non_empty_entries[0].text
            # Track section subheaders (e.g. "ASSETS:", "Current assets:", "Liabilities:")
            # so subsequent rows keep their statement side/group context.
            if len(solo) <= SECTION_ROW_MAX and not VALUE_LIKE.fullmatch(solo):
                if solo.rstrip().endswith(":") or solo.isupper():
                    section_label = solo.rstrip(":")
            continue
        if any(cell is None for cell in row):
            partial = True
        labels, data = [], []
        for cell in entries:
            columns = [column for column, value in enumerate(row) if value is cell]
            if cell.scope in {"row", "rowgroup"} or (
                not data and (
                    all(column in axis_columns for column in columns)
                    or (0 in columns and all(not by_column[column] for column in columns))
                )
            ):
                if cell.text:
                    labels.append(cell.text)
                continue
            associated = [references[ref] for ref in cell.references if ref in references]
            labels.extend(h.text for h in associated if h.scope in {"row", "rowgroup"} or h in entries[:1])
            explicit = unique_text(
                h.text for h in associated if h.scope in {"col", "colgroup"} or (h not in entries and h.scope == "")
            )
            if explicit:
                aligned = [[part for part in by_column[column] if part in explicit] for column in columns]
                if len(columns) > 1 and {part for path in aligned for part in path} == set(explicit):
                    header = " / ".join(unique_text(" › ".join(path) for path in aligned))
                else:
                    header = " › ".join(explicit)
            else:
                header = " / ".join(unique_text(" › ".join(by_column[column]) for column in columns))
            if not header:
                if not cell.text:
                    # Purely empty spacer cell between columns (common in financial layouts).
                    continue
                partial = True
                continue
            if not explicit and any(not by_column[column] for column in columns):
                partial = True
            if data and data[-1][0] == header:
                previous = data[-1][1]
                if not cell.text and previous:
                    # Ignore empty trailing spacer cell under the same period header.
                    continue
                if previous in CURRENCY_OR_PAREN or (cell.text == ")" and "(" in previous and ")" not in previous):
                    data[-1] = (header, previous + cell.text)
                    continue
                if not previous and cell.text:
                    data[-1] = (header, cell.text)
                    continue
            data.append((header, cell.text))
        if not (labels and data):
            continue
        if section_label and section_label.casefold() not in " ".join(labels).casefold():
            label = f"{section_label} › " + " › ".join(unique_text(labels))
        else:
            label = " › ".join(unique_text(labels))
        body = " | ".join(f"{key}: {value}" if value else f"{key}:" for key, value in data)
        row_text = f"{label} | {body}"
        referenced = {
            part for match in NOTE_REF.finditer(row_text) for part in match.groups() if part
        }
        # A terminal parenthesized number on its own is accounting notation, not a footnote.
        for _, value in data:
            if re.fullmatch(r"\(\d{1,3}\)", value):
                referenced.discard(value[1:-1])
        attached = [note for marker, note in footnotes.items() if marker in referenced]
        text = "\n".join(unique_text([*common_notes, row_text, *attached]))
        headers = " | ".join(unique_text(key for key, _ in data))
        result.append(TableRow(f"{label} | {headers}", text, index))
    return result, partial or not result
