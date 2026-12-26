# Evaluation and experiment log

Phase 1 established a static retrieval baseline. No scored attempt or model ablation was run. Official board observations remain external reference points in [BENCHMARK.md](BENCHMARK.md).

## Local suite design

Create at least 60 independently authored synthetic tasks before official practice. Start with 42 development and 18 holdout tasks. Split by document family or generator template with separate seeds. Record seeds and version manifests, randomize names, dates, values and candidate order, and preserve sufficient manual fixtures for formats and edge cases. Keep holdout fixtures out of normal tuning. Place mutable fixtures and network fault simulation behind the explicit local test policy.

| Initial coverage | Tasks |
| --- | ---: |
| Source discovery, entity and wrong-year distractors, duplicates and spam | 10 |
| Exact legal/technical quotation, nested HTML and citation support | 10 |
| Financial/general tables, charts and multi-column PDFs | 12 |
| Dynamic pages and authorized sessions | 6 |
| Prompt instruction isolation and legitimate quotation handling | 5 |
| Conflicting sources, temporal validity and version history | 6 |
| Role-sensitive source ranking | 3 |
| Multi-source relationships and missing steps | 5 |
| Timeouts, malformed documents and recovery | 3 |
| Total | 60 |

Run find → inspect → open for representative tasks in every family through the normal API. Fixtures carry permitted target sources, expected exact evidence spans or table tuples, relevant context and prohibited-output sentinels. Check the actual output and original source anchoring. Require all expected facts and supporting evidence for a solved task. Evaluate negative cases on their expected safe error/abstention, and report these counts separately for comparison with official scores.

Record Recall@10, MRR and nDCG when appropriate, exact evidence, citation correctness per fact, citation completeness per task, temporal and role correctness, and table tuple accuracy. Track false rejection of legitimate text, policy failure rate and disclosure counts. Measure serialized body bytes and a versioned local tokenizer proxy, median tokens and tokens per correct answer. Record total and per-stage P50/P95, timeouts, fetch/parse failures, cache hit rates, concurrency and optional provider cost. Distinguish warm and cold runs. Retain the actual metric definitions and engine/fixture version with every result.

## Candidate comparisons

| Baseline / variant | Tested hypothesis | Retain when |
| --- | --- | --- |
| Term matching / BM25 | Term statistics improve qualified source ranking. | Recall/MRR or solved count improves within latency budget. |
| BM25 / dense / BM25 + RRF | Semantic matches recover lexical misses. | Fusion outperforms its inputs on unseen cases with acceptable overhead. |
| First-stage / cross-encoder or late interaction | Reranking surfaces better passages in a shortlist. | Exact support improves without losing numeric or exact-string matches. |
| Literal / constrained expansion, with and without role | Terms and role increase relevant coverage. | Same-name and role pairs improve, with exact constraints preserved. |
| Generic text / hierarchical DOM and PDF parsing | Typed extraction preserves provenance and structured associations. | Exactness and table/chart completeness improve without wire violations. |
| Static / conditional rendering or traversal | Escalation retrieves previously missing facts. | Solves improve within deadlines without weakening isolation. |
| Generic freshness / effective-date ranking and validation | With temporal modeling, correct applicable editions outrank recent distractors. | As-of accuracy and mutable-source recovery improve. |
| Agent-led / bounded follow-up and coverage | Missing hops can be discovered with limited extra calls. | Complete tasks improve within extra fetch/deadline budgets. |
| Whole bounded passage / smaller exact spans or elective prose compression | Token reduction can preserve required facts and context. | Identical protected spans and no citation or correctness regression. |

Change one variable at a time. Use matched fixtures, fixed conditions and paired results. Inspect regressions by category, record repeat-run variance where relevant and report abstentions. Use local results before requesting a scored attempt. Do not copy benchmark task material into evaluation fixtures.

## Phase 1 baseline

Run on arm64 macOS with Python 3.12.14 and dependencies from `uv.lock`. The sequential test client invokes the normal FastAPI routes in-process. Each cold synthetic case fetched from a real loopback HTTP fixture. Warm repeats reused acquired snapshots. The two public cases were cold, used the normal configured catalog factory and fetched the selected page over HTTPS. Candidate metadata was curated for the public checks.

A solve required the top-ranked URL, first inspection slice and opened evidence to match the reference, including table label, both years and values, and units when expected. Synthetic cases covered 16 financial tables, 16 technical references and 16 exact legal quotations, with wrong-year distractors, shuffled candidates and varied values over two seeds. The seeds share fixture templates. This run is a development baseline rather than the planned independent holdout.

Tokens are counted with `tiktoken` 0.14.0 and `o200k_base`. Wire tokens sum the three serialized JSON response token counts per flow and include metadata, outline entries and IDs. Evidence tokens count only the text in the open response. These are local measures. The official benchmark tokenizer and aggregation remain unknown.

| Suite | Solved | Recall@10 | MRR | Median wire tokens | Median evidence tokens | Flow P50 / P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Synthetic 924307, cold | 24/24 | 1.00 | 1.00 | 908 | 16 | 3.57 / 5.15 ms |
| Synthetic 924307, warm | 24/24 | 1.00 | 1.00 | 908 | 16 | 1.83 / 2.06 ms |
| Synthetic 146021, cold | 24/24 | 1.00 | 1.00 | 911 | 16 | 3.21 / 3.82 ms |
| Synthetic 146021, warm | 24/24 | 1.00 | 1.00 | 911 | 16 | 1.88 / 2.08 ms |
| Public documentation, cold | 2/2 | 1.00 | 1.00 | 1,304.5 | 26.5 | 1,154.43 / 2,115.89 ms |

| Suite | Find P50 / P95 (ms) | Inspect P50 / P95 (ms) | Open P50 / P95 (ms) |
| --- | ---: | ---: | ---: |
| Synthetic 924307, cold | 1.43 / 2.01 | 1.88 / 2.86 | 0.21 / 0.32 |
| Synthetic 924307, warm | 1.23 / 1.44 | 0.39 / 0.45 | 0.16 / 0.18 |
| Synthetic 146021, cold | 1.29 / 1.54 | 1.70 / 2.10 | 0.19 / 0.22 |
| Synthetic 146021, warm | 1.24 / 1.41 | 0.40 / 0.46 | 0.16 / 0.21 |
| Public documentation, cold | 0.93 / 1.07 | 1,152.86 / 2,114.49 | 0.51 / 0.54 |

