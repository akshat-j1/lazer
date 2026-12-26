import json
import logging

import pytest

from app.acquisition import DestinationPolicy
from app.diagnostics import Trace, summarize
from app.discovery import CatalogProvider
from app.main import create_app
from tests.test_workflows import post

SECRET = "example-private-credential-value"


@pytest.mark.parametrize(("failure", "expected"), [
    ("timeout", "deadline"), ("unreachable", "engine_unreachable"), ("redirect", "engine_unreachable"),
    ("too_large", "response_limit"), ("invalid_json", "contract"),
])
def test_documented_runner_outcome_is_counted_without_echoing_sensitive_fields(failure, expected):
    report = summarize([
        f"Private resume handle: {SECRET}",
        f'{{"callId":"{SECRET}","failure":"{failure}","body":{{"cookie":"{SECRET}"}}}}',
        f'{{"failure":"{SECRET}","query":"{SECRET}"}}',
    ])
    assert report == {"engine_signals": {}, "runner_outcomes": {expected: 1}}
    assert SECRET not in json.dumps(report)


def test_trace_and_summary_use_a_closed_allowlist(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    trace = Trace("inspect")
    trace.events.update({"parse_partial", SECRET})
    trace.measures.update({"parsed_blocks": 4, "provider_calls": SECRET, "bytes": 123456})
    trace.publish(200, 90)
    message = caplog.records[-1].getMessage()
    assert SECRET not in message
    assert json.loads(message)["classification"] == "parse_review"
    assert json.loads(message)["bytes"] == 90
    assert summarize(["INFO:     " + message])["engine_signals"] == {"parse_review": 1}


async def test_request_errors_are_classified_without_payloads(client_for, caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    async with client_for(create_app(DestinationPolicy(), CatalogProvider())) as client:
        bad_body = await client.post("/find", json={"contract": SECRET})
        scoped = await post(client, "/find", query=SECRET, role=None, freshness=None,
                            source={"search_url": "https://scoped.example/" + SECRET})
        blocked = await post(client, "/inspect", url="https://unknown.example/" + SECRET, query=SECRET)
        assert [bad_body.status_code, scoped.status_code, blocked.status_code] == [422, 501, 403]
    assert SECRET not in caplog.text
    counts = summarize(record.getMessage() for record in caplog.records)
    assert counts["engine_signals"] == {"contract": 1, "scoped_discovery": 1, "source_access": 1}


async def test_mwmbl_public_adapter_and_cooldown(monkeypatch):
    from app.providers import AutomaticProvider, Mwmbl
    from app.discovery import Search
    from app.schemas import EngineError

    result = Mwmbl().decode([{
        "url": "https://source.example/record",
        "title": [{"value": "Primary"}, {"value": " document"}],
        "extract": [{"value": "A published record."}],
    }])[0]
    assert result.title == "Primary document"
    assert Mwmbl().parameters("test query") == {"s": "test query"}
    provider = AutomaticProvider(open_indexes=False, mwmbl=True)
    attempts = []

    async def limited(url, _user_agent):
        attempts.append(url)
        raise EngineError("internal", "Search provider rate limited the request.", 429)

    monkeypatch.setattr(provider.caller, "fetch_json", limited)
    try:
        for query in ("one independent public query", "another independent public query"):
            with pytest.raises(EngineError, match="Discovery providers could not be reached"):
                await provider.search(Search(query, None, None))
        assert len(attempts) == 1
        assert attempts[0].startswith("https://api.mwmbl.org/api/v1/search/?s=")
    finally:
        await provider.close()
