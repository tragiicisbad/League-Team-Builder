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

## cxal-game-numbers-01 — Persistent game numbers
- Owner and branch — @cxal-dev • cxal-dev/cxal-game-numbers-01
- Status and last update — In progress • 2026-12-15
- Scope — bot.py, voice_access.py, voice_controls.py, staff dashboard, tests and docs.
- Handoff — Verify unique numbers across restarts and parallel games.

## 70xrightt-devhub-sync-acceptance-01 — Verify independent development reporting
- Owner and branch — @70xrightt • 70xrightt-devhub-sync-acceptance-01
- Status and last update — In progress • 2026-12-16
- Scope — Private DevHub Site, isolated GitHub ingestion, sync health, tests and team/devhub docs. No bot changes.
- Handoff — PR #131 follow-up. Owner setup and three independent sessions required for live acceptance.

## cxal-captain-mmr-01 — Captain ratings and records
- Owner and branch — @cxal-dev · cxal-dev/cxal-captain-mmr-01
- Status and last update — In progress · 2026-12-16
- Scope — Independent captain results, Discord standings and profiles, website leaderboard and profiles, Season 2 reconciliation, tests and docs. bot.py, database.py, captain_standings.py, interactive_board.py, profile_card.py, season standings, website*.py, website/. Preserve separate voice and rank-row work.
- Handoff — PCL-6ad2cc86. Verify historical evidence, rollback and season boundaries before release. No matchmaking changes.

## cxal-web-emblems-01 — League emblems, preferred lanes and linked Solo/Duo ranks
- Owner and branch — @cxal-dev • cxal-dev/cxal-web-emblems-01
- Status and last update — In progress • 2026-12-16
- Scope — PCL-5a6e69aa. Website standings rows, static rank assets, read-only preferred roles and approved OP.GG snapshots, tests and docs.
- Handoff — Stack the website PR on this claim during active play. Check desktop and phone before merging.