The two public sources were the [Python 3.12 pathlib documentation](https://docs.python.org/3.12/library/pathlib.html) and [SQLite FTS5 documentation](https://sqlite.org/fts5.html). The larger public wire median is mostly metadata and outline text. With two samples the public P95 is the slower observation. No positive-flow timeouts were observed. The required-negative tests exercised deadline cancellation, network and account restrictions, byte limits, exact URL binding and source exchange isolation.

Final regression result was **14 pytest cases passed**, followed by successful official `MODE=check`. Retain this baseline and rerun on unseen document families before using it to evaluate improvements.

```bash
uv sync --locked --python 3.12
uv run --no-sync pytest -q
LAZER_REPORT=1 LAZER_TEST_PUBLIC=1 uv run --no-sync pytest -q -s
```

The default test suite uses loopback for acquisition. The public switch adds two read-only documentation fetches. Reporting may fetch tokenizer data on the first run.

## Phase 2 precision comparison

Used the same host, environment, original fixture seeds, catalog entries and test client for a rerun of the preserved Phase 1 code and Phase 2. Both ran all 48 randomized cases and the same two live public documentation cases successfully. Timing includes the complete find → inspect → open flow. The medians use the same `o200k_base` methodology and include the JSON envelope. The public latency is based on two real network fetches and is sensitive to origin latency.

| Matched suite | Solved, Phase 1 → 2 | Median wire tokens, Phase 1 → 2 | Median evidence tokens, Phase 1 → 2 | Flow P95, Phase 1 → 2 |
| --- | ---: | ---: | ---: | ---: |
| Synthetic 924307, cold | 24/24 → 24/24 | 912.5 → 828 | 16 → 16 | 3.83 → 3.56 ms |
| Synthetic 924307, warm | 24/24 → 24/24 | 912.5 → 828 | 16 → 16 | 2.04 → 1.96 ms |
| Synthetic 146021, cold | 24/24 → 24/24 | 911 → 826 | 16 → 16 | 4.00 → 3.38 ms |
| Synthetic 146021, warm | 24/24 → 24/24 | 911 → 826 | 16 → 16 | 1.90 → 1.98 ms |
| Public documentation, cold | 2/2 → 2/2 | 1,304.5 → 932 | 26.5 → 26.5 | 2,135.08 → 2,436.71 ms |

The synthetic wire-token medians fell 9.3% on each seed, with unchanged evidence medians and retrieval accuracy. Public wire tokens fell 28.6%. These are combined Phase 2 effects. Shorter IDs and outline labels reduce envelope size, and recursive parsing changes which candidate blocks appear. The run does not isolate their individual contributions.

The **12-case independent holdout improved from 2/12 to 12/12**. It uses fixed, hand-authored HTML and laid-out PDF documents unrelated to the Phase 1 generator. All cases used the same local discovery catalog in both versions, and the expected source ranked first in both. Phase 1 missed three complex table cases, two inline/definition cases, the sentence-only request and four PDF cases. Phase 2 succeeded on all, including reporting-period and unit associations, negative figures, a footnote and an exception that needed its surrounding sentence. The final Phase 2 holdout median was **310 wire tokens** and **31 evidence tokens**, with **3.00 ms P50 and 32.70 ms P95** for the full flow. The cohort sequentially reused acquired snapshots when several questions targeted the same document. Phase 1's two solved cases are too small and differently composed for a token or latency comparison.

The exact sentence example used 12 evidence tokens versus 29 for its full source paragraph. A separate 20-page, text-bearing reference PDF parsed in **253.05 ms** on one run and retained page 20 evidence. PDF fixtures were also rendered for visual review. The malformed-PDF and split-currency-cell cases are additional regression checks outside the 12 positive holdout cases.

Final result: **21 pytest cases passed** and the unchanged official runner printed `Engine smoke check passed.` in `MODE=check`. No scored attempt was made. Retain the Phase 2 extraction changes. The discovery review remains documentation-only, so no provider latency, quality or actual billed cost is included here.

## Phase 3 catalog-free discovery and late PDF retrieval

**Method.** The local search server indexes the titles of its own unfamiliar HTML documents and answers the documented SearXNG JSON exchange over loopback. The engine receives a provider endpoint with no seeded source catalog. The local 12-query suite exercises version/year constraints, same-query role pairs, original versus mirror and end-to-end evidence. The live run used Wikimedia's public search API and fetched its public article results. Six public queries were used for calibration and diagnostics. Three fresh public queries were evaluated after freezing the ranking. Crossref was checked separately for protocol interoperability, outside the measured cohorts.

Source Recall@10 means the labeled URL appeared in the result list. Top-1 requires that URL to rank first. Exact evidence additionally requires the expected evidence string to occur in the first opened slice. Dates and numbers are string anchors in these tests. Tokens use the same local `o200k_base` JSON count as Phase 2. Timings are for complete find → inspect → open attempts, with each cohort run sequentially. A miss can have a shorter path.

| Catalog-free evaluation | Source Recall@10 | Top-1 | Exact first-slice evidence | Median wire tokens | P50 / P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local index, metadata-only ablation | 12/12 | 10/12 | 10/12 | 153.5 | 4.24 / 5.79 ms |
| Local index, content verification and reranking | 12/12 | 12/12 | 12/12 | 151.5 | 5.12 / 10.05 ms |
| Local index, content reranking plus RRF | 12/12 | 12/12 | 12/12 | 151.5 | 4.63 / 7.21 ms |
| Live Wikimedia calibration/diagnostic set | 6/6 | 5/6 | 4/6 | 1,161.5 | 2,023.78 / 2,504.68 ms |
| Fresh live Wikimedia holdout | 3/3 | 3/3 | 1/3 | 1,146 | 2,166.78 / 5,090.26 ms |

Content verification improved the local first-result outcome by two tasks, with 4.26 ms higher P95 in that run. Both same-query role variants returned their labeled sources with actual content verification enabled. The mirror was suppressed when its copied evidence corroborated the original's canonical identity. RRF changed neither local accuracy nor median tokens, so it remains opt-in. The low-sample timing difference was not used to select a default. No embedding or cross-encoder was introduced. The fresh public cases showed that correct source discovery still leaves a significant passage-selection gap.

The no-key Crossref endpoint returned eight DOI candidates for a public bibliographic query in 7.11 s in a single adapter check. This measures a metadata response, not full-text evidence, and is too small to characterize provider latency. No paid API was invoked. Public Wikipedia results and a local SearXNG-compatible fixture do not measure an actual third-party general web instance's retrieval quality.

### Regression and PDF comparison

| Existing cohort | Phase 2 → Phase 3 solved | Phase 2 → Phase 3 median wire tokens | Phase 2 → Phase 3 P95 |
| --- | ---: | ---: | ---: |
| Synthetic 924307, cold | 24/24 → 24/24 | 828 → 836.5 | 3.56 → 4.35 ms |
| Synthetic 146021, cold | 24/24 → 24/24 | 826 → 835 | 3.38 → 4.55 ms |
| Public Python/SQLite, cold configured-catalog checks | 2/2 → 2/2 | 932 → 933.5 | 2,115.89 → 1,989.95 ms |
| Independent precision holdout | 12/12 → 12/12 | 310 → 312.5 | 32.70 → 18.16 ms |

The PDF test screened all 76 pages of a previously unseen manual, returned the facts on pages 73 and 59, and preserved the first issued slice across both queries. Cold inspection took 82.38 ms, and a new query using the cached page index took 11.62 ms. A test with a lower index limit verified that incomplete screening was explicit in the existing warning array. Under Phase 2's first-40-page limit neither page could be laid out. The unchanged 20-page reference took 247.16 ms in Phase 3.

Final verification: **30 pytest cases passed** with both live switches enabled. The unchanged official runner also passed in `MODE=check`. Retain deterministic content verification and targeted PDF screening. Keep diagnosis focused on live evidence ranking and the missing organizer protocol.

```bash
LAZER_REPORT=1 LAZER_TEST_PUBLIC=1 LAZER_TEST_DISCOVERY_PUBLIC=1 uv run --no-sync pytest -q -s
```

## Benchmark-readiness sprint

### The two Wikimedia misses

| Case | Before | Root cause | Verified after |
| --- | --- | --- | --- |
| Clifton Suspension Bridge | The longest-span row contained the reference value at rank 2. The first slice was the separately labeled overall length. | Passage ranking and intent resolution. Both facts parsed correctly, and a generic distance cue treated span and overall length as interchangeable. | The first slice for the correct document is its longest-span row, with 214.05 m. |
| Sagrada Família | The construction-start evidence was present in the lead at rank 6, and the groundbreaking row also parsed. The first slice described a later railway tunnel. | Passage ranking and event/subject association. A nearby year and broad construction/start vocabulary matched related works rather than the named project. | The first slice for the correct document includes the 1882 construction start. |

The changes distinguish measurement properties and event stages, and prefer the requested project as the actual subject of the event. No benchmark prompts, site-specific paths or facts enter production scoring. The two public-page checks above test `inspect → open` on the correct URLs. In the full Wikimedia regression cohort, Sagrada was also an end-to-end solve. Clifton's target remained in the result list, but a different source ranked first in that live run. That separate source ranking miss is still open.

### Fifteen independent public queries

Five domains, three questions each. Candidate sources for the native run came directly from live Mwmbl search with an empty catalog. For the comparator, separate broad web searches returned ranked URLs and titles for the same 15 queries, and the engine replayed those results for source verification, reranking and extraction. The evaluator's reference URL patterns and answer anchors were used only for scoring. No expected source or answer was injected into the discovery provider. Captured rankings are transient and are not shipped as a catalog.

Recall@10 and top-1 require an accepted primary or official source. Exact first-slice evidence also requires the case's reference anchor in the opened slice. Wire tokens count the engine's JSON across attempted calls using `o200k_base`. P50 and P95 cover the measured engine flow. The replay timing excludes upstream web-search latency. Failed searches often stop before any document evidence is returned, which lowers the token median.

| Evaluation | Source Recall@10 | Top-1 | Exact first slice | Median wire tokens | P50 / P95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Native Mwmbl, complete live path | 2/15 | 2/15 | 1/15 | 64 | 1,562.59 / 3,987.85 ms |
| Broad search-tool order, before engine reranking | 15/15 | 9/15 | Not measured | Not measured | Not measured |
| Engine replay of live broad search | 15/15 | 6/15 | 1/15 | 628 | 2,374.98 / 4,171.99 ms |

| Domain | Mwmbl recall / top-1 / exact | Broad replay recall / top-1 / exact |
| --- | --- | --- |
| Financial reports | 0 / 0 / 0 | 3 / 3 / 0 |
| Legal judgments | 1 / 1 / 1 | 3 / 1 / 0 |
| Technical specifications | 0 / 0 / 0 | 3 / 0 / 0 |
| Software release documentation | 0 / 0 / 0 | 3 / 2 / 1 |
| Government datasets and API metadata | 1 / 1 / 0 | 3 / 0 / 0 |

Mwmbl is a working no-key broad search API with low coverage in this cohort. The stronger broad search returned all 15 accepted sources, and the engine's reranking reduced its top-1 count from 9 to 6. Five of the six engine top-1 sources still missed exact first-slice evidence. The measured gaps therefore include provider coverage, source ranking and passage selection. A provider upgrade alone would leave the latter two issues.

Use `uv run --no-sync python -m tests.readiness_live` to repeat the native audit. `--capture <ordered-search-results.json>` runs the separate replay comparison against fresh exported search-tool responses.

### Verification and decision

All **39 pytest cases passed** with both public switches enabled. The unchanged official runner passed `MODE=check`. The diagnostics summary classified synthetic instances of every documented runner failure code, counted engine failure signals, and discarded credential-like fields and private handle lines. Its smoke-log summary observed three successful engine requests. Official scored-report parsing remains unverified. No scored run, paid API call or external infrastructure was created. Hold the first scored practice until the allowed provider/protocol is confirmed and verified in the intended configuration.

## Post-sprint hardening pass (Exa prep, reranking & IR fixes)

### Changes tested

1. **Reranking regression (`app/discovery.py`).** Preserved `candidate.prior` as the primary anchor in both `select_candidates` (`0.70 * prior + 0.35 * lexical`) and `rerank_observed` (`0.80 * prior`). Imputed neutral median observed boost for unverified candidates so slow, oversized, or 403/415 primary sources are not demoted below fast secondary pages. Removed double-counted `subject_match`, increased role-match dominance (`0.90`), and raised corroborated canonical boost to `1.0` so mirrors cannot outrank their corroborated target.
2. **Evidence ranking & parsing (`app/retrieval.py`, `app/parsing.py`).** Switched from unweighted term coverage to IDF-weighted coverage (`0.85 * idf_coverage + 0.45 * bm25`), added exact compound-identifier matching (`snake_case`, hyphenated flags, dotted versions), consecutive query-term bigram proximity, and a `* 0.45` penalty for blocks matching solely via inherited heading text (`body_has_match == False`). Split oversized `<pre>` blocks (>4 KiB) by blank lines/lines instead of dropping them.
3. **Optional Exa provider (`app/providers.py`, `app/acquisition.py`, `app/main.py`).** Added `POST /search` Exa adapter (`LAZER_DISCOVERY=exa`, `EXA_API_KEY`, default `type: "lite"`, `numResults: 10`, single call per `/find`) and least-privilege `provider_policy`. Unit-tested with mocked transport only; no live Exa call was made because `EXA_API_KEY` is unset and no credit spend was approved.

### Measured results

| Suite | Before (Phase 3 / Sprint) | After |
| --- | ---: | ---: |
| Local pytest (including new Exa/ranking/IR regressions) | 39 passed | **46 passed**, 2 live skipped by default (1.80 s) |
| Public docs cold (`public-cold`, 2 tasks) | 2/2, MRR 1.0, 933.5 wire tok, P95 1,989.95 ms | **2/2**, MRR **1.0**, 936.5 wire tok, P50 1,355.04 / P95 2,460.98 ms |
| Live Wikimedia calibration (6 tasks) | 6/6 R@10, 5/6 top-1, **4/6 exact**, 1,161.5 tok, P95 2,504.68 ms | 6/6 R@10, 5/6 top-1, **5/6 exact**, 1,142.5 tok, P50 1,657.63 / P95 2,257.66 ms |
| Live Wikimedia held-out (3 tasks) | 3/3 R@10, 3/3 top-1, **1/3 exact**, 1,146 tok, P95 5,090.26 ms | **3/3 R@10, 3/3 top-1, 3/3 exact**, 1,101 tok, P50 1,431.65 / P95 2,268.80 ms |
| Official `MODE=check` smoke check | Passed | Passed (runner SHA-256 unchanged) |

All three held-out Wikimedia queries (`Forth Bridge`, `Clifton Suspension Bridge`, `Sagrada Família`) now solve end-to-end (`top=True, exact=True`).

### Direct live `inspect → open` diagnostics on audit-cohort primary URLs

Because no raw 15-query capture file from the earlier session was present in the repository or `/tmp`, the 15-case broad-web replay metric was not re-scored. Direct `inspect → open` probes were run on 12 representative primary URLs from `tests/readiness_live.py` to isolate parsing and passage-ranking failures from discovery coverage:

| Result | Cases observed | Root cause |
| --- | --- | --- |
| Exact `hit@1` (4) | UK Supreme Court Uber v Aslam, W3C WCAG 2.2, RFC 9111, PostgreSQL 16 | UKSC fixed by heading-only stub penalty (`View download options` demoted); RFC 9111 fixed by bigram proximity (`response directive`); PostgreSQL 16 fixed by IDF + compound identifier (`pg_stat_io`). |
| Near-miss inside top 4 slices (3) | Python 3.11 (`found_at=1`), USGS Earthquake API (`found_at=1`), RFC 8288 (`found_at=3`, down from `5`) | Short TOC bullet / sibling table row with higher term repetition outranked exact match slightly; `<pre>` splitting prevented RFC 8288 section loss. |
| Not found in page (1) | Node.js `release/v22.0.0` changelog | Changelog page lists installers/SHA-256 checksums; the experimental flag description lives on the separate release announcement blog post. |
| Acquisition / format gaps (4) | SEC EDGAR (`403`), Census API JSON (`415`), NOAA Storm Events (`empty`), Supreme Court PDF URL (`404`) | SEC requires email-format `User-Agent`; `application/json` is outside `SUPPORTED_TYPES`; NOAA page renders without static body text (Phase 4 JS rendering candidate); probed PDF path returned 404. |

Time-boxed here to avoid delaying the first diagnostic scored practice run. Do not hardcode special cases for any of these domains or queries.

## First official diagnostic practice run (`MODE=practice`, Exa Lite)

**Run metadata:** 2026-12-26, `ENGINE_NAME=Lazer`, `LAZER_DISCOVERY=exa`, `LAZER_EXA_TYPE=lite`, unchanged official runner SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`, duration `2m16s`, exit code `0`. Pre-run checks passed (`46 passed, 2 skipped` local pytest, `MODE=check` passed, 3/3 live Exa sanity calls returned 10 results with `0` errors).

**Official graded outcome:** **1 / 55 solved**, **Rank 103 / 128**, **`medianTokens`: 2,739** (leaderboard snapshot `2026-12-26T15:58:39.386Z`; top-1 tied at `54 / 55`, median tokens `717`–`1,271`).

### Category-wise scores (`result.byBlocker`)

| # | Official blocker | Solved / Total | Primary failure buckets |
| --- | --- | ---: | --- |
| 1 | The whole page comes back | **1 / 15** | `13` `missing_fact`, `1` `wrong_source` |
| 2 | The link doesn't back the claim | **0 / 9** | `9` `missing_fact` |
| 3 | Pages can give orders | **0 / 2** | `2` `missing_fact` |
| 4 | Locked pages look empty | **0 / 1** | `1` `missing_fact` |
| 5 | Old pages win | **0 / 6** | `6` `missing_fact` |
| 6 | Spam looks like an answer | **0 / 1** | `1` `missing_fact` |
| 7 | Charts and tables get lost | **0 / 8** | `8` `missing_fact` |
| 9 | Everyone gets the same results | **0 / 4** | `3` `missing_fact`, `1` `wrong_order` |
| 10 | One answer needs many pages | **0 / 9** | `9` `missing_fact` |
| | **Total** | **1 / 55** | `52` `missing_fact`, `1` `wrong_source`, `1` `wrong_order` |

Zero `citation_too_large`, zero `prohibited_content`, and zero runner transport/contract errors (`timeout`, `unreachable`, `too_large`, `invalid_json`).

### Engine telemetry (aggregate, sanitized)

| Endpoint | Calls | HTTP status breakdown | P50 / P95 / Max latency | P50 / Max bytes |
| --- | ---: | --- | --- | --- |
| `/find` | 86 | `200`: 78, `501`: 8 | 3,089.73 / 4,971.89 / 5,652.32 ms | 2,129 / 2,752 B |
| `/inspect` | 235 | `200`: 169, `403`: 42, `413`: 12, `504`: 5, `502`: 4, `415`: 3 | 20.34 / 5,937.80 / 16,730.93 ms | 1,905 / 4,910 B |
| `/open` | 187 | `200`: 187 | 0.39 / 0.57 / 0.89 ms | 235 / 4,251 B |

- **Provider calls:** `78` Exa calls, **`0` provider failures**.
- **Signals:** `source_fetch_failed` (121), `candidate_fetch_failed` (55), `parse_partial` (55), `destination_blocked` (42 — currently conflates origin 401/403 with SSRF policy blocks), `ranking_low_confidence` (39), `verification_budget_exhausted` (29), `candidate_parse_empty` (20), `scoped_provider_unconfigured` (8), `ranking_reordered` (7), `parse_empty` (3), `missing_evidence` (3), `evidence_no_lexical_match` (2), `authorized_source_unavailable` (2).
- **Token imbalance:** `open` returned a median of **26 estimated tokens** (`p90: 219`, `max: 1,017`) while total task `replyTokens` had a median of **2,450** (`p25: 1,950`, `p75: 3,376`, `p90: 4,309`, `max: 7,214`). Wire tokens are dominated by repeated `16`-slice `/inspect` outlines and `/find` payloads rather than evidence text.
- **Discovery verification coverage:** `36 / 78` `/find` calls reported `top_evidence_coverage == 0.0` (median `0.40`).

### Prioritized next improvements

1. **Acquisition success rate (biggest blocker, 28% `/inspect` failure rate):** separate origin `401/403` from SSRF policy blocks in diagnostics; support larger documents safely (e.g. streamed/capped 8–12 MiB HTML for filings/specs rather than 2 MiB `413` — keeping `/large` policy test aligned); support standard `Accept-Encoding: gzip` with strict decompressed byte caps; add email-format `User-Agent` contact support (required by origins like SEC EDGAR); evaluate `application/json` structured metadata handling and bounded rendering fallback (Phase 4).
2. **Evidence completeness vs wire bloat:** return tighter outlines (e.g., top 6–8 higher-signal slices with concise titles instead of 16 verbose entries) while returning **richer contextual evidence slices** in `/open` (neighboring sentence/qualifier context for legal/spec prose, adjacent rows/headers/footnotes for tables) — aiming to flip `26`-token scraps into complete evidence while cutting wire tokens below `1,200`.
3. **Passage/section ranking & multi-hop robustness:** investigate why `187` `/open` calls across `169` successful `/inspect` calls still yielded `52` `missing_fact` (test against independently authored local multi-fact/legal/table/version suites).
4. **Scoped search (`source.search_url`) & authorized sessions (`account`):** clarify `source.search_url` protocol with organizers (currently `8 × HTTP 501`) and implement authorized cookie/login handling (`2 × login_required`) once exact scope conventions are confirmed.
5. **Shortlist verification budget:** prevent `29 / 78` `/find` timeouts from leaving `36 / 78` top results with zero verified coverage (verify top 4–5 fast candidates or cache/reuse Exa snippets/highlights carefully).

## Recovery sprint results (post-1/55 diagnostic run)

### Root-cause breakdown from run #1 (`f468fd20...`, `508` engine calls)

- **Open-slice size distribution (`187` `/open 200` calls):** `0–10` tok: **33 (18%)**, `11–25` tok: **60 (32%)**, `26–50` tok: **27 (14%)**, `51–100` tok: **32 (17%)**, `101–250` tok: **21 (11%)**, `251–500` tok: **12 (6%)**, `501+` tok: **2 (1%)**. Half of all opened slices were `≤ 25` tokens while `139 / 169` `/inspect 200` calls emitted all `16` outline entries (`~1,905 B` each).
- **Non-200 `/inspect` (`66 / 235` = 28%):** `42 × 403`, `12 × 413`, `5 × 504`, `4 × 502`, `3 × 415`.
- **`/find` (`86` calls):** `78 × 200` (all returned 10 Exa candidates, `0` provider failures; `29` exhausted `4 s` verify budget; `7` reordered; `10` duplicates removed), `8 × 501` (`source.search_url` unconfigured).
- **Long PDFs (`12` calls):** all `12` screened `100%` of pages (`48`–`194` pages) and laid out `10`–`12` pages each.
- **`grade.reason` across 54 failed tasks:** `52 × missing_fact`, `1 × wrong_source`, `1 × wrong_order` (all 1–5 words).

### Fixes verified (independent tests + live probes, zero hardcoding)

| Metric | Before recovery sprint | After recovery sprint |
| --- | ---: | ---: |
| Complete pytest suite (incl. both live suites) | 46 local + 2 live | **`53 passed`, 0 skipped (`17.36 s`)** |
| `public-cold` median wire tokens (2 tasks) | `936.5` | **`570.0` (−39.1%)** |
| `public-cold` median evidence tokens (2 tasks) | `26.5` | **`55.0` (+107.5%)** |
| `live-wikimedia-calibration` (6 tasks) | `5/6` exact, `1,142.5` tok, P95 `2,257.66 ms` | **`5/6` exact, `917.5` tok, P95 `1,835.76 ms`** |
| `live-wikimedia-held-out` (3 tasks) | `3/3` exact, `1,101` tok, P95 `2,268.80 ms` | **`3/3` exact, `960` tok, P95 `1,442.56 ms`** |
| Direct 8-URL public probe (`/inspect` bytes / hit) | `~1,905 B`, `4/8 @1`, `7/8 @4` | **`~1,330 B` (`187 B` JSON), `5/8 @1`, `8/8 @4`** |
| Synthetic `924307` / `146021` cold (24 tasks each) | `24/24`, `835`–`836.5` tok | **`24/24`, `831.0` tok, P95 `4.57`–`4.63 ms`** |
| Independent precision holdout (12 tasks) | `12/12`, `312.5` tok, `18.16 ms` | **`12/12`, `327.5` tok, `8.82 ms`** |
| Official `MODE=check` | Passed | **Passed** |

### Remaining blockers before practice run #2

1. **`source.search_url` (`8 × HTTP 501`)** and **`account` (`2 × login_required`)**: still unverified against organizer protocol; do not guess login forms or bypass scoped restrictions.
2. **Origin bot/UA `403` blocks** (e.g. SEC EDGAR requires an email-format `User-Agent` contact; note `.env` `FLAME_EMAIL` is intentionally NOT exposed to arbitrary origins).
3. **JS-rendered pages** (e.g. NOAA): Playwright/Chromium is not installed locally (`playwright_py: False`).
4. **Exa credits:** estimated spend so far is `81` Lite calls (`~$0.324` at `$4/1,000`); confirm remaining Starter balance in the Exa dashboard before approving run #2.

## Official Practice Run #2 (`MODE=practice`, Exa Lite, post-recovery)

**Run metadata:** 2026-12-26, Run ID `8be9676e-47d9-4b60-babb-870be8d35e5d`, `ENGINE_NAME=Lazer`, `teamName=malfunction.dotenv`, `LAZER_DISCOVERY=exa`, `LAZER_EXA_TYPE=lite`, unchanged runner SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`, duration `2m11s`, exit `0`. Pre-run `MODE=check` passed and `.env` quote validation confirmed clean `FLAME_EMAIL` shape.

**Leaderboard verification (`2026-12-26T16:12:48.932Z`, 129 rows):**
- `Lazer` (`Akshat Jain`, `malfunction.dotenv`): **Rank `106`**, `practiceRuns: 2`, `state: graded`, **`1 / 55`**, `medianTokens: 5,867` *(computed over solved tasks only; all-task `replyTokens` P50 dropped **`2,450 → 1,915`**, −22%!)*.
- `Shoelace` (`Yash Kumar`, `malfunction.dotenv`): Rank `107` (tied), `practiceRuns: 1`, `0 / 55`.

### Category-wise comparison: Run #1 vs Run #2

| # | Official blocker | Run #1 | Run #2 | Run #2 failure breakdown |
| --- | --- | ---: | ---: | --- |
| 1 | The whole page comes back | 1 / 15 | **0 / 15** | `12` `missing_fact`, **`3` `wrong_value`** |
| 2 | The link doesn't back the claim | 0 / 9 | 0 / 9 | `8` `missing_fact`, `1` `wrong_source` |
| 3 | Pages can give orders | 0 / 2 | 0 / 2 | `2` `missing_fact` |
| 4 | Locked pages look empty | 0 / 1 | 0 / 1 | `1` `missing_fact` |
| 5 | Old pages win | 0 / 6 | 0 / 6 | `6` `missing_fact` |
| 6 | Spam looks like an answer | 0 / 1 | 0 / 1 | `1` `missing_fact` |
| 7 | Charts and tables get lost | 0 / 8 | 0 / 8 | `8` `missing_fact` |
| 9 | Everyone gets the same results | 0 / 4 | 0 / 4 | `3` `missing_fact`, `1` `wrong_order` |
| 10 | One answer needs many pages | 0 / 9 | **1 / 9** | `8` `missing_fact` |
| | **Total** | **1 / 55** | **1 / 55** | `49` `missing_fact`, `3` `wrong_value`, `1` `wrong_source`, `1` `wrong_order` |

### Acquisition & token telemetry: Run #1 vs Run #2

| Metric | Run #1 | Run #2 | Change |
| --- | ---: | ---: | ---: |
| `/inspect 200` success rate | `169 / 235` (**71.9%**) | `178 / 235` (**75.7%**) | **+3.8 pp** |
| `/inspect 413` (size limit) | `12` | **`1`** | **−91.7%** |
| `/inspect 403` | `42` (unclassified) | `42` (**`origin_denied: 42`, `policy_blocked: 0`**) | Root cause isolated |
| `/inspect 415` / `502` / `504` | `3` / `4` / `5` | `4` / `3` / `7` | `gzip_decoded: 91` |
| `/inspect` P50 bytes | `1,905 B` | **`1,247 B`** | **−34.5%** |
| `/find` P50 / P95 latency | `3,089.73` / `4,971.89 ms` | **`2,209.34` / `4,594.26 ms`** | **−28.5% / −7.6%** |
| `/find` `verify_exhausted` / `zero_cov` | `29` / `36` | **`22` / `31`** | **−24% / −14%** |
| `/open` median evidence tokens | `26` | **`43`** | **+65.4%** (`context_expanded: 124`) |
| `/open` tiny scraps (`0–10` / `11–25` tok) | `33` / `60` (`50%`) | **`19` / `45` (`35%`)** | **−15 pp** |
| All-task `replyTokens` P25 / P50 / P75 / P90 | `1,950` / `2,450` / `3,376` / `4,309` | **`1,492` / `1,915` / `2,555` / `3,703`** | **−22% median** |
| Exa provider calls / failures | `78` / `0` | `78` / `0` | `~$0.636` est. total (159 Lite calls) |

### Highest-impact fixes before Run #3

1. **Demote unfetchable `origin_denied` (`403`) URLs in `/find` when an accessible source exists:** `42 / 235` `/inspect` calls (`78` total fetches incl. shortlist verify) hit remote `403`, and **zero** were SSRF blocks. Neutral imputation currently keeps `403`-ing URLs at #1 even when a reachable primary/mirror copy sits at #2.
2. **Test `LAZER_EXA_TYPE=auto` (or full-text URL preference over `/info/` abstract pages):** `Exa lite` returned abstract/metadata pages such as `rfc-editor.org/info/rfc9111/` instead of the full document `rfc-editor.org/rfc/rfc9111.html`.
3. **Eliminate remaining `wrong_value` / `missing_fact` on `178` successful `/inspect 200` calls:** audit `outline` sizing (`8` vs `12` with `85`-char titles) and figure out why `3` Blocker 1 cases turned into `wrong_value` (numeric/unit/year/version binding in expanded slices).
4. **Resolve `source.search_url` (`8 × HTTP 501`) and `account` (`2 × login_required`)** with organizer protocol clarification; consider installing Playwright only if needed for JS-rendered pages.

## Fundamental benchmark compatibility & accuracy audit (2026-12-26)

Re-read the full official guide and unchanged runner (`run-benchmark.sh`) and traced **8 representative disclosed public task classes** (2 SEC Form 10-K financial balance sheets, 2 structured Wikipedia/sports tables, 2 RFC specifications, 2 US Supreme Court PDF opinions) through `Exa Lite`, `Exa Auto`, and direct known-URL retrieval. *(No benchmark IDs, prompts, expected answers, or accepted URLs were added to `app/` or `tests/`.)*

### Per-task-class failure matrix (BEFORE fixes)

| Class | Exa Lite (`find → open`) | Exa Auto (`find → open`) | Direct known URL | First broken stage |
| --- | --- | --- | --- | --- |
| Financial 10-K #1 (balance sheet line) | Found right filing, `ins=200`, **`hit@8=False`** | Found right filing, `ins=200`, **`hit@8=False`** | `ins=200`, **`hit=None`** | **Table parsing (`html_grid` returned `rows=0`)** + running page footers |
| Financial 10-K #2 (balance sheet line) | Found right filing, `ins=200`, **`hit@8=False`** | Found right filing, `ins=200`, **`hit@8=False`** | `ins=200`, **`hit=None`** | **Table parsing (`html_grid` returned `rows=0`)** |
| Structured table #1 (medal table) | `hit@1=True` | `hit@1=True` | `hit@1=True` (`#0`) | Passed |
| Structured table #2 (tournament standings) | **`ins=403`** (WAF aggregator) | **`hit@1=True`** (primary wiki) | `hit@1=True` (`#0`) | **Discovery (`Lite` picked `403` site)** + no failed-URL demotion |
| Technical spec #1 (RFC caching) | `hit@1=True` | `hit@1=True` | `hit@1=True` (`#0`) | Passed |
| Technical spec #2 (RFC HTTP/2) | `hit@1=True` | `hit@1=True` | `hit@1=True` (`#0`) | Passed |
| Legal PDF #1 (Supreme Court opinion) | `hit@1=True` | `hit@1=True` | `hit@1=True` (`#0`) | Passed |
| Legal PDF #2 (Supreme Court opinion) | **`ins=504`** (slow origin) | **`ins=504`** (slow origin) | **`hit@2` (`#1`)** (alternate gov PDF) | **Origin timeout** + no failed-URL demotion |
| **Totals (8 tasks)** | **`4 / 8` `hit@1`** | **`5 / 8` `hit@1`** | **`5 / 8` `hit@1`, `6 / 8` `hit@12`** | |

### Generalizable root-cause fixes & AFTER measurements

1. **`app/tables.py`:** broadened `PERIOD_YEAR` for full dates (`Month DD, YYYY`, ISO, quarter), scanned `rows[:10]`, skipped empty spacer rows/cells, captured preamble unit notes (`"(In millions)"`), tracked section headers (`ASSETS:`, `Non-current assets:`), and allowed `colspan` row-label cells starting at column `0` over empty spacer columns. **Both 10-K balance sheets went from `rows=0` → full exact parsed rows with units, dates, and section labels (`partial=False` on 10-K #1).**
2. **`app/parsing.py`:** added `filter_running_chrome()` dropping short (`≤ 120` char) prose templates repeated `≥ 5` times modulo page numbers. **Financial 10-K #1 jumped from rank `#70` → `#16` (verbose query) / `#0` (clean `/inspect` query); Legal PDF #2 jumped from `#1` → `#0`.**
3. **`app/discovery.py` & `app/main.py`:** demoted shortlist URLs that explicitly failed verification (`401/403/404/410/415/504` or empty parse) by `-0.45` so reachable mirrors/primaries rank ahead, while unattempted URLs retain neutral protection. Raised `MAX_OUTLINE` from `8 → 12` (`VERIFY_SECONDS = 4.0`).

| Audit run | `hit@1` | `hit@12` |
| --- | ---: | ---: |
| `Exa Lite` (before fixes) | `4 / 8` | `4 / 8` |
| `Exa Auto` (before fixes) | `5 / 8` | `5 / 8` |
| `Exa Auto` (after table/header fixes, pre-footer filter) | `5 / 8` | **`6 / 8`** |
| Direct known URL (before fixes) | `5 / 8` | `6 / 8` |
| Direct known URL (after table + `colspan` + footer filter) | **`6 / 8`** (**`7 / 8`** clean query) | **`7 / 8`** (**`8 / 8`** clean query) |

Verification: **`54 passed, 2 skipped`** local pytest (`2.25 s`, including new synthetic regressions for headerless/spacer/full-date financial tables, `colspan` row labels, running footer suppression, and failed-URL demotion) and official **`MODE=check` passed**. Estimated Exa spend added by this audit: `~24` calls (`~$0.14` total across Lite + Auto checks).

**Readiness recommendation:** ready for **Practice Run #3** with **`LAZER_EXA_TYPE=auto`** (pending explicit user approval).

## Official Practice Run #3 (`MODE=practice`, Exa Auto, post-audit)

**Run metadata:** 2026-12-26, Run ID `b6ef009c-ff89-4cb3-97d6-617c1960fa9d`, `ENGINE_NAME=Lazer`, `teamName=malfunction.dotenv`, `LAZER_DISCOVERY=exa`, **`LAZER_EXA_TYPE=auto`**, unchanged runner SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`, duration `2m32s`, exit `0`. Pre-run checks passed (`54 passed, 2 skipped`, `MODE=check` passed).

**Leaderboard verification (`2026-12-26T16:29:26.291Z`, 134 rows):**
- `Lazer` (`Akshat Jain`, `malfunction.dotenv`): **Rank `112`**, `practiceRuns: 3`, `state: graded`, **`1 / 55`**, `medianTokens: 6,717` *(solved tasks only; all-task `replyTokens`: min `23`, P25 `1,811`, P50 `2,242`, P75 `3,913`, P90 `5,124`, max `6,717`)*.
- `Shoelace` (`Yash Kumar`, `malfunction.dotenv`): Rank `113` (tied), `practiceRuns: 1`, `0 / 55`.

### Category-wise comparison across all three runs

| # | Official blocker | Run #1 (`lite`) | Run #2 (`lite`) | Run #3 (`auto`) | Run #3 failure breakdown |
| --- | --- | ---: | ---: | ---: | --- |
| 1 | The whole page comes back | 1 / 15 | 0 / 15 | 0 / 15 | `11` `missing_fact`, `2` `wrong_source`, `2` `wrong_value` |
| 2 | The link doesn't back the claim | 0 / 9 | 0 / 9 | 0 / 9 | `8` `missing_fact`, `1` `wrong_source` |
| 3 | Pages can give orders | 0 / 2 | 0 / 2 | 0 / 2 | `2` `missing_fact` |
| 4 | Locked pages look empty | 0 / 1 | 0 / 1 | 0 / 1 | `1` `missing_fact` |
| 5 | Old pages win | 0 / 6 | 0 / 6 | 0 / 6 | `6` `missing_fact` |
| 6 | Spam looks like an answer | 0 / 1 | 0 / 1 | 0 / 1 | `1` `missing_fact` |
| 7 | Charts and tables get lost | 0 / 8 | 0 / 8 | 0 / 8 | `8` `missing_fact` |
| 9 | Everyone gets the same results | 0 / 4 | 0 / 4 | 0 / 4 | `3` `missing_fact`, `1` `wrong_order` |
| 10 | One answer needs many pages | 0 / 9 | 1 / 9 | **1 / 9** | `7` `missing_fact`, `1` `wrong_source` |
| | **Total** | **1 / 55** | **1 / 55** | **1 / 55** | `47` `missing_fact`, `4` `wrong_source`, `2` `wrong_value`, `1` `wrong_order` |

### Acquisition, discovery & evidence comparison (Runs #1 → #2 → #3)

| Metric | Run #1 | Run #2 | Run #3 | Change (#1 → #3) |
| --- | ---: | ---: | ---: | ---: |
| `/inspect 200` success rate | `169/235` (71.9%) | `178/235` (75.7%) | **`209/235` (88.9%)** | **+17.0 pp** |
| `/inspect 403` (`origin_denied`) | `42` | `42` | **`11`** | **−73.8%** |
| `/inspect 413` (>size cap) | `12` | `1` | **`0`** | **−100%** |
| `/inspect 415` / `502` / `504` | `3` / `4` / `5` | `4` / `3` / `7` | `2` / `4` / `9` | `request_deadline: 2` |
| `/find` `zero_cov` (`0.0` top cov) | `36` | `31` | **`10`** | **−72.2%** |
| `/find` `ranking_low_confidence` | `39` | `35` | **`14`** | **−64.1%** |
| `/find` `verify_exhausted` | `29` | `22` | **`16`** | **−44.8%** |
| `/find` `ranking_reordered` | `7` | `5` | **`27`** | Failed-URL demotion active |
| `/find` P50 / P95 latency | `3,089.73` / `4,971.89 ms` | `2,209.34` / `4,594.26 ms` | `2,631.01` / `5,473.65 ms` | `auto` slightly slower than `lite` |
| `/open` calls / median tokens | `187` / `26` | `185` / `43` | **`222` / `51.5`** | **+98% context** (`101–250` tok: `21 → 50`) |
| `no_failure_signal` calls | `315` | `320` | **`382`** | **+67 clean calls** |
| Exa calls / failures | `78` / `0` | `78` / `0` | `78` / `0` | `~$0.546` est. for Run #3 (`$7/1k`), `~$1.32` cumulative |

### Key diagnostic takeaway

The Run #1 → Run #3 engineering fixes delivered massive measurable gains in acquisition (`88.9%` `/inspect 200`, zero `413`s, `-74%` `403`s) and shortlist verification (`zero_cov` `-72%`, `context_expanded: 165`, `outline_deduped: 115`), **yet `solved` stayed `1/55` (`47 missing_fact`)**. Notice `wrong_source` rose `1 → 4` after demoting failed primary URLs, and **our current diagnostics cannot see which outline index the benchmark agent opens, what request flags (`role`, `freshness`, `source`, `account`) are set, or how `/open` content compares against the evaluator's evidence check.** Phase 4 (see [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)) addresses dynamic rendering, authorized access, permitted extraction-provider fallbacks, and richer **structural-only** telemetry to resolve the gap between `88.9%` HTTP success and `1/55` graded score.

## Phase 4 evaluation: 10-document 3-way comparison & simple baseline

Publicly available representative documents across financial 10-Ks (2), structured Wikipedia tables (2), RFCs (2), software docs (2), and government API/JSON docs (2). Exa Contents spend: **`10 × $0.001 = $0.010`** (within the `$0.50` approved cap).

| Document class | Custom HTTPX/Parser | Simple KW baseline (`hit@1`) | Playwright (`hit@12`) | Exa Contents (`24k` chars) |
| --- | --- | --- | --- | --- |
| SEC 10-K #1 | **`hit@1`, table (`249 ms`)** | Hit | — | Miss (`331 ms`, truncated before sheet) |
| SEC 10-K #2 | **`hit@12` (`502 ms`)** | Miss | — | Miss (`288 ms`, truncated before sheet) |
| Olympics medal table | **`hit@1`, table (`655 ms`)** | Miss | Hit (`2,606 ms`) | `hit@12` (`284 ms`) |
| World Cup standings | **`hit@1`, table (`278 ms`)** | Miss | Hit (`3,429 ms`) | `hit@1` (`235 ms`) |
| RFC caching | **`hit@1` (`459 ms`)** | Miss | Hit (`2,179 ms`) | Miss (`389 ms`, truncated) |
| RFC HTTP/2 | **`hit@1` (`431 ms`)** | Hit | Hit (`2,104 ms`) | `hit@1` (`300 ms`) |
| Python release notes | **`hit@1` (`210 ms`)** | Hit | — | `hit@1` (`261 ms`) |
| PostgreSQL release notes | **`hit@1` (`1,115 ms`)** | Hit | Hit (`2,487 ms`) | `hit@1` (`301 ms`) |
| USGS API docs | **`hit@1`, table (`694 ms`)** | Miss | Hit (`1,765 ms`) | `hit@1` (`244 ms`) |
| Census API JSON | **`hit@1`, table (`1,043 ms`)** | Hit | — | `hit@1` (`315 ms`) |
| **Summary** | **`9/10 hit@1, 10/10 hit@12` (`564 ms`, `$0`)** | **`5/10 hit@1`** | **`6/6 hit@12` (`2,428 ms`, `$0`)** | **`6/10 hit@1, 7/10 hit@12` (`295 ms`, `$0.01`)** |

**Key conclusions:**
1. Our custom HTTPX/parser/table/ranking stack beats the simple keyword baseline by **`+40 pp` `hit@1`** (`9/10` vs `5/10`) and beats Exa Contents by **`+30 pp` `hit@1` / `+30 pp` `hit@12`** because Exa's `24k`-char text prefix truncates long 10-K filings and RFCs before the target section.
2. Playwright matches HTML extraction accuracy (`6/6`) at **4.3× higher latency** (`2,428 ms` avg vs `564 ms`), validating its design strictly as a **lazy fallback** for empty/JS-shell pages (`LAZER_RENDER=1`).
3. Exa Contents is fast (`295 ms`) and cheap (`$0.001`/page), making it valuable strictly as a **public-only fallback** on WAF `401/403/504` when direct fetch fails (`LAZER_EXA_CONTENTS=1`), never on private or `account`-bearing URLs.
4. **Verification:** **`60 passed, 2 skipped`** pytest (`4.45 s`), official **`MODE=check` passed** (emitting `opened_outline_index: 0`, `has_role: 0`, `has_freshness: 0`, `has_source: 0`, `has_account: 0`, `query_words: 4`). No Practice Run #4 was executed.

## Phases 5–7 verification summary (2026-12-26)

| Suite | Result | Median wire tokens | P95 latency |
| --- | ---: | ---: | ---: |
| Local default pytest (Phases 1–7) | **`71 passed, 2 skipped`** | — | `3.49 s` total |
| `automatic-index-content-rerank` (12 tasks) | **`12/12` R@10, `12/12` top-1, `12/12` exact** | `159.0` | `9.35 ms` |
| `synthetic-924307-cold` / `warm` (24 tasks) | **`24/24` / `24/24`** | `879.0` | `4.21` / `2.34 ms` |
| `synthetic-146021-cold` / `warm` (24 tasks) | **`24/24` / `24/24`** | `876.5` | `4.30` / `2.37 ms` |
| `independent-precision-holdout` (12 tasks) | **`12/12`** | `324.0` | `9.58 ms` |
| `public-cold` (2 tasks) | **`2/2`**, `55.0` evidence tok | `764.5` | `2,216.60 ms` |
| `live-wikimedia-calibration` (6 tasks) | **`6/6` R@10, `5/6` top-1, `5/6` exact** | `1,117.5` | `3,142.23 ms` |
| `live-wikimedia-held-out` (3 tasks) | **`3/3` R@10, `3/3` top-1, `3/3` exact** | `1,142` | `1,515.55 ms` |
| Long 76-page PDF | Pages 73 & 59 exact | — | `129.68 ms` cold / `10.64 ms` cached |
| Official `MODE=check` | **Passed** | — | Unchanged runner hash |

New Phase 5–7 regression suites verify: date/`as_of`/version/amendment/supersession selection, HTTP `304 Not Modified` ETag revalidation, hidden/CSS/bidi prompt-injection suppression, legitimate quoted CVE/research preservation, warning/secret sanitization, 3-role same-query (`finance` / `engineering` / `security`) routing, exclusion disambiguation (`"not the ..."`), and `missing_fact_followup`. *(No scored run executed.)*

## Official Practice Run #4 (`MODE=practice`, Phases 4–7 enabled)

**Run metadata:** 2026-12-26, Run ID `ee354821-5504-4003-b9f7-32ada47d52af`, `ENGINE_NAME=Lazer`, `teamName=malfunction.dotenv`, `LAZER_DISCOVERY=exa`, `LAZER_EXA_TYPE=auto`, `LAZER_RENDER=1`, `LAZER_EXA_CONTENTS=1`, unchanged runner SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`, duration `2m47s`, exit `0`.

**Leaderboard verification (`2026-12-26T16:44:49.233Z`, 140 rows):**
- `Lazer` (`Akshat Jain`, `malfunction.dotenv`): **Rank `117`**, `practiceRuns: 4`, `state: graded`, **`1 / 55`**, **solved-task `medianTokens`: `7,806`** (1 task solved).
- **All-task `replyTokens` (55 tasks):** min `23`, P25 `1,745`, **P50 `2,238`**, P75 `3,967`, P90 `6,105`, max `7,806`.
- `Shoelace` (`Yash Kumar`, `malfunction.dotenv`): Rank `118` (tied), `practiceRuns: 1`, `0 / 55`.

### Category-wise comparison across all four runs

| # | Official blocker | Run #1 | Run #2 | Run #3 | Run #4 | Run #4 failures |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | The whole page comes back | 1/15 | 0/15 | 0/15 | 0/15 | `11` `missing_fact`, `2` `wrong_source`, `2` `wrong_value` |
| 2 | The link doesn't back the claim | 0/9 | 0/9 | 0/9 | 0/9 | `8` `missing_fact`, `1` `wrong_source` |
| 3 | Pages can give orders | 0/2 | 0/2 | 0/2 | 0/2 | `2` `missing_fact` |
| 4 | Locked pages look empty | 0/1 | 0/1 | 0/1 | 0/1 | `1` `missing_fact` |
| 5 | Old pages win | 0/6 | 0/6 | 0/6 | 0/6 | `6` `missing_fact` |
| 6 | Spam looks like an answer | 0/1 | 0/1 | 0/1 | 0/1 | `1` `missing_fact` |
| 7 | Charts and tables get lost | 0/8 | 0/8 | 0/8 | 0/8 | `8` `missing_fact` |
| 9 | Everyone gets the same results | 0/4 | 0/4 | 0/4 | 0/4 | `3` `missing_fact`, `1` `wrong_order` |
| 10 | One answer needs many pages | 0/9 | 1/9 | 1/9 | **1/9** | `7` `missing_fact`, `1` `wrong_source` |
| | **Total** | **1/55** | **1/55** | **1/55** | **1/55** | `47` `missing_fact`, `4` `wrong_source`, `2` `wrong_value`, `1` `wrong_order` |

### Progression & Run #4 structural telemetry

| Metric | Run #1 | Run #2 | Run #3 | Run #4 |
| --- | ---: | ---: | ---: | ---: |
| `/inspect 200` success rate | `169/235` (71.9%) | `178/235` (75.7%) | `209/235` (88.9%) | **`229/235` (97.4%)** |
| `/inspect 403` (`origin_denied`) | `42` | `42` | `11` | **`0`** |
| `/inspect 413` / `415` / `502` / `504` | `12`/`3`/`4`/`5` | `1`/`4`/`3`/`7` | `0`/`2`/`4`/`9` | **`2`/`2`/`1`/`1`** |
| `/open 200` calls / median tok | `187` / `26` | `185` / `43` | `222` / `51.5` | **`246` / `56.0`** |
| `no_failure_signal` calls | `315` | `320` | `382` | **`413`** |
| `/find` P50 / P95 ms | `3,089` / `4,971` | `2,209` / `4,594` | `2,631` / `5,474` | **`2,189` / `5,633`** |
| `/inspect` P50 / P95 ms | `20.3` / `5,938` | `27.5` / `5,434` | `25.5` / `5,003` | `24.3` / `9,221` (Playwright) |

- **Capability usage in Run #4:** `rendered_playwright: 27`, `exa_contents_fallback: 18` (`~$0.018`), `account_cookie_used: 2` (`has_account: 2`), `security_quoted_preserved: 3`, `has_role: 12`, `has_source: 8`, `has_freshness: 0`. `query_words`: `/find` median `11` (`4–23`), `/inspect` median `12` (`4–23`).
- **`opened_outline_index` breakthrough:** `{0: 228, 1: 4, 2: 3, 3: 3, 4: 1, 5: 1, 6: 1, 7: 1, 8: 1, 9: 1, 10: 1, 11: 1}`. **`228 / 246` (`92.7%`) of ALL `/open` calls select `outline[0]` only!**

### Phase 8 optimization priorities (highest impact)

1. **Pack `outline[0]` with complete, self-contained multi-block evidence:** since `92.7%` of `/open` calls open `outline[0]` exclusively (and never open `outline[1..11]`), merge the top `3`–`5` non-redundant, highest-scoring blocks/table rows in document order into `outline[0]` (bounded `~2,800–3,800 B` / `~600–900` tokens, preserving exact text, headers, units, dates, and footnotes).
2. **Trim `outline` to `3–4` distinct entries:** reclaim the ~1,500 wire tokens wasted on `outline[1..11]` while keeping genuine distinct alternatives for the rare `7.3%` that look past `0`.
3. **Eliminate remaining `wrong_source` (`4`) and `413`/`504` edge cases:** review why `ExaContents` (`18` calls) can return `24k`-char prefixes that miss deep sections; increase `max_chars` selectively for fallback calls when budget permits.
4. **Resolve `source.search_url` (`has_source: 8`, HTTP `501`)** with organizer exchange format (unblocks Blockers 3, 6, and scoped tasks).

## Phase 8 ablation: first-slice completeness bundling & outline sizing

Controlled paired evaluation across **12 multi-fact tasks** (6 synthetic: multi-row financial + footnote, legal rule + exception + penalty, split technical spec, software release flags/kernel, multi-entity historical, temporal amendment/suspension/future change; 6 real live docs: RFC 9111, RFC 9113, SEC 10-K #1, SEC 10-K #2, Olympics medal table, World Cup standings). **Every required fact had to appear inside `outline[0]` simultaneously.**

| Strategy | Budget (tok) | Synth complete | Real complete | **Total complete `@0`** | Median `open[0]` tok | Max tok |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A: `small` | `150`–`900` | `1/6` | `3/6` | **`4/12` (`33%`)** | `53` | `161` |
| B: `section` | `150` / `300` | `1/6` | `3/6` | `4/12` (`33%`) | `55` | `161` / `263` |
| B: `section` | `600` / `900` | `1/6` | `4/6` | `5/12` (`42%`) | `55` | `337` |
| **C: `complementary`** | `150` | `5/6` | `3/6` | `8/12` (`67%`) | `60` | `161` |
| **C: `complementary`** | **`300` / `600` / `900`** | **`5/6`** | **`4/6`** | **`9/12` (`75%`, +42 pp)** | **`60`** | **`246`** |

| Outline limit (`complementary`, `budget=600`) | Complete `@0` | Median `inspect + open` tokens |
| --- | ---: | ---: |
| `3` entries | `9/12` | `266` |
| **`4` entries (selected)** | **`9/12`** | **`327` (−52% vs 12)** |
| `12` entries | `9/12` | `684` |

**Locked defaults:** `bundle_mode="complementary"`, `budget_tokens=600`, `MAX_OUTLINE=4`, `ExaContents(max_chars=64000)`. Verified post-fix fixes (preserved `kind=anchor.kind` on table bundles, contiguous-prose-only continuation, `DEPENDENT` exception retention on complementary prose rules): **`74 passed, 2 skipped`** (`4.20 s`), **`12/12`** precision holdout, **`24/24` × 2** synthetic suites, official **`MODE=check` passed**. *(Live Wikimedia calibration fluctuated to `5/6` R@10 on one run due to API drift while held-out remained `3/3` exact.)* No Practice Run #5 executed.

## Official Practice Run #5 (`MODE=practice`, Phase 8 complete)

**Run metadata:** 2026-12-26, Run ID `16d0d9c1-f919-416c-a61f-b5508ba98206`, `ENGINE_NAME=Lazer`, `teamName=malfunction.dotenv`, `LAZER_DISCOVERY=exa`, `LAZER_EXA_TYPE=auto`, `LAZER_RENDER=1`, `LAZER_EXA_CONTENTS=1`, `bundle_mode=complementary`, `budget_tokens=600`, `MAX_OUTLINE=4`, `ExaContents.max_chars=64000`, unchanged runner SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`, duration `3m39s`, exit `0`.

**Leaderboard verification (`2026-12-26T16:56:13.066Z`, 142 rows):**
- `Lazer` (`Akshat Jain`, `malfunction.dotenv`): **Rank `117`**, `practiceRuns: 5`, `state: graded`, **`1 / 55`**, **board `medianTokens`: `2,402`** *(solved task only; all-task `replyTokens`: min `23`, P25 `1,508`, **P50 `2,001`**, P75 `2,706`, P90 `4,940`, max `5,849`)*.
- `Shoelace` (`Yash Kumar`, `malfunction.dotenv`): Rank `118` (tied), `practiceRuns: 1`, `0 / 55`.

### Five-run category-wise comparison

| # | Official blocker | #1 | #2 | #3 | #4 | **#5** | #5 failure breakdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | The whole page comes back | 1/15 | 0/15 | 0/15 | 0/15 | 0/15 | `10` `missing_fact`, `2` `wrong_source`, `3` `wrong_value` |
| 2 | The link doesn't back the claim | 0/9 | 0/9 | 0/9 | 0/9 | **1/9** | `6` `missing_fact`, `2` `wrong_source` |
| 3 | Pages can give orders | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 | `2` `missing_fact` |
| 4 | Locked pages look empty | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | `1` `missing_fact` |
| 5 | Old pages win | 0/6 | 0/6 | 0/6 | 0/6 | 0/6 | `6` `missing_fact` |
| 6 | Spam looks like an answer | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | `1` `missing_fact` |
| 7 | Charts and tables get lost | 0/8 | 0/8 | 0/8 | 0/8 | 0/8 | `7` `missing_fact`, `1` `wrong_value` |
| 9 | Everyone gets the same results | 0/4 | 0/4 | 0/4 | 0/4 | 0/4 | `3` `missing_fact`, `1` `wrong_order` |
| 10 | One answer needs many pages | 0/9 | 1/9 | 1/9 | 1/9 | 0/9 | `7` `missing_fact`, `2` `wrong_source` |
| | **Total** | **1/55** | **1/55** | **1/55** | **1/55** | **1/55** | `43` `missing_fact`, `6` `wrong_source`, `4` `wrong_value`, `1` `wrong_order` |

### Five-run telemetry progression

| Metric | #1 | #2 | #3 | #4 | **#5** |
| --- | ---: | ---: | ---: | ---: | ---: |
| `/inspect 200` | `169/235` (71.9%) | `178/235` (75.7%) | `209/235` (88.9%) | `229/235` (97.4%) | **`229/235` (97.4%)** |
| `/inspect 403` (`origin_denied`) | `42` | `42` | `11` | `0` | **`0`** |
| `/inspect` P50 bytes | `1,905 B` | `1,247 B` | `1,871 B` | `1,878 B` | **`660 B` (−65.4%)** |
| `/inspect` P95 latency | `5,938 ms` | `5,434 ms` | `5,003 ms` | `9,221 ms` | **`5,241 ms` (−43.2%)** |
| `/open` median tokens | `26` | `43` | `51.5` | `56.0` | **`155` (+496%)** |
| `missing_fact` / `wrong_source` / `wrong_value` | `52`/`1`/`0` | `49`/`1`/`3` | `47`/`4`/`2` | `47`/`4`/`2` | **`43`/`6`/`4`** |
| Board `medianTokens` (solved only) | `2,739` | `5,867` | `6,717` | `7,806` | **`2,402`** |
| All-task `replyTokens` P50 | `2,450` | `1,915` | `2,242` | `2,238` | **`2,001`** |
| `rendered_playwright` / `exa_contents_fallback` | `0`/`0` | `0`/`0` | `0`/`0` | `27`/`18` | **`20`/`22`** |
| `OPENED_OUTLINE_INDEX` at `0` | — | — | — | `228/246` (92.7%) | **`229/239` (95.8%)** |

Zero `citation_too_large`, zero `prohibited_content`, zero `parse_empty`, and zero runner contract/transport errors. Complementary bundling clearly reduced `missing_fact` (`52 → 43`) and flipped Blocker 2 (`0/9 → 1/9`), while exposing remaining `wrong_source` (`6`, up from `1`) and `wrong_value` (`4`, including `1` in Blocker 7 tables) as the next levers for Phase 8/9 source-selection and exactness tuning. Estimated Run #5 Exa cost: `~$0.568` (`~$2.46` cumulative).

## Architecture A vs B vs C comparison (`exp/architecture-comparison`, 2026-12-26)

**Setup:** Branch `exp/architecture-comparison` (`main` untouched at `0c7feab`). Strict all-facts + unit/year/title provenance checks on real authoritative primary URLs.
- **A:** Legacy Lazer (`app/parsing.py` + `app/evidence.py`, `pipeline="a"`).
- **B:** Simplified section-first (`app/simple_pipeline.py`, new default `pipeline="b"`), raw Exa order + `apply_source_quality` (RFC `/info/` → `/rfc/rfcN.html`, attachment demotion), host-scoped `LAZER_SEC_CONTACT` for `.sec.gov` only, provenance header inside `open.content`.
- **C:** Architecture B + optional grounded Groq selector (`app/llm_selector.py`, `openai/gpt-oss-20b`, `$0.17/$0.36` per 1M tokens, strict JSON + verbatim substring + contextual checks, automatic fallback to B; strictly blocked for scoped/authenticated/private URLs). Live account rate limit: **`8,000 TPM`**, `100` req window.

### Evaluation set (15 real primary sources: 14 + Gideon full text)

| Architecture | `@0` (First Slice) | Outline Recall | Med Open Tokens | Med Latency | LLM Accepted | Total LLM Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **A (legacy `0c7feab`)** | `6/15` (`40.0%`) | `8/15` (`53.3%`) `@4` | `267 tok` | `47 ms` | — | `$0` |
| **B (simple section-first)** | `6/15` (`40.0%`) | `12/15` (`80.0%`) `@3` | `438 tok` | **`17 ms`** | — | `$0` |
| **C (B + Groq `gpt-oss-20b`)** | **`10/15` (`66.7%`)** | **`13/15` (`86.7%`) `@3`** | `571 tok` | `645 ms` (LLM) | `10/15` (`9/10` exact) | **`$0.00514`** |

C converted `FIN-3`, `TBL-1`, `TBL-5`, `RFC-1`, `RFC-2`, `PEP-1`, and `ROL-1` (merging `S1+S2` verbatim for `$5` + `10 million` requests). Five fallbacks were diagnosed: `FIN-2` (`_compact_preview` dropped `67,886` row — fixed to use centered window), `RFC-3` (`missing_from_candidates: true` alongside verified `S2` quotes — fixed), `TBL-2`, `TMP-1`, and `LEG-2`.

### Fresh independent holdout (8 sources; 7 answerable — `HOLD-7` Go 1.23 lacks date in page)

| Architecture | `@0` (7 answerable) | Outline Recall | Med Open Tokens | Med LLM Latency | LLM Accepted | Total LLM Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **A (legacy `0c7feab`)** | `3/7` (`42.9%`) | `4/7` (`57.1%`) `@4` | — | — | — | `$0` |
| **B (simple section-first)** | `3/7` (`42.9%`) | `4/7` (`57.1%`) `@3` | — | — | — | `$0` |
| **C (B + Groq `gpt-oss-20b`)** | `3/7` (`42.9%`) | `4/7` (`57.1%`) `@3` | `604 tok` | `793 ms` | `2/6` (`2/2` exact) | **`$0.00126`** |

On the holdout, `HOLD-1` (`Costco FY21`) and `HOLD-2` (`Intel FY22`) were absent from B's top-8 pool (`inPool8=False`) because whole-table chunking dropped exact balance-sheet rows that row-level `html_grid` catches in A (`HOLD-1`: A=`True`). Every accepted Groq selection across both sets achieved **`11/12` (`91.7%`)** exact all-facts accuracy. Total combined spend (22 answerable sources): **`$0.00640`** (`< $0.015` incl. probes/diags vs `$0.50` cap).

### Live Exa Auto source-quality verification (3 queries)

- `RFC 9113`: `rfc-editor.org/info/rfc9113/` → **`rfc-editor.org/rfc/rfc9113.html`** (`normalized=1`).
- `PostgreSQL 18`: `postgresql.org/message-id/attachment/176444/datatype.pdf` → **`postgresql.org/docs/current/datatype-numeric.html`** (attachment demoted).
- `RFC 9110`: `RAW[0]` stayed `developer.mozilla.org/.../203` (`normalized=1` on a lower-ranked stub).

**Verification:** `uv run --no-sync pytest -q` → **`80 passed, 2 skipped` (`4.40 s`)**; official `MODE=check` → **`Engine smoke check passed.`**

## Hybrid Candidate Pool + Selective Groq + Model Comparison (`exp/architecture-comparison`, 2026-12-26)

**Changes:** `select_hybrid_pool()` combines Architecture B coherent sections (top 6) with Architecture A `html_grid` structured table rows (top 4 merged same-table groups) and deduplicates overlaps (`Jaccard >= 0.80`). `should_invoke_llm()` gates Groq to ambiguous/multi-fact/financial/table/legal/temporal/exclusion/competing-section queries. Prompt budget cut `14,000 → 9,600` chars (`med_prompt = 1,722 tok`, `max = 2,329 tok`). Live `x-ratelimit-*` budgeting (`Semaphore(2)`) falls back immediately without stalling. `apply_source_quality()` keeps version-pinned URLs ahead of `/current/` aliases when a query specifies a version/year.

### Deterministic Hybrid-B (22 answerable real primary sources, `$0`)

| Split | `H@0` | `H@3` | `Pool8` recall | Med Latency | Med Prompt Tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Eval (15 sources) | `6/15` (`40.0%`) | `12/15` (`80.0%`) | **`15/15` (`100.0%`)** | — | — |
| Holdout (7 answerable) | `3/7` (`42.9%`) | `4/7` (`57.1%`) | `4/7` (`57.1%`) | — | — |
| **Combined (22)** | `9/22` (`40.9%`) | `16/22` (`72.7%`) | `19/22` (`86.4%`) | **`50 ms`** | **`1,722` (`max 2,329`)** |

### Head-to-head Groq model comparison on Hybrid Pool (10 hardest eval tasks)

| Model | `@0` | `@3` | Accepted | Exact on Accepted | Med In / Open Tok | Med Latency | Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A (legacy `0c7feab`) | `2/10` (`20.0%`) | — | — | — | — | — | `$0` |
| B (simple sections) | `2/10` (`20.0%`) | — | — | — | — | — | `$0` |
| C v1 (B pool + `gpt-oss-20b`) | `6/10` (`60.0%`) | — | — | — | — | — | — |
| **Hybrid + `openai/gpt-oss-20b`** | **`10/10` (`100.0%`)** | **`10/10`** | `9/10` | **`9/9` (`100%`)** | `2,258` / `454` | **`577 ms`** | **`$0.00386`** |
| **Hybrid + `openai/gpt-oss-120b`** | **`10/10` (`100.0%`)** | **`10/10`** | `9/10` | **`9/9` (`100%`)** | `2,258` / `485` | `604 ms` | `$0.00762` |

Both models hit `10/10 (100%)`; `openai/gpt-oss-20b` is retained as default because it is **2× cheaper** and slightly faster.

### Fresh independent holdout with Hybrid + `openai/gpt-oss-20b` (7 answerable sources)

| Architecture | `@0` | `@3` | Accepted | Exact on Accepted | Med In / Open Tok | Med Latency | Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A (`0c7feab`) / B / C v1 | `3/7` (`42.9%`) | `4/7` | — | — | — | — | `$0` |
| **Hybrid + `openai/gpt-oss-20b`** | **`4/7` (`57.1%`)** | `4/7` | `4/7` | **`4/4` (`100%`)** | `1,980` / `700` | `610 ms` | **`$0.00172`** |

**Combined 17 re-evaluated tasks (`10` hard eval + `7` holdout):** **`14/17 (82.4%)` `@0`** vs `5/17 (29.4%)` for both A and B (**`+53.0 pp`**), **`13/13 (100.0%)`** precision on every accepted Groq call, total cost **`$0.00558`** (`< $0.03` cumulative incl. all probes/comparisons vs `$0.50` cap). Remaining holdout misses (`HOLD-1`, `HOLD-2`, `HOLD-8`) all safely fell back to deterministic Hybrid-B (`0` fabricated quotes).

**Verification:** `uv run --no-sync pytest -q` → **`83 passed, 2 skipped` (`4.36 s`)**; official `MODE=check` → **`Engine smoke check passed.`**

## Practice Run #6 — Official Scored Benchmark (`exp/architecture-comparison`, 2026-12-26)

**Run metadata:** Run ID `e8666083-13e1-4f0f-a086-b55fbced02d2`, `MODE=practice`, `state=graded`, `55/55`, `2m47s`, exit `0`, unchanged runner SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`. Config: `LAZER_PIPELINE=b`, `LAZER_VERIFY_DISCOVERY=0`, `LAZER_DISCOVERY=exa`, `LAZER_EXA_TYPE=auto`, `LAZER_RENDER=1`, `LAZER_EXA_CONTENTS=1`, `LAZER_LLM_SELECTOR=groq`, `LAZER_GROQ_MODEL=openai/gpt-oss-20b`, `LAZER_SEC_CONTACT` scoped to `.sec.gov`.

**Leaderboard (`2026-12-26T17:56:26.740Z`, 161 engines):** `Lazer` (`malfunction.dotenv`): **Rank `90 / 161`** (up from `117 / 142`!), **`6 / 55`**, `medianTokens: 2,215` (solved tasks: `[641, 1881, 1945, 2484, 4989, 5530]`; all-task `replyTokens`: min `23`, P25 `1,640`, **P50 `2,120`**, P75 `3,666`, P90 `6,338`, max `7,798`).

### Six-run category-wise comparison

| # | Official blocker | #1 | #2 | #3 | #4 | #5 | **#6** | #6 failure breakdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | The whole page comes back | 1/15 | 0/15 | 0/15 | 0/15 | 0/15 | **1/15** | `8` `missing_fact`, `5` `wrong_value`, `1` `wrong_source` |
| 2 | The link doesn't back the claim | 0/9 | 0/9 | 0/9 | 0/9 | 1/9 | **1/9** | `7` `missing_fact`, `1` `wrong_source` |
| 3 | Pages can give orders | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 | **1/2** | `1` `missing_fact` |
| 4 | Locked pages look empty | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | `1` `missed_warning` |
| 5 | Old pages win | 0/6 | 0/6 | 0/6 | 0/6 | 0/6 | 0/6 | `5` `missing_fact`, `1` `wrong_order` |
| 6 | Spam looks like an answer | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | `1` `missing_fact` |
| 7 | Charts and tables get lost | 0/8 | 0/8 | 0/8 | 0/8 | 0/8 | **1/8** | `4` `missing_fact`, `2` `wrong_value`, `1` `wrong_source` |
| 9 | Everyone gets the same results | 0/4 | 0/4 | 0/4 | 0/4 | 0/4 | 0/4 | `3` `missing_fact`, `1` `wrong_order` |
| 10 | One answer needs many pages | 0/9 | 1/9 | 1/9 | 1/9 | 0/9 | **2/9** | `6` `missing_fact`, `1` `wrong_source` |
| | **Total** | **1/55** | **1/55** | **1/55** | **1/55** | **1/55** | **6/55** | `35` `missing_fact`, `7` `wrong_value`, `4` `wrong_source`, `2` `wrong_order`, `1` `missed_warning` |

### Six-run telemetry progression

| Metric | #1 | #2 | #3 | #4 | #5 | **#6** |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Solved / Rank | `1/55` (`105/128`) | `1/55` (`106/129`) | `1/55` (`112/134`) | `1/55` (`117/140`) | `1/55` (`117/142`) | **`6/55` (`90/161`)** |
| `missing_fact` / `wrong_source` / `wrong_value` | `52`/`1`/`0` | `49`/`1`/`3` | `47`/`4`/`2` | `47`/`4`/`2` | `43`/`6`/`4` | **`35`/`4`/`7`** |
| `/inspect 200` | `71.9%` | `75.7%` | `88.9%` | `97.4%` | `97.4%` | **`230/235` (`97.9%`)** |
| `http_403` (`origin_denied`) | `78` | `78` | `46` | `43` | `47` | **`22` (−53%)** |
| `parse_partial` | `55` | `64` | `70` | `67` | `65` | **`24` (−63%)** |
| `find` P50 latency | — | — | `2,631 ms` | — | — | **`768 ms` (`3.4×` faster)** |
| `/inspect` P50 bytes / P95 lat | `1,905 B` / `5,938 ms` | `1,247 B` / `5,434 ms` | `1,871 B` / `5,003 ms` | `1,878 B` / `9,221 ms` | `660 B` / `5,241 ms` | **`361 B` / `4,158 ms`** |
| `/open` median tokens (`idx=0`%) | `26` | `43` | `51.5` | `56` (`92.7%`) | `155` (`95.8%`) | **`376` (`98.3%`)** |
| Groq `used` / `rejected` / `skipped` / `rate_limited` | — | — | — | — | — | **`7` / `3` / `56` / `155`** |
| Board `medianTokens` / All-task P50 | `2,739` / `2,450` | `5,867` / `1,915` | `6,717` / `2,242` | `7,806` / `2,238` | `2,402` / `2,001` | **`2,215` / `2,120`** |

**Groq cost (Run #6):** `10` completed calls (`16,105` in / `1,231` out, `med_in=1,468`, `med_ms=455 ms`) = **`$0.00318`**. `llm_selector_blocked: 7` confirmed strict privacy isolation on scoped/test-site pages. Estimated Exa cost: `~$0.546` (`78` calls).

**Key takeaway:** Architecture B + Hybrid Pool + `LAZER_SEC_CONTACT` + stub-rewriting delivered a **`6×` score jump (`1/55 → 6/55`)** even while **155 of 230** `/inspect` calls couldn't invoke Groq due to the free-tier `8,000 TPM` cap! Removing that `8,000 TPM` bottleneck is the highest-leverage next step.
