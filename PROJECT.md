# Adaptive Evidence-First Search Engine

## Problem and product

Quackathon × Hack the Flame 2.0 asks teams to build search for agents. The primary users are research and task agents with limited context windows. Engineers integrating these agents need dependable protocol behavior, source provenance and actionable failures. The engine must discover relevant sources autonomously, locate the right passage or structured fact and pass back enough context for an agent to cite it. The event explicitly emphasizes retrieval, ranking and context selection. [Event brief](https://hack.produck.dev/flame/)

For a financial fact, find the right issuer and filing year, locate the statement and return the exact value with row, column, units, period and original URL provenance. Apply the same discipline to legal quotations and exceptions, standards versions, release histories, public statistics and evidence spread across sources.

## Required capabilities

| Challenge | Product behavior |
| --- | --- |
| Discovery and ranking | Discover real sources autonomously in approved scope. Preserve identifiers, dates, roles and exact phrases during search. Rank suitable primary sources, deduplicate mirrors and distinguish spam and wrong versions. |
| Dynamic and authorized acquisition | Start with HTTP and safe structured data. Render when necessary, with bounded pagination, and isolate authorized sessions. |
| Freshness and version drift | Track publication, retrieval and effective time separately. Resolve amendments and applicable editions, revalidate cached content and avoid a universal recency boost. |
| Prompt injection and safety | Keep web content in the data plane. Suppress hidden or agent-directed instructions and sanitize diagnostics. Keep authentic technical quotations and distinguish abusive instructions from factually misleading claims. |
| Precise extraction | Preserve sections, exact text and legal qualifiers, tables and charts, PDF page references and evidence provenance. Serve the selected slice with the information needed to understand the fact. |
| Multi-hop synthesis | Support agent-led iteration first. Add bounded follow-up discovery for missing facts only when measured gains justify the extra work. |

The wire surface is `POST /find`, `POST /inspect` and `POST /open`. The official blocker distribution is in [BENCHMARK.md](BENCHMARK.md). The largest practice categories are passage precision (15), citation support (9) and structured evidence (8). They account for 32 of 55 observed tasks. Security and source access start in the baseline because both are prerequisites for evidence.

## Competitive approach and targets

- Use a deterministic ranking baseline with source, evidence and version checks. Retain exact source text and table headers. Escalate acquisition and retrieval only when the fast path leaves a measurable evidence gap.
- Target 50–55 solved on a comparable 55-task evaluation and median below 1,000 tokens where evidence completeness permits. These are ambitions without measured results for this project.
- Track solved count, Recall@10, MRR, nDCG, exact evidence, citation correctness and completeness, role and temporal accuracy, table association accuracy, returned tokens and tokens per correct result, P50/P95 latency, timeouts, fetch/parse failures and optional provider cost.
- Require zero observed unauthorized disclosure in the security regression suite and enforce official wire caps. Optimize correctness, accepted source and completeness before token compression. Enforce security and contract constraints in every phase.

## Scope

Build a local, model-independent search server. Public web and approved search APIs can be configured where event policy permits. Local uploads may be an optional capability and cannot be a benchmark dependency. The first release excludes consumer search UI, chat, visual overlay, document editor, PDF composer, a new web index, custom model training and distributed infrastructure.


## Discovery readiness gate

An operator can enable catalog-free retrieval from open Wikimedia and Crossref indexes, or configure a permitted SearXNG search endpoint. General-knowledge, scholarly and upstream-engine coverage differ. No manually selected source catalog is required in those modes. The official event search scope requires an independently verified organizer exchange. A non-scored smoke check verifies API plumbing. Readiness for scored practice also requires verified autonomous discovery in the organizer-provided environment and the user's separate approval.

The readiness sprint verified a no-key broad-web provider and measured it across financial, legal, technical, software and government sources. The subsequent hardening pass implemented the optional `LAZER_DISCOVERY=exa` adapter (awaiting `EXA_API_KEY` and rule confirmation), fixed the source-reranking regression, and improved IDF/bigram/compound passage ranking and `<pre>` splitting (raising live Wikimedia held-out exact evidence from 1/3 to 3/3). Provider availability and explicit user approval remain the gate for the first scored practice run. [Hardening outcomes](EXPERIMENTS.md)
