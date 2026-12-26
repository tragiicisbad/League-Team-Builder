# Match History Explorer

**70xrightt-match-explorer-01**

Use `!matches` in the PCL server to browse completed games, newest first. It starts on the current season with all dates included. Use `!matches @player` or a Discord user ID to start with one player. The existing `!history` and profile commands still work.

## Browse a game

- Choose a season, **All seasons**, or an archived season. The archive time distinguishes repeated season names. Game numbers can repeat across seasons.
- Choose a player to see wins and losses across the entire selection. Each row then shows that player’s side, result and recorded assignment. The role is the one played in that match.
- Choose **Dates**. Enter one day as `YYYY-MM-DD` or enter two dates to include both endpoints. The calendar follows the saved match date. Clear both fields to remove the filter. **Reset** restores the initial view.
- Open **View** for both rosters. **Newer** and **Older** follow the filtered results across page boundaries. **Back to list** returns to the page with that game.

The card is visible to the channel. Only the requester can change its filters or navigate. Open another card for a separate search. Controls expire after five idle minutes.

## What the numbers mean

The rating gap is the absolute difference between saved team totals. The base change comes from the recorded match value. Individual streak adjustments can differ. The explorer omits personal changes because these records do not reliably store each player's actual change. A dash means the assignment wasn't recorded. An unavailable date is excluded from date-filtered searches.

## Data boundaries

The explorer uses the existing completed-match records, season archives and historical identity resolver. Only active, validated identity links and unambiguous verified records qualify. Conflicting or unresolved games are excluded, so totals may be lower than a raw match table count. A current registration, guild membership and Discord standings eligibility are necessary to show a player's name. Unavailable players remain anonymous. The eligibility checks run on each refresh. Existing messages do not update retroactively.

The database transaction is read-only. No migration, new permission, Riot API request, external profile link or queue change is needed.

## Review

Run `python -m unittest discover -s tests -p 'test_match_explorer*.py'`, the command directory and layout tests, and the full offline suite. The additional `tests/postgres_match_explorer.py` fixture uses a disposable local PostgreSQL instance on port 55479 with the same configuration as the player relationship tests.

Check the card in an isolated Discord guild with sample matches. Verify requester controls, a second user's rejection, mobile layout, date submission, a revoked link, navigation across results and idle timeout. Confirm the player directory lists the command once.
