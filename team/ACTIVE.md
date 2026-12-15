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

## 70xrightt-profile-embed-links-01 — Embed approved profile links
- Owner and branch — @70xrightt • 70xrightt-profile-embed-links-01
- Status and last update — In progress • 2026-12-14
- Scope — Move approved OP.GG and League of Graphs links into the profile Overview description in bot.py and player_analytics.py. Preserve navigation and the unlinked fallback. Update tests/test_player_analytics.py and tests/test_profile_accounts.py.
- Handoff — Verify approved and unapproved profiles, single-link fallback, navigation and timeout. No changes to other Discord surfaces.

## 70xrightt-opgg-channel-discovery-01 — Handle unsupported guild channel types
- Owner and branch — @70xrightt • 70xrightt-opgg-channel-discovery-01
- Status and last update — In progress • 2026-12-14
- Scope — Live channel discovery for OP.GG setup and diagnosis in opgg_submissions.py, opgg_diagnostics.py, OP.GG tests and guide, team board. No ticket changes.
- Handoff — Verify with the discord.py parser and simulated HTTP, including incomplete inventory, duplicate targets and capacity.
