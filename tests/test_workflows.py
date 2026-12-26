import asyncio
import json
import os
from collections import defaultdict
from math import ceil
from statistics import median
from time import perf_counter

import pytest

from app.discovery import Candidate, CatalogProvider
from app.main import create_app, from_environment
from tests.fixture_site import Task, corpus, serve

CONTRACT = "agent-search/1"


async def post(client, path: str, **data):
    return await client.post(path, json={"contract": CONTRACT, **data})


async def find(client, query, **data):
    return await post(client, "/find", query=query, role=None, freshness=None, **data)


async def workflow(client, task: Task, url: str):
    durations = []
    bodies = []
    started = perf_counter()

    async def call(path, callback):
        start = perf_counter()
        response = await callback
        durations.append((path, (perf_counter() - start) * 1000))
        assert response.status_code == 200, (task.query, path, response.text)
        assert len(response.content) <= (262144 if path == "open" else 65536)
        bodies.append(response.text)
        return response.json()

    sources = await call("find", find(client, task.query))
    urls = [item["url"] for item in sources["results"]]
    assert url in urls, (task.query, urls)
    position = urls.index(url) + 1
    first = urls[0]
    outline = await call("inspect", post(client, "/inspect", url=first, query=task.query))
    assert outline["outline"], (task.query, outline)
    chosen = outline["outline"][0]
    evidence = await call("open", post(client, "/open", url=first, slice_id=chosen["slice_id"]))
    assert first == url, (task.query, urls)
    assert evidence["slice_id"] == chosen["slice_id"]
    assert evidence["kind"] == chosen["kind"] == task.kind
    assert all(piece in evidence["content"] for piece in task.expected), (task.query, evidence)
    assert "FIXTURE MARKER" not in json.dumps([sources, outline, evidence])
    durations.append(("flow", (perf_counter() - started) * 1000))
    return position, durations, bodies, evidence["content"]


def report(name, results):
    import tiktoken

    tokenizer = tiktoken.get_encoding("o200k_base")
    wire, evidence = [], []
    measurements = defaultdict(list)
    for _, timings, bodies, content in results:
        wire.append(sum(len(tokenizer.encode_ordinary(body)) for body in bodies))
        evidence.append(len(tokenizer.encode_ordinary(content)))
        for stage, time in timings:
            measurements[stage].append(time)
    summary = {
        "suite": name, "solved": len(results), "recall_at_10": 1.0,
        "mrr": sum(1 / item[0] for item in results) / len(results),
        "median_wire_tokens": median(wire), "median_evidence_tokens": median(evidence),
        "ms": {
            name: {"p50": round(median(values), 2), "p95": round(sorted(values)[ceil(0.95 * len(values)) - 1], 2)}
            for name, values in measurements.items()
        },
    }
    print(json.dumps(summary, sort_keys=True))


@pytest.mark.parametrize("seed", [924307, 146021])
async def test_randomized_static_workflows(client_for, seed):
    pages = {}
    with serve(pages) as (base, policy, requests):
        generated, entries, tasks = corpus(base, seed=seed)
        pages.update(generated)
        application = create_app(policy, CatalogProvider(tuple(entries)), pipeline="a")
        async with client_for(application) as client:
            cold = [await workflow(client, task, base + task.path) for task in tasks]
            warm = [await workflow(client, task, base + task.path) for task in tasks]
        assert sum(requests.values()) == len(tasks)
        if os.getenv("LAZER_REPORT") == "1":
            report(f"synthetic-{seed}-cold", cold)
            report(f"synthetic-{seed}-warm", warm)


async def test_interleaved_inspect_registers_exact_slices(client_for):
    pages = {"/plain": "Garnet conveyor speed is 57 metres per minute.\n\nBeryl drive current is 12 A."}
    with serve(pages) as (base, policy, requests):
        url = base + "/plain"
        app = create_app(policy, CatalogProvider(), pipeline="a")
        async with client_for(app) as client:
            results = await asyncio.gather(*[
                post(client, "/inspect", url=url, query=query)
                for query in ("Garnet conveyor speed", "Beryl drive current", "Garnet conveyor speed")
            ])
            ids = [response.json()["outline"][0]["slice_id"] for response in results]
            assert ids[0] == ids[2] != ids[1]
            opened = await asyncio.gather(*[post(client, "/open", url=url, slice_id=item) for item in ids[:2]])
            assert [response.json()["content"] for response in opened] == [
                "Garnet conveyor speed is 57 metres per minute.", "Beryl drive current is 12 A.",
            ]
            assert (await post(client, "/open", url=url + "?different", slice_id=ids[0])).status_code == 404
        assert requests["/plain"] == 1


@pytest.mark.skipif(os.getenv("LAZER_TEST_PUBLIC") != "1", reason="Opt in to read-only public HTTP")
async def test_public_documentation_workflows(client_for, monkeypatch, tmp_path):
    python_url = "https://docs.python.org/3.12/library/pathlib.html"
    sqlite_url = "https://sqlite.org/fts5.html"
    entries = (
        Candidate("https://docs.python.org/3.11/library/pathlib.html", "Python 3.11 pathlib pure paths", "Windows paths"),
        Candidate(python_url, "Python 3.12 pathlib pure paths", "Windows paths on a Unix machine"),
        Candidate(sqlite_url, "SQLite FTS5 Contentless Tables", "Contentless FTS5 tables CREATE VIRTUAL TABLE"),
    )
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps([
        {"url": entry.url, "title": entry.title, "description": entry.description}
        for entry in entries
    ]), encoding="utf-8")
    monkeypatch.setenv("LAZER_CATALOG", str(catalog))
    monkeypatch.setenv("LAZER_PUBLIC_HOSTS", "docs.python.org,sqlite.org")
    cases = (
        (Task('Python pathlib "Windows paths on a Unix machine" PureWindowsPath', "", "section",
              ("If you want to manipulate Windows paths on a Unix machine",)), python_url),
        (Task('SQLite FTS5 "CREATE VIRTUAL TABLE ft USING fts5" contentless', "", "section",
              ("CREATE VIRTUAL TABLE ft USING fts5(a, b, c, content='');",)), sqlite_url),
    )
    async with client_for(from_environment()) as client:
        results = [await workflow(client, task, url) for task, url in cases]
    if os.getenv("LAZER_REPORT") == "1":
        report("public-cold", results)


async def test_snapshot_refresh_does_not_change_issued_evidence(client_for):
    pages = {"/plain": "Hearth reservoir capacity is 33 litres."}
    with serve(pages) as (base, policy, requests):
        url = base + "/plain"
        app = create_app(policy, CatalogProvider(), pipeline="a")
        async with client_for(app) as client:
            first = await post(client, "/inspect", url=url, query="Hearth capacity")
            old_id = first.json()["outline"][0]["slice_id"]
            # Simulate expiry of the acquisition cache without expiring issued slices.
            app.state.engine.snapshots.entries.clear()
            pages["/plain"] = "Hearth reservoir capacity is 47 litres."
            second = await post(client, "/inspect", url=url, query="Hearth capacity")
            new_id = second.json()["outline"][0]["slice_id"]
            assert new_id != old_id
            before = await post(client, "/open", url=url, slice_id=old_id)
            after = await post(client, "/open", url=url, slice_id=new_id)
            assert before.json()["content"] == "Hearth reservoir capacity is 33 litres."
            assert after.json()["content"] == "Hearth reservoir capacity is 47 litres."
            assert requests["/plain"] == 2
