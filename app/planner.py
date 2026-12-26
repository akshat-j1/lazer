"""Deterministic query-type classification and adaptive retrieval strategy selection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from .temporal import AMENDMENT_CUE, SUPERSEDED_CUE, extract_as_of


class QueryType(Enum):
    MULTI_HOP = "multi_hop"
    TEMPORAL = "temporal"
    TABLE_NUMERIC = "table_numeric"
    LEGAL_CITATION = "legal_citation"
    TECHNICAL_SPEC = "technical_spec"
    ROLE_COMPARISON = "role_comparison"
    GENERAL = "general"


@dataclass(frozen=True, slots=True)
class Strategy:
    query_type: QueryType
    outline_limit: int
    max_context_bytes: int
    multi_fact: bool
    prefer_sentence: bool
    temporal_mode: bool


MULTI_HOP_CUE = re.compile(
    r"\b(?:difference between|how old was|separate|follow(?:ed)?\s+.*\s+to|"
    r"co-laureate|namesake|born\s+in\s+.*\s+and\s+.*\s+year|both\s+.*\s+years)\b",
    re.I,
)
TABLE_CUE = re.compile(
    r"\b(?:balance\s+sheet|income\s+statement|10-k|annual\s+report|total\s+(?:assets|revenue|net\s+sales|medals|population)|"
    r"goodwill|property,?\s+plant|deferred\s+tax|standings|medal\s+table|bronze|silver|gold|"
    r"goals\s+(?:for|against)|census|in\s+millions|in\s+thousands|table)\b",
    re.I,
)
LEGAL_CUE = re.compile(
    r"\b(?:v\.\s+[A-Z]|U\.S\.\s+\d+|F\.\d+d|UKSC|SCC|supported\s+or\s+contradicted|"
    r"exact\s+sentence|majority\s+opinion|holding|ruling|judgment|brief\s+cites|amendment|clause|statute|ordinance)\b",
    re.I,
)
TECH_CUE = re.compile(
    r"\b(?:RFC\s+\d+|SETTINGS_[A-Z_]+|directive|parameter|octets?|frame\s+size|"
    r"freshness|heuristic|protocol|specification|flag|--[a-z0-9-]+|[a-z0-9]+_[a-z0-9_]+|v\d+\.\d+)\b",
    re.I,
)
MULTI_CLAUSE = re.compile(r"\b(?:and|both|compare|also|give\s+each|as\s+well\s+as|along\s+with)\b", re.I)


def plan_strategy(query: str, role: str | None = None) -> Strategy:
    """Choose deterministic retrieval parameters without extra LLM calls."""
    has_as_of = extract_as_of(query) is not None
    is_temporal = has_as_of or bool(AMENDMENT_CUE.search(query) or SUPERSEDED_CUE.search(query))
    is_multi_fact = bool(MULTI_CLAUSE.search(query)) and len(query.split()) >= 8

    if role:
        return Strategy(QueryType.ROLE_COMPARISON, 10, 2800, is_multi_fact, False, is_temporal)
    if MULTI_HOP_CUE.search(query):
        return Strategy(QueryType.MULTI_HOP, 12, 3000, True, False, is_temporal)
    if has_as_of:
        return Strategy(QueryType.TEMPORAL, 12, 3000, is_multi_fact, False, True)
    if LEGAL_CUE.search(query):
        return Strategy(QueryType.LEGAL_CITATION, 12, 2800, is_multi_fact, bool(re.search(r"\b(?:exact\s+sentence|quote|verbatim)\b", query, re.I)), is_temporal)
    if TABLE_CUE.search(query):
        return Strategy(QueryType.TABLE_NUMERIC, 12, 3400 if is_multi_fact else 2400, is_multi_fact, False, is_temporal)
    if TECH_CUE.search(query):
        return Strategy(QueryType.TECHNICAL_SPEC, 12, 3000 if is_multi_fact else 2400, is_multi_fact, False, is_temporal)
    if is_temporal:
        return Strategy(QueryType.TEMPORAL, 12, 3000, is_multi_fact, False, True)
    return Strategy(QueryType.GENERAL, 12, 2800, is_multi_fact, False, False)


EXCLUSION_PAT = re.compile(
    r"\b(?:not(?:\s+the)?|rather\s+than|as\s+distinct\s+from|instead\s+of|excluding)\s+([^,.;:?!]{2,60})",
    re.I,
)


def extract_exclusions(query: str) -> tuple[str, ...]:
    """Extract explicitly excluded sibling concepts (e.g. 'not the income tax note')."""
    return tuple(dict.fromkeys(" ".join(m.group(1).split()).casefold() for m in EXCLUSION_PAT.finditer(query)))[:4]


def missing_fact_followup(query: str, covered_text: str, *, max_terms: int = 6) -> str | None:
    """Return a compact follow-up query containing uncovered high-signal terms, or None."""
    from .retrieval import STOP_WORDS, terms

    wanted = [t for t in dict.fromkeys(terms(query)) if t not in STOP_WORDS and len(t) >= 3]
    seen = set(terms(covered_text))
    missing = [t for t in wanted if t not in seen]
    if not missing or len(missing) >= len(wanted):
        return None
    return " ".join(missing[:max_terms])
