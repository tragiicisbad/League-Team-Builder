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

## cxal-draft-ui-01 - Simplify Captains Draft controls
- Owner and branch - @cxal-dev / cxal-dev/cxal-draft-ui-01
- Status and last update - In progress / 2026-12-17
- Scope - Simplify the shared draft card and private picker in bot.py and draft_roles.py, with UI tests.
- Handoff - Local preview for review. Keep pairing, Fill and role locks unchanged.

## cxal-role-streaks-01 - Independent role streak bonuses
- Owner and branch - @cxal-dev / cxal-dev/cxal-role-streaks-01
- Status and last update - In progress / 2026-12-17
- Scope - database.py settlement and rollover, bot.py rollback_player_match_update only, rating tests and season docs.
- Handoff - Preserve overall records, separate Captain and Mayram ratings, draft UI and coin work.
