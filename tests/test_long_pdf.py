from io import BytesIO
import os
from time import perf_counter

from reportlab.pdfgen import canvas

from app.discovery import CatalogProvider
from app.main import create_app
from tests.fixture_site import serve
from tests.test_workflows import post


def long_manual():
    stream = BytesIO()
    pdf = canvas.Canvas(stream, invariant=1)
    for page in range(1, 77):
        pdf.setFont("Helvetica-Bold", 18)
        pdf.drawString(54, 760, f"Falcon Reach Pump Operations - Record {page}")
        pdf.setFont("Helvetica", 11)
        pdf.drawString(54, 722, f"File the routine measurements under job ticket FR-{1000 + page}.")
        pdf.drawString(54, 705, "The service supervisor authorizes changes to the inspection schedule.")
        if page == 59:
            pdf.drawString(54, 685, "Use ceramic packing on the silver brine seal during the winter overhaul.")
        if page == 73:
            pdf.drawString(54, 685, "The alternate overpressure relief tube uses a 62-centimetre clearance.")
        pdf.showPage()
    pdf.save()
    return stream.getvalue()


async def test_late_pdf_page_retrieval_respects_distinct_queries_and_issued_ids(client_for):
    with serve({"/long.pdf": long_manual()}) as (base, policy, requests):
        url = base + "/long.pdf"
        async with client_for(create_app(policy, CatalogProvider(), pipeline="a")) as client:
            started = perf_counter()
            first = await post(client, "/inspect", url=url, query="alternate overpressure relief tube clearance")
            initial_ms = round((perf_counter() - started) * 1000, 2)
            started = perf_counter()
            second = await post(client, "/inspect", url=url, query="ceramic packing silver brine seal")
            warm_ms = round((perf_counter() - started) * 1000, 2)
            assert first.status_code == second.status_code == 200, (first.text, second.text)
            assert "screened 76/76 pages" in first.json()["warnings"][0]["detail"]
            assert first.json()["outline"][0]["title"].startswith("p. 73")
            assert second.json()["outline"][0]["title"].startswith("p. 59")
            first_id = first.json()["outline"][0]["slice_id"]
            again = await post(client, "/open", url=url, slice_id=first_id)
            assert again.json()["content"].startswith("Page 73\n")
            assert "62-centimetre clearance" in again.json()["content"]
            assert requests["/long.pdf"] == 1
    if os.getenv("LAZER_REPORT") == "1":
        print(f"long_pdf_76_pages cold_inspect_ms={initial_ms} new_query_cached_index_ms={warm_ms}")


async def test_pdf_page_index_truncation_is_explicit(client_for, monkeypatch):
    monkeypatch.setattr("app.pdf_index.INDEX_PAGE_LIMIT", 42)
    with serve({"/long.pdf": long_manual()}) as (base, policy, _):
        async with client_for(create_app(policy, CatalogProvider(), pipeline="a")) as client:
            response = await post(client, "/inspect", url=base + "/long.pdf", query="alternate overpressure relief tube")
    assert response.status_code == 200
    assert "screened 42/76 pages" in response.json()["warnings"][0]["detail"]
    assert "No screened page matched" in response.json()["warnings"][0]["detail"]
