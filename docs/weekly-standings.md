# Weekly movement in Discord

Private comparison for `70xrightt-stats-boards-01-history-weekly`. This view has no effect on scoring, titles or season resets.

## Using the board

In the PCL server, open **#leaderboard → Browse Leaderboard → Current → Overall**. Pick a minimum of 1, 5, 10, 20 or 50 games. Choose **Weekly movement** to see a private comparison by Overall PCL rating. The default minimum is five. Other sorts on Overall do not change what the weekly comparison measures.

- **All** lists the current standings and counts players who held their rank. **Up** and **Down** sort by the most places gained or lost, then current rank. **New** shows players who had no Monday rank at this minimum. They may have played before Monday.
- **My spot** jumps to your page in All. **Refresh** reads current standings and **Back to standings** restores the original board, filters and page if it still exists.
- The card separates rating change from rank movement. A player can move because someone else gained rating, left or newly qualified. The gap to the next position is a rating difference. A tie can still leave players in different positions.
- A green up arrow means **Up**. A red down arrow means **Down**. A blue dot means **Held rank**, including when the player's rating changed. **New to board** means no qualifying Monday rank. A missing snapshot has its own message and no movement indicators.
- Controls expire after five minutes. Reopen Browse Leaderboard for a new view. The public post, `!leaderboard`, role boards, Captains and Season 1 keep their existing controls.

## Comparison rules

The scheduled publisher attempts one snapshot per server, active season and Monday during 00:00–00:04:59 in America/New_York. The first successful observation wins. The card shows the actual capture time and the latest read time. It never reconstructs a historical rank from match results, borrows an earlier week or compares across a season change. A missed or invalid snapshot shows the next opportunity. A valid empty board can have new entrants.

Both lists use the regular Overall eligibility rules and the selected minimum at each point in time. Order is higher rating, then more games, then lower Discord ID. Only currently eligible players appear. Historical positions retain the original eligible field even if a player leaves. Hard deletion removes that player's saved details and invalidates the comparison until the next valid capture.

## Setup

- Use the existing PCL server and one `#leaderboard` text channel. Verified members need View Channel and Read Message History. They can use the buttons with Send Messages disabled. The bot needs View Channel, Read Message History and Send Messages. Keep its existing member access and Server Members Intent. Manage Channels is only relevant to existing automatic channel creation. No role assignment, new command, additional service or Railway variable is needed.
- The bot uses the existing PostgreSQL `DATABASE_URL`, member records and active `title_seasons` row. The first eligible capture creates `pcl_weekly_standings` and `pcl_weekly_players` in the existing schema. The runtime needs schema creation privileges for tables, references on `players(discord_id)`, reads of the existing standings sources, and ownership or appropriate read, insert, delete and reference rights for the new tables.
- Only snapshot keys, timestamps, row counts, ordering, player IDs, rating and games are saved. No names, profile links, wallet balances or Wrapped data are saved. A successful capture prunes earlier weeks for that server. A missed capture can delay cleanup. Private comparison reads are read-only.
- The existing publisher lock serializes workers. A membership change before commit aborts the transaction. A capture error is logged by exception type and the regular public update can proceed. Reverting the application stops new snapshots. Review retained comparison data separately before any table removal.

The background rank icon task reuses the application's `pcl_weekly_up_v1` and `pcl_weekly_down_v1` emojis or creates them from the two weekly PNGs. If lookup fails, the bot skips uploads. Until each arrow is available the card uses a colored circle, a Unicode arrow and the direction in words. Held rank always uses a standard blue dot and text. Guild emoji slots and Manage Expressions are unnecessary.

## Acceptance checks

Run `python -m unittest discover -s tests -p "test_weekly*.py"` and the full `python -m unittest discover -s tests`. The storage fixture uses in-memory SQLite with PostgreSQL clock, parameter and transaction adaptations. Discord interactions are simulated.

1. On isolated PostgreSQL with synthetic members, verify creation and rollback under the bot role, overlapping workers, restarts, a skipped window, an active-season change, pruning and player deletion. Compare both lists with the ordinary Overall query.
2. On a test guild, check the one public post, Verified access, loss of access mid-view, minimum changes, arrows and their fallbacks, button wrapping on desktop and phone, private replies, timeout and return navigation.
3. Verify a real Monday observation and the first subsequent rated result against the ordinary board before claiming the feature works live.
