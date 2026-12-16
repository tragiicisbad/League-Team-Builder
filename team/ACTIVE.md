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

## 70xrightt-queue-stability-01 — Queue interaction and recovery incident
- Owner and branch — @70xrightt • 70xrightt-queue-stability-01
- Status and last update — In progress • 2026-12-16
- Scope — Queue, ready checks, captain controls, recovery snapshots and Staff Dashboard. Independent of paused rematch work.
- Handoff — Preserve existing series worktree. No production resets, restarts or game operations.

## 70xrightt-rematch-01 — Instant rematches and series (PCL-1a79810d)
- Owner and branch — @70xrightt • 70xrightt-rematch-01
- Status and last update — Paused for 70xrightt-queue-stability-01 • 2026-12-16
- Scope — Match history, ready checks, queue lifecycle, series storage, captain rewards, staff controls, tests and docs.
- Handoff — Preserve independent web and DevHub work. Isolated Discord acceptance required.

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
