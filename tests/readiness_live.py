"""Public-domain readiness audit, separate from the scored Flame benchmark.

Use --capture to evaluate ordered live search-tool responses with engine
reranking and extraction. The labels below are never passed to discovery.
"""

import argparse
import asyncio
import json
import re
from dataclasses import dataclass
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter
from urllib.parse import unquote

import httpx
import tiktoken

from app.acquisition import DestinationPolicy
from app.discovery import Candidate
from app.main import create_app
from app.providers import AutomaticProvider
from tests.test_workflows import post


@dataclass(frozen=True, slots=True)
class Case:
    family: str
    query: str
    source: str
    anchors: tuple[str, ...]


CASES = (
    Case("financial", "Micron 2024 form 10-k fiscal 2024 total revenue consolidated statements official",
         r"(?:sec\.gov/.*mu-20240829|micron\.gcs-web\.com/static-files/c5f6c770|investors\.micron\.com/.*2024.*results)",
         (r"\b(?:25,111|25\.11\s*billion)\b",)),
    Case("financial", "Ford Motor Company 2024 annual report total company revenue 2024 official",
         r"(?:sec\.gov/.*f-20241231|q4cdn\.com/.*2024/ar/Ford-|ford\.com/.*2024[^/]*annual.report|proxyvote\.com/.*MMLRY3hUO44W2vK)",
         (r"\b184,992\b",)),
    Case("financial", "Logitech International fiscal 2024 annual results total net sales official",
         r"(?:sec\.gov/Archives/edgar/data/1032975/000103297524|q4cdn\.com/.*2024/ar/logitech-10-k-2024|news\.logitech\.com/.*full.fiscal.year.2024.results)",
         (r"\b(?:4,298(?:,\d+)?|4\.30?\s*billion)\b",)),
    Case("legal", "UK Supreme Court Uber BV Aslam 2021 judgment neutral citation official",
         r"(?:supremecourt\.uk/.*uksc[-_]2019[-_]0029|caselaw\.nationalarchives\.gov\.uk/uksc/2021/5)",
         (r"2021\]?\s+UKSC\s+5\b",)),
    Case("legal", "US Supreme Court Kisor v Wilkie June 2019 opinion genuinely ambiguous regulation official",
         r"(?:supremecourt\.gov/opinions/18pdf/18-15_|govinfo\.gov/.*USREPORTS-588-18-15)",
         (r"genuinely ambiguous", r"traditional tools of construction")),
    Case("legal", "Supreme Court Canada 2020 Uber Technologies Heller judgment arbitration unconscionable official",
         r"(?:scc-csc\.ca/(?:judgments-jugements/cb/2020|cases-dossiers/search-recherche)/38534|scc-csc\.lexum\.com/.*18406)",
         (r"inequality of bargaining power", r"improvident bargain")),
    Case("technical", "RFC 8288 Web Linking extension relation type URI RFC Editor official",
         r"(?:rfc-editor\.org/(?:rfc|pdfrfc)/rfc8288(?:[./?#]|$)|datatracker\.ietf\.org/doc/html/rfc8288)",
         (r"absolute URI",)),
    Case("technical", "W3C WCAG 2.2 focus appearance minimum area perimeter criterion official",
         r"(?:w3\.org/WAI/WCAG22/Understanding/focus-appearance|w3\.org/TR/(?:WCAG22|\d+/REC-WCAG22))",
         (r"2\s+CSS\s+pixel", r"perimeter")),
    Case("technical", "RFC 9111 HTTP caching max-age response directive stale RFC Editor official",
         r"(?:rfc-editor\.org/(?:rfc|pdfrfc)/rfc9111(?:[./?#]|$)|datatracker\.ietf\.org/doc/html/rfc9111)",
         (r"response is to be considered stale", r"specified number of seconds")),
    Case("software", "Python 3.11 what's new concurrent asynchronous task groups release documentation",
         r"docs\.python\.org/(?:3(?:\.11)?/)?whatsnew/3\.11\.html",
         (r"TaskGroup",)),
    Case("software", "PostgreSQL 16 release notes new I/O statistics view official",
         r"postgresql\.org/(?:docs/(?:release/16\.0|16/release-16\.html)|about/news/postgresql-16-released-2715)",
         (r"\bpg_stat_io\b",)),
    Case("software", "Node.js v22.0.0 release notes require ECMAScript modules experimental flag official",
         r"nodejs\.org/en/blog/(?:announcements/v22-release-announce|release/v22\.0\.0)",
         (r"--experimental-require-module",)),
    Case("government", "NOAA Storm Events Database earliest date event records begin official",
         r"(?:ncei\.noaa\.gov/.*(?:storm.events|stormevents|Storm%20Events)|noaa\.gov/.*storm-events-database)",
         (r"(?:January|Jan\.?)[ ,]+1950|\b1950\b",)),
    Case("government", "USGS Earthquake Catalog API event search minimum magnitude parameter official",
         r"earthquake\.usgs\.gov/fdsnws/event/1(?:/|$)",
         (r"\bminmagnitude\b",)),
    Case("government", "US Census 2023 ACS five-year B01003 total population estimate variable official",
         r"(?:api\.census\.gov/data/2023/acs/acs5/(?:groups/B01003|variables/B01003_001E)|"
         r"data\.census\.gov/table[^#]*ACSDT5Y2023\.B01003)",
         (r"\bB01003_001E\b",)),
)


