# PCL Community Statistics

One managed Discord message always shows the overview. **Explore Statistics** opens a private session for the person who clicks it. Other viewers keep their own page and filters. The bot never creates channels or changes permissions.

## Setup before rollover

1. Install the repository requirements. The existing Pillow package and bundled DejaVu fonts render charts locally. The tzdata dependency supplies Eastern time on hosts without an IANA timezone database. Use the existing PostgreSQL database, configured membership guild and Server Members intent. No additional service or secrets are required.
2. Choose an existing text channel. Hide it from everyone except Verified, authorized staff and the bot. Remove individual visibility grants other than the bot. Verified needs View Channel and Read Message History. Native administrators bypass Discord restrictions. Give the bot View Channel, Read Message History and Send Messages on the dashboard and selected news destination. Allow Attach Files for private charts. Without attachments, use the text breakdowns.
3. In **Staff Dashboard → Administration & Settings → Community Statistics**, open **Configure**. Alternatively run `!communitysetup` and click the temporary launcher. Select the dashboard channel, announcement destination and existing Verified role. The announcement channel can be public and must be visible to Verified members.
4. Choose **Privacy** to set a minimum distinct-player sample of 5–500. Choose **Milestones**, select a category and use **Edit thresholds** for comma-separated positive integers. Blank disables that category. Use **Preview**, then return to configuration.
5. Select **Enable panel** and, separately, **Enable news** if authorized. Click **Save configuration**. This arms tracking for the next authorized rollover. The dashboard can show its waiting state immediately. No historical matches are imported. Pausing the display or announcements independently leaves the tracking boundary and facts intact.
6. Check **Preview → Explore sample** for a fictional, private walkthrough. No sample enters the database or a production channel. **Milestone preview** shows the announcement format. **Announcement history** contains message links, attempts and failed deliveries.
7. Use the [existing season workflow](season-management.md) only when staff intend to begin the next season. Confirm **Active** and the tracking date after the committed transition. No separate activation command exists.

Admin, native Administrator and owner access covers settings, publication, repair and forced refresh. Moderators have private read-only status, history and previews. Access is checked again after acknowledging interactions.

| Command | Purpose |
|---|---|
| `!communitysetup` | Configure the existing destinations, role, privacy and milestones |
| `!communitystatus` | Inspect tracking, permissions, health and last successful refresh |
| `!communitypanel` | Reconcile the saved post or publish a missing enabled panel |
| `!communityrefresh` | Force the same safe refresh and reconciliation |

## Example layouts

These are illustrative renderings with fictional data. See the private sample for native controls.

> **PCL | Community Statistics**
> Sample season • Eastern time
>
> **Community**
> 24 registered • 20 Verified • 20 active (14d)
> 0 new registrations this week
>
> **Match activity**
> 2 today • 5 this week • 33 this season
>
> **Community voice activity**
> 84h 16m today • 562h 48m this week
> 2,348h 12m this month • 6,824h 34m this season
> 12,486h 32m since season launch
> 24 connected at update • 46 all-time peak
>
> **Server performance**
> 20 participants • 330 appearances
> 16.5 games per player • 1,612.5 average rating
>
> **Peak activity**
> Sunday, Monday • 06–08 ET
>
> **Standard games** · 33 / 100
> ▰▰▰▱▱▱▱▱▱▱▱▱ 33%
>
> **Verified members** · 20 / 100
> ▰▰▱▱▱▱▱▱▱▱▱▱ 20%
>
> **Explore Statistics**
> Updated 3 minutes ago

> **PCL | Activity and Participation**
> Last 7 days • Eastern time
> **Daily games · oldest first**
> 12/09 – 12/15 • 4 · 3 · 4 · 3 · 4 · 3 · 2

![Sample daily activity chart](community-activity-sample.png)

> **Explore statistics ▾** · **Reporting period ▾** · **Breakdown ▾**
> Home · Back · Refresh · Close

