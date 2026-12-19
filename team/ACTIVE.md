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


## 70xrightt-pcl-live-01 — PCL Live streaming and match perspectives
- Owner and branch — @70xrightt • 70xrightt-pcl-live-01
- Status and last update — In progress • 2026-12-19
- Scope — Twitch opt-in, polling, role and voice notices, read-only match POVs, website homepage and /live. New twitch_client.py, pcl_live*.py, live_matches.py, bot.py and riot_integration.py wiring, website/index.html and static app/live/live-link JS and CSS, tests and documentation.
- Handoff — Keep prediction cards, result hooks, rating sync and standings untouched. Disabled until configured. Live acceptance pending.

## 70xrightt-opgg-sunset-01 — End Missing OP.GG grace period
- Owner and branch — @70xrightt • 70xrightt-opgg-sunset-01
- Status and last update — In progress • 2026-12-19
- Scope — Retire legacy intake, migrate role holders to returning review, preserve history. opgg_submissions.py, returning.py, ticketing.py, command metadata, onboarding hooks, tests and docs.
- Handoff — Separate from Twitch wiring and rating sync. Discord acceptance pending.

## 70xrightt-baseline-repair-01 — Repair staff undo and test queue regressions
- Owner and branch — @70xrightt • 70xrightt-baseline-repair-01
- Status and last update — In progress • 2026-12-19
- Scope — staff_audit.py role undo, bot.py synthetic test roster, PostgreSQL match, rematch, audit and voice coverage.
- Handoff — Separate prerequisite to #211. No Twitch, rating sync or production matchmaking changes.
- Testing — PR #212. Also addressing repeat cold staff metrics timeouts in staff_dashboard_analytics.py on both test runs.
