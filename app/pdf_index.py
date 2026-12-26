from dataclasses import dataclass
from threading import Lock
from time import monotonic

import pypdfium2 as pdfium

from .retrieval import rank

PDFIUM_LOCK = Lock()
INDEX_PAGE_LIMIT = 512
INDEX_TEXT_LIMIT = 2_500_000
PAGE_TEXT_LIMIT = 32_000
LAYOUT_PAGE_LIMIT = 12
PROBE_SECONDS = 5


@dataclass(frozen=True, slots=True)
class PdfIndex:
    total: int
    scanned: int
    pages: tuple[tuple[int, str], ...]
    text_limited: bool


@dataclass(frozen=True, slots=True)
class PdfCoverage:
    total: int
    scanned: int
    laid_out: int
    text_limited: bool
    matched: bool

    def detail(self) -> str:
        text = f"PDF coverage: screened {self.scanned}/{self.total} pages and laid out {self.laid_out}."
        if self.text_limited:
            text += " Some page text was omitted from screening."
        if not self.matched:
            text += " No screened page matched the query."
        return text


def index_pdf(body: bytes, *, full_layout_limit: int) -> PdfIndex | None:
    # PDFium requires process-wide serialization, including open and close.
    if not PDFIUM_LOCK.acquire(timeout=1):
        return None
    try:
        finish = monotonic() + PROBE_SECONDS
        with pdfium.PdfDocument(body) as document:
            total = len(document)
            if total <= full_layout_limit:
                return None
            scanned, size = 0, 0
            limited = False
            pages = []
            for index in range(min(total, INDEX_PAGE_LIMIT)):
                if monotonic() >= finish or size >= INDEX_TEXT_LIMIT:
                    limited = True
                    break
                try:
                    page = document[index]
                    try:
                        textpage = page.get_textpage()
                        try:
                            limit = min(PAGE_TEXT_LIMIT, INDEX_TEXT_LIMIT - size)
                            if textpage.count_chars() <= limit:
                                text = textpage.get_text_bounded()
                            else:
                                text = textpage.get_text_range(0, limit)
                                limited = True
                        finally:
                            textpage.close()
                    finally:
                        page.close()
                except pdfium.PdfiumError:
                    limited = True
                    continue
                scanned += 1
                if len(text) > limit:
                    text, limited = text[:limit], True
                size += len(text)
                if text.strip():
                    pages.append((index + 1, text.replace("\x00", " ")))
            return PdfIndex(total, scanned, tuple(pages), limited)
    except (pdfium.PdfiumError, ValueError, UnicodeError):
        return None
    finally:
        PDFIUM_LOCK.release()


def select_pages(index: PdfIndex, query: str) -> tuple[frozenset[int], bool]:
    records = [(f"page {page}", text) for page, text in index.pages]
    matches = rank(query, records)
    if not matches:
        return frozenset(page for page, _ in index.pages[:4]), False
    selected = {index.pages[i][0] for i in matches[:8]}
    screened = {page for page, _ in index.pages}
    for i in matches[:4]:
        page = index.pages[i][0]
        selected.update(neighbor for neighbor in (page - 1, page + 1) if neighbor in screened)
        if len(selected) >= LAYOUT_PAGE_LIMIT:
            break
    if len(selected) > LAYOUT_PAGE_LIMIT:
        selected.remove(max(selected - {index.pages[i][0] for i in matches[:8]}))
    return frozenset(selected), True
