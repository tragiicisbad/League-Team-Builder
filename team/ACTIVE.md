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

## 70xrightt-onboarding-preview-01 — Adjustable private peak preview
- Owner and branch — @70xrightt • 70xrightt-onboarding-apply-01
- Status and last update — In progress • 2026-12-14
- Scope — ticketing.py, pcl_ratings.py, signup_sandbox.py and tests for evidence, preferences and lane overrides.
- Handoff — Published board PR by exception. Code depends on #9. Coordinate overlapping edits here.

## 70xrightt-onboarding-apply-01 — Staff Apply & Verify
- Owner and branch — @70xrightt • 70xrightt-onboarding-apply-01
- Status and last update — In progress • 2026-12-14
- Scope — Shared guarded writes, retries, ticket checklist, activity, sandbox, database.py, bot.py, tests and ticket documentation.
- Handoff — Published board PR by exception. Code depends on #9. Coordinate overlapping edits here.

## 70xrightt-edit-peak-01 — Peak Rank in !edit
- Owner and branch — @70xrightt • 70xrightt-onboarding-apply-01
- Status and last update — In progress • 2026-12-14
- Scope — EditRatingsView, player display and shared verification in bot.py plus tests. Preserve #9 profile management.
- Handoff — Published board PR by exception. Code depends on #9. Coordinate overlapping edits here.

## 70xrightt-profile-opgg-01 — Show staff-approved OP.GG links in profiles
- Owner and branch — @70xrightt • 70xrightt-profile-opgg-01
- Status and last update — In review • 2026-12-13
- Scope — Store one staff-approved public OP.GG link per player independently of ticket evidence. Add a link to `!profile` and an authorized management control to `!edit`.
- Handoff — @70xrightt finished for the night. [PR #9](https://github.com/tragiicisbad/League-Team-Builder/pull/9) remains open for review. Sync with `main` and reconcile `team/ACTIVE.md` and `team/CHANGELOG.md`, preserving merged entries and unrelated claims. The branch previously passed 101 Python tests and frontend, compilation, and diff checks. Rerun them after syncing and complete isolated Discord and native PostgreSQL verification before merging.
