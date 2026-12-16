# PCL Season Management

Open **Staff Dashboard → Administration & Settings → Season Management**, or use **Season Statistics → Open**. Everything after the shared entry is private. The guild owner, native Discord Administrators and the designated Admin role can configure and execute a transition. Moderators can review operational status, awards, standings and archive summaries. Receipt details, delivery repairs and individual reset projections are administrative. Wrapped management still requires native Administrator.

## Unfinished rating writes

Run `!seasoncheck` → **Open privately** or **Season Management → Readiness → Review**. When there are pending writes, administrators can open **Resolve Rating Sync**. Review the player, original operation, staff actor, saved and current ratings, ticket state, timestamps, failure and current roles. Older failures may identify only an exception class. Current diagnostics cannot prove why a past request failed.

- For a matching operation, restore missing roles, Manage Roles and bot hierarchy first. **Review recovery → Confirm recovery** retries the current rank and completes only the saved approval. If verification was originally approved, this can grant Verified and start normal ticket closure. Ticket support permissions and return restrictions still apply.
- For a closed or missing-status ticket or a superseded snapshot, verify the current rating is correct. Confirmation checks or repairs its rank role and archives the obsolete request without applying old ratings or granting Verified. Use normal ticket review for any outstanding verification.
- A fresh Discord Unknown Member response permits archiving the request without assigning roles. An outage, missing guild, inaccessible membership, missing registration or missing original save evidence cannot establish safe recovery. Resolve those issues before proceeding.
- Confirmation expires after two minutes. Changed state requires a fresh review. If interrupted, reload to check Discord and the database before retrying. Recheck **Readiness** and confirm the unfinished-write blocker is absent. This action never initiates rollover.

Startup adds `rating_sync_recovery` to preserve the original payload and resolution with actor and timestamps. The private activity event and pending operation transition commit together. Preserve this table on code rollback. Discord role changes are external and can survive a failed database confirmation. Never remove a pending row manually or reapply ratings just to clear readiness.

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

Halfway uses the arithmetic midpoint rounded to the nearest integer with ties to even. The shared overall helper averages all five lanes for Fill and applies the existing rounding rules. All four policies clear competitive wins, losses, current streak, both season maxima and seasonal rating change. None changes Mayrams, registrations, account links, preferences or coins.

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

## Isolated acceptance

Use a test guild and disposable database. Verify the shared select on an existing dashboard after restart, member lookup on desktop and mobile, moderator denial, role removal during confirmation and a stale summary after a result. Check an overdue season still accepts games. Run a test rollover with repeated names, change resets, and verify earlier results and placements. Deny a delivery permission only on the test server, restore it and retry one step. Check one start and one end per transition, ceremony policy, no mass mentions and no Wrapped release. Verify a Mayrams session and its leaderboard stay unchanged.

## Community Statistics activation

After setup, the next committed rollover receipt starts prospective community tracking in the same transaction. The Verified count becomes the launch baseline. No activation on preview or failure. Check `!communitystatus` after rollover. See [configuration and recovery](community-statistics.md).
