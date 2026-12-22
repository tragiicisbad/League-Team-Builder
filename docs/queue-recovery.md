# PCL priority requeue

Use green **JOIN** and red **LEAVE** on the Discord signup card. Green **READY** confirms once for this check. Red **DECLINE** leaves the queue. Adding or removing emoji has no effect. Website participation remains available. No reaction permission is required.

All standard 5v5 queues using the ready check keep their signup post, mode and original expiry. On a three-minute timeout confirmed players retain their relative signup order. The first eligible waitlisted members fill the vacancies in FIFO order. Remaining players keep their waitlist order. New joins come last. Retention gives no role, team or captain advantage.

Every full replacement roster gets a new message, identity and three-minute window once the integrated controls are published. **All ten players must confirm again.** The old post expires. Website confirmations include the displayed check ID. Refresh older browser sessions before confirming. If removed, select JOIN again or use the normal website join. With no confirmations, only eligible waitlisted members carry over. Automated recovery never extends the original queue lifetime.

A voluntary departure invalidates that check, preserves the remaining roster and fills vacancies. A reset, interrupted publication, lost Discord connection, missing check post or unreliable button delivery cannot produce penalties. During a temporary gateway disconnect the same check keeps acknowledged confirmations until its deadline. If it remains incomplete, preserve the roster and retry with a fresh generation when connected. A worker restart during an unfinished ready check requires fresh confirmations. Test queues bypass automatic checks. Captains Draft starts only after unanimous confirmation and keeps its established captain policy.

Once all ten confirm, the completed timer leaves the queue before the bot posts the draft. The bot saves the latest published draft in the existing queue snapshot. After a restart, the same eligible roster can continue on the original Discord message within the remaining 15-minute draft window. Picks, published role assignments and the first team confirmation survive. Captains should reopen **Assign Roles** for a new private menu. Restarting does not extend the deadline.

A changed lineup or expired checkpoint follows the normal queue rules. A full eligible lineup must confirm again. While a valid draft checkpoint exists, a Discord fetch or edit failure instead holds that roster for recovery through the remaining draft window.

## First-opening notifications

An intentional new signup (queue selector, staff dashboard, or a fresh `!queuepost`) includes a single role notification in the signup card. Emerald and Below allows only **@Chuds**. Open, Diamond and Up, Captains Draft and Mayrams allow only **@Verified**. A missing or duplicate intended role suppresses the ping without blocking signup. No fallback to the other role, user mentions, or everyone/here mentions is allowed.

Refreshing or replacing an existing card, restoring a saved signup, automatic waitlist promotion and result rollback do not announce a new opening. Opening a second signup while a match is in progress follows the same mode-specific rule; the existing match, votes and predictions are unchanged.

Owner acceptance (Discord only after verifying the running revision): check that the target role can be mentioned by the bot in the queue channel (Chuds is created non-mentionable by default, so the bot requires the relevant channel permission unless the role was separately made mentionable). No role permissions are changed by this feature. Open each queue mode, check the intended role is notified and the other never is; repeat a refresh, restart/recovery and a second signup while a match is running. Member notification settings can still suppress delivery. If the initial Discord send itself succeeds but its response is lost, a manual retry may notify again; this change does not introduce a delivery journal.

## Signup delivery and single-worker operation

Discord JOIN and the website acknowledge a position only after a successful queue checkpoint and verification of the bot-owned Discord post. If synchronization is pending, check the current roster or press **JOIN** again. This leaves existing positions in place. Repeating JOIN checks Discord even if the player is already enrolled. A concurrent withdrawal or eligibility change can change the final response. The waitlist still shows its first eight entries or fewer when space is limited.

One writer serializes signup renders, including dashboard refreshes. A changing roster is checked again after asynchronous work. Failed synchronization is retried by the existing persistence loop after 2, 4, 8, 16, 32 and then 60 seconds, subject to connectivity and Discord limits. Fresh user actions may retry sooner. An integrity check runs about once per minute while an active signup exists. Unchanged cards avoid a Discord edit. A confirmed unknown-message response allows replacement. A permissions failure, transient outage or ownership mismatch never authorizes a repost. If the signup disappears mid-check, a replacement retains confirmations and marks delivery uncertain. A full eligible queue retries ready startup under the original queue rules.

**Queue Diagnostics** shows the most recent delivery state, consecutive failures and local worker lock. Look for `Signup sync failed` and the phase, error class and Discord status/code. For checkpoint failures, check database availability and snapshot ownership. For fetch or edit failures, verify channel access, message history and send permissions. Use **Refresh Queue Panel** after repairs. Never clear the queue to fix visibility. During a database outage a pending in-memory change cannot survive a process loss until the checkpoint succeeds.

