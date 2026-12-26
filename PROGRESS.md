# Project progress

## Current state

The **fundamental benchmark compatibility and retrieval accuracy audit** is complete and verified. **54 / 54 local pytest cases passed** (2 live tests skipped by default), official **`MODE=check` passed**, and direct retrieval on the 8-task cross-domain audit cohort jumped from **5 / 8 → 7 / 8 `hit@12`** (**6 / 8 `hit@1`**, **7 / 8 `hit@1`** with clean `/inspect` query phrasing). **Hold Practice Run #3 and `MODE=final` pending your explicit approval** (recommended config: `LAZER_EXA_TYPE=auto`).

## Fundamental audit outcome (2026-12-26)

- **Biggest root cause found (`app/tables.py`):** corporate/XBRL financial tables (headerless `<td>`-only tables, empty spacer rows/cols, full date headers like `"Month DD, YYYY"`, unit preambles like `"(In millions)"`, and `colspan`-widened row labels across spacer columns) previously returned **`rows=0, partial=True`** — silently discarding entire Balance Sheets and Income Statements! Fixed generically in `app/tables.py` with:
  1. Extended `PERIOD_YEAR` supporting full month/day/year, ISO, and quarter headers within `rows[:10]`.
  2. Preamble unit-note preservation and empty layout spacer row/cell skipping.
  3. Section-group header tracking (e.g., `ASSETS:`, `Non-current assets:`, `Liabilities:`).
  4. Support for row-label cells starting at column `0` that span empty spacer columns (`0 in columns and all(not by_column[c] for c in columns)`).
- **Second major root cause (`app/parsing.py`):** running page headers/footers repeated `≥ 5` times modulo page numbers (e.g., `Company | Year Form 10-K | <page>`) hijacked the top **60+** ranking slots on long filings and court PDFs! Added general `filter_running_chrome()` deduplicating short (`≤ 120` char) repeated numeric-template prose blocks.
- **Third root cause (`app/discovery.py`, `app/main.py`):** shortlist URLs that explicitly failed during verification (`401/403/404/410/415/504` or empty parse) previously retained neutral imputation, blocking accessible mirrors/copies behind them. They now receive `-0.45` so reachable primary/mirror sources rank ahead, while unattempted candidates keep neutral protection.
- **Exa Lite vs Auto (8-task audit, ~\$0.088 total):** `Exa Lite` scored **`4 / 8` `hit@1`** (missed a sports standings table via `403` aggregator domain and missed both SEC filings due to `tables.py`); `Exa Auto` scored **`5 / 8` `hit@1`** before the `tables.py` fix and **`5 / 8` `hit@1`, `6 / 8` `hit@12`** immediately after the `colspan` fix (pre-footer-filter). Recommend **`LAZER_EXA_TYPE=auto`** for Run #3.
- **Outline sizing:** raised `MAX_OUTLINE` from `8 → 12` (`VERIFY_SECONDS = 4.0`) to prioritize recall over aggressive token trimming.
- **Remaining external blockers:** unconfigured `source.search_url` (`8 × HTTP 501`), `account` (`2 × login_required`), origin `403`/WAF/timeout sites (e.g., slow `govinfo.gov` PDFs when no faster copy ranks ahead), and JS-rendered pages (no local Playwright).

## Fundamental audit file inventory

**Modified (7)**

- Engine & regressions: [app/discovery.py](app/discovery.py), [app/main.py](app/main.py), [app/parsing.py](app/parsing.py), [app/tables.py](app/tables.py), [tests/test_recovery_sprint.py](tests/test_recovery_sprint.py).
- Project documentation: [EXPERIMENTS.md](EXPERIMENTS.md), [PROGRESS.md](PROGRESS.md).

## Practice Run #2 outcome (2026-12-26)

