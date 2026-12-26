import os

import pytest

from app.discovery import Candidate, CatalogProvider
from app.main import create_app
from tests.fixture_site import Task, serve
from tests.holdout_documents import HTML_DOCUMENTS, PDF_DOCUMENTS
from tests.test_workflows import post, report, workflow

HOLDOUT = (
    Task("Westmere collateral posted audited 2025 liquidity", "/accounts/westmere", "table", (
        "Network › Collateral posted", "Audited › 2025: (2.41) [a]", "Audited › 2024: (1.95)",
        "Operating plan › 2025: —", "Operating plan › 2024:",
        "millions of pounds sterling", "(a) Restricted until completion of the northern pumping station.",
    )),
    Task("Trent Basin Crane road resurfacing spent September 2026", "/district/allocations", "table", (
        "Quays › Crane road resurfacing", "September 2026 › Approved: 2,880",
        "September 2026 › Spent: (34)", "thousands of euros",
    )),
    Task("Trent Basin Tern habitat boardwalk September 2026 approved spent", "/district/allocations", "table", (
        "Parks › Tern habitat boardwalk", "September 2026 › Approved / September 2026 › Spent: Not started",
    )),
    Task("Mercury Cabinet isolation lock blue witness mark", "/manual/mercury", "section", (
        "The isolation lock has a blue witness mark when fully seated.",
    )),
    Task("Mercury Cabinet deferred start oil return gauge", "/manual/mercury", "section", (
        "Wait until the oil return gauge reads zero before restarting.",
    )),
    Task('Mercury Cabinet quote sentence "humidity logger" circular buffer', "/manual/mercury", "section", (
        "The humidity logger stores 288 samples in its circular buffer.",
    )),
    Task('East Embankment quote storage permit "expires at sunset" final day', "/permits/embankment", "section", (
        "A storage permit expires at sunset on the final day.",
        "However, a permit issued for frost protection remains valid until noon on the next working day.",
    )),
    Task("Estuary Station eastern gate highest tracer concentration", "/bulletin/field-survey", "chart", (
        "Figure 4. The highest tracer concentration was 18.6 mg/L at station E7.",
    )),
    Task("Northbridge Compressor technicians sign change log control cabinet", "/circular/northbridge.pdf", "section", (
        "Page 2", "Two technicians must sign the change log. The log remains with the control cabinet.",
    )),
    Task("Northbridge Compressor measure intake pressure commissioning register", "/circular/northbridge.pdf", "section", (
        "Page 2", "Measure the intake pressure after ten minutes. Enter the value in the commissioning register.",
    )),
    Task("Wye Transit deferred fare refunds audited financial year 2025", "/ledger/wye.pdf", "table", (
        "Page 1", "Deferred fare refunds", "2025: (1,418)", "2024: (1,203)", "thousands of Australian dollars",
    )),
    Task("Shore Point field vehicle retirements 2024 2023", "/accounts/shore.pdf", "table", (
        "Page 1", "Field vehicle retirements", "2024: (0.58)", "2023: (0.19)", "millions of Canadian dollars",
    )),
)
CATALOG = (
    ("/district/allocations", "Trent Basin Works Committee September 2026", "Crane road resurfacing, Tern habitat boardwalk."),
    ("/accounts/westmere", "Westmere Water 2025 Members Report", "Audited liquidity and collateral posted."),
    ("/permits/embankment", "East Embankment temporary occupancy storage permit", "Ordinance, expiry, frost protection."),
    ("/manual/mercury", "Mercury Cabinet Service Manual", "Witness mark, deferred start and humidity logger."),
    ("/bulletin/field-survey", "Estuary Station May Bulletin", "Eastern gate tracer concentration."),
    ("/circular/northbridge.pdf", "Northbridge Compressor Service Circular", "Change log and commissioning register."),
    ("/ledger/wye.pdf", "Wye Transit 2025 Year-End Ledger", "Audited financial year, deferred fare refunds."),
    ("/accounts/shore.pdf", "Shore Point Program Accounts 2024", "Field vehicle retirements."),
)


async def test_independent_precision_holdout(client_for):
    pages = HTML_DOCUMENTS | {path: make() for path, make in PDF_DOCUMENTS.items()}
    results, failures = [], []
    with serve(pages) as (base, policy, _):
        entries = tuple(Candidate(base + url, title, desc) for url, title, desc in CATALOG)
        async with client_for(create_app(policy, CatalogProvider(entries), pipeline="a")) as client:
            for case in HOLDOUT:
                try:
                    result = await workflow(client, case, base + case.path)
                    if "quote sentence" in case.query:
                        assert result[3] == case.expected[0], result[3]
                    results.append(result)
                except AssertionError as failure:
                    failures.append(f"{case.query}: {failure}")
    if os.getenv("LAZER_REPORT") == "1" and results:
        report("independent-precision-holdout-passed-cases", results)
    assert not failures, "\n".join(failures)