### Railway rollout and rollback

- Use one bot replica and a direct or session-sticky PostgreSQL connection. The gateway now reserves one extra database session for advisory lock pair (775408, 1). No new variable or schema migration is required. Transaction pooling cannot guarantee ownership.
- Deploy in an idle window. Old builds do not take this lock. Verify the prior deployment has stopped and no independent client runs the same bot. A new worker waits before Discord login and web startup while another updated worker holds the lock. Check any HTTP health gate that might wait for the new worker before draining the old one.
- Confirm one acquisition in the active worker logs and one granted lock on the bot database using the read-only query below. A standby does not process events. If the session becomes unhealthy the gateway shuts down so a fresh process can restore the saved queue. Do not force-unlock or terminate an active session.
- In a staging guild, deny an edit during JOIN, retry with the same player and verify one slot. Delete the signup and confirm one replacement. Repeat with ten concurrent joins in each mode. Confirm one ready check, waitlist order, unchanged game IDs and no duplicate receipt after restart. Verify website errors report pending sync.
- Roll back only after queues are idle and saved. Return to the previous revision with exactly one bot worker. The saved queue format is unchanged.

```sql
SELECT count(*) AS queue_owners
FROM pg_locks
WHERE locktype = 'advisory' AND granted AND classid = 775408
  AND objid = 1 AND objsubid = 2
  AND database = (SELECT oid FROM pg_database WHERE datname = current_database());
```

## Recover a queue without clearing it

Open **Staff Dashboard → Queue**. Check the game number first. The controls apply to the current signup, even when another match is running. A changed roster or game invalidates an older confirmation.

- **Queue Diagnostics** shows confirmed and pending responses, delivery uncertainty, outstanding retirement edits, draft progress and recent checkpoint timing. The persistence interval includes sleep, I/O and scheduling time. It is not a pure event-loop latency measurement.
- **Refresh Queue Panel** redraws the existing signup without starting another check. Use the regular missing-signup recovery if Discord deleted the post.
- **Repair Ready Check** retries failed final edits and checks the last 50 channel messages for expired bot-authored standard checks with recognizable controls and a past deadline. It refreshes a live check in place. Only a confirmed missing message can be replaced. The deadline and confirmations stay unchanged and uncertain delivery exempts that check from enforcement.
- **Refresh Draft Controls** rebinds the current public message. Captains reopen **Assign Roles** to replace stale private menus. Missing roles appear beside each team. Changing one side leaves the other side confirmed.
- **Resume Interrupted Draft** also permits replacing a verified deleted draft post using its unexpired saved picks, roles, confirmation state and auction. If Discord denies access, restore permissions first. Do not clear the queue or start a fresh draw as a repair.

Final ready edits are retried with backoff up to five minutes. Pending edits travel in the existing queue snapshot. Repair skips the current active message and validates guild, channel, bot authorship and ready controls. The queue timer and draft callbacks still reject obsolete interactions independently of appearance. No migration or new setting is required.

### Isolated Discord acceptance

1. In a staging guild, use ten eligible fictional accounts plus a waitlisted replacement. Confirm nine, interrupt the final edit, then restore permissions. Check the old controls disable, the nine stay in order, the replacement joins and the new counter starts at zero.
2. Disconnect briefly after two acknowledgements. Reconnect before expiry and finish the check. Separately restart the staging worker mid-check and confirm everyone must respond again with no penalty.
3. Finish all picks. Have both captains rapidly assign roles, reopen a menu and try the older menu. Confirm a changed lineup requires review. Confirm both teams together and verify exactly one match and one result post.
4. Restart staging during bidding, picking, partial roles and one confirmation. Exercise the dashboard repairs, including a deleted draft post. Confirm the original deadline, picks and roles survive. Check a second active game and its result controls remain unchanged.
5. Before deployment check the bot service logs, instance count, disconnects and database latency. Deploy only in an idle window. Roll back to the previous build in an idle window if needed. Avoid rolling back with pending retirement edits because older workers ignore them.

## Persistence and rollout

Run one bot worker for the shared queue. PostgreSQL startup reuses bot_queue_state and ticket_activity. The text snapshot now preserves insertion order and records test mode and the ready generation, mode, roster, confirmations, message and deadline. Earlier sorted snapshots cannot reveal their original signup order. Finish any existing game before the approved rollout. Do not clear historic tables.

