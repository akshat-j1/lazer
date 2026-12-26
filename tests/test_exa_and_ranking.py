import json
import logging

import pytest

from app.acquisition import DestinationPolicy, Download
from app.discovery import Candidate, Search, rerank_observed, select_candidates
from app.evidence import select_blocks
from app.main import from_environment
from app.parsing import MAX_EVIDENCE_BYTES, parse
from app.providers import AutomaticProvider, Exa
from app.retrieval import rank
from app.schemas import EngineError

TEST_KEY = "exa-test-placeholder-key-not-real"


def test_exa_adapter_payload_headers_decode_and_redaction():
    adapter = Exa(TEST_KEY, search_type="lite", num_results=10)
    assert TEST_KEY not in repr(adapter)
    assert adapter.headers()["x-api-key"] == TEST_KEY
    body = json.loads(adapter.payload("sample engineering specification"))
    assert body == {"query": "sample engineering specification", "type": "lite", "numResults": 10}

    candidates = adapter.decode({
        "results": [
            {
                "url": "https://docs.example.org/spec",
                "title": "Specification v3",
                "publishedDate": "2024-05-19T12:00:00Z",
                "highlights": ["First relevant excerpt.", "Second relevant excerpt."],
            },
            {
                "url": "https://docs.example.org/fallback",
                "title": "",
                "text": "Fallback body snippet.",
            },
        ]
    })
    assert len(candidates) == 2
    assert candidates[0].url == "https://docs.example.org/spec"
    assert candidates[0].date.isoformat() == "2024-05-19"
    assert "First relevant excerpt." in candidates[0].description
    assert candidates[1].title == "Source"
    assert candidates[1].description == "Fallback body snippet."

    with pytest.raises(ValueError, match="search type"):
        Exa(TEST_KEY, search_type="invalid")
    with pytest.raises(ValueError, match="API key"):
        Exa("   ")