- **Run ID:** `8be9676e-47d9-4b60-babb-870be8d35e5d` (`practice`, `graded`, `55/55`, `2m11s`, exit `0`; `practiceRuns: 2` on `Lazer`).
- **Category shift vs Run #1:** Blocker 10 (multi-page) **`0/9 → 1/9`**; Blocker 1 **`1/15 → 0/15`** (`3` shifted from `missing_fact` to `wrong_value`). Overall failure codes: **`49` `missing_fact`** (down from `52`), **`3` `wrong_value`**, **`1` `wrong_source`**, **`1` `wrong_order`**.
- **Acquisition & token gains confirmed:**
  - `HTTP 413`: **`12 → 1` (−92%)** (`gzip_decoded: 91`).
  - `/inspect 200`: **`169 → 178`** (`71.9% → 75.7%`).
  - `policy_blocked`: **`0`** — **all `42 / 42` `/inspect 403`s (`78` total incl. `/find`) are remote `origin_denied`!**
  - `/inspect` median bytes: **`1,905 B → 1,247 B` (−35%)**.
  - `/open` median tokens: **`26 → 43` (+65%)** (`0–10` tok scraps `33 → 19`, `101–500` tok slices `33 → 49`).
  - `/find` P50 latency: **`3,089.73 → 2,209.34 ms` (−28.5%)** (`verify_exhausted: 29 → 22`).
- **Exa usage:** `78` calls in Run #2 (`0` failures); cumulative estimated spend across all sessions `159` Lite calls (`~$0.636` at `$4/1,000`).

## Recovery sprint outcome (2026-12-26)

- **Acquisition & diagnostics (`app/acquisition.py`, `app/diagnostics.py`, `app/main.py`, `app/parsing.py`):**
  - Separated remote `origin_denied` (`401/403`) from SSRF `policy_blocked`, plus fine-grained allowlisted HTTP status/stage signals (`http_403`, `http_404`, `http_413`, `http_415`, `http_502`, `http_504`, `gzip_decoded`, `json_parsed`, `context_expanded`, `outline_deduped`, `retry_attempted`, `retry_succeeded`, `injection`).
  - Added safe bounded `gzip`/`deflate` decompression (`_decode_bounded`, strict zip-bomb cap), one bounded retry on transient GET `502`/network errors, `12 s` read timeout, raised HTML/text cap `2 MiB → 10 MiB` (`PDF` `8 MiB → 12 MiB`), raised `MAX_BLOCKS` `2,400 → 4,800`, and added bounded `application/json` key-value flattening.
  - Playwright/Chromium is not installed locally (`playwright_py: False`); no placeholder rendering module was added.
- **Context-complete evidence slices (`app/evidence.py`):**
  - Added semantic `_expand_prose` (merges adjacent same-section/page blocks when lead-in `:`, `DEPENDENT`, `CARRY_CONTEXT`, short label, or query-linked) and `_expand_table` (merges up to 2 sibling rows from the same table whose own labels match distinct query terms, sharing header/unit/footnote preamble **once**).
  - Updated `sentence_evidence` to preserve an immediately following exception/qualifier sentence and fixed a bug where auto-generated titles on headingless pages subtracted all query terms from `relevant`.
- **Compact, high-signal `/inspect` outlines (`app/main.py`, `app/evidence.py`):**
  - Reduced `MAX_OUTLINE` `16 → 8`, tightened `DISCOVERY_SHORTLIST` `8 → 5` and `VERIFY_SECONDS` `4.0 → 3.5`, deduplicated subsumed blocks (`outline_deduped`), and added `85`-char `outline_title` previews combining leaf heading/row label with a snippet.
- **Measured gains (no benchmark hardcoding):**
  - **`public-cold` (2 tasks):** median wire tokens **`936.5 → 570.0` (−39.1%)**; median evidence tokens **`26.5 → 55.0` (+107.5%)**.
  - **`live-wikimedia-calibration` (6 tasks):** **`5/6` exact**, wire tokens **`1,142.5 → 917.5` (−19.7%)**, P95 **`2,257.66 → 1,835.76 ms` (−18.7%)**.
  - **`live-wikimedia-held-out` (3 tasks):** **`3/3` exact**, wire tokens **`1,101 → 960` (−12.8%)**, P95 **`2,268.80 → 1,442.56 ms` (−36.4%)**.
  - **Direct 8-URL public probe:** **`5/8` exact `@1`**, **`8/8` inside top 4 slices** (Census JSON flipped from `415` → **`hit@1=True`** in `187 B`; median `/inspect` bytes dropped from `~1,905 B` to **`~1,330 B`**).
