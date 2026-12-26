"""An independent, live loopback index with no source data passed to the engine."""
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from lxml import html

from app.acquisition import DestinationPolicy


def document(title, text, *, canonical=""):
    link = f'<link rel="canonical" href="{canonical}">' if canonical else ""
    return f"<html><head><title>{title}</title>{link}</head><body><h1>{title}</h1><p>{text}</p></body></html>"


CANONICAL = document(
    "Elswick Footbridge renewal announcement",
    "The Elswick River Board issued the footbridge renewal announcement. "
    "The deck will reopen on 14 October following load inspection and resurfacing of the west landing.",
    canonical="/river/notice",
)
PAGES = {
    "/mirror/announcement": CANONICAL,
    "/river/notice": CANONICAL,
    "/forge/current": document("Osprey Rolling Mill interlock v2.6.1", "The restart delay is 83 seconds after a primary interlock trip."),
    "/forge/archive": document("Osprey Rolling Mill interlock v2.5.4", "The restart delay is 31 seconds after a primary interlock trip."),
    "/storm/access": document("Graybank storm barrier advisory", "The barrier advisory gives residents access hours, a contact line and parking fees. The towpath closes at 19:15."),
    "/storm/service": document("Graybank storm barrier advisory", "The barrier advisory sets operating procedure, maintenance and installation checks for the safety team. The isolation valve shall be shut before disassembly."),
    "/west-branch/ledger": document("West Branch 2024 Canal Trust accounts", "The lock restoration contribution was 480,000 euros in fiscal 2024."),
    "/west-branch/old": document("West Branch 2023 Canal Trust accounts", "The lock restoration contribution was 231,000 euros in fiscal 2023."),
    "/larch/technical": document("Larchhold Seed Bank freezer transfer protocol", "The backup freezer alarm must be set to minus 14 Celsius during a transfer."),
    "/marina/notice": document("Otter Quay loading permit terms", "A loading permit expires 14 days after the vessel leaves the assigned berth."),
    "/station/codes": document("Plover Sound station identification bulletin", "The eastern relay station identification code is PS-742."),
    "/dune/reserve": document("Marram Reserve nesting boardwalk opening", "The eastern nesting boardwalk opens on 6 June following the ranger survey."),
    "/glass/spec": document("Alderwick Glassworks annealing stage specification", "The annealing stage holds the panels at 542 Celsius for 23 minutes."),
    "/pollen/plan": document("Eastmere Orchard pollinator survey plan", "Surveyors must record the transect at 08:40 before the enclosure opens."),
    "/library/office": document("Harwood Archive visiting rules", "Uncatalogued manuscripts require two working days of advance notice."),
    "/false-directory": document("Directory of maintenance notices and instructions", "Directory for interlock service, public advisory, library office, reserve, boardwalk and archive resources."),
}


def independent_results(pages, query, base):
    """Fixture index ranks real document titles dynamically, with intentionally limited snippets."""
    wanted = set(re.findall(r"[\w]+", query.casefold()))
    ranked = []
    for path, content in pages.items():
        root = html.fromstring(content)
        title = " ".join(root.xpath("//title/text()"))
        title_words = set(re.findall(r"[\w]+", title.casefold()))
        score = len(title_words & wanted)
        if score:
            ranked.append((score, {"url": base + path, "title": title, "content": ""}))
    ranked.sort(key=lambda item: -item[0])
    return [row for _, row in ranked[:14]]


@contextmanager
def search_site(pages=None, *, broken=False):
    documents = PAGES if pages is None else pages
    requests = Counter()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            parsed = urlsplit(self.path)
            requests[parsed.path] += 1
            if parsed.path == "/search":
                query = parse_qs(parsed.query)
                if broken or query.get("format") != ["json"] or query.get("categories") != ["general"]:
                    self.send_error(403)
                    return
                content = json.dumps({
                    "results": independent_results(documents, query["q"][0], f"http://127.0.0.1:{self.server.server_port}")
                })
                mime = "application/json"
            elif parsed.path in documents:
                content, mime = documents[parsed.path], "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            payload = content.encode()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        port = server.server_port
        policy = DestinationPolicy(fixture_origins=frozenset({("127.0.0.1", port)}))
        yield f"http://127.0.0.1:{port}", policy, requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
