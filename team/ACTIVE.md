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

## 70xrightt-queue-substitution-01-captains — Staff reset before Captains match creation
- Owner and branch — @cxal-dev · cxal-dev/70xrightt-queue-substitution-01-captains
- Status and last update — In review · 2026-12-26
- Scope — Captains follow-up to 70xrightt-queue-substitution-01. Staff departure controls, queue priority, readiness and draft invalidation in bot.py, staff_dashboard_queue.py and draft_departure modules with tests and docs.
- Handoff — Keep the Open Queue pilot, format vote, pick-history capture and weekly movement separate. No post-creation roster changes or remakes.

## 70xrightt-stats-boards-01-history-weekly — Weekly leaderboard movement
- Owner and branch — @cxal-dev · cxal-dev/70xrightt-stats-boards-01-history-weekly
- Status and last update — In progress · 2026-12-26
- Scope — Private current Overall movement, Monday snapshot, accessible direction markers. interactive_board.py, leaderboard_post.py, rank_icons.py, weekly_board.py, weekly_standings.py, weekly artwork, tests and docs.
- Handoff — Preserve scoring, eligibility, public standings and all other active work. Validate isolated PostgreSQL and Discord separately.

## cxal-coin-predictions-01 — PCL Coin balances and matched predictions
- Owner and branch — @cxal-dev · cxal-dev/cxal-coin-predictions-01
- Status and last update — In progress · 2026-12-16
- Scope — PCL-87b7d95b. Captain wallet views in Discord and web profiles and standings, isolated prediction module, match card and result hooks, tests and docs.
- Handoff — Preserve queue recovery, rematches, bid rewards and archived standings. Reconcile shared hooks with 70xrightt and Season 1 before integration. No production operations.

## cxal-draft-balance-01 — Pre-draft Discord balance and format vote
- Owner and branch — @cxal-dev · cxal-dev/cxal-draft-balance-01-vote-release
- Status and last update — In review · 2026-12-26
- Scope — draft_projection.py, draft_vote.py, bot.py setup, confirmed team generation and successor waitlist mode, tests and documentation.
- Handoff — Preserve the independent queue substitution, match tracking, archive and history changes. No mid-draft pick suggestions or real game testing.