class CapturedIndex:
    """Replays ordered tool output for one identical query, without gold labels."""

    def __init__(self, queries: list[dict]):
        self.queries = {
            row["query"]: [
                Candidate(item["url"], item["title"], prior=1 / (1 + index))
                for index, item in enumerate(row["results"][:10])
            ]
            for row in queries
        }

    async def search(self, search):
        return self.queries[search.query]


def qualifies(case: Case, url: str) -> bool:
    return bool(re.search(case.source, unquote(url), re.I))


async def attempt(client, known_raw, case: Case, tokenizer):
    started = perf_counter()
    found = await post(client, "/find", query=case.query, role=None, freshness=None)
    bodies = [found.text]
    urls = [item["url"] for item in found.json().get("results", [])]
    source = urls[0] if urls else ""
    top = qualifies(case, source)
    evidence = False
    status = "exact"
    if not urls:
        status = "provider_error" if not found.is_success else "no_results"
    elif not any(qualifies(case, url) for url in urls):
        status = "source_missing"
    elif not top:
        status = "source_ranking"
    else:
        inspected = await post(client, "/inspect", query=case.query, url=source)
        bodies.append(inspected.text)
        outline = inspected.json().get("outline", [])
        if not outline:
            status = f"inspect_{inspected.status_code}" if not inspected.is_success else "parse_empty"
        else:
            opened = await post(client, "/open", url=source, slice_id=outline[0]["slice_id"])
            bodies.append(opened.text)
            text = opened.json().get("content", "")
            evidence = all(re.search(anchor, text, re.I) for anchor in case.anchors)
            if not evidence:
                status = "evidence_ranking" if opened.is_success else f"open_{opened.status_code}"
    return {
        "family": case.family, "query": case.query,
        "raw_recall": any(qualifies(case, candidate.url) for candidate in known_raw) if known_raw is not None else None,
        "raw_top": bool(known_raw and qualifies(case, known_raw[0].url)) if known_raw is not None else None,
        "recall": any(qualifies(case, url) for url in urls), "top": top, "evidence": evidence,
        "status": status, "ms": round((perf_counter() - started) * 1000, 2),
        "wire_tokens": sum(len(tokenizer.encode_ordinary(body)) for body in bodies),
    }


async def evaluate(args):
    if args.capture:
        provider = CapturedIndex(json.loads(args.capture.read_text()))
        assert set(provider.queries) == {case.query for case in CASES}
    else:
        provider = AutomaticProvider(open_indexes=False, mwmbl=True)
    tokenizer = tiktoken.get_encoding("o200k_base")
    app = create_app(DestinationPolicy(public_web=True), provider, verify_discovery=True)
    rows = []
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://readiness.test",
    ) as client:
        for case in CASES:
            raw = provider.queries[case.query] if isinstance(provider, CapturedIndex) else None
            row = await attempt(client, raw, case, tokenizer)
            rows.append(row)
            print(json.dumps(row), flush=True)
    durations = sorted(row["ms"] for row in rows)
    result = {
        "mode": "search-tool-replay" if args.capture else "mwmbl-live", "tasks": len(rows),
        "recall_at_10": sum(row["recall"] for row in rows), "top_1": sum(row["top"] for row in rows),
        "exact_first_slice": sum(row["evidence"] for row in rows),
        "median_wire_tokens": median(row["wire_tokens"] for row in rows),
        "p50_ms": round(median(durations), 2), "p95_ms": durations[ceil(len(rows) * 0.95) - 1],
    }
    if args.capture:
        result["raw_recall_at_10"] = sum(row["raw_recall"] for row in rows)
        result["raw_top_1"] = sum(row["raw_top"] for row in rows)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run a live 15-question public retrieval audit")
    parser.add_argument("--capture", type=Path, help="Optional ordered raw general-search candidates keyed by query")
    asyncio.run(evaluate(parser.parse_args()))
