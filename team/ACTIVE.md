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

## 70xrightt-captains-01 — Alternating Captains Draft picks
- Owner and branch — @70xrightt • 70xrightt-captains-01
- Status and last update — In review • 2026-12-13
- Scope — Alternate single picks in the Captains Draft flow in `bot.py`, preserve existing draft recovery, and extend `tests/test_captains.py`.
- Handoff — [PR #1](https://github.com/tragiicisbad/League-Team-Builder/pull/1) is ready for teammate review. All 59 Python tests and the frontend regression check passed.

## 70xrightt-captains-02 — Random priority and side selection
- Owner and branch — @70xrightt • 70xrightt-captains-02
- Status and last update — In review • 2026-12-13
- Scope — Add a random priority draw and side selection to `CaptainDraftView` in `bot.py` and extend `tests/test_captains.py`.
- Handoff — [PR #2](https://github.com/tragiicisbad/League-Team-Builder/pull/2) is stacked on [PR #1](https://github.com/tragiicisbad/League-Team-Builder/pull/1). Review PR #1 first, then retarget PR #2 to main after PR #1 merges. All 63 Python tests and the frontend check passed. Live Discord steps are in PR #2.