> **PCL | Community Milestone**
> **250 standard games** • Since launch
> Thank you for helping Prim Customs League grow.
> Next milestone
> **Standard games** · 250 / 500
> ▰▰▰▰▰▰▱▱▱▱▱▱ 50%

## Voice time

When the bot is ready it begins observing ordinary voice channels in the configured membership guild. Tell members before rollout that the bot counts presence for community totals and personal Wrapped highlights. This starts at deployment even with the panel paused or unconfigured. The first season can be partial. Earlier activity cannot be reconstructed. Match statistics still require their normal rollover.

Every human in an eligible voice channel contributes one second per second. Ten people for six minutes add one community hour. Solo, muted, deafened, streaming and match-room presence all count. Bots, reserved test accounts, Stage channels and the server's designated AFK channel are excluded. Discord's AFK setting determines the exclusion, independent of the channel name. An eligible room move preserves the session. Leaving or going AFK ends it. Voice access is managed by Discord, without another role filter.

The overview and Explore home show aggregate totals only. Days, Monday weeks and months use Eastern time. The season follows the active PCL season UUID. Lifetime and the concurrent peak survive rollover. Connected counts describe the last checkpoint at panel refresh. The existing automatic panel cadence is 25 minutes. Use Explore → Refresh for a newer snapshot. A stale checkpoint hides the connected count.

