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

## 70xrightt-queue-buttons-01-history — Post-match routing and launcher
- Owner and branch — @70xrightt • 70xrightt-queue-buttons-01-history
- Status and last update — In progress • 2026-12-15
- Scope — Match-history result routing, post-match launcher, dashboard result links and tests. Continues the post-match scope of 70xrightt-queue-buttons-01 from #106.
- Handoff — Draft and button-only readiness are landing separately. Integrate only the post-match changes on refreshed main, keeping the draft controls and readiness fixes. Do not publish the local comparison base.

## 70xrightt-match-card-01 — Unified match history card
- Owner and branch — @70xrightt • 70xrightt-match-card-01
- Status and last update — In progress • 2026-12-15
- Scope — Dedicated match_history_ui.py single-container rendering, tests and documentation. Only wire into match_posts.render and bot.py history presentation after the history routing work lands.
- Handoff — 70xrightt-queue-buttons-01-history retains routing, repair, delivery and launcher ownership. Keep its marker and controller contract. No shared panel redesign.

## cxal-queue-ranks-01 — Linked Solo/Duo ranks for signup and Match Ready
- Owner and branch — @cxal-dev • cxal-queue-ranks-01
- Status and last update — In progress • 2026-12-15
- Scope — bot.py signup and Match Ready player rows, queue_ranks.py and tests. Excludes match history, results, routing, launcher and balance logic.
- Handoff — Verify approved links, fallbacks and size limits before review.