A restart discards previous confirmations and preserves the saved queue. An expired queue closes before any new launch. The recovery transaction locks the saved generation, records private activity and commits the new ordered snapshot together. If PostgreSQL is unavailable, restore connectivity and inspect the live panel before any staff reset.

Deploy the bot and its static website together after authorization. No changes to the reference React app are required. To roll back, pause intake, let any active game finish, stop the worker and roll back bot and website to the same approved revision. Older builds may depend on reactions. Verify permissions and recovery in isolation before reopening intake.

## Isolated Discord acceptance

Use a test guild, separate bot and disposable database. Confirm the bot can post messages, embed links and read history with Add Reactions denied. Verify the private activity destination separately.

1. Queue ten accounts in a nonnumeric order. Confirm nine, let one time out and check the original panel shows nine retained positions. Rejoin normally and verify all ten must confirm again.
2. Repeat with three waiting, then with seven confirmations and two waiting. Check FIFO, remaining vacancies and a second independent timeout. Try zero confirmations and confirm normal expiration still wins.
3. Mix web and Discord confirmations. Replay an old web request and try a stale button. Remove an active signup, lock or cancel a queue during publication and check the prior timer cannot change the replacement.
4. Restart during a check. Delete a check post, disconnect the gateway and interrupt the database separately. Restore access and confirm positions survive, without duplicate panels or punishments.
5. Exercise Open, Emerald, Diamond, Mayrams and Captains. Check that a failed check starts neither team generation nor a draft. Confirm normal game and result controls after all ten respond.

6. Add and remove a checkmark manually on both posts. Verify unchanged membership and progress. Try duplicate READY clicks and DECLINE. Check that every completed, interrupted or expired check has disabled controls.
7. On a Captains signup, verify the drawn pair occupies one fixed rank bracket and is at most 400 PCL apart. Excuse the pair as staff and check both players remain draftable. Double-click Start Draft while delaying the test database. Confirm one draw and private feedback for stale or unauthorized clicks. Choose First Pick, let the other captain choose side, then draft eight players in snake order. Assign all five roles per side from private menus and confirm both teams. Verify one match. Repeat with a side choice first.

## Queue enforcement

The PCL production bot defaults to enforcement when both Railway service and environment IDs match. Other services and environments default off. Explicit `PCL_QUEUE_ENFORCEMENT=true` or `false` takes precedence. Use `false` and restart the worker to disable enforcement without affecting priority recovery. After a service migration, check both IDs in `queue_enforcement.py`. Verify the effective policy privately with `!queuestatus @member` and confirm staff activity is private.

Enabling requires the existing configured membership guild. Set `PCL_QUEUE_COOLDOWNS=10,30,60` for the second through fourth misses in minutes. Three nondecreasing positive whole-minute values no greater than 1440 are supported. Invalid settings disable enforcement. Restart the worker after an approved configuration change.

Only enabled, uninterrupted three-minute checks in the configured guild count. The rolling window excludes events at or before 24 hours ago. One miss earns a private warning, the next three apply the configured cooldowns, and a fifth requires a staff decision. Automatic cooldowns expire at their UTC deadline. The review remains until resolved. Disabling enforcement stops recording and gating without erasing history. Re-enabling honors still-active restrictions without reconstructing disabled checks.

Queue startup creates `pcl_queue_misses` (per generation and member, UTC time, policy, notification and forgiveness state) and `pcl_queue_limits` (per guild and member, cooldown, review and version). There is no backfill. Recovery and penalties commit together. Keep both tables on rollback. No player registration, rating, history or role is modified.

No strikes apply for a changed roster, voluntary departure, reset, cancellation, queue expiry, sandbox, test fill, missing panel, publication failure, restart, disconnect, failed button acknowledgement or interrupted database write. Missing member access, active timeouts and uncertain timing also exempt participants. Recovery requires an intact bot post with enabled READY and DECLINE controls, an uninterrupted connection and matching stored confirmations. These checks cannot prove a member read the post. Disabled DMs fall back to authenticated queue status. Delivery failures go to private activity. Do not post a player's history in public.

For isolated acceptance, test one through five misses with fictional accounts, including a closed DM inbox. Compare button and authenticated web admission, eligibility on restoration and waitlist promotion. Verify the private history remains absent from public queue and failed-check embeds. Never enable penalties in production for testing.

## Private commands and staff decisions

Run staff commands in a private staff channel. Prefix commands send results by DM. Do not put a reason in the channel. When DMs are unavailable, players can use `/cooldown` for an ephemeral reply or view their authenticated queue status. Staff must enable DMs to use the decision forms.

