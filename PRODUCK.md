# Produck workflow record

## Verified public event process

The event instructs teams to sign in with GitHub, form the team in the dashboard, install and pair Produck in their existing Claude Code or Codex harness, then invoke `/draw-theme` for the shared brief. It identifies `/find-workflow` for discovery and `produck check` for verifying runs. Judging considers build trace and replay versus cold-run pass rate, turns and time. Network reuse and later workflow use are bonus criteria. [Event instructions](https://hack.produck.dev/flame/), [Flame account entry](https://agentic.tryproduck.com/hackathon/flame)

The account entry reached a GitHub sign-in page. Exact event-specific install and pairing commands remain unverified past that point. The public Produck skills repository documents a Codex plugin marketplace for feedback and skills. The public repository alone does not establish availability of the Flame workflow commands. Use the event team setup or a user-provided official pairing guide to verify those commands. [Produck skills repository](https://github.com/tryproduck/produck-skills)

## Actual status

| Item | Observed state |
| --- | --- |
| Installation | No `produck` executable found on PATH, no matching path in checked Codex plugin/skill directories and no directory plugin result. An event-specific installation elsewhere is unverified. |
| Team pairing | Unverified. No account sign-in or pairing performed in Phase 0. |
| Workflow discovery | Public capabilities include scraping, structured extraction and E2E checks. Team catalog, replay IDs and support for the target workflow categories were not inspected. |
| Workflows used / check results | None. |
| Reusable workflows captured | None. |
| Development improvement | Unmeasured. |
| Submission evidence | Pending a verified paired session and actual checks. |

## Proposed use after pairing is verified

| Development need | Candidate workflow search | Record |
| --- | --- | --- |
| HTML acquisition / extraction | Scraping, pagination, structured extraction | Workflow ID/version, precise test it helped, command outcome |
| Ranking and regression | Search implementation, end-to-end testing | Baseline and replay pass rate, wall time, turns |
| Security and performance | Defensive regression checks, profiling | Independent verification, false positives, before/after stage timing |

Compare a cold and replay run on comparable synthetic work units with identical acceptance criteria and record the harness, version and environment. Store sanitized check summaries and workflow IDs for the write-up. Keep tokens, contact details, private trace URLs and protected fixture data out of the repository. Review reporting behavior and team permission before capturing or sharing externally.


## Phase 1 availability check

The directory search again returned no Produck plugin, and no `produck` executable was found on the active shell PATH. Team pairing remained unverified, so there was no available workflow replay or `produck check` to verify. The Phase 1 tests and official smoke output are engine evidence. Produck-specific submission evidence remains pending a paired session.


## Phase 3 availability check

No `produck` executable was found on the active shell PATH. The scope of the open-index tests was ordinary public search and local fixture execution. No paired workflow or Produck build-trace verification was available for this phase.

## Phase 7 availability check

Rechecked `which produck` on 2026-12-26: `produck` is still not installed on the active shell PATH. No paired workflow or replay could be invoked; verification used local pytest suites, live public probes, and the official `MODE=check` runner.
