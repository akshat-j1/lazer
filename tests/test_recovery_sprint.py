import gzip
import json
import logging
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from app.acquisition import DestinationPolicy, Download, _decode_bounded
from app.diagnostics import Trace
from app.discovery import CatalogProvider
from app.evidence import MAX_OUTLINE_TITLE, outline_title, select_blocks
from app.main import MAX_OUTLINE, create_app
from app.parsing import parse
from app.schemas import EngineError
from tests.test_workflows import post


@contextmanager
def recovery_server():
    flaky_hits = {"n": 0}
    big_html = (
        "<html><head><title>Large Filing</title></head><body><h1>Large Filing</h1>"
        + (("<p>" + "Filler narrative schedule paragraph for size testing. " * 35 + "</p>") * 1300)
        + "<section><h2>Consolidated Revenue</h2><p>FY2025 total revenue reached 412,800 thousand EUR.</p></section>"
        + "</body></html>"
    ).encode("utf-8")
    assert len(big_html) > 2 * 1024 * 1024
    gzip_html = gzip.compress(
        b"<html><head><title>Compressed Spec</title></head><body>"
        b"<h1>Wire Spec</h1><p>Initial window size is 65535 octets.</p></body></html>"
    )
    json_doc = json.dumps({
        "name": "B99001_001E",
        "label": "Estimate!!Total Population",
        "concept": "Total Population",
        "metadata": {"dataset": "sample_acs5", "year": 2024, "units": "persons"},
    }).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path == "/origin-403":
                self.send_error(403)
                return
            if self.path == "/flaky":
                flaky_hits["n"] += 1
                if flaky_hits["n"] == 1:
                    self.send_error(502)
                    return
                body, ct, enc = b"<html><body><p>Recovered value is 719 kPa.</p></body></html>", "text/html", None
            elif self.path == "/gzip":
                body, ct, enc = gzip_html, "text/html; charset=utf-8", "gzip"
            elif self.path == "/big":
                body, ct, enc = big_html, "text/html; charset=utf-8", None
            elif self.path == "/meta.json":
                body, ct, enc = json_doc, "application/json", None
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ct)
            if enc:
                self.send_header("Content-Encoding", enc)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        port = server.server_port
        yield f"http://127.0.0.1:{port}", DestinationPolicy(fixture_origins=frozenset({("127.0.0.1", port)}))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def test_acquisition_distinguishes_403_handles_gzip_json_retry_and_large_html(client_for, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    with recovery_server() as (base, policy):
        async with client_for(create_app(policy, CatalogProvider())) as client:
            r403 = await post(client, "/inspect", url=base + "/origin-403", query="test")
            assert r403.status_code == 403

            rpolicy = await post(client, "/inspect", url="https://blocked.example/page", query="test")
            assert rpolicy.status_code == 403

            rgzip = await post(client, "/inspect", url=base + "/gzip", query="initial window size octets")
            assert rgzip.status_code == 200
            gz_open = await post(client, "/open", url=base + "/gzip", slice_id=rgzip.json()["outline"][0]["slice_id"])
            assert "65535 octets" in gz_open.json()["content"]

            rjson = await post(client, "/inspect", url=base + "/meta.json", query="B99001_001E total population")
            assert rjson.status_code == 200
            j_open = await post(client, "/open", url=base + "/meta.json", slice_id=rjson.json()["outline"][0]["slice_id"])
            assert "B99001_001E" in j_open.json()["content"]
            assert "Total Population" in j_open.json()["content"]

            rflaky = await post(client, "/inspect", url=base + "/flaky", query="recovered value kPa")
            assert rflaky.status_code == 200
            f_open = await post(client, "/open", url=base + "/flaky", slice_id=rflaky.json()["outline"][0]["slice_id"])
            assert "719 kPa" in f_open.json()["content"]

            rbig = await post(client, "/inspect", url=base + "/big", query="FY2025 total revenue EUR")
            assert rbig.status_code == 200
            b_open = await post(client, "/open", url=base + "/big", slice_id=rbig.json()["outline"][0]["slice_id"])
            assert "412,800 thousand EUR" in b_open.json()["content"]

    records = [json.loads(r.getMessage()) for r in caplog.records if r.getMessage().startswith('{"event":"retrieval_request"')]
    assert any("origin_denied" in r["signals"] and "policy_blocked" not in r["signals"] for r in records)
    assert any("policy_blocked" in r["signals"] and "origin_denied" not in r["signals"] for r in records)
    assert any("gzip_decoded" in r["signals"] for r in records)
    assert any("json_parsed" in r["signals"] for r in records)
    assert any("retry_attempted" in r["signals"] and "retry_succeeded" in r["signals"] for r in records)


def test_gzip_decompression_rejects_oversized_payload():
    bomb = gzip.compress(b"A" * 10000)
    with pytest.raises(EngineError) as exc:
        _decode_bounded(bomb, "gzip", 1024)
    assert exc.value.status == 413


def test_context_complete_prose_legal_exception_and_sentence_qualifier():
    legal_html = b"""
    <html><body><article><h1>Harbor Licensing Rule</h1>
    <p>Every commercial barge must file an annual safety declaration by 30 April.</p>
    <p>However, vessels under 12 metres are exempt unless carrying hazardous cargo.</p>
    <p>Unrelated archive note about painting schedules.</p>
    </article></body></html>
    """
    snap = parse(Download("https://law.example/rule", "text/html", None, legal_html))
    blocks = select_blocks("commercial barge annual safety declaration", snap.blocks, 5)
    top = blocks[0].text
    assert "30 April" in top
    assert "exempt unless carrying hazardous cargo" in top
    assert "painting schedules" not in top

    # Exact sentence requests still preserve an immediately following exception sentence.
    single_para = b"""
    <html><body><p>Every operator shall maintain logs for five years.
    However, emergency incidents require ten-year retention.
    Parking permits are issued on Mondays.</p></body></html>
    """
    snap2 = parse(Download("https://law.example/logs", "text/html", None, single_para))
    quoted = select_blocks("exact sentence operator maintain logs five years", snap2.blocks, 1)[0].text
    assert "five years" in quoted
    assert "ten-year retention" in quoted
    assert "Parking permits" not in quoted


def test_multifact_table_merges_matching_sibling_rows_without_duplicating_units():
    table_html = b"""
    <html><body><section><h2>Financial Summary</h2>
    <p>All amounts are in USD millions unless noted.</p>
    <table>
      <thead><tr><th>Metric</th><th>FY2024</th><th>FY2023</th></tr></thead>
      <tbody>
        <tr><th>Total revenue</th><td>18,450</td><td>16,120</td></tr>
        <tr><th>Net income</th><td>2,310</td><td>1,940</td></tr>
        <tr><th>Employee headcount</th><td>14,200</td><td>13,800</td></tr>
      </tbody>
    </table></section></body></html>
    """
    snap = parse(Download("https://ir.example/summary", "text/html", None, table_html))
    merged = select_blocks("FY2024 total revenue and net income USD millions", snap.blocks, 5)[0]
    assert "Total revenue" in merged.text and "18,450" in merged.text
    assert "Net income" in merged.text and "2,310" in merged.text
    assert merged.text.count("USD millions") == 1
    assert "Employee headcount" not in merged.text


def test_compact_outline_limit_and_informative_previews():
    html = (
        "<html><body><article><h1>Long Section Heading That Contains Way Too Much Metadata And Extra Descriptive Context</h1>"
        + "".join(f"<section><h2>Part {i}</h2><p>Measurement parameter alpha-{i} equals {100 + i} volts.</p></section>" for i in range(1, 20))
        + "</article></body></html>"
    ).encode("utf-8")
    snap = parse(Download("https://docs.example/parts", "text/html", None, html))
    selected = select_blocks("measurement parameter alpha volts", snap.blocks, MAX_OUTLINE)
    assert len(selected) <= MAX_OUTLINE == 12
    for block in selected:
        title = outline_title(block)
        assert len(title) <= MAX_OUTLINE_TITLE
        assert "—" in title or len(title) > 0


def test_headerless_spacer_financial_table_with_full_date_headers():
    financial_html = b"""
    <html><body><table>
      <tr><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
      <tr><td>(In millions)</td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
      <tr><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
      <tr><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr>
      <tr><td></td><td colspan="3">March 31, 2025</td><td></td><td colspan="3">March 31, 2024</td></tr>
      <tr><td colspan="8">ASSETS:</td></tr>
      <tr><td>Cash and equivalents</td><td>$</td><td>14,920</td><td></td><td></td><td>$</td><td>11,480</td><td></td></tr>
      <tr><td>Equipment, net</td><td></td><td>38,210</td><td></td><td></td><td></td><td>35,105</td><td></td></tr>
    </table></body></html>
    """
    snap = parse(Download("https://filings.example/annual.htm", "text/html", None, financial_html))
    table_blocks = [b for b in snap.blocks if b.kind == "table"]
    assert any("14,920" in b.text and "$14,920" in b.text and "March 31, 2025" in b.text for b in table_blocks)
    top = select_blocks("March 31 2025 equipment net millions", snap.blocks, 3)[0]
    assert "38,210" in top.text
    assert "March 31, 2025" in top.text
    assert "In millions" in top.text
    assert "ASSETS" in top.text

    # Also cover tables whose row label uses colspan across blank spacer columns.
    colspan_html = b"""
    <html><body><table>
      <tr><td colspan="3"></td><td colspan="3">December 31, 2024</td><td colspan="3">December 31, 2023</td></tr>
      <tr><td colspan="9">NON-CURRENT ASSETS:</td></tr>
      <tr><td colspan="3">Intangibles, net</td><td>$</td><td>7,410</td><td></td><td>$</td><td>6,890</td><td></td></tr>
    </table></body></html>
    """
    csnap = parse(Download("https://filings.example/colspan.htm", "text/html", None, colspan_html))
    ctop = select_blocks("December 31 2024 intangibles net", csnap.blocks, 2)[0]
    assert "Intangibles, net" in ctop.text and "$7,410" in ctop.text and "December 31, 2024" in ctop.text


def test_running_page_footers_are_suppressed_before_ranking():
    footers = "".join(f"<div><p>Acme Corp. | 2025 Annual Filing | {p}</p></div>" for p in range(1, 25))
    body = (
        "<html><body>"
        + footers
        + "<section><h2>Consolidated Balance Sheet</h2>"
        + "<p>Equipment, net totaled 52,300 million USD as of December 31, 2025.</p></section>"
        + "</body></html>"
    ).encode("utf-8")
    snap = parse(Download("https://filings.example/acme.htm", "text/html", None, body))
    top = select_blocks("Acme Corp 2025 Annual Filing equipment net December 31 2025", snap.blocks, 1)[0]
    assert "52,300 million USD" in top.text


def test_rerank_demotes_explicitly_failed_url_below_accessible_match():
    from app.discovery import Candidate, Search, rerank_observed

    policy = DestinationPolicy(public_web=True)
    search = Search("annual harbour report 2024 tonnage", None, None)
    blocked = Candidate("https://waf.example/report", "Annual Harbour Report 2024", prior=1.0)
    open_ok = Candidate("https://archive.example/report", "Annual Harbour Report 2024", prior=0.5)
    selected = [(blocked, "Metadata"), (open_ok, "Metadata")]
    ok_snap = parse(Download(
        open_ok.url, "text/html", None,
        b"<title>Annual Harbour Report 2024</title><p>Annual harbour report 2024 tonnage was 92,000.</p>",
    ))
    ranked, _ = rerank_observed(search, selected, {open_ok.url: ok_snap}, policy, failed_urls={blocked.url})
    assert ranked[0].candidate.url == open_ok.url
