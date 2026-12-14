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

## 70xrightt-profile-opgg-01 — Show staff-approved OP.GG links in profiles
- Owner and branch — @70xrightt • 70xrightt-profile-opgg-01
- Status and last update — In review • 2026-12-13
- Scope — Store one staff-approved public OP.GG link per player independently of ticket evidence. Add a link to `!profile` and an authorized management control to `!edit`.
- Handoff — Review [PR #9](https://github.com/tragiicisbad/League-Team-Builder/pull/9). Isolated Discord and native PostgreSQL verification remain pending.

## 70xrightt-testsignup-01 — Administrator test signup sandbox
- Owner and branch — @70xrightt • 70xrightt-testsignup-01
- Status and last update — In review • 2026-12-13
- Scope — Add isolated test session storage and Discord controls. Reuse signup and peak-rank UI through sandbox-specific entry points in bot.py and ticketing.py. PR #9 owns profile and account management; sandbox evidence does not touch those paths.
- Handoff — Review [PR #11](https://github.com/tragiicisbad/League-Team-Builder/pull/11). Isolated PostgreSQL passed. Live Discord verification remains pending.
