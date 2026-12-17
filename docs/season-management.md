# PCL Season Management

Open **Staff Dashboard → Administration & Settings → Season Management**, or use **Season Statistics → Open**. Everything after the shared entry is private. The guild owner, native Discord Administrators and the designated Admin role can configure and execute a transition. Moderators can review operational status, awards, standings and archive summaries. Receipt details, delivery repairs and individual reset projections are administrative. Wrapped management still requires native Administrator.

## Unfinished rating writes

Run `!seasoncheck` → **Open privately** or **Season Management → Readiness → Review**. When there are pending writes, administrators can open **Resolve Rating Sync**. Review the player, original operation, staff actor, saved and current ratings, ticket state, timestamps, failure and current roles. Older failures may identify only an exception class. Current diagnostics cannot prove why a past request failed.

- For a matching operation, restore missing roles, Manage Roles and bot hierarchy first. **Review recovery → Confirm recovery** retries the current rank and completes only the saved approval. If verification was originally approved, this can grant Verified and start normal ticket closure. Ticket support permissions and return restrictions still apply.
- For a closed or missing-status ticket or a superseded snapshot, verify the current rating is correct. Confirmation checks or repairs its rank role and archives the obsolete request without applying old ratings or granting Verified. Use normal ticket review for any outstanding verification.
- A fresh Discord Unknown Member response permits archiving the request without assigning roles. An outage, missing guild, inaccessible membership, missing registration or missing original save evidence cannot establish safe recovery. Resolve those issues before proceeding.
- Confirmation expires after two minutes. Changed state requires a fresh review. If interrupted, reload to check Discord and the database before retrying. Recheck **Readiness** and confirm the unfinished-write blocker is absent. This action never initiates rollover.

Startup adds `rating_sync_recovery` to preserve the original payload and resolution with actor and timestamps. The private activity event and pending operation transition commit together. Preserve this table on code rollback. Discord role changes are external and can survive a failed database confirmation. Never remove a pending row manually or reapply ratings just to clear readiness.

## Masters+ role audit

Diamond IV through I use **Diamond**. Master, Grandmaster and Challenger use **Masters+**. Keep one exact shared role below the bot with Manage Roles. No additional roles are needed. The rating ladder still tops out at Master from 2800. Peak tier, LP, rank icons and rating math stay separate from Discord role names.

**Blocker investigation (2026-12-16).** The old first-word lookup requested Master after committing the ratings and checkpoint. In a guild with only Masters+ above Diamond, that lookup failed before Verified assignment and database confirmation. Recovery also expected Master. An isolated PostgreSQL test reproduced one readiness blocker and cleared it with the shared role, including a retry after failed audit confirmation. The player row stayed unchanged during recovery.

This establishes a possible cause. The original live operation and logs were unavailable. Privately compare the original saved total, failure stage and timestamp with historical role configuration and any matching `Rank role not found: Master` log. A generic exception or current roles alone cannot establish cause. Investigate membership, permissions, ticket changes and database confirmation separately if evidence differs.

1. In the authorized bot environment with DATABASE_URL, DISCORD_TOKEN and the correct PCL_MEMBERSHIP_GUILD_ID (fallback NATIVE_TICKETS_GUILD_ID), run `python audit_rank_roles.py`. It reads saved ratings and fetches registered members individually. Allow time for Discord rate limits. Output is aggregate only. Resolve lookup failures before treating coverage as complete.
2. Use `--private-ids` only in a private terminal without shared logging. Review accounts at or above Master and lower ranks still holding shared or legacy high roles. Check **Resolve Rating Sync** separately for all pending writes, including departures. Use the guarded recovery above for those operations.
3. During a quiet window with no games, rating edits or rollover, run `python audit_rank_roles.py --repair DISCORD_ID` for one reviewed, repairable member. This rechecks saved state under the ticket guard, changes rank roles only and fetches the member again. It skips bots, unverified members, pending writes and unresolved returns. It never changes ratings, grants Verified or clears a checkpoint. If interrupted or unconfirmed, audit again before retrying.
4. Repeat the aggregate audit and private readiness check. Keep all account details private. Do not trigger rollover to test recovery.

