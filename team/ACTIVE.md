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

## 70xrightt-tickets-02 — OP.GG intake, activity logs and departure cleanup
- Owner and branch — @70xrightt • 70xrightt-tickets-02
- Status and last update — In review • 2026-12-13
- Scope — Extend native ticket intake, logging and recovery, and filter active leaderboards by configured guild membership. Preserve player records and ratings.
- Handoff — [PR #5](https://github.com/tragiicisbad/League-Team-Builder/pull/5) is stacked on PR #4, which depends on PR #3. All 87 Python tests and the frontend regression check passed. Live Discord and native PostgreSQL verification remain pending in an isolated pilot.

## 70xrightt-signup-01 — Shared Discord signup and safe registration
- Owner and branch — @70xrightt • 70xrightt-signup-01
- Status and last update — In review • 2026-12-13
- Scope — Share the Discord signup launcher, bind its controls to the player, and protect signup writes in `bot.py` and `database.py` with focused tests.
- Handoff — [PR #3](https://github.com/tragiicisbad/League-Team-Builder/pull/3) is ready for teammate review. All 66 Python tests and the frontend regression check passed. Live PostgreSQL and Discord checks remain pending.

## 70xrightt-tickets-01 — Native Discord signup tickets
- Owner and branch — @70xrightt • 70xrightt-tickets-01
- Status and last update — In review • 2026-12-13
- Scope — Add private signup tickets, persistence, transcripts, and the shared signup control. Touch `ticketing.py`, `bot.py`, database setup, focused tests, and ticket configuration documentation.
- Handoff — [PR #4](https://github.com/tragiicisbad/League-Team-Builder/pull/4) is stacked on [PR #3](https://github.com/tragiicisbad/League-Team-Builder/pull/3). Review signup first. All 74 Python tests and frontend checks passed. Keep Tickety enabled during isolated Discord and PostgreSQL testing.
