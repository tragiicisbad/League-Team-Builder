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

## 70xrightt-onboarding-return-01 — Returning player recognition and staff reverification
- Owner and branch — @70xrightt • 70xrightt-onboarding-return-01
- Status and last update — In progress • 2026-12-15
- Scope — Track guild membership cycles and gate active participation until staff approval. Preserve live registration, account links and history. Require rank reassessment at 90 days, manual review for uncertain absences or prior discipline, and explicit moderation checks where history is unavailable.
- Files — membership.py, database.py, bot.py, returning-player module, native ticket and verification modules, signup_sandbox.py, active leaderboard queries, tests, native ticket and Railway documentation, team board.
- Handoff — Reuse the private ticket, rating review, role synchronization, activity and five-minute completion workflows. Test migration, eligibility, recovery and repeat returns with simulated Discord and disposable PostgreSQL. No implementation merge or deployment without approval.

## 70xrightt-stats-relationships-01 — Player synergy and rivalries
- Owner and branch — @70xrightt • 70xrightt-stats-relationships-01
- Status and last update — In progress • 2026-12-15
- Scope — Read-only PCL 5v5 pair analytics, profile navigation and Discord commands. Limit bot.py to profile and command wiring and passing IDs at save_match. Reserve only match schema, save_match and season_match_history copy in database.py for additive ID and role storage. Use player_analytics.py, new relationship modules, tests, docs and board. No eligibility, verification or ticket edits.
- Handoff — Check ID coverage, duplicate records, privacy, season rollover and performance against disposable PostgreSQL. Preserve returning-player ownership of participation gates.