## First setup

1. Deploy with the existing PCL guild, PostgreSQL and member intents. Keep the same bot identity. Give it View Channel, Send Messages and Read Message History in an existing announcements text channel. Check its rank-role hierarchy and Manage Roles for follow-up synchronization. No new role or channel is required.
2. Run `!seasonsetup` in the PCL guild and choose **Open privately → Season details**. Enter the actual display name and positive season number. Leave the optional start blank unless documented. Enter the scheduled end as YYYY-MM-DD. Manually entered dates use midnight UTC and Discord localizes the display.
3. Select the announcement destination, review the dates and choose **Save settings**. This edits the active season metadata only. No announcement, reset, title finalization or historical backfill occurs.
4. Check `!season`, `!titles` and the existing standings message after its normal refresh. Before setup, the board says schedule pending. Run `!seasoncheck` for private readiness. Use **Center → Ceremony** for the policy and a private preview of lifecycle posts.
5. Open **Center → Rating reset → Configure** and inspect the player distribution. The default is Standard. Previewing a method does not save it. Save the selected policy explicitly.

## Timing and standings

The active UUID stays authoritative until commit. A new season starts immediately at activation, including after a late rollover. Add three months in UTC, keeping the activation time and clamping the day to the last valid day in the destination month. November 30, 2023 becomes February 29, 2024. Local daylight saving changes do not shift the UTC schedule. Generated boundaries are fixed. The successor defaults to the following number, Standard reset, manual ceremony and the existing destination.

Standings show native localized dates and relative time. The final week and final day change the status in place. At the deadline the board says awaiting rollover and the dashboard shows an attention item. Games, queues and title calculations continue. Only a committed transition queues the end and start announcements. There is no preseason gameplay mode.

## Policies

| Reset | Role example | Overall |
|---|---|---|
| Standard | 1,870 → 1,800 and 1,645 → 1,600 | Recalculate from preferences |
| Full carryover | 1,870 → 1,870 | Preserve the exact stored overall |
| Verified baseline | 2,000 → recorded 1,600 | Recalculate from preferences |
| Halfway | 2,000 toward 1,600 → 1,800 or 1,500 toward 1,800 → 1,650 | Recalculate from preferences |

Halfway uses the arithmetic midpoint rounded to the nearest integer with ties to even. The shared overall helper averages all five lanes for Fill and applies the existing rounding rules. All four policies clear competitive wins, losses, overall and all five role streaks, both season maxima and seasonal rating change. None changes Mayrams, registrations, account links, preferences or coins.

Baseline evidence comes from the earliest recorded native verification completion for the guild and player. Its staff-reviewed signup snapshot captures all five starting role ratings. Later rank edits, returns, games and rollovers never replace that payload. Missing, malformed or return-only evidence cannot be substituted. Baseline and Halfway require complete evidence for every registered row, including inactive players. Filter **Missing baseline** or use the member selector. If any are missing, use Standard or Carry. No manual baseline grant or historical reconstruction is provided.

## Authorized rollover checklist