async def test_exa_provider_policy_single_call_and_rate_limit(monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    provider = AutomaticProvider(open_indexes=False, exa_api_key=TEST_KEY, exa_type="lite")
    try:
        provider.caller.policy.validate("https://api.exa.ai/search")
        with pytest.raises(EngineError):
            provider.caller.policy.validate("https://en.wikipedia.org/w/api.php")
        with pytest.raises(EngineError):
            provider.caller.policy.validate("https://api.mwmbl.org/api/v1/search/")

        calls = []

        async def fake_post(url, payload, user_agent, extra_headers=None):
            calls.append((url, json.loads(payload), extra_headers))
            return json.dumps({
                "results": [{"url": "https://primary.example/report", "title": "Primary Report"}],
            }).encode("utf-8")

        monkeypatch.setattr(provider.caller, "post_json", fake_post)
        found = await provider.search(Search('Find "Primary Report" FY2024 v2.1.0', None, None))
        assert len(calls) == 1
        assert calls[0][0] == "https://api.exa.ai/search"
        assert calls[0][1]["type"] == "lite"
        assert found[0].url == "https://primary.example/report"
        assert TEST_KEY not in caplog.text
    finally:
        await provider.close()

    no_exa = AutomaticProvider(open_indexes=False, mwmbl=True)
    try:
        with pytest.raises(EngineError):
            no_exa.caller.policy.validate("https://api.exa.ai/search")
    finally:
        await no_exa.close()


def test_from_environment_requires_exa_api_key(monkeypatch):
    monkeypatch.setenv("LAZER_DISCOVERY", "exa")
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    with pytest.raises(ValueError, match="EXA_API_KEY"):
        from_environment()


def test_rerank_preserves_top_unverified_primary_over_fast_secondary():
    policy = DestinationPolicy(public_web=True)
    search = Search("Harbor Authority 2024 annual compliance filing official", None, None)
    primary = Candidate("https://agency.gov/2024/filing.pdf", "Harbor Authority 2024 Compliance Filing", prior=1.0)
    blog = Candidate("https://summary-blog.example/harbor-2024", "Official Harbor Authority 2024 Compliance Filing Guide", prior=0.25)
    selected = select_candidates(search, [primary, blog], policy, scoped=False, limit=10)
    assert selected[0][0].url == primary.url

    blog_snap = parse(Download(
        blog.url, "text/html", None,
        b"<html><head><title>Official Harbor Authority 2024 Compliance Filing Guide</title>"
        b'<link rel="canonical" href="https://summary-blog.example/harbor-2024"></head>'
        b"<body><p>Official summary of the Harbor Authority 2024 annual compliance filing.</p></body></html>",
    ))
    ranked, _ = rerank_observed(search, selected, {blog.url: blog_snap}, policy)
    assert ranked[0].candidate.url == primary.url


def test_rerank_demotes_wrong_year_even_with_higher_prior():
    policy = DestinationPolicy(public_web=True)
    search = Search("Meridian Canal 2024 operating budget", None, None)
    old_doc = Candidate("https://canal.example/2023", "Meridian Canal 2023 Operating Budget", prior=1.0)
    new_doc = Candidate("https://canal.example/2024", "Meridian Canal 2024 Operating Budget", prior=0.5)
    selected = [(old_doc, "Metadata"), (new_doc, "Metadata")]
    snaps = {
        old_doc.url: parse(Download(old_doc.url, "text/html", None, b"<title>Meridian Canal 2023 Operating Budget</title><p>Meridian Canal 2023 operating budget.</p>")),
        new_doc.url: parse(Download(new_doc.url, "text/html", None, b"<title>Meridian Canal 2024 Operating Budget</title><p>Meridian Canal 2024 operating budget.</p>")),
    }
    ranked, _ = rerank_observed(search, selected, snaps, policy)
    assert ranked[0].candidate.url == new_doc.url


def test_rerank_role_preference_overrides_moderate_prior_gap():
    policy = DestinationPolicy(public_web=True)
    search = Search("Pinegate weir advisory", "maintenance technician", None)
    resident = Candidate("https://weir.example/public", "Pinegate weir advisory", prior=1.0)
    tech = Candidate("https://weir.example/service", "Pinegate weir advisory", prior=0.5)
    selected = [(resident, "Metadata"), (tech, "Metadata")]
    snaps = {
        resident.url: parse(Download(
            resident.url, "text/html", None,
            b"<title>Pinegate weir advisory</title><p>Pinegate weir advisory gives residents access hours, fees and contact details.</p>",
        )),
        tech.url: parse(Download(
            tech.url, "text/html", None,
            b"<title>Pinegate weir advisory</title><p>Pinegate weir advisory sets maintenance, installation, operating procedure and service safety checks.</p>",
        )),
    }
    ranked, _ = rerank_observed(search, selected, snaps, policy)
    assert ranked[0].candidate.url == tech.url


def test_idf_and_compound_identifier_ranking():
    records = [
        ("Release Notes 14", "Release notes for platform 14 mention official release notes and general notes."),
        ("Release Notes 14", "Release notes introduce new metrics view."),
        ("Release Notes 14", "Added telemetry view metric_io_stat to report device throughput."),
        ("Release Notes 14", "Release notes summarize official module notes for experimental features."),
    ]
    assert rank("platform 14 release notes metric_io_stat official", records)[0] == 2

    flag_records = [
        ("Notes", "Experimental module loading can require manual module setup."),
        ("Notes", "Enable with the --allow-legacy-loader experimental flag in runtime options."),
    ]
    assert rank("runtime experimental flag --allow-legacy-loader", flag_records)[0] == 1


def test_large_preformatted_block_is_split_instead_of_dropped():
    paragraphs = [f"Section {i}: " + ("specification detail " * 30) for i in range(1, 20)]
    paragraphs[12] += " TARGET_DIRECTIVE_TOKEN must be preserved verbatim."
    html_body = ("<html><body><pre>" + "\n\n".join(paragraphs) + "</pre></body></html>").encode("utf-8")
    assert len(html_body) > MAX_EVIDENCE_BYTES
    snapshot = parse(Download("https://specs.example/doc", "text/html", None, html_body))
    assert any("TARGET_DIRECTIVE_TOKEN" in block.text for block in snapshot.blocks)
    top = select_blocks("TARGET_DIRECTIVE_TOKEN specification detail", snapshot.blocks, 1)
    assert "TARGET_DIRECTIVE_TOKEN" in top[0].text


def test_body_match_outranks_heading_only_stub_and_bigrams_break_ties():
    records = [
        ("Neutral Citation Number [2024] EX 99", "View download options"),
        ("Case Overview", "Neutral Citation Number [2024] EX 99"),
    ]
    assert rank("neutral citation 2024 EX 99", records)[0] == 1

    directive_records = [
        ("5.1 Request Directives", "The limit request directive indicates a client prefers a response whose age is less than a stale limit."),
        ("5.2 Response Directives", "The limit response directive indicates that the response is considered stale after its age exceeds the limit."),
    ]
    assert rank("limit response directive stale", directive_records)[0] == 1
