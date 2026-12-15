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

## 70xrightt-tickets-reminders-01 — Configure inactivity reminders and closure
- Owner and branch — @70xrightt • 70xrightt-tickets-reminders-01
- Status and last update — In progress • 2026-12-14
- Scope — Durable player reminders in ticketing.py, ticket reminder module, ticket_activity.py, bot.py as needed, tests, sample configuration, native ticket documentation and team board. Reuse guarded transcript and cleanup recovery.
- Handoff — Start only when staff explicitly request player input. Proposed reminders at 24 and 48 hours. Keep 72-hour inactive closure disabled by default pending team approval. Exclude staff waits, holds, reviews, conflicts, exceptions, verification timers and recovery.

## 70xrightt-tickets-lifecycle-01 — Staff ticket management
- Owner and branch — @70xrightt • 70xrightt-tickets-lifecycle-01
- Status and last update — In review • 2026-12-14
- Scope — Staff unclaim, reassignment, rename and private closure reasons in ticketing.py, ticket_activity.py, ticket tests and native ticket documentation. Reuse cancellation and resume from #42. Preserve staff checks, assignment ownership, managed identity, duplicate restrictions and historical archives.
- Handoff — [PR #45](https://github.com/tragiicisbad/League-Team-Builder/pull/45) is stacked on #42. Passed 198 Python tests, frontend, compilation, diff and disposable PostgreSQL checks. Live acceptance and archived case policy remain open.

## 70xrightt-onboarding-close-01 — Complete native signup tickets after verification
- Owner and branch — @70xrightt • 70xrightt-onboarding-close-01
- Status and last update — In review • 2026-12-14
- Scope — Confirm saved ratings and successful staff verification in the private ticket, refresh the checklist and persist a five-minute countdown with staff cancellation, resume and confirmed immediate closure. Revalidate eligibility and identity before guarded private archival and cleanup. Preserve retention, overrides, departure handling and sandbox isolation.
- Files — ticketing.py, rating_application.py, ticket_intake.py, ticket_activity.py, database.py, bot.py, membership.py as needed, ticket completion module, tests, native ticket and Railway docs, team board.
- Handoff — [PR #42](https://github.com/tragiicisbad/League-Team-Builder/pull/42) passed 194 Python tests, frontend, compilation, diff and disposable PostgreSQL checks. Isolated Discord acceptance remains open.

## 70xrightt-opgg-setup-fix-01 — Recover OP.GG panel setup
- Owner and branch — @70xrightt • 70xrightt-opgg-setup-fix-01
- Status and last update — In progress • 2026-12-14
- Scope — OP.GG setup, private diagnostics, status, recovery and logging in opgg_submissions.py and supporting modules, OP.GG tests, OP.GG and Railway documentation and board. No ticket changes.
- Handoff — Verify with mocked Discord and disposable PostgreSQL. Review before integration and isolated Discord acceptance.