1. Take a recoverable database backup. Check the season name, number and end date. Run `!seasonalaudit`, check standings and review outstanding results with match staff.
2. Finish active competitive games and result processing. Close the active competitive signup through normal queue controls, including a fresh empty signup left by the last result. Resolve outstanding ready checks, drafts, voice cleanup and incomplete rating writes. Do not clear a Mayrams session to run this workflow.
3. Open **Guided rollover** or `!seasonrollover` → **Open privately**. The old season2ratings and fullseasonreset commands open the same wizard. No name argument authorizes a transition. Review identity, then **Save and continue**.
4. Read **Readiness**. Resolve red blockers and refresh. Missing membership, an invalid archive target, an empty eligible season and concurrent processing fail closed. Review yellow warnings and unavailable optional checks. Open tickets, pending account reviews, partial relationships, partial streaks, vacant awards and missing Wrapped configuration do not force a reset or prevent one.
5. Review provisional winners and **Final standings preview**. Share the normal five-game leaderboard threshold and competition ranking. Title eligibility and tiebreakers remain independent. Check Wrapped counts, tracking gaps and release settings. No personal Wrapped is shown. Native Administrators can open the fictional demo.
6. Choose a reset, review the distribution, save and check the paged individual projections. Search by member or filter increases, decreases, unchanged and missing baselines. Verify successor name and number. The date shown is an estimate until activation.
7. Review the ceremony and destination. **Manual** allows explicit publication from Archives or `!seasonalannounce`. **Publish on completion** schedules the approved ceremony independently. **Do not publish** blocks publication. Check the two announcement previews. Saving these preferences never finalizes the season.
8. Inspect the final summary. Only when ready, choose **Type confirmation** and enter exactly the phrase displayed, for example `ROLLOVER SEASON 1` for season number 1. The summary expires after three minutes. One authorized administrator suffices. Stale inputs require a fresh review.
9. Check **Archives** for the ending UUID and receipt. Confirm player and match counts, final standings, awards, the successor and each delivery outcome. Check `!hof`, `!season`, standings, winrates, rank roles, the two posts and any configured ceremony. New provisional titles start vacant.
10. Release Wrapped only by a separate deliberate native Administrator action in the [Wrapped controls](pcl-wrapped.md). Its five-game requirement and private ownership checks remain intact.

## Storage and recovery

The existing unique active row in `title_seasons` has JSON settings and an optimistic revision. The archive uses the same UUID plus existing name and stamp joins, now with UTC microsecond precision. Repeated names are safe. Existing archives keep their original identifiers. Missing legacy dates, placement snapshots and reset methods are left unknown.

The bot holds result, team-generation and signup creation locks. PostgreSQL uses the existing transaction advisory lock and table locks. A fresh fingerprint covers the season, configuration, membership, official counters, winners, preferences, ratings, projected scores and match rows. The existing rollover transaction finalizes awards, freezes placements, moves match identity links, archives player and result records, applies projections and captures exact next-season Wrapped starts. It commits the successor, private `season_receipts` row and unique `season_delivery` steps together. Any required failure aborts the transition. The receipt UUID is the ending season ID. In-progress execution is represented by locks that release on disconnect. There is no durable half-reset state.

After commit, the delivery worker verifies archives, refreshes standings, winrates and the managed dashboard, synchronizes ranks and publishes authorized messages. It resumes pending and interrupted steps at readiness. Session locks serialize delivery. No Discord call holds a database transaction. Bot-owned markers allow recovery after a lost send acknowledgement. Keep history access and existing posts intact. A reserved legacy ceremony without a reliable marker requires reviewed investigation.

- **Unknown outcome or redeploy** — Refresh Archives first. A receipt means the database transition committed. Never submit rollover again to repair Discord. Check the public season and successor ID.
- **Delivery failed** — Restore channel access, role hierarchy, membership or database availability first. Choose the affected archive and **Retry a failed step**. A removed destination or unverifiable ownership may require operator repair. Do not redirect messages blindly.
- **Uncommitted failure** — Resolve the blocker and request a new summary. No historical replay is necessary. Never use factory reset, clear history or a rating maintenance command to simulate a season change.
- **Emergency** — Pause staff execution and writers, preserve backups and receipts, and inspect active and archived UUIDs. Prefer a compatible forward repair. A code rollback cannot undo a committed transition. Avoid older writers that bypass confirmation or omit tracking. Database restoration requires a separately authorized recovery plan accounting for any subsequent games.

## Archive upgrade and interrupted confirmation

On older installations, creating the archive table again left its original columns unchanged. Startup now adds missing `season_rating_change` (integer) and `coins` (bigint) to `season_player_history`. Existing rows keep their known values and missing evidence stays NULL. New archives explicitly copy both counters. No new configuration is required. Keep the added columns on rollback.

