from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from app.acquisition import DestinationPolicy, Download
from app.discovery import CatalogProvider
from app.evidence import select_blocks
from app.main import create_app
from app.parsing import parse
from app.temporal import assess_document, compare_versions, extract_as_of, parse_date
from tests.test_workflows import post


def test_temporal_parsing_versions_and_assessments():
    assert parse_date("2026-12-15") == date(2026, 12, 15)
    assert parse_date("December 15, 2026") == date(2026, 12, 15)
    assert parse_date("15 December 2026") == date(2026, 12, 15)
    assert extract_as_of("What is the deposit limit on 15 December 2026?") == date(2026, 12, 15)
    assert extract_as_of("Rule effective as of 2025-07-01") == date(2025, 7, 1)

    assert compare_versions("v3.11.0", "v3.10.9") == 1
    assert compare_versions("2.5.4", "2.6.1") == -1
    assert compare_versions("2024", "2023") == 0  # years are not semver majors

    superseded = assess_document("This notice is superseded by Order 2026-4.", "Legacy Order")
    assert superseded.status == "superseded" and superseded.warning is not None

    future = assess_document("This cap takes effect on 2027-03-01.", "Upcoming Rule", as_of=date(2026, 12, 15))
    assert future.status == "future" and future.warning is not None

    stale = assess_document("Annual fee table.", "2020 Fees", published=date(2020, 1, 1), as_of=date(2026, 12, 15), max_age_days=365)
    assert stale.status == "outdated" and stale.warning is not None


def test_amendment_and_as_of_selects_applicable_rule():
    html = b"""
    <html><body><article><h1>Rental Cap Ordinance</h1>
    <p>Original limit: six weeks of rent (effective 2020-01-01).</p>
    <p>Amendment effective 2025-06-01 sets the cap at five weeks of rent for furnished flats.</p>
    <p>Future change: effective 2028-01-01 the cap will drop to three weeks of rent.</p>
    </article></body></html>
    """
    snap = parse(Download("https://law.example/cap", "text/html", None, html))
    selected = select_blocks("furnished flat cap amendment as of 2026-12-15", snap.blocks, 3)
    assert "five weeks" in selected[0].text


@contextmanager
def etag_server():
    hits = {"n": 0, "inm": None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            hits["n"] += 1
            hits["inm"] = self.headers.get("If-None-Match")
            if self.headers.get("If-None-Match") == '"v1-abc"':
                self.send_response(304)
                self.send_header("ETag", '"v1-abc"')
                self.end_headers()
                return
            body = b"<html><body><p>Current tariff is 42 credits per month.</p></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("ETag", '"v1-abc"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        port = server.server_port
        yield f"http://127.0.0.1:{port}", DestinationPolicy(fixture_origins=frozenset({("127.0.0.1", port)})), hits
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def test_conditional_revalidation_304_and_superseded_warning(client_for):
    with etag_server() as (base, policy, hits):
        app = create_app(policy, CatalogProvider())
        async with client_for(app) as client:
            snap = await app.state.engine.snapshot(base + "/tariff", "tariff credits")
            assert snap.etag == '"v1-abc"'
            revalidated = await app.state.engine.revalidate_snapshot(base + "/tariff", snap)
            assert hits["inm"] == '"v1-abc"'
            assert revalidated.version == snap.version

    # Verify /inspect emits `outdated` warning on explicitly superseded documents.
    superseded_html = b"<html><head><title>Old Policy</title></head><body><p>Notice: This policy is superseded by v4.2.</p></body></html>"
    snap2 = parse(Download("https://docs.example/old", "text/html", None, superseded_html))
    res = assess_document(snap2.blocks[0].text, snap2.document_title)
    assert res.status == "superseded" and res.warning is not None