PostgreSQL setup adds voice_clock, voice_days and wrapped_voice. The first two hold guild counts and daily totals, the third holds [private seasonal counters](pcl-wrapped.md#private-voice-highlights). No channel or audio history is stored. The bot checkpoints every 30 seconds and retries failures from up to 2,048 recent in-memory observations. A crash can lose uncommitted time. Disconnects, unavailable guilds and observation gaps over 90 seconds break sessions. Restarting counts from the new observation. Do not infer offline time.

For acceptance use an isolated guild and database. Move a solo deafened human between two ordinary rooms, add another human, then move the first into the designated AFK room. Check summed member time, peak and refresh. Reconnect the bot and verify no offline credit. Confirm a rollover preserves lifetime and only an eligible requester can see their own released season. Roll back by restoring the prior bot version and preserving the additive tables.

## Reporting rules

- A committed rollover receipt supplies the successor UUID and timestamp. No preview, deadline, failed transaction or bot restart begins tracking. Tracked history starts there. Each future rollover stores the ending eligible rating aggregate, preserves previous seasons and opens the successor. Registration and Verified totals are current snapshots. The registration count excludes reserved test IDs. New registrations count first successful signups observed since activation.
- Standard participation counts official completed 5v5 rosters with ten distinct player IDs. No alias lookup or match reconstruction is used. Test rosters, cancellations, unsupported queues and duplicate results do not add games. A result rollback reverses the fact and counters within the same transaction. Player appearances divided by distinct participants gives games per participant.
- Active means one qualifying result within 336 elapsed hours. Calendar days, Monday weeks, months and two-hour peak blocks follow America/New_York. Last 7, 14 and 30 days include today. Comparisons end at the equivalent local time in the prior period. Early windows can be partial from launch. Season growth compares completed tracked seasons only.
- The explorer covers Overview, Activity and Participation, Rating Distribution, Game Modes, Match Balance, Role Preferences, Season History, Community Records, Community Milestones and Mayrams. Dates and seasons filter historical facts. Ratings, role preference snapshots, active-now and current membership remain clearly separate. All tracked history excludes pre-activation data.
- Rating and preference snapshots use the standings membership filter. Only positive initialized ratings are distributed. The shared PCL converter ends at Master. Master+ covers the upper range because Grandmaster and Challenger have no separate PCL rating thresholds. Mayrams uses its own MMR and participants. Never combine the two ladders.
- Open, Emerald and Diamond identify queue rules. Balanced and Captains Draft identify formation. Average wait uses known queue creation to team finalization. Ready rates include observed passes and confirmed timeouts, excluding interrupted checks. This optional listener can miss an event during downtime. Missing evidence is omitted.
- Team totals and assigned ratings come from the final team snapshot before rating updates. Gap is the absolute difference. The existing lane limit is captured per game. Equal teams count for side win rates and are excluded from favorite and upset rates. Full aligned lanes are required for lane statistics. Fill is separate from explicit preferences. Queue-forced Fill retains the original preference when available.
- The record page shows the value and ties. Names require explicit public sharing, current eligibility and visibility of the whole tied group. Small sensitive breakdowns are suppressed. There are no website routes or changes to website statistics visibility, title ownership or Wrapped release controls.
- Reports are serializable and independent of Discord. The worker edits only changed content on the 25-minute cycle. The public timestamp reflects the last content update. Staff diagnostics also record successful unchanged checks. Private sessions replace prior chart attachments when navigating.

## Milestones and delivery

| Category | Scope | Defaults |
|---|---|---|
| Standard games | Lifetime tracked | 100, 250, 500, 1000, 2500 |
| Verified members | Lifetime high since launch baseline | 100, 150, 200, 250, 500 |
| Unique standard participants | Season UUID | 50, 75, 100, 150 |
| Standard games today | Eastern date | 10, 15, 20, 25 |
| Standard appearances | Lifetime tracked | 1000, 2500, 5000, 10000 |
| Mayrams | Lifetime tracked | 50, 100, 250, 500 |

Only future threshold crossings while announcements are enabled create deliveries. Existing Verified membership forms the launch baseline. Changes to targets do not backfill prior milestones. Recrossing an announced target after rollback never sends a second message. Previously posted announcements remain in history.

The additive PostgreSQL tables are `community_config` (settings, revision, last successful snapshot and post), `community_cycles` (season boundaries and rating summaries), `community_events` (prospective facts), `community_counts` (scoped counters) and `community_delivery` (unique threshold deliveries). Keep all five together in backups. Indexed event sequences support incremental reads. Corrections invalidate the local cache. One advisory lock serializes publishers without a database transaction across Discord calls. Sends use stable markers, nonces and a persisted intent. A lost response triggers a history check before retry.

## Troubleshooting and rollback

- **Unconfigured or preseason** — Save settings before the next transition. Do not run a rollover just to test this feature.
- **Degraded** — Check channel visibility, Verified role, member intent, database access and the existing dashboard's Attention Required section. Temporary read errors retain the last good post. Overly broad visibility triggers an attempt to hide the managed content. Restrict channel access manually if the bot cannot edit.
- **Missing post** — Restore access to the previous destination, then run `!communitypanel`. Do not purge the channel. If changing destinations, keep the old channel accessible for ownership checks.
- **Failed announcement** — Restore history and send access to the attempted destination. Use Announcement history → Retry failed. An uncertain post is reconciled in its original destination before sending again. Never clear delivery records to force retries.
- **Rollback** — Pause news and the panel, save, and restore the preceding release if needed. Retain all five tables. Avoid rolling over or playing competitive games while capture is absent. Such a gap cannot be reconstructed by this feature. Check the season receipt chain before resuming. Never reset competitive ratings or repeat a committed rollover for a display failure.

## Isolated Discord acceptance

1. Try an unsafe channel and a missing bot permission. Confirm actionable diagnostics and no permission changes.
2. Configure a safe destination and inspect the preseason panel. Confirm a moderator cannot change settings and an unverified member cannot open the explorer.
3. Navigate with two Verified accounts simultaneously on desktop and mobile. Check all pages, time ranges, options, back, close, chart fallback and role revocation. The public overview must stay unchanged.
4. In a disposable guild and database only, test an authorized rollover, a standard result, a draft, Mayrams, cancellation, test mode and rollback. Compare counts with the official results.
5. Set small future thresholds in isolation. Verify a single announcement, restart recovery, loss of send access, retry and no mentions. Reconnect, delete the panel, repair it and check the next automatic refresh.
