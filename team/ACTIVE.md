# Active work

One heading per claim. Copy the template below outside the code block. Keep your entry here through review. An empty list means no claims are recorded.

```md
## task-id — Short title
- Owner and branch — @username • branch-name
- Status and last update — In progress / Blocked / In review • YYYY-MM-DD
- Scope — Expected behavior and files or functions being edited
- Handoff — Next step, blocker or PR link
```

## Claims

## 70xrightt-devhub-sync-acceptance-01 — Verify independent development reporting
- Owner and branch — @70xrightt • 70xrightt-devhub-sync-acceptance-01
- Status and last update — In progress • 2026-12-16
- Scope — Private DevHub Site, isolated GitHub ingestion, sync health, tests and team/devhub docs. No bot changes.
- Handoff — PR #131 follow-up. Owner setup and three independent sessions required for live acceptance.

## cxal-coin-predictions-01 — PCL Coin balances and matched predictions
- Owner and branch — @cxal-dev · cxal-dev/cxal-coin-predictions-01
- Status and last update — In progress · 2026-12-16
- Scope — PCL-87b7d95b. Captain wallet views in Discord and web profiles and standings, isolated prediction module, match card and result hooks, tests and docs.
- Handoff — Preserve queue recovery, rematches, bid rewards and archived standings. Reconcile shared hooks with 70xrightt and Season 1 before integration. No production operations.

## 70xrightt-ticket-sync-02 — New signup rating sync
- Owner and branch — @70xrightt • 70xrightt-ticket-sync-02
- Status and last update — In progress • 2026-12-17
- Scope — Rating application, rank role sync, ticket retry and focused regression tests.
- Handoff — Diagnose post-save failures and preserve pending writes.

## 70xrightt-acceptance-review-02 — Record owner acceptance of merged work
- Owner and branch — @70xrightt • 70xrightt-acceptance-review-02
- Status and last update — In progress • 2026-12-19
- Scope — Team roadmap and changelog only. Preserve other owners and unmerged work.
- Handoff — Retain links to the original acceptance checks.

## 70xrightt-queue-ping-01 — First queue opening role ping
- Owner and branch — @70xrightt • 70xrightt-queue-ping-01
- Status and last update — In progress • 2026-12-19
- Scope — bot.py initial signup announcement and focused tests. Emerald and Below mentions Chuds, other openings mention Verified.
- Handoff — Check refresh and recovery do not repeat the ping.


## 70xrightt-match-result-vote-01 — Participant match result confirmation
- Owner and branch — @70xrightt • 70xrightt-match-result-vote-01
- Status and last update — Blocked pending claim landing and shared hook coordination • 2026-12-22
- Scope — Seven distinct roster participants must agree on Blue or Red in the existing match-history result card; persistent per-match votes, vote changes, staff immediate confirmation, restart recovery and duplicate-safe result invocation. Reuse scoring, settlement and voice cleanup unchanged. Add focused tests and docs; no changes to prediction settlement or queue signup pings.
- Handoff — Coordinate shared match card and result-hook boundaries with the prediction owner before overlapping edits. Land board-only claim first. Full suite and isolated PostgreSQL required; Discord acceptance owner-run.
