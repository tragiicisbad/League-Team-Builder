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

## cxal-draft-ranks-01 — Captains Draft player rows
- Owner and branch — @cxal-dev • cxal-draft-ranks-01
- Status and last update — In progress • 2026-12-15
- Scope — bot.py CaptainDraftView, draft_ranks.py and tests. Bold captain names, plain PCL rank and linked Solo/Duo rank from approved profiles. No approval workflow edits.
- Handoff — Prepare review branch and verify fallback behavior.

## 70xrightt-opgg-submissions-01 — Collect OP.GG submissions from verified players
- Owner and branch — @70xrightt • 70xrightt-opgg-submissions-01
- Status and last update — In review • 2026-12-14
- Scope — Opt-in Discord submission panel, staff review, public-account approval, role reconciliation, and setup documentation.
- Handoff — 180 Python tests, isolated PostgreSQL concurrency and migration checks, frontend regression, compilation and diff validation passed. Isolated Discord acceptance is pending.
