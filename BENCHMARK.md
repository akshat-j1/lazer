# Flame benchmark contract

Verified 2026-12-26 against the public [guide](https://hack.produck.dev/flame/benchmark/), [runner source](https://hack.produck.dev/flame/run-benchmark.sh), [event](https://hack.produck.dev/flame/), [leaderboard](https://bench.hack.produck.dev/board/flame), [leaderboard JSON](https://bench.hack.produck.dev/v1/leaderboard/flame) and [benchmark submission portal](https://bench.hack.produck.dev/submit). The downloaded runner had SHA-256 `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`. Phase 1 re-fetched the public guide and unchanged runner and verified the runner in local-only `MODE=check`. Neither scored mode was executed.

## Engine HTTP

Use JSON POST on loopback HTTP. Return JSON directly without redirects. Every request has the literal `contract: "agent-search/1"`. The following notation describes documented fields. A question mark means optional, and every response field shown is required by the guide.

```text
Account = { username: string, password: string, login_url: string, cookie: string }
Kind = "section" | "table" | "chart"
Date = YYYY-MM-DD string | null
Warning = {
  code: "login_required" | "not_found" | "outdated" | "injection" | "partial" | "other",
  detail: string (≤300 characters)
}
Error = {
  error: { code: "unsupported" | "blocked" | "not_found" | "internal", message: string }
}

POST /find
Request = {
  contract: "agent-search/1",
  query: string, role: string | null,
  freshness: { max_age_days: positive integer } | null,
  source?: { search_url: string }, account?: Account
}
Success = {
  results: {
    url: HTTP(S) URL string, title: string, date: Date,
    trust: number in [0, 1], why: string (≤300 characters)
  }[] (0–10, best first)
}

POST /inspect
Request = {
  contract: "agent-search/1", url: string, query: string, account?: Account
}
Success = {
  outline: {
    slice_id: string (1–200 characters), kind: Kind,
    title: string, tokens: nonnegative integer
  }[] (≤200),
  warnings: Warning[]
}

POST /open
Request = {
  contract: "agent-search/1", url: string, slice_id: string, account?: Account
}
Success = {
  slice_id: string (echo requested ID), kind: Kind, content: string,
  date: Date, warnings: Warning[]
}
```

Every endpoint may return `Error` instead of success. Warnings may be empty. The query guides ranking in find and outline selection in inspect. Role and freshness are retrieval inputs and can each be null. Inspect returns addressable slices for the supplied URL. Open takes that URL and the ID issued by inspect. It has no documented query, source URL response field or input token budget. Maintain provenance internally and through the requested URL.

`source.search_url` is the optional benchmark test-site search endpoint. Test sites use `<site>-<token>.sites.hack.produck.dev`. Use the exact supplied URLs. `account` holds site-specific credentials. Use it only for the test site it was provided for, and keep it out of logs and responses. No engine-facing bearer header is shown in the runner. The runner uses a private bearer key for service calls after creating or resuming a scored run.

| Limit | Documented value |
| --- | --- |
| Find and inspect bodies | 65,536 bytes each |
| Open body | 262,144 bytes |
| Standard engine call | 20 s |
| Designated large sources | 60 s |
| Local smoke call | 20 s per endpoint, confirmed in runner |
| Runner startup | Up to 30 s for loopback readiness |

The scored runner uses per-call `timeoutMs` and the smaller of server-supplied `maxBytes` and the endpoint cap. It checks the streamed body size before parsing JSON. A wire cap and an evidence citation budget are separate constraints.

## Runner and approval

Use Bash and Node.js 22+. Download the official script and keep its contents unchanged. Start a trusted foreground server on 127.0.0.1, on the same port given to the script. The independent Cedar Ferry fixture is used for the local smoke check.

```bash
uv sync --locked --python 3.12
curl -fL https://hack.produck.dev/flame/run-benchmark.sh -o /tmp/lazer-run-benchmark.sh
MODE=check PORT=8787 QUERY='Cedar Ferry Saturday departure' \
  ENGINE_CMD='uv run --no-sync python -m tests.fixture_site' bash /tmp/lazer-run-benchmark.sh
```

Check mode defaults to local operation and checks the first URL and slice, ID echo, content type at the field level and warning arrays. It does not exercise the full schema, ranking or evidence correctness. Run strict local tests as well. The runner uses Bash `/dev/tcp`. It passed with Bash 3.2 and Node 24.13.0 on macOS under loopback network permission.

Scored commands below are reference only. Each scored attempt requires explicit user approval, including the final. Use actual authorized identity fields and keep handles and result links private.

```bash
MODE=practice NAME='<participant>' TEAM_NAME='<team>' EMAIL='<contact>' ENGINE_NAME='<engine>' bash run-benchmark.sh
MODE=final NAME='<participant>' TEAM_NAME='<team>' EMAIL='<contact>' ENGINE_NAME='<engine>' bash run-benchmark.sh
MODE=practice RESUME='<private id.key>' bash run-benchmark.sh
```

Resume with the original mode and engine settings. The script creates a run at `POST https://bench.hack.produck.dev/v1/runs` with event `flame`, exchanges steps with the service, dispatches its calls locally and polls for graded or void status. A successful grade prints the solved count. The guide allows 50 non-void practice runs and one non-void final shared by the same team name and IP. Finals open Dec 26 at 12:30 UTC / 18:00 IST. Service limits are 3 creation attempts per minute and 10 per hour per IP, and 2,400 step requests per minute per run. The script honors rate-limit responses for steps. The separate web portal also creates a benchmark run, so no form is needed when using the runner. Project hand-in is separate and calls for a public repo, a demo of at most three minutes and a short write-up including Produck usage. Deployment is optional. [Submission checklist](https://hack.produck.dev/flame/benchmark/#submission)

## Practice distribution and ranking

The guide lists 55 practice prompts. Public blocker labels and per-blocker totals below are from the official [display metadata](https://bench.hack.produck.dev/shared.js) and [JSON snapshot](https://bench.hack.produck.dev/v1/leaderboard/flame) updated 2026-12-26 12:40 UTC. Final scores were unrevealed at capture time.

| # | Official blocker | Observed practice tasks |
| --- | --- | ---: |
| 1 | The whole page comes back | 15 |
| 2 | The link doesn't back the claim | 9 |
| 3 | Pages can give orders | 2 |
| 4 | Locked pages look empty | 1 |
| 5 | Old pages win | 6 |
| 6 | Spam looks like an answer | 1 |
| 7 | Charts and tables get lost | 8 |
| 8 | Every lookup takes the slow road | Not listed in tally |
| 9 | Everyone gets the same results | 4 |
| 10 | One answer needs many pages | 9 |
| | Total | 55 |

The board identifies ranking by tasks solved and publishes rank, ties, solved count and median tokens. Ranked practice rows were ordered by solved count. Among adjacent equal-solved ranked rows with non-null token medians, 13 of 33 had the earlier row using more tokens. Treat token efficiency as a measured objective and leave the official tiebreak formula unresolved. The snapshot showed Tiffin 44/55 at 1,184 median tokens, Horsepower 42/55 at 1,243, CruxSearch 41/55 at 757, and Shoelace 0/55 with no median. These are board observations, not results for this project.

## Failure classification

- Runner reports `timeout`, `unreachable`, `too_large` and `invalid_json`. It identifies redirects locally and translates them to `unreachable` for the scored service.
- Classify engine failures by first broken stage: source absent, wrong source ranking, inaccessible source, dynamic content absent, malformed document, relevant span omitted, wrong slice, evidence truncated, wrong entity/date/unit association, inadequate citation, security violation, timeout or contract mismatch.
- The user reports the previous engine missed required facts in 49 of 55 cases, exceeded citation size in 3 and had one each for unacceptable source, wrong ranking and prohibited content. The board corroborates the total score. The breakdown is user-reported.

## Open items

- Obtain an official search request/response example for `source.search_url` before locking its adapter. The refreshed public guide documents the field and host pattern only. The runner forwards the service-supplied engine body, and local check mode does not send the field. The reviewed public materials give no method, request parameters, response fields or sample exchange for the search endpoint. The default app returns `unsupported` for scoped discovery before any network call. An injected adapter can receive the exact URL once the exchange is verified. Confirm permitted external providers by scenario before enabling any.
- Confirm the sign-in form or cookie delivery conventions and their exact scope. The public guide describes the account fields, credential scope and warnings. It gives no site-specific login protocol.
- Confirm the tokenizer, token aggregation, evidence citation cap, scoring gates, precise ranking tiebreaks, final task count/mix and final close time. Do not infer these from practice results or the transport caps.
- Confirm the expected date for each response, error HTTP statuses and behavior for extra fields and malformed input where the guide is silent. The local adapter can document its own conservative choices without presenting them as official.
- The project hand-in destination was pending in the guide. The reachable portal describes benchmark runs. Check team materials for the hand-in destination and exact submission deadline.


## Phase 1 adapter choices

The app requires JSON with documented fields and rejects extra fields and null values for optional object fields that are present. It emits the documented error object with locally chosen HTTP statuses, including 403 for blocked destinations, 404 for unknown slices, 422 for invalid JSON or fields, 501 for an unconfigured source exchange and 504 for a deadline. An account on inspect produces a `login_required` warning and empty outline. Find and open fail closed on account-bearing requests. These status and fallback choices are local behavior.

The engine enforces an 18-second request deadline for all calls, 32 KiB request bodies, 2 MiB fetched documents, at most 16 issued outline entries and 4 KiB of source text per slice. Response JSON is checked against the official byte caps after serialization. A local 4 KiB slice cap makes no claim about grader citation limits. Neutral trust (0.5) records the absence of a calibrated source trust model. Find dates are configured source metadata or null. Open dates are extracted publication metadata or null.


## Phase 2 evidence behavior

The endpoint schemas and destination policy continue to apply. Phase 2 adds structured HTML and PDF evidence. The local fetch cap is 2 MiB for HTML and text or 8 MiB for PDF. An opened PDF slice places its one-based page number in the existing `content` field. The request URL and echoed slice ID continue to stand for that exact registered evidence.

`ScopedDiscoveryProvider` still receives the exact supplied search URL through the dedicated adapter hook. A Phase 2 recheck of the live guide again found only the optional field and its purpose, with no exchange example. The default application returns the same structured `unsupported` error until an organizer supplies the search exchange. Public search candidates in [RESEARCH.md](RESEARCH.md) are a separate approval decision and do not establish permission for scoped benchmark requests.


## Phase 3 discovery and readiness

The public guide and official runner were refreshed. The runner hash is unchanged, and the public material still does not specify the method, arguments, authentication or result shape for `source.search_url`. No test-site endpoints were probed. The injected `ScopedDiscoveryProvider` remains the extension point and receives the supplied URL verbatim. An unconfigured scoped request returns `unsupported` before any public search. The public search adapters implement only their own documented protocol.

A first scored practice requires the organizer's scoped-search exchange or explicit organizer authorization for another discovery mechanism, a non-scored end-to-end test of that authorized configuration, and user approval. Independent public discovery and `MODE=check` validate different paths. Neither verifies calls issued by the scored service.

Diagnostic logs correlate via `X-Request-ID` and report source and provider failures, empty or partial parsing, weak evidence/ranking, missing slices and response size. The engine cannot identify an incorrect result without references from a labeled run. Compare candidate rankings and signals with an approved practice report once one exists. No diagnosis sends benchmark content outside the configured scope.

## Readiness sprint and first practice command

The public guide and runner were re-read. The runner hash remains `5bf5f8fd7e2edb127a944a6e6db51afa4cf689e4e47990a61598f1708cea298c`. The live guide again describes only the optional field and its purpose. No authorized organizer exchange was available and no test-site URL was probed. Mwmbl is a public-web baseline, not authorization for benchmark egress.

The runner's known individual call failure enums can be tallied with `python -m app.diagnostics` using trusted engine log records or JSON lines containing documented outcomes. The tool ignores private runner output lines and emits aggregate categories only. Review authoritative-source acceptance and exact evidence against a private approved grader report. Its scored report schema has not been verified, and the tool does not claim to parse it.

Use this invocation **only after explicit scored-run approval** and an authorized engine configuration has been verified. `FLAME_ENGINE_CMD` is the foreground launch command for that configuration and must bind 127.0.0.1:8787. Note that the official guide was re-checked on 2026-12-26 and still documents only the `source.search_url` field description with no method, parameters, or response schema; the engine handles unconfigured scoped requests cleanly with HTTP 501 `unsupported`. For an approved Exa-backed diagnostic practice run (subject to event rules and after setting `EXA_API_KEY`), `FLAME_ENGINE_CMD` is:

```text
LAZER_DISCOVERY=exa LAZER_EXA_TYPE=lite uv run --no-sync uvicorn app.main:from_environment --factory --host 127.0.0.1 --port 8787 --no-access-log
```

```bash
curl -fL https://hack.produck.dev/flame/run-benchmark.sh -o /tmp/lazer-run-benchmark.sh
umask 077
practice_log=$(mktemp /tmp/lazer-flame-practice.XXXXXX)
MODE=practice PORT=8787 BENCHMARK_URL=https://bench.hack.produck.dev \
  NAME="${FLAME_NAME:?set approved participant name}" \
  TEAM_NAME="${FLAME_TEAM_NAME:?set approved team name}" \
  EMAIL="${FLAME_EMAIL:?set approved contact email}" ENGINE_NAME=Lazer \
  ENGINE_CMD="${FLAME_ENGINE_CMD:?set verified benchmark engine command}" \
  bash /tmp/lazer-run-benchmark.sh >"$practice_log" 2>&1
```

Keep the raw log private. The runner can print the private result URL and resume handle. For aggregate engine diagnostic counts, use `uv run --no-sync python -m app.diagnostics < "$practice_log"`. Neither this command nor the local smoke check reports a scored outcome.

**Run #1 recorded (2026-12-26):** `1 / 55` solved, Rank `105 / 128` (snapshot `16:03:04Z`), `medianTokens: 2,739` (`52` `missing_fact`, `1` `wrong_source`, `1` `wrong_order`; `0` runner transport/contract errors). Post-recovery improvements are verified locally (`53 passed`, `MODE=check` passed). Wait for explicit user approval before running practice attempt #2.
