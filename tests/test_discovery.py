import json
import logging
import os
from math import ceil
from statistics import median
from time import perf_counter

import pytest

from app.acquisition import DestinationPolicy
from app.discovery import Candidate
from app.main import create_app, from_environment
from app.providers import AutomaticProvider, Crossref, fuse
from app.query import analyze
from app.schemas import EngineError
from tests.discovery_site import search_site
from tests.test_workflows import post

CASES = (
    ("Quote the Osprey Rolling Mill interlock v2.6.1 restart delay", None, "/forge/current", "83 seconds"),
    ("Elswick Footbridge renewal announcement reopening", None, "/river/notice", "14 October"),
    ("Graybank storm barrier advisory", "resident", "/storm/access", "19:15"),
    ("Graybank storm barrier advisory", "maintenance technician", "/storm/service", "isolation valve shall be shut"),
    ("West Branch Canal Trust accounts FY2024 lock restoration", None, "/west-branch/ledger", "480,000 euros"),
    ('Find the "Larchhold Seed Bank" freezer transfer protocol', None, "/larch/technical", "minus 14 Celsius"),
    ("Otter Quay loading permit terms expires", None, "/marina/notice", "expires 14 days"),
    ("Plover Sound station identification bulletin eastern relay code", None, "/station/codes", "PS-742"),
    ("Marram Reserve nesting boardwalk opening", None, "/dune/reserve", "6 June"),
    ("Alderwick Glassworks annealing stage specification", None, "/glass/spec", "542 Celsius"),
    ("Eastmere Orchard pollinator survey plan transect", None, "/pollen/plan", "08:40"),
    ("Harwood Archive visiting rules uncatalogued manuscripts", None, "/library/office", "two working days"),
)


async def measure_cases(client, cases, base=""):
    results = []
    for query, role, path, expected in cases:
        started = perf_counter()
        found = await post(client, "/find", query=query, role=role, freshness=None)
        assert found.status_code == 200, (query, found.text)
        urls = [result["url"] for result in found.json()["results"]]
        answer = base + path
        opened = None
        if urls:
            outlined = await post(client, "/inspect", url=urls[0], query=query)
            if outlined.is_success and outlined.json()["outline"]:
                outlined_id = outlined.json()["outline"][0]["slice_id"]
                opened = await post(client, "/open", url=urls[0], slice_id=outlined_id)
        bodies = [found.text]
        if urls:
            bodies.append(outlined.text)
        if opened is not None:
            bodies.append(opened.text)
        duration = (perf_counter() - started) * 1000
        content = opened.json().get("content", "") if opened is not None and opened.is_success else ""
        results.append({
            "query": query, "urls": urls, "target": answer, "contains": expected in content,
            "hit": answer in urls, "top": bool(urls) and urls[0] == answer,
            "exact": bool(urls) and urls[0] == answer and expected in content, "bodies": bodies,
            "ms": duration,
        })
    return results


def report_discovery(name, rows):
    import tiktoken

    tokenizer = tiktoken.get_encoding("o200k_base")
    latencies = sorted(row["ms"] for row in rows)
    size = len(rows)
    print(json.dumps({
        "suite": name, "tasks": size, "recall_at_10": sum(item["hit"] for item in rows) / size,
        "top_1": sum(item["top"] for item in rows) / size, "exact_evidence": sum(item["exact"] for item in rows) / size,
        "median_wire_tokens": median(sum(len(tokenizer.encode_ordinary(body)) for body in row["bodies"]) for row in rows),
        "p50_ms": round(median(latencies), 2), "p95_ms": round(latencies[ceil(size * .95) - 1], 2),
    }, sort_keys=True))