async def test_sentence_and_paragraph_are_independent(client_for):
    with serve({"/manual/mercury": HTML_DOCUMENTS["/manual/mercury"]}) as (base, policy, _):
        url = base + "/manual/mercury"
        async with client_for(create_app(policy, CatalogProvider(), pipeline="a")) as client:
            sentence = await post(client, "/inspect", url=url, query="quote sentence humidity logger circular buffer")
            paragraph = await post(client, "/inspect", url=url, query="full paragraph humidity logger circular buffer")
            exact_id = sentence.json()["outline"][0]["slice_id"]
            full_id = paragraph.json()["outline"][0]["slice_id"]
            assert exact_id != full_id
            exact = await post(client, "/open", url=url, slice_id=exact_id)
            full = await post(client, "/open", url=url, slice_id=full_id)
            short, long = exact.json()["content"], full.json()["content"]
            assert short == "The humidity logger stores 288 samples in its circular buffer."
            assert long == (
                "The inspection sheet lists the cabinet serial number. "
                "The humidity logger stores 288 samples in its circular buffer. "
                "Retrieve the history through the service console."
            )
            assert sentence.json()["outline"][0]["tokens"] < paragraph.json()["outline"][0]["tokens"]


async def test_pdf_provenance_and_no_column_contamination(client_for):
    make_pdf = PDF_DOCUMENTS["/circular/northbridge.pdf"]
    with serve({"/circular.pdf": make_pdf(), "/other.pdf": make_pdf()}) as (base, policy, _):
        url = base + "/circular.pdf"
        query = "technicians sign change log cabinet"
        async with client_for(create_app(policy, CatalogProvider(), pipeline="a")) as client:
            inspect = await post(client, "/inspect", url=url, query=query)
            selected = inspect.json()["outline"][0]
            assert selected["title"].startswith("p. 2 ·")
            result = await post(client, "/open", url=url, slice_id=selected["slice_id"])
            exact = result.json()["content"]
            assert "Two technicians" in exact
            assert "bypass valve" not in exact
            cross = await post(client, "/open", url=base + "/other.pdf", slice_id=selected["slice_id"])
            assert cross.status_code == 404


@pytest.mark.parametrize("blob", [b"this is not a PDF", b"%PDF-1.5\nBroken contents"])
async def test_unreadable_pdfs_produce_structured_warnings(client_for, blob):
    with serve({"/unreadable.pdf": blob}) as (base, policy, _):
        async with client_for(create_app(policy, CatalogProvider(), pipeline="a")) as client:
            response = await post(client, "/inspect", url=base + "/unreadable.pdf", query="any evidence")
            assert response.status_code == 200
            assert response.json()["outline"] == []
            assert {w["code"] for w in response.json()["warnings"]} == {"partial", "not_found"}


async def test_financial_period_headers_and_split_value_cells(client_for):
    statement = """
    <article><h1>Working balances (in thousands of dollars)</h1>
    <table><tr><td>Account</td><td colspan="4">2025</td><td colspan="2">2024</td></tr>
    <tr><td>Income tax payable</td><td>(</td><td>$</td><td>2,608</td><td>)</td><td>$</td><td>1,988</td></tr>
    </table></article>
    """
    with serve({"/balance": statement}) as (base, policy, _):
        url = base + "/balance"
        async with client_for(create_app(policy, CatalogProvider(), pipeline="a")) as client:
            inspected = await post(client, "/inspect", url=url, query="income tax payable 2025 2024")
            entry = inspected.json()["outline"][0]
            assert entry["kind"] == "table"
            opened = await post(client, "/open", url=url, slice_id=entry["slice_id"])
            assert opened.json()["content"] == (
                "Working balances (in thousands of dollars)\n"
                "Income tax payable | 2025: ($2,608) | 2024: $1,988"
            )


def test_twenty_page_pdf_retains_tail_and_stays_inside_layout_budget():
    from io import BytesIO
    from time import perf_counter

    from reportlab.pdfgen import canvas

    from app.acquisition import Download
    from app.parsing import parse

    sample = BytesIO()
    doc = canvas.Canvas(sample, invariant=1)
    for page in range(1, 21):
        doc.setFont("Helvetica-Bold", 19)
        doc.drawString(54, 766, f"Harbor Trust Portfolio Review {page}")
        text = doc.beginText(54, 728)
        text.setFont("Helvetica", 11)
        for item in range(1, 21):
            text.textLine(f"Portfolio page {page}, entry {item} records the internal cost center.")
        if page == 20:
            text.textLine("The revision release cross-reference is MX-209.")
        doc.drawText(text)
        doc.showPage()
    doc.save()
    start = perf_counter()
    parsed = parse(Download("https://portfolio.example/review.pdf", "application/pdf", None, sample.getvalue()))
    elapsed = (perf_counter() - start) * 1000
    assert not parsed.partial
    assert any(block.page == 20 and "MX-209" in block.text for block in parsed.blocks)
    if os.getenv("LAZER_REPORT") == "1":
        print(f"pdf-20-pages: {elapsed:.2f} ms parse")
