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

## cxal-two-games-01 — Two independent games and voice lobbies
- Owner and branch — @cxal-dev • cxal-dev/cxal-two-games-01
- Status and last update — In progress • 2026-12-15
- Scope — bot.py, queue and match state, history, result routing, staff controls, voice modules, command catalog, website/index.html and website/static/profile.js queue controls, tests and docs.
- Handoff — Verify separate rosters, result order, restart, recovery and cleanup.


## cxal-auction-01 — PCL-87b7d95b live captain auction
- Owner and branch — @cxal-dev • cxal-dev/cxal-auction-01
- Status and last update — In progress • 2026-12-15
- Scope — captain_auction.py, draft_recovery.py, narrow bot.py draft and result hooks, tests and docs. Leave parallel game routing, voice and queue ownership to cxal-two-games-01.
- Handoff — Default off. Recheck parallel match integration before rollout.
