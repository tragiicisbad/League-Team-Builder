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

## cxal-open-rescue-01 — Open Queue emergency fills and one-game lane limits
- Owner and branch — @cxal-dev · cxal-dev/cxal-open-rescue-01
- Status and last update — In progress · 2026-12-27
- Scope — Open signup diagnosis, private fill offers and admin lane exceptions. Queue panel, role prompts, team solver, staff queue diagnostics, bot signup and ready lifecycle, tests and docs.
- Handoff — Preserve one normal ready check. Keep Captains voting, substitutions, scoring, other games and active claims separate.

## cxal-coin-predictions-01 — PCL Coin balances and matched predictions
- Owner and branch — @cxal-dev · cxal-dev/cxal-coin-predictions-01
- Status and last update — In progress · 2026-12-16
- Scope — PCL-87b7d95b. Captain wallet views in Discord and web profiles and standings, isolated prediction module, match card and result hooks, tests and docs.
- Handoff — Preserve queue recovery, rematches, bid rewards and archived standings. Reconcile shared hooks with 70xrightt and Season 1 before integration. No production operations.

## cxal-draft-balance-01 — Shorter Open Queue vote and admin overrides
- Owner and branch — @cxal-dev · cxal-dev/cxal-draft-balance-01-quick-vote
- Status and last update — In review · 2026-12-27
- Scope — Pre-draft vote timing, turnout and admin decisions in draft_vote.py, CaptainDraftView and generate_teams in bot.py, plus vote tests and docs.
- Handoff — Recheck current main, permissions and waitlist isolation. No emergency fill, lane cap, tracking or coin changes. Keep cxal-draft-balance-live-01 for staging.