| Command | Purpose |
| --- | --- |
| `!cooldown` or `!strikes` | Personal eligibility, active strikes, rolling expiry, escalation policy, cooldown or review. |
| `!queuestatus @player` | Staff inspection of the selected member. |
| `!forgive @player` | Choose an active miss, enter a reason and preview the reduced count and timer. |
| `!clearcooldown @player` | Clear only an active automatic timer. Preserve the miss history and any review. |
| `!resolvequeuereview @player` | Resolve the mandatory review after the staff decision. Existing strikes and independent eligibility gates still apply. |
| `!queuepenalties` | Page through active restrictions and recent private activity, ten entries per page. |

The bot rechecks existing PCL staff permissions in the configured guild. A different moderator must handle their own case. Enter a private reason in the form and press **Confirm decision** after checking the preview. **Cancel** makes no change. Stale or expired previews require a new command. Forgiveness recalculates the latest remaining timer using the recorded schedule, without extending it or reinstating a cleared timer. Staff review can only be cleared by a dedicated decision.

Verify these actions in isolation before enabling enforcement. Remove a staff role between opening and confirming a preview, submit two competing decisions and check exactly one commits. Test the fifth miss after the rolling window expires, check that review persists and verify a separate moderator can resolve it. Audit the private activity log. Disable the feature and restart if enforcement needs to stop. Preserve all records for reconciliation and obtain authorization before re-enabling or rolling back.

## Match handoff and result recovery

Use one text channel named `queues` and one named `match-history` in the configured server. The bot needs View Channel, Read Message History and Send Messages in both. Use the five-option **PCL | Custom Games** panel to start a signup. It supports Open, Emerald, Diamond, Mayrams and Captains Draft.

Teams, swaps and voice instructions stay in #queues. The generated teams message ID identifies the match. One #match-history container shows that ID, the mode, Discord-local time, both rosters with assigned role icons where applicable, and **Blue Victory** and **Red Victory**. Staff should check the rosters and confirm the winner there. A swap invalidates any outstanding confirmation. The staff command `!result blue` or `!result red` also requires #match-history. Other channels receive no result. For a misplaced prefix command, enable DMs to receive guidance.

The same history post becomes the final card, including applicable rating changes, promotions, demotions and voice recall. The winning side and recording staff member replace the buttons, with automatic credit for tournament results. A test fill shows the chosen side and **Test match, no ratings changed** without creating an official result. When the game finishes, eligible waitlisted players retain priority in the successor signup. Without waiters the signup closes and a fresh selector replaces the previous launcher at the bottom of #queues. A cancelled game retires its result controls. The bot rejects clicks on obsolete panels, even if Discord prevented their removal.

### If a result is missing

**Leave the game active.** After the bot locks teams it saves both lineups and the signup ID. It records the team post ID immediately after Discord responds. On restart and about every 30 seconds while a post is pending, it checks for a matching bot post and retries missing scoring controls. The check uses the game number, mode, both lineups and ratings. No player needs to ready up again after teams lock.

If #queues history is unreadable or multiple posts conflict, resolve that first. The bot can only send a missing lineup for a saved publication attempt after it has checked the channel. Older snapshots and tournament games must have an existing team post to recover this way. Automatic repair never chooses a winner, reopens betting or restores a cleared queue.

1. Check **Staff Dashboard → Matches** for the active history link or a repair alert. Restore the channel and the three bot permissions. Resolve duplicate channel names.
2. Choose **Repair result post**. This restores the pending roster or retries delivery of a committed result. Confirm only a still-pending game. An automated tournament result can retry through Riot polling. Review interrupted tournament processing before any manual intervention.
3. If delivery failed after the result committed, retry delivery or reconnect the worker. Never record another game to repair a Discord post. Regular results checkpoint the final card in the same transaction as the result. Mayrams uses its saved winner and changes. No historical replay or schema migration is needed.
4. For a wrong regular result, use the existing rollback in the same process before a new signup changes the roster. Review the restored post in #match-history and enter the corrected winner there. A rollback does not recreate finished voice lobbies.

### Isolated acceptance

Use fictional players on a staging bot with an isolated database. Complete a balanced game and Captains Draft, then repeat with Mayrams and a test fill. Confirm there are no winner controls in #queues, both rosters match and the footer opens #match-history. Swap two players before confirming a regular game and check that an older confirmation fails. Try a misplaced result, a double confirmation and a restart. Verify one final history card, no active result buttons and one usable idle launcher. Repeat with a waitlist, a cancellation and a temporary denial of history access. Check FIFO order, recovery through Matches and the normal voice recall. Check automated results only with an isolated Riot fixture.