async def test_unfamiliar_documents_discovered_without_catalog(client_for):
    with search_site() as (base, policy, requests):
        async with client_for(create_app(
            policy, AutomaticProvider(open_indexes=False, searxng_url=base + "/search"), verify_discovery=True,
        )) as client:
            observed = await measure_cases(client, CASES, base)
        assert all(item["hit"] and item["top"] and item["exact"] for item in observed), observed
        assert base + "/mirror/announcement" not in observed[1]["urls"]
        assert requests["/search"] >= len(CASES)
        if os.getenv("LAZER_REPORT") == "1":
            report_discovery("automatic-index-content-rerank", observed)
            async with client_for(create_app(
                policy, AutomaticProvider(open_indexes=False, searxng_url=base + "/search"),
            )) as client:
                baseline = await measure_cases(client, CASES, base)
            report_discovery("automatic-index-metadata-ablation", baseline)
            async with client_for(create_app(
                policy, AutomaticProvider(open_indexes=False, searxng_url=base + "/search", fusion=True),
                verify_discovery=True,
            )) as client:
                fused_results = await measure_cases(client, CASES, base)
            report_discovery("automatic-index-rrf-ablation", fused_results)


async def test_failed_provider_scoped_isolation_and_sanitized_diagnostics(client_for, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    private_marker = "private-diagnostic-sentinel"
    with search_site(broken=True) as (base, policy, requests):
        discovery = AutomaticProvider(open_indexes=False, searxng_url=base + "/search")
        async with client_for(create_app(policy, discovery, verify_discovery=True)) as client:
            failed = await post(client, "/find", query=private_marker, role=None, freshness=None)
            assert failed.status_code == 502
            before = requests["/search"]
            scoped = await post(client, "/find", query=private_marker, role=None, freshness=None,
                                source={"search_url": base + "/search"})
            assert scoped.status_code == 501 and requests["/search"] == before
            missed = await post(client, "/open", url=base + "/river/notice", slice_id=private_marker)
            assert missed.status_code == 404
    assert private_marker not in caplog.text
    traces = [json.loads(record.getMessage()) for record in caplog.records if record.message.startswith('{"event":"retrieval_request"')]
    assert any("provider_failure" in item["signals"] and "discovery_failure" in item["signals"] for item in traces)
    assert any("scoped_provider_unconfigured" in item["signals"] for item in traces)
    assert any("missing_evidence" in item["signals"] for item in traces)
    assert failed.headers["X-Request-ID"] in {item["request_id"] for item in traces}


@pytest.mark.skipif(os.getenv("LAZER_TEST_DISCOVERY_PUBLIC") != "1", reason="Opt in to open public index and page requests")
async def test_public_wikimedia_discovery_no_catalog(client_for, monkeypatch):
    monkeypatch.delenv("LAZER_CATALOG", raising=False)
    monkeypatch.delenv("LAZER_SEARXNG_URL", raising=False)
    monkeypatch.setenv("LAZER_DISCOVERY", "public")
    cases = (
        ("Matsue Castle Japan construction completed", None, "https://en.wikipedia.org/wiki/Matsue_Castle", "1611"),
        ("University of Tartu Estonia founded", None, "https://en.wikipedia.org/wiki/University_of_Tartu", "1632"),
        ("Technetium chemical element symbol atomic number", None, "https://en.wikipedia.org/wiki/Technetium", "43"),
    )
    earlier_probes = (
        ("Ponte Vecchio construction completed Florence", None, "https://en.wikipedia.org/wiki/Ponte_Vecchio", "1345"),
        ("Glenfinnan Viaduct length Scotland", None, "https://en.wikipedia.org/wiki/Glenfinnan_Viaduct", "380"),
        ("RRS Discovery Dundee Antarctic expedition launch date", None, "https://en.wikipedia.org/wiki/RRS_Discovery", "1901"),
    )
    holdout = (
        ("Forth Bridge opened Scotland date", None, "https://en.wikipedia.org/wiki/Forth_Bridge", "1890"),
        ("Clifton Suspension Bridge span length Bristol", None,
         "https://en.wikipedia.org/wiki/Clifton_Suspension_Bridge", "214"),
        ("Sagrada Família construction began Barcelona", None, "https://en.wikipedia.org/wiki/Sagrada_Fam%C3%ADlia", "1882"),
    )
    async with client_for(from_environment()) as client:
        rows = await measure_cases(client, cases + earlier_probes)
        independent = await measure_cases(client, holdout)
    if os.getenv("LAZER_REPORT") == "1":
        report_discovery("live-wikimedia-calibration", rows)
        report_discovery("live-wikimedia-held-out", independent)
        print("Public holdout outcomes", [(item["query"], item["top"], item["exact"]) for item in independent])
    assert all(item["hit"] for item in rows + independent), [
        (item["query"], item["urls"][:3]) for item in rows + independent
    ]
    # Keep the real-world evidence metrics separate from the catalog-free
    # discovery gate. Live page layouts and result ordering can drift.


def test_query_preserves_locked_constraints_and_fusion_promotes_corroboration():
    text = 'Find "Upper Basin Revision" by Kendall Press in FY2024 for v2.7.1 and TR-88'
    plan = analyze(text)
    assert plan.phrases == ("Upper Basin Revision",)
    assert plan.years == {"2024"}
    assert set(plan.identifiers) == {"v2.7.1", "TR-88"}
    assert all('"Upper Basin Revision"' in form and "Kendall Press" in form and "FY2024" in form
               and "v2.7.1" in form and "TR-88" in form for form in plan.variants)
    yes = Candidate("https://index.example/primary", "Primary")
    first = Candidate("https://index.example/a", "Sparse")
    second = Candidate("https://index.example/b", "Sparse")
    assert fuse([[first, yes, yes], [second, yes]])[0].url == yes.url


def test_crossref_decoder_uses_publisher_discovery_and_date():
    body = {"message": {"items": [{
        "URL": "https://doi.org/10.1234/example", "title": ["Synthetic ecology"],
        "container-title": ["Experimental Methods"], "published": {"date-parts": [[2023, 4, 7]]},
    }]}}
    candidate = Crossref().decode(body)[0]
    assert candidate.title == "Synthetic ecology"
    assert candidate.date.isoformat() == "2023-04-07"


def test_public_destinations_do_not_admit_internal_ips_or_private_names():
    policy = DestinationPolicy(public_web=True)
    for locator in ("http://127.0.0.1", "https://169.254.169.254", "http://unpublished.internal",
                    "https://localhost/", "https://192.168.1.1"):
        with pytest.raises(EngineError, match="Destination is not allowed"):
            policy.validate(locator)


def test_fact_priority_retrieves_grounded_measurement_and_date():
    from app.acquisition import Download
    from app.evidence import select_blocks
    from app.parsing import parse

    body = b"""
    <article><h1>Hillside Cut Viaduct</h1>
    <p>The Hillside Cut Viaduct length is often discussed in corridor proposals.</p>
    <table class="infobox"><tr><th scope="row">Length</th><td>328 metres</td></tr>
    <tr><th scope="row">Construction completed</th><td>1912</td></tr></table>
    <p>Construction plans appeared in several engineering journals.</p></article>
    """
    parsed = parse(Download("https://structures.example/viaduct", "text/html", None, body))
    assert select_blocks("Hillside Cut Viaduct length", parsed.blocks, 1)[0].text == "Length: 328 metres"
    assert select_blocks("Hillside Cut Viaduct construction completed", parsed.blocks, 1)[0].text == (
        "Construction completed: 1912"
    )


def test_fact_priority_distinguishes_span_from_total_length_and_project_start_from_components():
    from app.acquisition import Download
    from app.evidence import select_blocks
    from app.parsing import parse

    bridge = b"""<article><h1>Westmill Suspension Bridge</h1><table class="infobox">
    <tr><th scope="row">Total length</th><td>397 metres</td></tr>
    <tr><th scope="row">Longest span</th><td>204 metres</td></tr></table></article>"""
    hall = b"""<article><h1>Fernhill Concert Hall</h1>
    <p>In 1891, construction of Fernhill Concert Hall began under the original architect.</p>
    <section><h2>Later projects</h2>
    <p>Work on a city transit tunnel near Fernhill Concert Hall began in 2006.
    The tunnel's construction was controversial.</p>
    <p>The annex was completed in 2014.</p></section></article>"""
    for body, query, expected in [
        (bridge, "Westmill Suspension Bridge span length", "Longest span: 204 metres"),
        (bridge, "Westmill Suspension Bridge total length", "Total length: 397 metres"),
        (hall, "Fernhill Concert Hall construction began", "1891"),
    ]:
        parsed = parse(Download("https://structures.example/works", "text/html", None, body))
        assert expected in select_blocks(query, parsed.blocks, 1)[0].text
