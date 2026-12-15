# Seasonal title administration

## Deployment and startup

1. Obtain release approval. Back up PostgreSQL and stop every old bot instance before switching revisions. A PR #68 worker left running could recreate its triggers and send old notifications.
2. Use the existing database owner or a migration role able to create the new objects and remove the old capture triggers. Keep the existing DATABASE_URL, PCL_MEMBERSHIP_GUILD_ID (or NATIVE_TICKETS_GUILD_ID), Server Members intent, Verified role and standings permissions. No new secrets or dependencies are required.
3. Start one bot instance. Database setup is idempotent. The existing minute worker and fresh lookups replace version 1 provisional data with version 2. No manual import, identity approval, reset or additional configuration is required. Finalized records stay untouched.
4. In PCL, run `!seasonalstatus`, `!seasonalaudit` and `!seasonalpreview`. Run `!seasonalaudit @Player` and compare `!winrate`, #winrates, `!titles`, `!profile @Player`, `!titles @Player`, `!hof` and #standings. Use `!seasonalrefresh` and confirm privately to refresh the calculation and managed post. Existing `!standingspost` still updates that message.

## Private controls

The configured guild owner, Discord administrators and Customs Admin members use the same live authorization as historical recovery. Enable DMs. The bot checks the requester again before confirmation. Previews expire after three minutes. Close or let them expire to cancel. A prefix invocation itself is visible in its channel. Detailed records go to DMs.

- `!seasonalstatus` shows the current projection, version, coverage issues, finalized seasons, event count and uncertain ceremony deliveries.
- `!seasonalaudit` privately shows the current official source, registered and participating counts, minimums, version, last saved calculation time, integrity warnings, streak coverage and all ten leaders. The Grinder includes wins, losses and GP.
- `!seasonalaudit @Player` checks a guild member's ID, registration, presence, verification, return review, official counters, win fraction, rating, change, streak and observed maxima. Each title reports qualification, position and holder. An unregistered player cannot qualify. When membership is unavailable, rankings pause. Check the Server Members intent, full guild cache, Verified role and configured guild before refreshing. Do not approve identity mappings to change GP.
- `!seasonalpreview` shows the current projection without finalizing. `!seasonalbackfill` and historical correction previews are retired.
- `!seasonalannounce` in the intended text channel opens a DM preview for finalized seasons. Check the destination and season before **Publish / refresh**. This explicitly configures that channel on first publication. Subsequent publication edits the saved message there, including after an approved correction. Mentions cannot ping. If delivery is uncertain, publication remains reserved. Verify the Discord message and permissions before any separately reviewed repair of the reservation. Do not blindly repost.

## Season rollover

Only at an authorized season boundary, pause play, finish outstanding results, check `!seasonalaudit` and run `!seasonrollover Season 3` with the actual ending season name. The legacy database has no canonical active display name. Current boards say **Current season** until staff supplies the final name. Never use a maintenance reset to finish a season.

Review the private preview and resolve unexpected gaps first. **Confirm rollover** rechecks the active UUID, eligibility, evidence and winners under the result lock and database locks. At least one eligible player with official GP is required. No roster reconstruction is performed. A duplicate name and archive minute cannot replace an existing archive. The transaction records winners, snapshots player and match rows, moves history links, archives both seasonal maxima, runs the existing rating and record reset, zeroes both maxima and creates the next active UUID. A failure rolls everything back. Discord role and queue sync happen after commit. If those fail, inspect `!hof` and `!seasonalstatus` before retrying any work. Never repeat a committed rollover to repair Discord.

## Limits and recovery

- Official `players` counters drive the board. Only rate titles require 20 games. No roster gaps, missing Discord IDs or relationship reversals reduce GP. Check the private player audit before investigating a difference. A fresh profile may lead an older managed post by one refresh.
- At upgrade, maxima begin at zero. The next official result can extend a current run. These observations are lower bounds, so both streak titles remain vacant until rollover. New seasons track full peaks from game one. Normal result rollback works for the existing in-process latest-result window and restores both pre-result maxima without replay.
- Stop the process for software rollback. Retain the additive schema and all archives. Use a reviewed build that preserves version 2 counters and blocks rollover if tracking is interrupted. Returning to #71 would reintroduce the discrepancy and stop peak tracking. Never replay or reset official player records to repair the display.

## Database and integration

`title_seasons` uses UUIDs, a unique active row and unique archive pairs. It records summary evidence, finalization time and ceremony destination. `seasonal_awards` has one row per season and category with a nullable holder, exact inputs and comparison details. `title_events` records actor, time, action and archive changes or publication reservation. The existing `season_standings_posts` stores managed post IDs.

Startup removes only legacy capture triggers using enqueue_achievement on matches, season_match_history, history_links and riot_games. The inactive function and ach_jobs, ach_config, ach_profiles, ach_facts, ach_events, ach_firsts and ach_outbox remain untouched. Any future removal requires explicit separate authorization, a verified backup and a dependency review.

`players` and `season_player_history` add season_best_win_streak and season_best_loss_streak. Old archive columns remain null. The active title_seasons row records streaks_complete. A unique non-null matches.result_message_id prevents duplicate credit for the same team message. Result writes and rollback share a transaction lock with rollover. Counter updates lock player rows before capturing prior values.

The existing minute worker and on-demand views use a repeatable-read player snapshot. The version 2 fingerprint includes official statistics and eligibility. Only version 2 provisional winners can retain exact ties. No historical match or recovery query is needed to calculate standings.

The optional `bot.staff_dashboard_seasonal_titles` provides async `read(guild, save=False)` for a read-only list with the live snapshot first, `render(board, ceremony=False)`, `diagnostics(board)` and async `panel(ctx, action)` for audit, status, preview, refresh or announce. Pass a real authorized guild context to the private panel. Use preview for finalization review and announce for ceremony review. Hide missing capabilities. Preserve both registration calls when integrating the dashboard. The compatibility standings renderer uses the persisted verified board. It ignores legacy raw counters. No achievement dependency is required.

## Acceptance in an isolated guild

Use fictional players and a disposable database. Check desktop and mobile profile links, five tabs, empty records, season menus, page navigation, repeat winners, requester denial and timeouts. Check 19 versus 20 games, one holder after a tie, transfer, rollback, departure, return and 49 versus 48 official GP with no recoverable rosters. Confirm a recovery reversal leaves GP unchanged. Confirm the managed post keeps its ID. Verify moderator denial, closed DMs, expired and stale confirmations, new season maxima, three season archives and a single editable ceremony without notifications. Test interruption before commit and restart. Live acceptance and release require separate approval.

## PCL Wrapped at rollover

Review the [Wrapped pre-rollover checks](pcl-wrapped.md) before the next authorized season boundary. The same transaction freezes eligible placements before reset and starts prospective collection afterwards. Existing season preview and title rules remain authoritative. No automatic announcement or release occurs. Use the separate Administrator confirmation after verification.
