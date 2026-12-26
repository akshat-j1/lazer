import os
import random
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from app.acquisition import DestinationPolicy
from app.discovery import Candidate, CatalogProvider
from app.main import create_app


@dataclass(frozen=True, slots=True)
class Task:
    query: str
    path: str
    kind: str
    expected: tuple[str, ...]


def corpus(base: str, *, seed=924307, per_family=8):
    rng = random.Random(seed)
    pages = {}
    entries = []
    tasks = []
    for family in ("finance", "technical", "quotation"):
        for index in range(per_family):
            token = f"{rng.choice(('Larch', 'Marsh', 'Tern', 'Rowan', 'Shale', 'Aster'))} {rng.randrange(1000, 10000)}"
            year = rng.randrange(2019, 2026)
            for edition in (year - 1, year):
                path = f"/{family}/{index}/{edition}"
                if family == "finance":
                    cash = f"{rng.randrange(100, 900)},{rng.randrange(100, 1000):03d}"
                    prior = f"{rng.randrange(100, 900)},{rng.randrange(100, 1000):03d}"
                    body = f"""
                    <section><h2>Consolidated financial statements</h2><div><section><h3>Balance sheet</h3>
                    <p>Amounts are reported in thousands of euros.</p>
                    <div class="responsive"><table>
                    <caption>Year-end balances (EUR thousands)</caption>
                    <thead><tr><th>Assets</th><th>{edition}</th><th>{edition - 1}</th></tr></thead>
                    <tbody><tr><th>Short-term receivables</th><td>121,200</td><td>103,210</td></tr>
                    <tr><th>Cash and cash equivalents</th><td>{cash}</td><td>{prior}</td></tr>
                    <tr><th>Cash reserve restrictions</th><td>(8,211)</td><td>(2,108)</td></tr></tbody>
                    </table></div></section></div></section>
                    """
                    title = f"{token} {edition} Annual Report"
                    desc = "Consolidated balance sheet cash and cash equivalents, EUR thousands."
                    query = f"{token} {year} annual report cash and cash equivalents EUR"
                    expected = (
                        "Cash and cash equivalents", f"{year}: {cash}", f"{year - 1}: {prior}", "EUR thousands",
                    )
                    kind = "table"
                elif family == "technical":
                    value = rng.randrange(130, 900)
                    body = f"""
                    <section><h2>Administrator documentation</h2><div><section><h3>Read deadline</h3>
                    <p>The default <code>read_timeout_ms</code> is <strong>{value} ms</strong>
                    for a persistent connection.</p>
                    <p><code>write_timeout_ms</code> is set independently for streaming writes.</p>
                    </section><section><h3>Deployment</h3><p>A service restart applies timeout changes.</p></section>
                    </div></section>
                    """
                    title = f"{token} {edition} Transport Reference"
                    desc = "Technical documentation for connections, default read_timeout_ms and write_timeout_ms."
                    query = f"{token} {year} reference default read_timeout_ms persistent connections"
                    expected = (f"The default read_timeout_ms is {value} ms for a persistent connection.",)
                    kind = "section"
                else:
                    days = rng.randrange(4, 32)
                    sentence = f"A permit is void after {days} days unless a written extension has been recorded."
                    body = f"""
                    <section><h2>Operating permits</h2><div><section><h3>Duration and exceptions</h3>
                    <p>A renewal request must include the applicant's name and the existing permit number.</p>
                    <blockquote><p>{sentence}</p></blockquote></section>
                    <section><h3>Written extensions</h3><p>An extension may be revoked by the clerk.</p></section>
                    </div></section>
                    """
                    title = f"{token} {edition} Operating Permit Ordinance"
                    desc = "Ordinance covers when a permit is void, and written extension exceptions."
                    query = f'{token} {year} ordinance exact quote "permit is void" written extension'
                    expected = (sentence,)
                    kind = "section"
                pages[path] = (
                    "<!doctype html><html><head><meta charset='utf-8'>"
                    f"<meta property='article:published_time' content='{edition}-06-30T11:00:00Z'>"
                    f"<title>{title}</title></head><body><nav>HOME NAVIGATION</nav>"
                    f"<main><article><header><h1>{title}</h1></header><div>{body}</div></article>"
                    "<p hidden>HIDDEN FIXTURE MARKER</p><!-- COMMENT FIXTURE MARKER -->"
                    "</main><footer>FOOTER FIXTURE MARKER</footer></body></html>"
                )
                entries.append(Candidate(base + path, title, desc, date(edition, 6, 30)))
                if edition == year:
                    tasks.append(Task(query, path, kind, expected))
    rng.shuffle(entries)
    rng.shuffle(tasks)
    return pages, entries, tasks


@contextmanager
def serve(pages: dict[str, str | bytes]):
    requests = Counter()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format, *_args):
            pass

        def do_GET(self):
            requests[self.path] += 1
            if self.path == "/redirect-away":
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:1/")
                self.end_headers()
                return
            if self.path == "/redirect-valid":
                self.send_response(302)
                self.send_header("Location", "/plain")
                self.end_headers()
                return
            if self.path == "/large":
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(12 * 1024 * 1024))
                self.end_headers()
                return
            if self.path == "/restricted":
                self.send_error(401)
                return
            if self.path not in pages:
                self.send_error(404)
                return
            page = pages[self.path]
            self.send_response(200)
            if isinstance(page, bytes):
                body, media_type = page, "application/pdf"
            else:
                body = page.encode()
                media_type = ("text/plain" if self.path == "/plain" else "text/html") + "; charset=utf-8"
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 0.2
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        port = server.server_port
        yield f"http://127.0.0.1:{port}", DestinationPolicy(fixture_origins=frozenset({("127.0.0.1", port)})), requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def smoke():
    import uvicorn

    pages = {"/plain": "The Cedar Ferry departs at 06:50 local time on Saturdays."}
    with serve(pages) as (base, policy, _):
        entry = Candidate(f"{base}/plain", "Cedar Ferry Saturday timetable", "Cedar Ferry departure")
        uvicorn.run(
            create_app(policy, CatalogProvider((entry,))), host="127.0.0.1",
            port=int(os.environ["PORT"]), access_log=False,
        )


if __name__ == "__main__":
    smoke()