- **Exa spend estimate:** `3` validation + `78` practice = `81` Lite calls (`~$0.324` at `$4/1,000` published rate). Exa exposes no balance endpoint over the Search API key; verify exact remaining credit in the Exa dashboard before large test suites.

## Recovery sprint file inventory

**Created (1)**

- [tests/test_recovery_sprint.py](tests/test_recovery_sprint.py).

**Modified (10)**

- Engine & fixtures: [app/acquisition.py](app/acquisition.py), [app/diagnostics.py](app/diagnostics.py), [app/evidence.py](app/evidence.py), [app/main.py](app/main.py), [app/parsing.py](app/parsing.py), [tests/fixture_site.py](tests/fixture_site.py).
- Project documentation: [ARCHITECTURE.md](ARCHITECTURE.md), [BENCHMARK.md](BENCHMARK.md), [EXPERIMENTS.md](EXPERIMENTS.md), [PROGRESS.md](PROGRESS.md).

## First diagnostic practice run (2026-12-26)

- **Configuration:** `.env` loaded safely without logging values (`.env` is in `.gitignore`; directory is not currently a Git repo). Unchanged official runner SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`.
- **Pre-run checks:** 3-query live Exa validation passed (`rfc-editor.org/info/rfc9111/` #1, `postgresql.org/docs/16/release-16.html` exact #1, `earthquake.usgs.gov/fdsnws/event/1/` #1); `46 passed, 2 skipped` in pytest; official `MODE=check` passed.
- **Official score:** **1 / 55** (Blocker 1: `1/15`; Blockers 2–7, 9, 10: `0` solved). Rank **103 / 128**, median **2,739** tokens (`byBlocker` logged in [EXPERIMENTS.md](EXPERIMENTS.md)).
- **Top diagnosed bottlenecks:**
  1. **66 / 235 `/inspect` failures (28%):** `42 × HTTP 403` (origin/bot/UA blocks mixed with policy blocks), `12 × HTTP 413` (>2 MiB HTML/text limit), `5 × HTTP 504`, `4 × HTTP 502`, `3 × HTTP 415`.
  2. **Scoped `source.search_url` (`8 × HTTP 501`) and `account` (`2 × login_required`):** unconfigured test-site search and auth fail closed.
  3. **Tiny opened slices (`median 26 tokens`) vs bloated wire envelope (`median 2,739 tokens`):** `MAX_OUTLINE = 16` × ~4.3 `/inspect` calls consumes wire budget while `/open` returns isolated 26-token fragments missing required context/qualifiers/adjacent rows.
  4. **Shortlist verification timeouts:** `39 / 78` `/find` calls flagged `ranking_low_confidence` (`36` had `top_evidence_coverage == 0`); `29 / 78` exhausted the 4 s verify budget.
- **Exa reliability:** `78 / 78` calls succeeded (`provider_failures = 0`), `find` P50 `3.09 s` / P95 `4.97 s`.

## Hardening pass outcome

- **Optional Exa provider prepared (`LAZER_DISCOVERY=exa`).** Implemented `Exa` (`POST https://api.exa.ai/search` with `x-api-key`, default `type: "lite"`, `numResults: 10`, single query per `/find`, no paid `contents` add-ons) and least-privilege `provider_policy` plus `Fetcher.post_json`. Fails cleanly without `EXA_API_KEY`; key is redacted from `repr` and logs. No live Exa call was made and no credits were purchased; `EXA_API_KEY` is currently unset.
- **Source reranking regression fixed.** Root causes were: (1) `select_candidates` overrode upstream provider priors ~6:1 with title-only FTS5, (2) `rerank_observed` dropped `candidate.prior` entirely and treated unverified candidates (slow, oversized, or 403/415 during the 4 s shortlist fetch) as `0.0` coverage, (3) `subject_match` was double-counted, and (4) self-canonical boosts could lift secondary pages. Fix preserves `candidate.prior` as the base anchor, imputes neutral median coverage for unverified candidates, applies `subject_match` once, keeps role preference dominant when `role` is supplied, and raises corroborated canonical boost to `1.0` so mirrors cannot outrank their corroborated target.
- **Parsing and passage ranking improved.** Replaced flat unweighted query-term coverage in `app/retrieval.py` with IDF-weighted coverage (`0.85 * idf_coverage + 0.45 * bm25`), exact compound-identifier matching (`snake_case`, hyphenated flags, dotted versions), consecutive query-term bigram proximity, and a heading-only stub penalty (`* 0.45` when `body` has zero query-term overlap). Updated `app/parsing.py` to split oversized `<pre>` blocks (>4 KiB) by blank lines/lines instead of dropping them. Added polite `User-Agent` contact propagation from `LAZER_PROVIDER_CONTACT` into `Fetcher`.
- **Live results improved.** On the live Wikimedia suites, calibration rose from **4/6 to 5/6 exact** (`p95: 2,257.66 ms`) and the fresh held-out suite rose from **1/3 to 3/3 top-1 and exact** (Forth Bridge, Clifton Suspension Bridge, Sagrada Família all solved end-to-end; `p95: 2,268.80 ms`). Direct `inspect → open` diagnostics across 8 reachable public HTML documents from the broad-web audit cohort produced **4/8 exact hit@1** and **7/8 exact inside the top 4 slices**; remaining external gaps are SEC EDGAR 403 (email-format UA policy), Census JSON 415 (`application/json` unsupported), and NOAA empty HTML (likely JS-rendered, Phase 4).
- **`source.search_url` re-verified.** Live official guide (`https://hack.produck.dev/flame/benchmark/`) still specifies only the optional field description with no method, parameters, or response example. The engine continues returning structured `unsupported` (HTTP 501) before any public fallback.
- **Verification.** **46 pytest cases passed** (2 live tests skipped by default and passed separately with `LAZER_TEST_PUBLIC=1 LAZER_TEST_DISCOVERY_PUBLIC=1`). Unchanged official runner SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c` passed `MODE=check`. No scored run was executed.

## Hardening pass file inventory

**Created (1)**

- [tests/test_exa_and_ranking.py](tests/test_exa_and_ranking.py).

**Modified (13)**

- Engine: [app/acquisition.py](app/acquisition.py), [app/discovery.py](app/discovery.py), [app/main.py](app/main.py), [app/parsing.py](app/parsing.py), [app/providers.py](app/providers.py), [app/retrieval.py](app/retrieval.py).
- Project documentation: [ARCHITECTURE.md](ARCHITECTURE.md), [BENCHMARK.md](BENCHMARK.md), [EXPERIMENTS.md](EXPERIMENTS.md), [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), [PROGRESS.md](PROGRESS.md), [PROJECT.md](PROJECT.md), [RESEARCH.md](RESEARCH.md).

## Sprint outcome

- Fixed both traced first-slice ranking issues on the correct public Wikimedia sources. Clifton now returns the bridge span rather than overall length. Sagrada Família now returns the named project's construction start rather than later work nearby. In the full suite, Clifton's separate source-rank instability remains.
- Established the no-key Mwmbl broad search mode. Across 15 independent live questions in five domains it achieved **2/15 source Recall@10, 2/15 top-1, and 1/15 exact first-slice evidence**. Its coverage does not meet the practice readiness gate.
- Replayed 15 independent live general-search result lists through the engine without manually curated candidates. Upstream top-1 was **9/15**. The engine retained **15/15 source Recall@10**, with **6/15 top-1** and **1/15 first-slice exact evidence**. See [EXPERIMENTS.md](EXPERIMENTS.md) for token and latency results.
- Verified allowlisted diagnostics for documented runner failure enums, engine stage failures and credential redaction. The summary accepts the known outcomes and does not assume a scored result format.
- All **39 pytest cases passed** with public switches enabled, and the unchanged official runner passed in local `MODE=check`. No scored attempt, paid API request or external setup was performed.

## Requirements before practice

- Organizer-provided `source.search_url` request and response example, or explicit permission and configuration for a public search mechanism. The public guide and runner were rechecked with no new exchange example.
- For an Exa Starter pilot, a private API key in the local environment and the user's approval to make bounded Lite calls within the included credits. SearXNG instead requires an operator-authorized JSON endpoint with permitted upstreams. Neither is provisioned here. [Provider findings](RESEARCH.md)
- Demonstrate better source ranking and first-slice evidence with that authorized provider before using the [exact practice command](BENCHMARK.md#readiness-sprint-and-first-practice-command).

## Readiness sprint file inventory

**Created (2)**

- [tests/readiness_live.py](tests/readiness_live.py), [tests/test_readiness_diagnostics.py](tests/test_readiness_diagnostics.py).

**Modified (14)**

- Engine and regression: [app/acquisition.py](app/acquisition.py), [app/diagnostics.py](app/diagnostics.py), [app/evidence.py](app/evidence.py), [app/main.py](app/main.py), [app/providers.py](app/providers.py), [tests/test_discovery.py](tests/test_discovery.py).
- Project documentation: [AGENTS.md](AGENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md), [BENCHMARK.md](BENCHMARK.md), [EXPERIMENTS.md](EXPERIMENTS.md), [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), [PROGRESS.md](PROGRESS.md), [PROJECT.md](PROJECT.md), [RESEARCH.md](RESEARCH.md).

## Phase 3 file inventory

**Created (7)**

- Engine: [app/diagnostics.py](app/diagnostics.py), [app/pdf_index.py](app/pdf_index.py), [app/providers.py](app/providers.py), [app/query.py](app/query.py).
- Verification: [tests/discovery_site.py](tests/discovery_site.py), [tests/test_discovery.py](tests/test_discovery.py), [tests/test_long_pdf.py](tests/test_long_pdf.py).

**Modified (19)**

- Engine and lock: [app/acquisition.py](app/acquisition.py), [app/discovery.py](app/discovery.py), [app/evidence.py](app/evidence.py), [app/main.py](app/main.py), [app/parsing.py](app/parsing.py), [app/pdf.py](app/pdf.py), [app/retrieval.py](app/retrieval.py), [app/tables.py](app/tables.py), [pyproject.toml](pyproject.toml), [uv.lock](uv.lock).
- Project documentation: [AGENTS.md](AGENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md), [BENCHMARK.md](BENCHMARK.md), [EXPERIMENTS.md](EXPERIMENTS.md), [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), [PRODUCK.md](PRODUCK.md), [PROGRESS.md](PROGRESS.md), [PROJECT.md](PROJECT.md), [RESEARCH.md](RESEARCH.md).

## Phase 2 file inventory

**Created (4)**

- Engine: [app/tables.py](app/tables.py), [app/pdf.py](app/pdf.py).
- Verification: [tests/holdout_documents.py](tests/holdout_documents.py), [tests/test_precise_evidence.py](tests/test_precise_evidence.py).

**Modified (14)**

- Engine and dependency setup: [app/acquisition.py](app/acquisition.py), [app/parsing.py](app/parsing.py), [app/evidence.py](app/evidence.py), [app/main.py](app/main.py), [pyproject.toml](pyproject.toml), [uv.lock](uv.lock).
- Verification: [tests/fixture_site.py](tests/fixture_site.py).
- Project documents: [AGENTS.md](AGENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md), [BENCHMARK.md](BENCHMARK.md), [EXPERIMENTS.md](EXPERIMENTS.md), [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), [RESEARCH.md](RESEARCH.md), [PROGRESS.md](PROGRESS.md).

## Phase 1 file inventory

**Created (16)**

- Project setup: [.gitignore](.gitignore), [pyproject.toml](pyproject.toml), [uv.lock](uv.lock).
- Engine: [app/__init__.py](app/__init__.py), [app/main.py](app/main.py), [app/schemas.py](app/schemas.py), [app/discovery.py](app/discovery.py), [app/acquisition.py](app/acquisition.py), [app/parsing.py](app/parsing.py), [app/retrieval.py](app/retrieval.py), [app/evidence.py](app/evidence.py).
- Verification: [tests/__init__.py](tests/__init__.py), [tests/conftest.py](tests/conftest.py), [tests/fixture_site.py](tests/fixture_site.py), [tests/test_contract.py](tests/test_contract.py), [tests/test_workflows.py](tests/test_workflows.py).

**Modified (7)**

- [AGENTS.md](AGENTS.md), [ARCHITECTURE.md](ARCHITECTURE.md), [BENCHMARK.md](BENCHMARK.md), [EXPERIMENTS.md](EXPERIMENTS.md), [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), [PRODUCK.md](PRODUCK.md), [PROGRESS.md](PROGRESS.md).
