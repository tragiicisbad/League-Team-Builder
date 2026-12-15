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

## 70xrightt-discord-ui-01 — Bot-wide Components V2
- Owner and branch — @70xrightt • 70xrightt-discord-ui-01
- Status and last update — In progress • 2026-12-15
- Scope — Discord UI helpers, non-profile game, leaderboard and command sections of bot.py, ticket, account and utility presentation, tests and docs.
- Handoff — Profile wiring, player analytics and relationship presentation remain exclusively with 70xrightt-profile-v2-01. Preserve dashboard delivery and synchronize shared files before merge.

## 70xrightt-voice-lobbies-01 — Automated game voice lobbies
- Owner and branch — @70xrightt • 70xrightt-voice-lobbies-01
- Status and last update — In progress • 2026-12-15
- Scope — Independent voice service, PostgreSQL state, bot.py lifecycle and website voice privacy hooks, staff dashboard controls, tests and docs. Per-member overrides only.
- Handoff — UI agent retains game presentation. Integrate countdowns by adapting existing announcements and synchronize before merging. Disabled until administrator setup.
