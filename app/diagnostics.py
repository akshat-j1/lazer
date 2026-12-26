import json
import logging
import math
import sys
from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import perf_counter
from typing import Iterable
from uuid import uuid4

LOGGER = logging.getLogger("uvicorn.error")
CURRENT: ContextVar["Trace | None"] = ContextVar("retrieval_trace", default=None)

RUNNER_FAILURES = {
    "timeout": "deadline",
    "unreachable": "engine_unreachable",
    "redirect": "engine_unreachable",
    "too_large": "response_limit",
    "invalid_json": "contract",
}
SIGNAL_CLASS = (
    ("response_too_large", "response_limit"),
    ("request_deadline", "deadline"),
    ("contract_invalid", "contract"),
    ("scoped_provider_unconfigured", "scoped_discovery"),
    ("authorized_source_unavailable", "source_access"),
    ("destination_blocked", "source_access"),
    ("provider_rate_limited", "provider_rate_limit"),
    ("discovery_failure", "provider_unavailable"),
    ("discovery_empty", "source_missing"),
    ("source_fetch_failed", "source_access"),
    ("parse_failed", "parse_failure"),
    ("parse_empty", "parse_empty"),
    ("missing_evidence", "evidence_missing"),
    ("ranking_low_confidence", "ranking_review"),
    ("evidence_no_lexical_match", "evidence_review"),
    ("parse_partial", "parse_review"),
    ("response_budget_pressure", "response_review"),
    ("internal_error", "engine_error"),
)
ALLOWED_SIGNALS = frozenset(signal_name for signal_name, _ in SIGNAL_CLASS) | {
    "scoped_discovery", "automatic_discovery", "configured_discovery", "provider_failure",
    "ranking_reordered", "candidate_fetch_failed", "candidate_parse_failed",
    "candidate_parse_empty", "verification_budget_exhausted", "client_disconnected",
    "provider_rate_limited", "http_403", "http_404", "http_413", "http_415", "http_502",
    "http_504", "gzip_decoded", "json_parsed", "context_expanded", "outline_deduped",
    "retry_attempted", "retry_succeeded", "injection", "origin_denied", "policy_blocked",
    "rendered_playwright", "render_unavailable", "render_failed",
    "exa_contents_fallback", "exa_contents_blocked",
    "account_cookie_used", "account_origin_mismatch", "source_authority_preserved",
    "revalidated_304", "temporal_warning", "security_quoted_preserved",
    "source_url_normalized", "llm_selector_used", "llm_selector_fallback",
    "llm_selector_rejected", "llm_selector_rate_limited", "llm_selector_blocked",
    "llm_selector_skipped", "hybrid_pool_used",
}
ALLOWED_MEASURES = frozenset({
    "discovery_ms", "provider_candidates", "admissible_candidates", "verified_sources",
    "duplicate_sources", "verification_ms", "top_evidence_coverage", "results", "parsed_blocks",
    "outline_slices", "pdf_total_pages", "pdf_screened_pages", "pdf_layout_pages",
    "evidence_tokens_estimate", "provider_calls", "provider_failures", "query_variants",
    "opened_outline_index", "has_role", "has_freshness", "has_source", "has_account",
    "query_words", "fallback_used", "rendered_playwright", "exa_contents_fallback",
    "account_session_used", "llm_prompt_tokens", "llm_completion_tokens", "llm_ms",
})


def classify(signals: set[str]) -> str:
    return next((label for name, label in SIGNAL_CLASS if name in signals), "no_failure_signal")


@dataclass(slots=True)
class Trace:
    endpoint: str
    request_id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=perf_counter)
    events: set[str] = field(default_factory=set)
    measures: dict[str, int | float] = field(default_factory=dict)

    def publish(self, status: int, size: int):
        events = self.events & ALLOWED_SIGNALS
        sanitized_measures = {
            name: value for name, value in self.measures.items()
            if name in ALLOWED_MEASURES and type(value) in {int, float}
            and 0 <= value <= 1_000_000_000 and math.isfinite(value)
        }
        LOGGER.info("%s", json.dumps({
            "event": "retrieval_request", "request_id": self.request_id, "endpoint": self.endpoint,
            "status": status, "bytes": size, "latency_ms": round((perf_counter() - self.started) * 1000, 2),
            "signals": sorted(events), "classification": classify(events), **sanitized_measures,
        }, separators=(",", ":"), allow_nan=False))


def signal(name: str):
    trace = CURRENT.get()
    if trace is not None and name in ALLOWED_SIGNALS:
        trace.events.add(name)


def measure(**numbers: int | float):
    trace = CURRENT.get()
    if trace is not None:
        trace.measures.update(numbers)


def summarize(lines: Iterable[str]) -> dict[str, dict[str, int]]:
    """Count recognized engine events and runner outcomes without echoing input."""
    engine: Counter[str] = Counter()
    runner: Counter[str] = Counter()
    for line in lines:
        if len(line) > 65536:
            continue
        line = line.strip().removeprefix("INFO:").strip()
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(record, dict):
            continue
        if record.get("event") == "retrieval_request":
            names = record.get("signals")
            if isinstance(names, list):
                events = {name for name in names if isinstance(name, str) and name in ALLOWED_SIGNALS}
                engine[classify(events)] += 1
        else:
            failure = record.get("failure")
            if isinstance(failure, str) and failure in RUNNER_FAILURES:
                runner[RUNNER_FAILURES[failure]] += 1
    return {"engine_signals": dict(sorted(engine.items())), "runner_outcomes": dict(sorted(runner.items()))}


if __name__ == "__main__":
    print(json.dumps(summarize(sys.stdin), separators=(",", ":")))
