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

## 70xrightt-staff-dashboard-01 — Private interactive staff dashboard
- Owner and branch — @70xrightt • 70xrightt-staff-dashboard-01
- Status and last update — In progress • 2026-12-15
- Scope — Persistent private overview, queue and match controls, player and ticket services, OP.GG, moderation, activity reporting (including 70xrightt-tickets-metrics-01), diagnostics, settings and optional integration hooks. Dedicated staff_dashboard modules, tests and docs. Limit bot.py to dashboard registration, explicit service hooks and necessary guards.
- Handoff — Dashboard owns its own PostgreSQL setup and ready listener. Leave database.py, relationship_discord.py, achievements, profile navigation and their startup wiring to 70xrightt-achievements-01. Optional integration via bot.staff_dashboard_achievements. No production publication, implementation merge or deployment without approval.

## 70xrightt-seasonal-titles-01 — Exclusive Seasonal Titles and Hall of Fame
- Owner and branch — @70xrightt • 70xrightt-seasonal-titles-01
- Status and last update — In progress • 2026-12-15
- Scope — Retire PR #68 runtime and capture triggers, replace profiles, standings, rollover, storage, tests and guides. Limit bot.py to title wiring, profile and season workflows.
- Handoff — Preserve staff dashboard files. Optional integration moves to bot.staff_dashboard_seasonal_titles. No live rollover, backfill or deployment.
