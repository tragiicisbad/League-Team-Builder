# Seasonal title administration

## Deployment and startup

1. Obtain release approval. Back up PostgreSQL and stop every old bot instance before switching revisions. A PR #68 worker left running could recreate its triggers and send old notifications.
2. Use the existing database owner or a migration role able to create the new objects and remove the old capture triggers. Keep the existing DATABASE_URL, PCL_MEMBERSHIP_GUILD_ID (or NATIVE_TICKETS_GUILD_ID), Server Members intent, Verified role and standings permissions. No new secrets or dependencies are required.
3. Start one bot instance. Database setup is idempotent. Live calculation starts through the existing standings service or a fresh lookup. No automatic archive import, rollover or ceremony runs.
4. In PCL, run `!seasonalstatus`, `!seasonalaudit` and `!seasonalpreview`. Compare `!titles`, `!profile @Player`, `!titles @Player`, `!hof` and #standings. Use `!seasonalrefresh` and confirm privately to refresh the calculation and managed post. Existing `!standingspost` still updates that message.

## Private controls

The configured guild owner, Discord administrators and Customs Admin members use the same live authorization as historical recovery. Enable DMs. The bot checks the requester again before confirmation. Previews expire after three minutes. Close or let them expire to cancel. A prefix invocation itself is visible in its channel. Detailed records go to DMs.

- `!seasonalstatus` shows the current projection, version, coverage issues, finalized seasons, event count and uncertain ceremony deliveries.
- `!seasonalaudit` reads current, finalized and projected archive coverage without saving holders. Page through the ten categories and review the evidence counts. Legacy, stale, invalid and conflicting rosters need investigation through `!historyaudit`. Use the [identity workflow](historical-identity-recovery.md) only with separate authorization.
- `!seasonalpreview` shows the end-of-season projection without finalizing.
- `!seasonalbackfill` previews completed archive pairs only. Check the name, timestamp, winners and unavailable categories. **Confirm backfill** saves one displayed season. Run again for another season. Already saved evidence is skipped. Changed, complete evidence can produce **Confirm correction**. Check prior holders first. A fresh preview is required after concurrent changes. No control accepts a chosen winner.
- `!seasonalannounce` in the intended text channel opens a DM preview for finalized seasons. Check the destination and season before **Publish / refresh**. This explicitly configures that channel on first publication. Subsequent publication edits the saved message there, including after an approved correction. Mentions cannot ping. If delivery is uncertain, publication remains reserved. Verify the Discord message and permissions before any separately reviewed repair of the reservation. Do not blindly repost.

## Season rollover

Only at an authorized season boundary, pause play, finish outstanding results, check `!seasonalaudit` and run `!seasonrollover Season 3` with the actual ending season name. The legacy database has no canonical active display name. Current boards say **Current season** until staff supplies the final name. Never use a maintenance reset to finish a season.

Review the private preview and resolve unexpected gaps first. **Confirm rollover** rechecks the active UUID, eligibility, evidence and winners under the result lock and database locks. A season without verified results cannot be finalized. A duplicate name and archive minute cannot replace an existing archive. The transaction records winners, snapshots player and match rows, moves history links, runs the existing rating and record reset and creates the next active UUID. A failure rolls everything back. Discord role and queue sync happen after commit. If those fail, inspect `!hof` and `!seasonalstatus` before retrying any work. Never repeat a committed rollover to repair Discord.

## Limits and recovery

- Legacy archives use registered seasonal standings and resolved matches. Past guild membership, bot flags and Verified roles were not snapshotted. Check this limitation before approving a legacy archive. New rollovers preserve their eligible ID set. Present membership never rewrites past titles.
- Exact duplicate results count once. Conflicts and incomplete identities cannot extend a streak. Missing or nonmonotonic timestamps withhold streaks and earned changes. The private audit reports observed runs separately. Counter disagreements, past manual resets or an unverified old rating formula can leave titles unavailable. Unsupported archive results never justify guessing a winner. A changed archive with incomplete evidence is flagged in the audit and cannot overwrite prior results.
- Correct the underlying evidence through its authorized workflow. Recheck the audit, preview an archive correction and confirm only the affected season. Reversing the evidence and confirming the resulting correction follows the same process. New winners never erase earlier seasons. Live ownership follows fresh reads after results, rollback, eligibility and recovery changes.
- For a software rollback, stop the process and retain both sets of tables. Use a reviewed build that keeps PR #68 inactive and blocks rollover until transactional archival is available. Reverting directly to #68 re-enables capture and delivery. Restore backups only under a separate data recovery plan.

## Database and integration

`title_seasons` uses UUIDs, a unique active row and unique archive pairs. It records summary evidence, finalization time and ceremony destination. `seasonal_awards` has one row per season and category with a nullable holder, exact inputs and comparison details. `title_events` records actor, time, action and archive changes or publication reservation. The existing `season_standings_posts` stores managed post IDs.

Startup removes only legacy capture triggers using enqueue_achievement on matches, season_match_history, history_links and riot_games. The inactive function and ach_jobs, ach_config, ach_profiles, ach_facts, ach_events, ach_firsts and ach_outbox remain untouched. Any future removal requires explicit separate authorization, a verified backup and a dependency review.

The existing minute worker and on-demand views use one projection. A repeatable-read check compares eligible player stats and row versions for live matches, recovery links and relevant tournament candidates before reusing a saved board. Only archive audit and backfill need a complete history pass. Finalization and corrections recalculate under locks.

The optional `bot.staff_dashboard_seasonal_titles` provides async `read(guild, save=False)` for a read-only list with the live snapshot first, `render(board, ceremony=False)`, `diagnostics(board)` and async `panel(ctx, action)` for audit, status, preview, backfill, refresh or announce. Pass a real authorized guild context to the private panel. Use preview for finalization review, announce for ceremony review and backfill for historical reconciliation. Hide missing capabilities. Preserve both registration calls when integrating the dashboard. The compatibility standings renderer uses the persisted verified board. It ignores legacy raw counters. No achievement dependency is required.

## Acceptance in an isolated guild

Use fictional players and a disposable database. Check desktop and mobile profile links, five tabs, empty records, season menus, page navigation, repeat winners, requester denial and timeouts. Check 19 versus 20 games, one holder after a tie, transfer, rollback, departure, return and recovered identity reversal. Confirm the managed post keeps its ID. Verify moderator denial, closed DMs, expired and stale confirmations, three season archives and a single editable ceremony without notifications. Test interruption before commit and restart. Live acceptance and release require separate approval.
