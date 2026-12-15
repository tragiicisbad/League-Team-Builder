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

## 70xrightt-staff-audit-01 — Staff Activity & Audit Center
- Owner and branch — @70xrightt • 70xrightt-staff-audit-01
- Status and last update — In progress • 2026-12-15
- Scope — Independent staff_audit modules, Activity/Action Log and contextual routes, bot.py player editor and operation logging only, tests and docs.
- Handoff — Preseason retains season controls, receipts, startup and database.py. Audit owns its schema through dashboard storage. Seasonal writers may call staff_audit.season_event(db, guild, actor, reference, action, outcome) and open service.routes["Season activity"](page, interaction). No seasonal writes by audit.
