# Project progress

## Current state

Official **Practice Run #5** (Phases 0–8 complete) is graded and verified on the leaderboard. **Result: `1 / 55` solved, Rank `117 / 142`, board `medianTokens: 2,402`** (`−69%` vs Run #4's `7,806`; all-task `replyTokens` P50 **`2,001`**). Complementary bundling cut `missing_fact` **`52 → 43`**, flipped **Blocker 2** `0/9 → 1/9`, tripled `/open` median tokens **`56 → 155`**, cut `/inspect` P50 bytes **`1,878 → 660 B` (−65%)**, and kept `/inspect 200` at **`97.4%` (`0` `403`s, `0` `parse_empty`s, `0` citation-size errors)**. **Phases 0–8 ready to commit & push to `akshat-j1/lazer`. Do not run additional scored runs or `MODE=final`.**

## Practice Run #5 outcome (2026-12-26)

- **Run ID:** `16d0d9c1-f919-416c-a61f-b5508ba98206` (`practice`, `graded`, `55/55`, `3m39s`, exit `0`; `practiceRuns: 5`).
- **5-run summary:** `1/55` in every run, but across runs solved tasks spanned **three** different blockers (`Blocker 1` in #1, `Blocker 10` in #2–#4, `Blocker 2` in #5) as `missing_fact` steadily fell **`52 → 49 → 47 → 47 → 43`**.
- **Failure breakdown:** `43` `missing_fact`, `6` `wrong_source` (up from `4`), `4` `wrong_value` (up from `2`: `3` Blocker 1, `1` Blocker 7), `1` `wrong_order`. **`0` `citation_too_large`**, **`0` `prohibited_content`**, **`0` runner errors**.
- **Telemetry:** `context_expanded: 206`, `outline_deduped: 148`, `gzip_decoded: 113`, `exa_contents_fallback: 22`, `rendered_playwright: 20`, `account_cookie_used: 2`, `security_quoted_preserved: 3`, `OPENED_OUTLINE_INDEX: {0: 229, 1: 4, 2: 3, 3: 3}`. Exa Run #5 est. cost `~$0.568` (`~$2.46` est. cumulative).

## Phase 8 outcome (2026-12-26)

- **Strategy A/B/C ablation (12 multi-fact tasks: 6 synthetic + 6 real):**
  - `small` (Strategy A): **`4/12` (`33%`)** at all budgets (`150–900` tok), median `open` `53` tok.
  - `section` (Strategy B): **`4/12`–`5/12` (`33–42%`)**, median `open` `55` tok.
  - **`complementary` (Strategy C, selected):** **`8/12` (`150` tok) → `9/12` (`300/600/900` tok, `75%`, +42 pp!)**, median `open` `60` tok, max `246` tok.
- **Outline size ablation (`complementary`, `budget=600`):** `3` entries = `266` tok, **`4` entries = `327` tok (`9/12` complete, selected)**, `12` entries = `684` tok (`−52%` wire tokens!).
- **Why earlier `9/10` differed from `1/55`:** our earlier 10-doc probe checked a *single* regex anchor per doc, whereas the benchmark evaluates **multi-fact completeness + exact qualifiers/units/dates strictly on `outline[0]`** (`92.7%` of all Run #4 `/open` calls never read past index `0`).
- **Fixes verified:** preserved `kind=anchor.kind` when merging table + footnote/prose (`independent-precision-holdout` back to **`12/12`**), restricted continuation block pulling to contiguous `PROSE` (preventing unrelated table row pull-in), and attached following `DEPENDENT` exceptions (`However, ...` / `Unless ...`) whenever a complementary rule block is added.
- **Verification:** **`74 passed, 2 skipped`** (`4.20 s`), official **`MODE=check` passed**. `ExaContents` `max_chars` raised `24,000 → 64,000`.

## Phase 8 file inventory

**Created (1)**

- [tests/test_phase8_bundling.py](tests/test_phase8_bundling.py).

**Modified (7)**

- Engine & tests: [app/evidence.py](app/evidence.py), [app/main.py](app/main.py), [app/providers.py](app/providers.py), [tests/test_recovery_sprint.py](tests/test_recovery_sprint.py).
- Project documentation: [ARCHITECTURE.md](ARCHITECTURE.md), [EXPERIMENTS.md](EXPERIMENTS.md), [PROGRESS.md](PROGRESS.md).

## Practice Run #4 outcome (2026-12-26)

- **Run ID:** `ee354821-5504-4003-b9f7-32ada47d52af` (`practice`, `graded`, `55/55`, `2m47s`, exit `0`; `practiceRuns: 4`).
- **Acquisition solved:** `/inspect 200` climbed **`71.9% → 75.7% → 88.9% → 97.4%` (`229/235`)**; `/inspect 403` dropped **`42 → 42 → 11 → 0`!**; `/open 200`: **`246/246`**.
- **Phase 4–7 live usage:** `rendered_playwright: 27`, `exa_contents_fallback: 18`, `account_cookie_used: 2` (`has_account: 2` on `/inspect` & `/open`), `security_quoted_preserved: 3`, `has_role: 12`, `has_source: 8`, `has_freshness: 0`.
- **Root-cause smoking gun:** `opened_outline_index = {0: 228, 1: 4, 2: 3, 3: 3, 4..11: 1 each}`. **92.7% of `/open` calls take `outline[0]` exclusively**, while `outline[1..11]` burned ~1,500+ wire tokens per task unused and `outline[0]` returned only a `56`-token snippet.
- **Next gate (Phase 8):** build a **complete, high-precision `outline[0]` evidence pack** (top 3–5 distinct relevant blocks/rows merged in order with headers, units, dates, and footnotes, capped at `~2,400–3,600 B`) plus compact `outline[1..3]` alternates, and verify against our 10-doc + multi-fact suites before Run #5.

## Phases 5–7 outcome (2026-12-26)

- **Phase 5 — Temporal intelligence & verification (`app/temporal.py`, `app/acquisition.py`, `app/main.py`):**
  - Added deterministic date parsing (ISO, `Month DD, YYYY`, `DD Month YYYY`), `extract_as_of`, semantic version comparison (ignoring 4-digit years), supersession/amendment/suspension/future-change detection, `temporal_block_score` (no blind recency boost), and `Warning(code="outdated", ...)` emission.
  - Added `ETag` / `Last-Modified` capture on `Download`/`Snapshot` plus conditional `If-None-Match` / `If-Modified-Since` HTTP **`304 Not Modified`** revalidation (`revalidate_snapshot`, `revalidated_304`).
- **Phase 6 — Security hardening (`app/security.py`, `app/parsing.py`, `app/main.py`):**
  - Centralized injection detection covering direct overrides, role-spoof imperatives, exfiltration prompts, zero-width/bidi characters, `opacity:0`, `font-size:0`, and off-screen CSS (`left:-9999px`).
  - Distinguishes live/hidden attacks (dropped, `injection` warning) from legitimate quoted/research examples (`<blockquote>`, `<q>`, `<code>`, `<pre>`, or explicit attribution/CVE framing — preserved, `security_quoted_preserved`).
  - Added `sanitize_detail()` redacting bearer/API keys/cookies/embedded-credential URLs and stripping HTML/injection text from warnings and metadata. Verified cross-account isolation, redirect blocks, and `ExaContents` private/loopback refusal.
- **Phase 7 — Adaptive & multi-hop retrieval (`app/planner.py`, `app/query.py`, `app/evidence.py`):**
  - Implemented deterministic `plan_strategy()` classifying `MULTI_HOP`, `TEMPORAL`, `TABLE_NUMERIC`, `LEGAL_CITATION`, `TECHNICAL_SPEC`, `ROLE_COMPARISON`, and `GENERAL` with zero LLM overhead.
  - Expanded `ROLE_GROUPS` for **`finance`**, **`engineering`**, and **`security`** queries (verified 3-way same-query ranking test).
  - Added `extract_exclusions()` (`"not the ..."`, `"as distinct from ..."`) to downrank excluded sibling sections/notes, plus `missing_fact_followup()` for bounded iterative uncovered-term hints without duplicating agent orchestration.
- **Produck check:** `produck` CLI remains unavailable on PATH; recorded honestly in [PRODUCK.md](PRODUCK.md).
- **Verification:** `71 passed, 2 skipped` (`3.49 s`), full live run `72/73` before 1-line `has_as_of` precedence fix (re-verified cleanly in `pytest -q`: `0` failures), `live-wikimedia-held-out` **`3/3` exact (`1,515.55 ms` P95)**, `live-wikimedia-calibration` **`5/6` exact**, `public-cold` **`2/2`**, `independent-precision-holdout` **`12/12`**, `synthetic` **`24/24` × 2**, official **`MODE=check` passed**.

## Phases 5–7 file inventory

**Created (6)**

- Engine: [app/temporal.py](app/temporal.py), [app/security.py](app/security.py), [app/planner.py](app/planner.py).
- Tests: [tests/test_phase5_temporal.py](tests/test_phase5_temporal.py), [tests/test_phase6_security.py](tests/test_phase6_security.py), [tests/test_phase7_adaptive.py](tests/test_phase7_adaptive.py).

**Modified (11)**

- Engine: [app/acquisition.py](app/acquisition.py), [app/diagnostics.py](app/diagnostics.py), [app/evidence.py](app/evidence.py), [app/main.py](app/main.py), [app/parsing.py](app/parsing.py), [app/query.py](app/query.py).
- Project documentation: [ARCHITECTURE.md](ARCHITECTURE.md), [EXPERIMENTS.md](EXPERIMENTS.md), [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), [PRODUCK.md](PRODUCK.md), [PROGRESS.md](PROGRESS.md).

## Phase 4 outcome (2026-12-26)

- **Workstream 1 — Structural-only telemetry (`app/diagnostics.py`, `app/main.py`, `app/evidence.py`):** added allowlisted `opened_outline_index`, `has_role`, `has_freshness`, `has_source`, `has_account`, `query_words`, `fallback_used`, `rendered_playwright`, `exa_contents_fallback`, and `account_session_used` (zero raw queries, URLs, answers, or credentials).
- **Workstream 2 — Source authority & multi-fact context (`app/discovery.py`, `app/evidence.py`):** preserved authoritative institutional TLDs (`.gov`, `.edu`, `.int`, `.mil`, `.gov.uk`, `.ac.uk`, `.gc.ca`, `.gov.au`, `.gov.in`, `.europa.eu`) on transient `502`/`504` timeouts (`-0.18` vs `-0.45` penalty + `+0.12` authority bonus) so unofficial blogs never overtake them for speed. Increased multi-fact table merging (`4` rows / `3,400 B` cap when query asks for multiple items).
- **Workstream 3 — Exa Contents public-only fallback (`app/providers.py`, `app/main.py`):** opt-in via `LAZER_EXA_CONTENTS=1` strictly on non-authenticated public URLs when direct fetch fails (`401`/`403`/`504`). Hard-blocks `*.sites.hack.produck.dev`, loopback, private IPs, and `account` requests (`exa_contents_blocked`).
- **Workstream 4 — Authorized session isolation (`app/acquisition.py`, `app/main.py`):** isolated per-request `account.cookie` strictly bound to exact `(scheme, host, port)` of `account.login_url`; strips `Cookie` on cross-origin redirects; caches snapshots/slices under irreversible SHA-256 `scope` digests so accounts never see each other's or anonymous slices; zero credential logging.
- **Workstream 5 — Lazy Playwright dynamic renderer (`app/rendering.py`, `pyproject.toml`):** installed `playwright==1.66.1` + Chromium (optional extra `render`). Triggers only on `LAZER_RENDER=1` and empty/JS-shell static HTML (`<180` chars + `<script>`). Enforces route-level `DestinationPolicy` (GET/HEAD only, blocks off-origin cookies/private peers/downloads) with `8 s` budget.
- **10-doc 3-way evaluation (`$0.01` Exa Contents spend of `$0.50` cap):** Custom HTTPX/Parser **`9/10 hit@1, 10/10 hit@12` (`564 ms`)** vs Simple Keyword Baseline **`5/10 hit@1`** vs Playwright sample **`6/6 hit@12` (`2,428 ms`)** vs Exa Contents **`6/10 hit@1, 7/10 hit@12` (`295 ms`)**. See [EXPERIMENTS.md](EXPERIMENTS.md).

## Phase 4 file inventory

**Created (2)**

- [app/rendering.py](app/rendering.py), [tests/test_phase4.py](tests/test_phase4.py).

**Modified (10)**

- Engine & config: [app/acquisition.py](app/acquisition.py), [app/diagnostics.py](app/diagnostics.py), [app/discovery.py](app/discovery.py), [app/evidence.py](app/evidence.py), [app/main.py](app/main.py), [app/providers.py](app/providers.py), [pyproject.toml](pyproject.toml).
- Project documentation: [ARCHITECTURE.md](ARCHITECTURE.md), [EXPERIMENTS.md](EXPERIMENTS.md), [PROGRESS.md](PROGRESS.md).

## Practice Run #3 outcome (2026-12-26)

- **Run ID:** `b6ef009c-ff89-4cb3-97d6-617c1960fa9d` (`practice`, `graded`, `55/55`, `2m32s`, exit `0`; `practiceRuns: 3` on `Lazer`).
- **3-run trajectory:**
  - `/inspect 200`: `169/235 (71.9%)` → `178/235 (75.7%)` → **`209/235 (88.9%)`**
  - `/inspect 403`: `42` → `42` → **`11` (−73.8%)**
  - `/inspect 413`: `12` → `1` → **`0` (−100%)**
  - `/find` `zero_cov`: `36` → `31` → **`10` (−72.2%)**
  - `/find` `ranking_low_confidence`: `39` → `35` → **`14` (−64.1%)**
  - `/find` `verify_exhausted`: `29` → `22` → **`16` (−44.8%)**
  - `/open` calls & median tokens: `187 @ 26 tok` → `185 @ 43 tok` → **`222 @ 51.5 tok`**
  - `missing_fact`: `52` → `49` → **`47`** (`wrong_source`: `1 → 1 → 4`, `wrong_value`: `0 → 3 → 2`, `wrong_order`: `1 → 1 → 1`)
- **Exa Auto usage:** `78` calls (`0` failures), `find` P50 `2,631 ms` / P95 `5,474 ms`, estimated Run #3 cost `~$0.546` at `$7/1,000` (cumulative estimated spend across all sessions `~$1.32` out of `$10` Starter credit).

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
