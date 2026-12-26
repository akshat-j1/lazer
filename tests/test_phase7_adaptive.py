from app.acquisition import DestinationPolicy, Download
from app.discovery import Candidate, Search, rerank_observed
from app.evidence import select_blocks
from app.parsing import parse
from app.planner import QueryType, extract_exclusions, missing_fact_followup, plan_strategy


def test_query_planner_classifies_all_strategies():
    assert plan_strategy("Cloudflare plan", role="finance").query_type is QueryType.ROLE_COMPARISON
    assert plan_strategy("Who was the bridge namesake and what is the difference between both years?").query_type is QueryType.MULTI_HOP
    assert plan_strategy("FY2024 balance sheet total assets in millions").query_type is QueryType.TABLE_NUMERIC
    assert plan_strategy("Phillips v. AWH Corp., 415 F.3d 1303 exact sentence from majority opinion").query_type is QueryType.LEGAL_CITATION
    assert plan_strategy("RFC 9113 SETTINGS_MAX_FRAME_SIZE initial octets").query_type is QueryType.TECHNICAL_SPEC
    assert plan_strategy("Deposit limit as of 15 December 2026 amendment").query_type is QueryType.TEMPORAL
    assert plan_strategy("Local ferry hours").query_type is QueryType.GENERAL


def test_three_role_same_query_ranks_distinct_primary_docs():
    policy = DestinationPolicy(public_web=True)
    docs = {
        "https://vendor.example/pricing": b"<title>Platform Paid Plan</title><p>Platform paid plan pricing: minimum charge $5 monthly, plus $0.30 per extra million requests, free tier allowance.</p>",
        "https://vendor.example/limits": b"<title>Platform Paid Plan</title><p>Platform paid plan limits: 128 MB memory runtime limit and 30 ms CPU time per request, vCPU quota.</p>",
        "https://vendor.example/security": b"<title>Platform Paid Plan</title><p>Platform paid plan security: tenant isolation sandbox boundary with encrypted KMS keys and rapid V8 vulnerability patches.</p>",
    }
    candidates = [(Candidate(u, "Platform Paid Plan", prior=0.8), "Metadata") for u in docs]
    snaps = {u: parse(Download(u, "text/html", None, b)) for u, b in docs.items()}

    for role, expected_url in [
        ("finance", "https://vendor.example/pricing"),
        ("engineering", "https://vendor.example/limits"),
        ("security", "https://vendor.example/security"),
    ]:
        ranked, _ = rerank_observed(Search("Platform paid plan", role, None), candidates, snaps, policy)
        assert ranked[0].candidate.url == expected_url, (role, [r.candidate.url for r in ranked])


def test_exclusions_disambiguate_preferred_source_section():
    html = b"""
    <html><body><article><h1>Annual Report</h1>
    <section><h2>Balance Sheet</h2><p>Deferred taxes on the balance sheet face: 4,210 million USD.</p></section>
    <section><h2>Income Tax Note</h2><p>Deferred taxes in the income tax note reconciliation: 9,880 million USD.</p></section>
    </article></body></html>
    """
    query = "Deferred taxes line on balance sheet, not the income tax note"
    assert "income tax note" in extract_exclusions(query)
    snap = parse(Download("https://ir.example/report", "text/html", None, html))
    top = select_blocks(query, snap.blocks, 2)[0]
    assert "4,210" in top.text


def test_missing_fact_followup_identifies_uncovered_terms():
    followup = missing_fact_followup(
        "SETTINGS_MAX_FRAME_SIZE initial value maximum octets connection error type",
        "The initial value is 16,384 octets.",
    )
    assert followup is not None
    assert "maximum" in followup
    assert "connection" in followup
    assert missing_fact_followup("initial value", "The initial value is 16,384.") is None
