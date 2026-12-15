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

## 70xrightt-opgg-channel-discovery-01 — Handle unsupported guild channel types
- Owner and branch — @70xrightt • 70xrightt-opgg-channel-discovery-01
- Status and last update — In progress • 2026-12-14
- Scope — Live channel discovery for OP.GG setup and diagnosis in opgg_submissions.py, opgg_diagnostics.py, OP.GG tests and guide, team board. No ticket changes.
- Handoff — Verify with the discord.py parser and simulated HTTP, including incomplete inventory, duplicate targets and capacity.
