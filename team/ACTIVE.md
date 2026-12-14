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

## 70xrightt-captains-03 — Select the two lowest-rated captains
- Owner and branch — @70xrightt • 70xrightt-captains-03
- Status and last update — In progress • 2026-12-13
- Scope — In `bot.py` and `tests/test_captains.py`, select captains by stored overall PCL rating, keep random tie order fixed, pause for invalid ratings with staff retry, and promote the next eligible player after a staff excuse before the priority draw.
- Handoff — Preserve alternating picks, random priority and side selection from PRs #1 and #2. Verify the full regression suite and open a PR for teammate review. The previously reported local patch was not found in this workspace.
