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

## 70xrightt-ticket-sync-02 — New signup rating sync
- Owner and branch — @70xrightt • 70xrightt-ticket-sync-02
- Status and last update — In progress • 2026-12-17
- Scope — Rating application, rank role sync, ticket retry and focused regression tests.
- Handoff — Diagnose post-save failures and preserve pending writes.

## 70xrightt-return-verify-01 — High priority returning player verification
- Owner and branch — @70xrightt • 70xrightt-return-verify-01 • Codex return session
- Status and last update — In progress • 2026-12-18
- Scope — Return controls and repair, returning.py, return_state.py, return-only ticket and role adapters, tests and handoff. Leave signup rating writer and signup retry to ticket-sync-02.
- Handoff — Verify role reconciliation before completion, track live acceptance separately.

## cxal-draft-room-01 - Optional website Captains Draft
- Owner and branch - @cxal-dev / cxal-dev/cxal-draft-room-01
- Status and last update - In progress / 2026-12-18
- Scope - PCL-5a6e69aa. Captain draft actions in bot.py and draft_roles.py, riot_integration.py, web draft API, website assets, tests and docs.
- Handoff - Keep one Discord draft and captain-only actions. Keep plans browser-local.
