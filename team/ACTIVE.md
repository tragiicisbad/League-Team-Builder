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

## 70xrightt-queue-substitution-01 - Open Queue pre-match substitutions
- Owner and branch - @cxal-dev on cxal-dev/70xrightt-queue-substitution-01-release
- Status - In review 2026-12-26
- Scope - Staff dashboard waitlist offers, consent, ready checks, queue recovery and lane warnings in staff_dashboard_queue.py, queue_substitution.py, bot.py, three_roles.py and substitution tests.
- Handoff - Before teams only. Keep Captains, posted matches, bids and results separate. Preserve parallel releases and their claims.

## 70xrightt-match-explorer-01 — Match History Explorer
- Owner and branch — @cxal-dev · cxal-dev/70xrightt-match-explorer-01
- Status and last update — In review · 2026-12-26
- Scope — Read-only Discord !matches command, filters and roster detail, directory entry, documentation and tests.
- Handoff — Preserve existing match history, standings and scoring. No edits to queue, substitution, draft or ticket flows. Live Discord check pending.

## cxal-coin-predictions-01 — PCL Coin balances and matched predictions
- Owner and branch — @cxal-dev · cxal-dev/cxal-coin-predictions-01
- Status and last update — In progress · 2026-12-16
- Scope — PCL-87b7d95b. Captain wallet views in Discord and web profiles and standings, isolated prediction module, match card and result hooks, tests and docs.
- Handoff — Preserve queue recovery, rematches, bid rewards and archived standings. Reconcile shared hooks with 70xrightt and Season 1 before integration. No production operations.

## cxal-coin-predictions-acceptance-01 — Private PCL Coin receipts
- Owner and branch — @cxal-dev · cxal-dev/cxal-coin-predictions-acceptance-01
- Status and last update — In review · 2026-12-26
- Scope — PCL-87b7d95b. Reviewed prediction panels, previews and private receipts in coin_predictions.py, coin tests and docs/coin-predictions.md.
- Handoff — Keep payout rules and shared match hooks unchanged. Coordinate team notes with the archive and Match History releases. Live Discord acceptance remains separate.
