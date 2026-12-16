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

## cxal-web-season-one-01 - Season 1 website standings
- Owner and branch - @cxal-dev / cxal-dev/cxal-web-season-one-01
- Status and last update - In progress, 2026-12-16
- Scope - PCL-5a6e69aa. Verified website leaderboard, archived overall and lane stats, charts, website_standings.py, website files and tests. Read only.
- Handoff - Stack on #173. Keep current season default and verify archive availability after deployment.
