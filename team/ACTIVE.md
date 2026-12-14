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

## john-tickets-20 — Handle unknown Discord channel types
- Owner and branch — @tragiicisbad • codex/john-tickets-20
- Status and last update — In progress • 2026-12-14
- Scope — Marker lookup in ticketing.py and signup_sandbox.py, tests/test_channel_lookup.py
- Handoff — Verify both paths and Railway startup. Leave PR #9 files untouched apart from shared board updates.

## 70xrightt-profile-opgg-01 — Show staff-approved OP.GG links in profiles
- Owner and branch — @70xrightt • 70xrightt-profile-opgg-01
- Status and last update — In review • 2026-12-13
- Scope — Store one staff-approved public OP.GG link per player independently of ticket evidence. Add a link to `!profile` and an authorized management control to `!edit`.
- Handoff — @70xrightt finished for the night. [PR #9](https://github.com/tragiicisbad/League-Team-Builder/pull/9) remains open for review. Sync with `main` and reconcile `team/ACTIVE.md` and `team/CHANGELOG.md`, preserving merged entries and unrelated claims. The branch previously passed 101 Python tests and frontend, compilation, and diff checks. Rerun them after syncing and complete isolated Discord and native PostgreSQL verification before merging.
