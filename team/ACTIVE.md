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

## cxal-three-roles-01 — Guaranteed three-role selection and volunteer Fill
- Owner and branch — @cxal-dev • cxal-dev/cxal-three-roles-01
- Status and last update — In progress • 2026-12-17 • Local pilot review
- Scope — Three ordered preferences, top-two overall MMR, Open Queue and waitlist coverage, captain picks and assignments, voluntary one-game Fill incentive. Expected changes in bot.py, database.py, queue and draft recovery, signup, website, profile views, tests and docs.
- Handoff — Coordinate wallet and result hooks with cxal-coin-predictions-01 and preserve substitution and draft recovery work. Board claim only. Implementation pending review.