1. Pause confirmation attempts. Compare Railway bot and PostgreSQL logs at the same UTC time. Earlier bot versions logged only `Rollover check receipt`, the ending UUID and exception class. SQLSTATE 42703 indicates an undefined column. Check the database log for the actual relation and column. Other errors require separate investigation.
2. Before deployment, use an authorized read-only connection and the ending UUID from the bot log. Compare aggregate counts and archive timestamps with the last known state. Keep results private. Run the same checks after startup to verify column presence.

```sql
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT column_name, data_type FROM information_schema.columns
WHERE table_schema=current_schema() AND table_name='season_player_history'
AND column_name IN ('season_rating_change','coins');
SELECT t.finalized, t.archived, r.completed, r.successor,
       (SELECT count(*) FROM title_seasons WHERE finalized IS NULL) AS active_seasons,
       (SELECT count(*) FROM players) AS registered,
       (SELECT count(*) FROM matches) AS live_games,
       (SELECT count(*) FROM wrapped_places WHERE season=t.id) AS frozen_places,
       (SELECT count(*) FROM season_delivery WHERE season=t.id) AS delivery_steps
FROM title_seasons t LEFT JOIN season_receipts r ON r.season=t.id
WHERE t.id = '<ending UUID>'::uuid;
SELECT archived_at,count(*) FROM season_player_history GROUP BY archived_at ORDER BY archived_at DESC LIMIT 3;
SELECT archived_at,count(*) FROM season_match_history GROUP BY archived_at ORDER BY archived_at DESC LIMIT 3;
COMMIT;
```

3. A finalized ending UUID with a receipt means committed. Use **Season Management → Archives** for delivery recovery. An unchanged active UUID, one active season, no ending receipt, no frozen placements or delivery steps for it and unchanged source and archive counts support rollback. Missing rows, unexpected changes or uncertain outcomes require investigation before retry. A public countdown alone cannot confirm rollback.
4. After deployment open **Archives** from Season Management, Readiness or the final summary. Check the readiness blockers, requested carryover and dates in a fresh preview. Only the authorized operator submits confirmation. A database error now triggers a separate read-only receipt check under the transition lock. The bot never automatically resubmits. Review the logged step, SQLSTATE and constraint without sharing raw errors.
5. After a confirmed transition verify a single successor, receipt, matching archive totals, tracking starts and delivery outcomes. Never use another rollover to repair a delivery step.

Run `python tests/postgres_season_upgrade.py` with the repository and tests on PYTHONPATH and the disposable local cluster configured in `tests/postgres_relationships_smoke.py`.

## Isolated acceptance

Use a test guild and disposable database. Verify the shared select on an existing dashboard after restart, member lookup on desktop and mobile, moderator denial, role removal during confirmation and a stale summary after a result. Check an overdue season still accepts games. Run a test rollover with repeated names, change resets, and verify earlier results and placements. Deny a delivery permission only on the test server, restore it and retry one step. Check one start and one end per transition, ceremony policy, no mass mentions and no Wrapped release. Verify a Mayrams session and its leaderboard stay unchanged.

## Community Statistics activation

After setup, the next committed rollover receipt starts prospective community tracking in the same transaction. The Verified count becomes the launch baseline. No activation on preview or failure. Check `!communitystatus` after rollover. See [configuration and recovery](community-statistics.md).


## Role streak bonuses

Each rated result uses the assigned lane's previous streak. A first win or loss changes that lane by 30 points. Consecutive results in the same direction on that lane add 5 each, up to 50. Playing another lane leaves the streak intact. A reversal starts at 30 in the other direction. Fill counts toward the lane played.

The five counters start at zero on upgrade. Historical ratings and results stay intact. Profiles and season titles still count the overall run of wins or losses. Captain and Mayram scoring remain separate. Undo restores both the affected lane and the overall streak.
