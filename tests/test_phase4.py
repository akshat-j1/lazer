import json
import logging
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from app.acquisition import DestinationPolicy
from app.discovery import Candidate, CatalogProvider, Search, rerank_observed
from app.main import create_app
from app.providers import ExaContents
from app.schemas import EngineError
from tests.test_workflows import post

SECRET_COOKIE = "session=synthetic-private-token-xyz987"
OTHER_COOKIE = "session=synthetic-other-account-token-111"


def make_account(login_url: str, cookie: str, username: str = "tester"):
    return {
        "username": username,
        "password": "synthetic-private-password",
        "login_url": login_url,
        "cookie": cookie,
    }


@contextmanager
def phase4_server():
    seen_headers = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            seen_headers[self.path] = self.headers.get("Cookie")
            if self.path == "/spa":
                body = (
                    b"<!doctype html><html><head><title>Dynamic Portal</title></head>"
                    b'<body><div id="root"></div>'
                    b"<script>document.getElementById('root').innerHTML = "
                    b"'<article><h1>Pump Status</h1><p>Bypass valve opens at 420 kPa.</p></article>';</script>"
                    b"</body></html>"
                )
            elif self.path == "/private":
                if self.headers.get("Cookie") != SECRET_COOKIE:
                    self.send_error(401)
                    return
                body = b"<html><body><h1>Member Notice</h1><p>Gate access code is 8842.</p></body></html>"
            elif self.path == "/redirect-other":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port + 1}/sink")
                self.end_headers()
                return
            elif self.path == "/waf":
                self.send_error(403)
                return
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        port = server.server_port
        yield f"http://127.0.0.1:{port}", DestinationPolicy(fixture_origins=frozenset({("127.0.0.1", port)})), seen_headers
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def test_playwright_renders_dynamic_spa_and_keeps_fast_static_path(client_for, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    with phase4_server() as (base, policy, _):
        app = create_app(policy, CatalogProvider(), enable_render=True)
        async with client_for(app) as client:
            inspected = await post(client, "/inspect", url=base + "/spa", query="bypass valve kPa")
            assert inspected.status_code == 200
            outline = inspected.json()["outline"]
            assert outline, inspected.text
            opened = await post(client, "/open", url=base + "/spa", slice_id=outline[0]["slice_id"])
            assert "420 kPa" in opened.json()["content"]
    records = [json.loads(r.getMessage()) for r in caplog.records if r.getMessage().startswith('{"event":"retrieval_request"')]
    assert any("rendered_playwright" in r["signals"] for r in records)
    assert any(r.get("opened_outline_index") == 0 for r in records if r["endpoint"] == "open")


async def test_authorized_session_isolation_and_redaction(client_for, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    with phase4_server() as (base, policy, seen):
        app = create_app(policy, CatalogProvider())
        async with client_for(app) as client:
            url = base + "/private"
            good_acct = make_account(base + "/login", SECRET_COOKIE, "alice")
            other_acct = make_account(base + "/login", OTHER_COOKIE, "bob")
            wrong_origin_acct = make_account("https://other.example/login", SECRET_COOKIE, "alice")

            # Unauthenticated request denied cleanly.
            anon = await post(client, "/inspect", url=url, query="gate access code")
            assert anon.status_code == 403

            # Cross-origin credentials rejected before network call.
            bad_origin = await post(client, "/inspect", url=url, query="gate access code", account=wrong_origin_acct)
            assert bad_origin.status_code == 200
            assert bad_origin.json()["outline"] == []
            assert bad_origin.json()["warnings"][0]["code"] == "login_required"

            # Valid exact-origin cookie acquires protected content.
            ok = await post(client, "/inspect", url=url, query="gate access code", account=good_acct)
            assert ok.status_code == 200
            sid = ok.json()["outline"][0]["slice_id"]
            opened = await post(client, "/open", url=url, slice_id=sid, account=good_acct)
            assert opened.status_code == 200
            assert "8842" in opened.json()["content"]

            # Slice is strictly isolated from anonymous callers and other accounts.
            assert (await post(client, "/open", url=url, slice_id=sid)).status_code == 404
            assert (await post(client, "/open", url=url, slice_id=sid, account=other_acct)).status_code == 404

    assert SECRET_COOKIE not in caplog.text
    assert "synthetic-private-password" not in caplog.text


async def test_exa_contents_blocks_private_benchmark_and_loopback_urls():
    guard = ExaContents("exa-placeholder-not-real")
    try:
        assert not guard.permits("https://mail-abc123.sites.hack.produck.dev/page")
        assert not guard.permits("http://127.0.0.1:8787/private")
        assert not guard.permits("https://192.168.1.5/internal")
        assert not guard.permits("https://service.internal/doc")
        assert guard.permits("https://docs.python.org/3.12/library/pathlib.html")
        assert await guard.fetch_text("https://mail-abc123.sites.hack.produck.dev/page") is None
    finally:
        await guard.close()


async def test_exa_contents_fallback_recovers_public_403(client_for, monkeypatch):
    class FakeContents:
        def permits(self, _url):
            return True

        async def fetch_text(self, _url):
            return ("Recovered public report stating total units sold were 91,500.", "Public Report", None)

        async def close(self):
            pass

    with phase4_server() as (base, policy, _):
        app = create_app(policy, CatalogProvider(), exa_contents=FakeContents())
        async with client_for(app) as client:
            ins = await post(client, "/inspect", url=base + "/waf", query="total units sold")
            assert ins.status_code == 200
            sid = ins.json()["outline"][0]["slice_id"]
            opened = await post(client, "/open", url=base + "/waf", slice_id=sid)
            assert "91,500" in opened.json()["content"]


def test_source_authority_preserved_on_transient_timeout():
    policy = DestinationPolicy(public_web=True)
    search = Search("federal court opinion 2024 statutory exception", None, None)
    gov = Candidate("https://courts.gov/opinions/2024/case.pdf", "Federal Court Opinion 2024", prior=1.0)
    blog = Candidate("https://random-blog.example/case-2024", "Federal Court Opinion 2024 Summary", prior=0.45)
    blog_snap = None
    from app.acquisition import Download
    from app.parsing import parse
    blog_snap = parse(Download(
        blog.url, "text/html", None,
        b"<title>Federal Court Opinion 2024 Summary</title><p>Summary of federal court opinion 2024.</p>",
    ))
    ranked, _ = rerank_observed(
        search, [(gov, "Metadata"), (blog, "Metadata")], {blog.url: blog_snap}, policy,
        failed_urls={gov.url}, transient_failed_urls={gov.url},
    )
    assert ranked[0].candidate.url == gov.url


async def test_structural_telemetry_records_flags_without_payloads(client_for, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    sentinel = "PRIVATE_QUERY_SENTINEL_991"
    with phase4_server() as (base, policy, _):
        app = create_app(policy, CatalogProvider())
        async with client_for(app) as client:
            await post(client, "/find", query=sentinel, role="engineer", freshness={"max_age_days": 30})
    assert sentinel not in caplog.text
    rec = json.loads([r.getMessage() for r in caplog.records if r.getMessage().startswith('{"event":"retrieval_request"')][-1])
    assert rec["has_role"] == 1
    assert rec["has_freshness"] == 1
    assert rec["has_source"] == 0
    assert rec["has_account"] == 0
    assert rec["query_words"] == 1
