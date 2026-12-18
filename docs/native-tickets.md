# Native signup tickets

This pilot is opt-in and can run alongside Tickety. Use an isolated Discord bot application, test guild, and separate PostgreSQL database. Use fictitious player profiles. Keep credentials in private environment configuration.

For Railway setup, startup errors, and a source-based decision tree, see the [Railway ticket handoff](railway-ticket-handoff.md).

## Configure the pilot

1. In the test guild, create a visible panel text channel, a **Tickets** category, and a separate staff-only archive text channel. Turn off View Channel for `@everyone` in the archive. Grant it to the two support roles and the bot. Remove unrelated role and member grants. Discord administrators retain their platform-level access.
2. Enable Developer Mode in Discord and copy the test guild, panel channel, category, archive channel, and the actual support role IDs. Set these environment variables on the test bot:

   ```dotenv
   NATIVE_TICKETS_ENABLED=true
   NATIVE_TICKETS_GUILD_ID=<test guild ID>
   NATIVE_TICKETS_PANEL_CHANNEL_ID=<panel text channel ID>
   NATIVE_TICKETS_CATEGORY_ID=<Tickets category ID>
   NATIVE_TICKETS_ARCHIVE_CHANNEL_ID=<staff-only archive text channel ID>
   NATIVE_TICKETS_SUPPORT_ROLE_IDS=<Admin role ID>,<Moderator role ID>
   TICKET_ACTIVITY_CHANNEL_ID=<staff-only activity text channel ID>
   PCL_MEMBERSHIP_GUILD_ID=<same test guild ID>
   ```

   Select the support roles explicitly. The native ticket permission check accepts guild administrators and members with a configured role ID. It does not alter the existing command permission rules or infer support status from a role named `Admin` or `Moderator`.
3. Configure the test bot's `DISCORD_TOKEN` and `DATABASE_URL`. Enable Server Members and Message Content in the test application's Developer Portal and invite the bot with the `bot` and `applications.commands` scopes. Grant it Manage Channels and Manage Roles as needed to create private channels and set overwrites. Grant View Channel, Send Messages, Embed Links, Read Message History, and Pin Messages in ticket channels, and Attach Files in the archive. Permit configured support-role mentions in the ticket category if those roles are not mentionable. Place the bot above the rank and queue roles it syncs during signup. To register `/signup` for a fresh test application, start it with `SYNC_SLASH_COMMANDS=true` for the initial sync and then restore `false`.
4. Start the test bot using `python bot.py`. As a guild administrator, run `!ticketpanel publish` in a channel the bot can read and reply to. The embed appears in the configured panel channel. Re-running the command refreshes the same panel. `!ticketpanel disable` removes the active panel controls and stops new intake while existing tickets remain usable. To disable all native ticket interactions, set `NATIVE_TICKETS_ENABLED=false` and restart. Leave Tickety in service.

## Progressive registration card

The pinned Components V2 card shows **Register Your Roles → Sign Up** and **Link Your Account → Submit OP.GG** together. Complete either first. Submit one profile for the account with the highest Solo/Duo peak in the last 12 months. Players can use the private URL form or paste a link in the ticket. Staff using the same button get the existing staff evidence form. A form submission records the interaction ID and time without creating a chat message to scan for edits. Public profile consent remains separate.

Each finished instruction disappears on refresh. Before ratings are saved, **Edit Roles** and **Update OP.GG** sit beside existing information. After ratings, use `/signup` where permitted, paste corrected evidence or use the staff preview. Corrections retain the original evidence and can require fresh review. The integrity warning remains until verification. The submitted account and region link to OP.GG and League of Graphs inline. **View Profiles** still lists all evidence.

The staff rows contain **Claim · Close · View Profiles · Set Peak Rank** and **Manage Ticket · Verify**. Green **Verify** becomes available after a current staff-reviewed rating save with valid evidence, no conflicts and no pending sync. It rechecks the active ticket, staff membership, assignment and review on click. Only authorized staff or a [self-managing administrator](admin-self-management.md) can verify, and only the claimant can use this shortcut on a claimed ticket. It grants no public account approval. Returning players still use **Review Return**.

After verification, the button reads **Verified** and is disabled. The card reflects the existing five-minute countdown and cancellation. Use the existing confirmation controls to cancel or resume. The worker updates existing open cards in place on recovery. No re-registration, schema change or new configuration is needed.

## Discord acceptance walkthrough

1. Click **Create Signup Ticket** as a member with no support role. Check that the channel name begins `signup-ticket-`, the welcome message is pinned, and only the creator, bot, configured support, and guild administrators can access it. Test with a separate unrelated member. Click twice and confirm that one channel exists and the second click privately links to it. Two simultaneous requests may get a retry response until the first finishes.
2. Click **Sign Up** on desktop and mobile. Check the one-account instruction and competitive integrity warning. Submit a fixture URL such as `https://op.gg/lol/summoners/na/Example%20Player-NA1` in a private test ticket. Use **Submit OP.GG** and repeat on another ticket by pasting the URL. Test both completion orders. Check that only unfinished instructions remain and profile links appear once inside the card. Confirm the checklist updates without a final confirmation button. Close a partially completed signup menu and reopen it. Repeat with existing signup, `/signup`, and website signup. Existing lane ratings and season gains should survive a preference update. Verify staff cannot use another owner's Sign Up button and that ordinary staff chat links are ignored; only the explicit staff submission control adds evidence for the owner.
3. Click **Claim** as each of two support staff members. The first claim should persist and the second should be rejected. Confirm that an unrelated role named `Admin` does not grant access unless its ID was configured. Restart the test bot and exercise the existing panel and ticket controls again. Unpin or delete the welcome message and allow up to two minutes for repair. Delete a disposable test channel and verify that a subsequent click can create a replacement.
4. Post test text and an image. As a non-administrator owner and then as a non-staff member, confirm that **Close** cannot start a closure. As separate staff, click **Close → Cancel** and confirm the ticket stays open. Repeat with **Confirm Close**. Check the private archive for the text transcript with authors and timestamps, no copied images and no mentions. Confirm the original channel disappears and the staff log identifies the moderator and closure time. Reopen a fresh ticket and submit the sample URL again before the next check.
5. Post a duplicate URL as `https://www.op.gg/summoners/NA/example%20player%23na1/?view=ranked` and check there is one profile. Post another fictitious profile and check **View Profiles**, the pinned review notice, and the staff log. Edit or delete a submitted message and verify the prior evidence remains. Test that an invalid OP.GG page followed by a valid link does not count as two accounts, and that submitting an identity matching another test player's linked Riot ID triggers private review.
6. Verify activity logs for creation, claim, submission, manual review, and closing. Keep the activity destination separate from the transcript archive and restrict both to support roles and the bot. The activity channel needs View Channel, Read Message History, Send Messages, and Embed Links. Temporarily revoke its Send Messages permission, perform a ticket action, restore access, and verify the pending event arrives exactly once. Use **Assign Verified** through the existing editor to test the verification activity hook.
7. With an isolated member's open ticket, remove the test member from the test guild or have them leave. Verify the transcript is uploaded before deletion. Repeat with a retained closed ticket, a leaderboard-only member, a member with both, a member with neither, and the claiming moderator. A departing moderator's claims must not delete tickets owned by others. Confirm logs show actual outcomes and that rankings move up without any changes to stored player ratings or history.
8. Repeat with archive Attach Files revoked, then with channel deletion unavailable. Confirm the appropriate pending failure is logged, the channel is retained if archive fails, and permission restoration leads to deletion without re-uploading the transcript. Repeat with the bot offline during departure and restart it. Have another test member rejoin while cleanup is pending and verify the delayed deletion is cancelled. Run the leaderboard-only case with native tickets disabled and `PCL_MEMBERSHIP_GUILD_ID` explicitly set.

## Staff ratings and verification

Use the **View OP.GG** and **View League of Graphs** links to inspect account evidence. In `!edit`, **Check Ranked History** opens the authorized staff preview. The bot does not retrieve live rank history. See [Ranked history for onboarding](ranked-history.md) for the rolling-window rules, sandbox scenarios, and provider limitations.

Use a second account for staff. Only a self-managing administrator may approve their own real ratings. The ticket uses configured support access and the player editor uses its existing staff rules.

1. From the pinned message select **Set Peak Rank**. Alternatively, run `!edit @player` and select **Set Peak Rank**. The editor works without a ticket or public profile. OP.GG is preferred, and an approved public profile can serve as evidence. Ordinary staff chat links are ignored by intake. Use **Submit OP.GG** on the ticket or in the preview to enter a profile privately on the player's behalf. Evidence stays private until separately approved via **Approve Public OP.GG** or **Manage OP.GG**. Approval retains the editor's existing staff permission check. Staff submissions outside tickets remain private editor evidence. Changing evidence refreshes the preview and requires a new resolution for any flagged cases.
2. Review the submitted accounts, any warnings and the saved preferences. Select the highest qualifying Solo/Duo tier and division in the last 12 months across all accounts. Staff confirm history and ownership manually. Use **No Qualifying Peak** for unranked, Flex-only or missing history.
3. Inspect the five proposed ratings and overall. For Iron through Diamond, the primary gets peak. A specific secondary gets two divisions below peak and the other three get four below. With voluntary **Secondary Fill**, all four non-primary roles (including the avoided role) get two divisions below peak. Suggestions stop at Iron IV (0). **Adjust Ratings** opens five editable inputs prefilled from the preview. Use the existing staff scale of 0 through 4800. For Master, Grandmaster and Challenger, enter the confirmed Solo/Duo peak LP. The preview starts at 2800 for 0–200 LP and adds 200 per additional 200 LP bracket, up to 4800. The primary gets the bracket rating, secondary gets 200 less and the remaining roles get 400 less. Voluntary Secondary Fill gives each non-primary role 200 less. No lane goes below 2800. For example, Master 429 LP with Mid primary and Top secondary proposes Mid 3200, Top 3000 and 2800 elsewhere. Review the proposal and use **Resolve Review** before applying. Enter all five manually for primary Fill, forced matchmaking overrides, unresolved preferences or no qualifying peak. Correct invalid registration first. Use **Resolve Review** only after resolving every flagged exception. Record the reason without sensitive details. Adjustments reset review. **Change Peak** starts over and **Cancel** discards the proposal.
4. **Apply Ratings** replaces all five ratings and syncs rank roles while leaving Verified unchanged, including when OP.GG is missing. **Apply & Verify** also confirms the Verified role. Without identifiable submitted or approved evidence it opens **Manual Verification Override**. Confirm only after checking the player's eligibility and the pending proposal. Canceling has no effect. The confirmation expires and is invalidated by relevant changes. Missing-evidence confirmation is separate from **Resolve Review** for account and rating exceptions. Confirm the pinned checklist shows a completed account review and only the staff log identifies the override. For a ticket without evidence, use Set Peak Rank for the manual override instead of the standalone **Assign Verified** action.
5. Test **Apply Ratings** with valid evidence. Confirm the card has no player instructions, five ratings and an enabled green **Verify**. Check that a non-administrator owner and a different non-claimant cannot use it. Change evidence and check that a stale click fails. Review again, then click **Verify** twice as the claimant. Expect one verification and one five-minute countdown. Cancel, restart, confirm the same card and cancelled state, then resume. With missing evidence the shortcut must stay disabled and **Apply & Verify** must still require explicit override confirmation.
6. To exercise recovery in isolation, temporarily move Verified above the bot. Expect saved ratings and a pending event without completed verification. Restore the hierarchy, reopen **Set Peak Rank**, then use **Retry Discord Sync**. Confirm a single completion event. A changed player or evidence snapshot requires new review. After restart reopen expired private views. Never treat a pending operation as completed.

The core schema creates `pending_rating_sync`, `staff_opgg_evidence` and the staff activity table. Ticket setup adds `ticket_ratings`, including the additive `manual_override` flag. The private staff evidence rows record the target, ticket scope when present, submitter, canonical account and time. The pending record stores the saved snapshot fingerprint and action details, including override intent when confirmed, until synchronization succeeds or a new review replaces a stale action. Failed checklist delivery uses existing ticket recovery. No additional environment variables are required.

## Staff ticket management

**Claim** an open ticket before using **Manage Ticket** on the pinned checklist. The private menu expires after two minutes. Reopen it after a restart or a change. Only the current claimant can release, transfer or rename the ticket. Other staff, including administrators, cannot take over an existing assignment. An owner who is the server owner, a Discord Administrator or a member of **Admin** may claim and manage their own ticket. Existing close permissions remain separate.

- **Unclaim Ticket** returns the ticket to the staff pool. A new claimant must use **Claim**.
- **Reassign Ticket** transfers the ticket to another current support member or administrator. The bot checks both members again and rejects bots, the ticket owner and self-transfers.
- **Rename Ticket** changes only the channel name. Use a player-safe name starting with a letter or digit and containing at most 100 ASCII letters, digits, underscores or hyphens. Names are lowercased. Do not include private reasons. The channel ID and managed topic stay intact.
- **Close** and **Close Now** offer **Closure Reason** in the private confirmation. Enter an optional staff-only reason and then click **Confirm Close**. The bot saves the reason in private activity when closure commits. Cancelling discards the draft. The reason stays out of channel messages, deletion audit text and transcripts.

Native ticket startup creates `native_ticket_management` with the latest staff action ID, moderator, channel and pending rename information. No configuration changes are needed. Assignment changes and their private events commit together. If Discord loses a rename acknowledgement, recovery compares the actual name to the saved request. Check **Ticket rename unconfirmed** before retrying. Recovery never blindly repeats a rename. Before rolling back, finish outstanding renames and preserve the table and staff activity.

### Isolated management acceptance

1. Claim as one support member. Test another staff member, the ticket owner, a bot and an unrelated member as transfer targets. Only a different eligible human staff member should succeed. Confirm private activity records the owner, ticket, prior and new assignments, actor and time.
2. Reopen a stale menu after reassignment and after removing the actor's staff role. Confirm both fail. Release and reclaim, restart the worker, and check the pin and menu.
3. Rename the ticket. Verify its topic and ID are unchanged. Repeat with Manage Channels denied and check private activity. Confirm verified countdown controls still work after a rename.
4. Enter a distinctive fictional closure reason. Cancel once and confirm once. Verify exactly one private reason, no player-visible reason, and one archived transcript before deletion.

### Proposed recovery for archived cases

No reopening control is enabled. A deleted channel cannot be restored. If approved, staff would select the original ticket ID, verify the private archive and member identity, and record a private reason. Under the existing guild lock, check pending cleanup and the unique active ticket constraint. Use any existing active ticket or create one new private channel with a fresh ID and managed marker. Link the old and new ticket IDs in staff activity only. Never copy private evidence into the new channel or alter the old transcript. Decide who may authorize a linked case and how to handle abandoned claims before implementing recovery.

## Player inactivity reminders

Tickets default to **Waiting for staff**. A silent ticket alone never starts reminders. The current claimant must post an unedited request in the private channel, then choose **Manage Ticket → Await Player**. The latest human message must be theirs. Reusing a previous request is rejected. The clock starts when staff choose the control.

- **Await Staff** and **Hold** stop reminders and inactivity closure. Starting again requires a new staff request. A player reply, another human message, signup update, reassignment, release or departure also stops the wait.
- At 24 and 48 hours the bot mentions only the owner in the ticket. Recovery checks roughly every two minutes, matches bot-authored reminder markers after interrupted sends and scans for replies during downtime. Delayed notices keep the full configured gap before the next step.
- **Inactivity closure is off by default.** If the team approves it later, both the original request and the expiry check must allow it. An enabled wait requires two confirmed notices and at least the final response interval before guarded closure. Enabling the flag cannot enroll a wait that started with it off.
- Staff review, account conflicts, pending sync, saved ratings awaiting verification, verification countdowns and cleanup take precedence. Missing member access, a changed request or an uncertain ticket identity requires staff review. Check private activity for **Ticket reminders blocked**. Post a fresh request only after resolving the issue.
- Closure uses the same private transcript and deletion checkpoints as manual closure. Once closure commits, changing reminder settings does not reverse archival or cleanup.

### Optional settings

| Worker variable | Default | Meaning |
| --- | --- | --- |
| `NATIVE_TICKETS_REMINDER_FIRST_HOURS` | 24 | Delay before the first reminder |
| `NATIVE_TICKETS_REMINDER_SECOND_HOURS` | 48 | Target age of the second reminder |
| `NATIVE_TICKETS_INACTIVE_CLOSE_HOURS` | 72 | Earliest eligible closure age |
| `NATIVE_TICKETS_INACTIVE_CLOSE_ENABLED` | false | Leave disabled pending team approval |

Use strictly increasing whole hours from 1 to 8760. Invalid thresholds block scheduling. Before changing thresholds, put current waits on hold. Each due time is persisted when its stage starts. A delay in delivery extends the later deadlines.

### Isolated reminder acceptance

1. In an isolated guild and disposable database use 1, 2 and 3 hours. Keep closure off. Confirm an unanswered player message never starts reminders. Have the claimant ask for information and explicitly select **Await Player**. Check two notices, two distinct private events and no deletion after three hours. Restart between notices.
2. In separate waits, test a reply while offline, a review flag, a missing role, lost player send access, staff reassignment and **Hold**. Verify no inappropriate notice or closure. Check duplicate or stale actions as the owner and another moderator.
3. Only in an authorized isolated test, enable inactivity closure for a new wait. Verify the final response window, two previous notices, private archive and original-channel deletion. Repeat with archive permissions denied and with a replacement ticket. Restore the disabled setting.

## Five-minute verification closure

A new **Apply & Verify**, approved missing-profile override or **Assign Verified** following a matching ticket rating save starts one five-minute countdown after successful synchronization. Applying ratings alone, a role observed on startup, older verified tickets, non-ticket actions and administrator simulations never start one. Missing or stale ticket rating evidence leaves the ticket for staff. An unresolved ownership conflict blocks automation.

The pinned checklist and one private confirmation show the result. The confirmation uses the saved rating snapshot, preferences and a Discord relative deadline. Support staff and [self-managing administrators](admin-self-management.md) can use **Cancel Auto-Close** to keep the channel open without undoing verification. **Resume Auto-Close** starts a fresh five minutes. **Close Now** opens the existing private confirmation. Cancelling that dialog leaves the existing timer unchanged. A committed manual closure or departure supersedes the timer. Rejoining does not restart it.

PostgreSQL stores one native_ticket_completion row per ticket with its original identifiers, verifier, time, review fingerprint, rating summary, notice ID, state, deadline, generation, last staff interaction ID and retry information. Replayed staff clicks cannot reverse a newer decision. If Discord cannot update the notice immediately, the staff decision persists and recovery retries the edit. The worker checks every five seconds while ready. Delivery retries recover the bot-authored marker after a lost acknowledgement. If the first notice could not be delivered before expiry, it grants a fresh five minutes. Normal restarts preserve the deadline. An overdue delivered notice goes through the same checks as a live timer.

Before committing closure the worker checks the original private channel, checklist, confirmation, current membership and Verified role, new evidence, review state, registration, saved ratings and pending sync. A changed review or uncertain identity keeps the ticket open and queues private activity. Check **Automatic closure blocked** events. Transient failures retry after a minute. Cancel the timer while investigating. Use confirmed manual closure after resolving changes that invalidate the original review. Committed closes use the same transcript checkpoints, private attachment checks and cleanup retries as staff closure below. The bot is the closing actor for automatic jobs. Verification and staff controls retain moderator attribution.

### Isolated Discord acceptance

Use a separate bot, guild, disposable PostgreSQL database, fictional registration and two staff accounts. Keep Tickety running.

1. Apply ratings alone, restart and check there is no countdown. Use the editor to assign Verified. Repeat on separate tickets with Apply & Verify, a confirmed override, and a failed role assignment followed by retry. Expect exactly one notice only after success. Compare all six rank labels and values and both preferences. Check the pin and verify no staff rationale appears.
2. Try each control as owner and unrelated member. Cancel as support, restart beyond the deadline and verify the channel stays open. Resume and check the fresh relative deadline. Race a second staff action. Try Close Now, dismiss it and then confirm it on a separate ticket.
3. Restart once before expiry and once after expiry. Check new account evidence, loss of Verified, a changed marker and departure followed by rejoin separately. Confirm unsafe timers never delete a channel. Check staff events and any independent departure cleanup.
4. For a clean expiry, repeat the archival and deletion permission failures below. Compare transcript text, attachment count and staff events. Check a replacement channel, a previously verified ticket and the administrator sandbox remain unaffected.

## Staff-confirmed closure and recovery

Support staff or Discord Administrators can use **Close → Confirm Close** on other tickets. Only [self-managing administrators](admin-self-management.md) can close their own ticket. Confirmation belongs to the initiating moderator and expires after two minutes. **Cancel** leaves the ticket open. An existing role alone never starts a closure. The separate **Close Test** flow for `!testsignup` is unchanged.

The bot records the moderator and request time, restricts posting and archives the transcript in the configured private archive. It checks each saved attachment, the original channel ID, guild and managed topic before deletion. Legacy channels without a token also require the original bot welcome. A channel name, category or copied topic alone is insufficient. No historical closed channels are queued by this update.

- **Archive pending.** The ticket stays active and the channel is retained. Check Read Message History on the ticket and privacy, View Channel, Read Message History, Send Messages, Embed Links and Attach Files on the archive. Check Manage Roles for the ticket permission changes.
- **Deletion pending.** The archived ticket is closed and no longer occupies the player's active slot. Check Manage Channels on that ticket. The recovery loop retries the recorded channel after restart and roughly every two minutes while enabled. A replacement ticket has a different ID and is left alone. The saved transcript is reused.
- **Identity or archive mismatch.** Preserve the channel. Check the original managed topic, archive destination, transcript messages and permissions. Missing or altered proof blocks deletion. Do not substitute another channel or fabricate a marker. Staff can use the activity log to distinguish closure, cleanup failure and deletion.

For isolated acceptance, repeat the close with archive Attach Files denied and then restored. Separately deny Manage Channels on a disposable ticket while leaving the archive usable. After archival, open a replacement ticket, restart the bot and restore deletion permission. Confirm exactly one transcript per part, one deletion event, and that the replacement channel and player records remain intact.

## Storage and retention

With native tickets enabled, startup creates the panel, ticket, transcript staging, profile, source-message, intake, review reason, and departure tables. The existing one-active-ticket constraint continues to apply. The independent `pcl_membership` table stores last confirmed eligibility. Unknown membership is initially eligible, so migration does not hide existing players. `ticket_activity` persists delivery state for staff events. Signup progress is derived from the existing player record. The peak and rating boxes reflect staff approval. A manual exception without qualifying history is labeled separately. The Verified box advances after Discord role confirmation and the database checkpoint.

Closure records the actor and request time and pauses posting. The staff-only Discord archive keeps the text transcript without copied images. Staged text is removed from PostgreSQL after archival. Committed staff and automatic closes create a `native_ticket_close_cleanup` record with the source and archive IDs, transcript message references and cleanup status. Deleting a channel preserves the ticket, staff activity, registration, ratings, verification and OP.GG evidence. For departure cleanup, the bot checks the recorded managed-channel marker, validates the staff archive, checks membership again immediately before deletion, and retains ticket records and transcripts. A random marker token recorded before channel creation allows recovery of newly created channels if the channel ID could not be saved. A legacy channel with no recorded ID and only a predictable topic requires staff review. A transcript failure leaves the channel intact; deletion failures retry against the saved archive. An externally deleted channel is reported missing. Set archive retention and access before production cutover.

## OP.GG and membership rules

- Accept `op.gg`, `www.op.gg`, and region-matching `<region>.op.gg` hosts with `/lol/summoners/<region>/<name>-<tag>` or `/summoners/<region>/<name>-<tag>`. Supported region codes are `na`, `euw`, `eune`, `kr`, `br`, `jp`, `lan`, `las`, `oce`, `tr`, `ru`, `me`, `ph`, `sg`, `th`, `tw`, and `vn`. Percent-encoded names and `%23` separators are supported. Casing, query strings, and trailing slashes do not create a second record. The bot stores the original link separately from its canonical URL and region/Riot ID key. No profile URL is fetched.
- One supported, identifiable profile satisfies submission. Ambiguous slugs, multiple identities, a Riot ID matching another player's stored association, and changes to previously recorded submission messages go to review. Existing Verified members also go to review. A format error does not count as an account. A submitted URL cannot establish account existence, ownership, or rank. **View Profiles** exposes all retained profiles to the owner and staff. Evidence is retained on edits and deletions; a message deleted before the bot ever observed it cannot be reconstructed.
- Leave `TICKET_ACTIVITY_CHANNEL_ID` unset to keep activity pending in PostgreSQL without posting it. Configure `PCL_MEMBERSHIP_GUILD_ID` explicitly for leaderboard eligibility independent of native ticket enablement. With native tickets configured, both guild IDs must match. Enable Server Members and Message Content intents. Discord API `Unknown Member` in that guild is the confirmation used for absence. A cache miss, a different 404, rate limits, and guild outages do not authorize removal. Reconciliation checks up to ten tracked IDs per two-minute cycle, even if a raw departure event was missed. It does not enumerate the entire guild. A successful lookup establishes presence. A recognized return requires staff approval before active Discord rankings and queue access resume. A returning player may need a new ticket if the previous one was already archived or deleted.

## Returning members

A rejoin never opens a ticket or grants Verified. The membership monitor matches the configured guild and Discord ID to an existing registration. A first successful background lookup alone leaves continuous members unchanged. A confirmed absence followed by presence, a registered member joining, or a Discord join time newer than the last successful membership observation starts a review. A changed name has no effect. Use the existing **Sign Up** button or **Create Signup Ticket**. Repeated clicks open the same private channel. A paused panel prevents new return tickets.

The bot uses UTC receipt time of the live Discord removal event when a lookup confirms absence, and Discord’s join timestamp. Polling can detect absence but cannot establish the actual departure time. Missing or inconsistent timestamps require manual review. A recorded interval of exactly 90 days or longer requires reassessment. Staff can approve shorter returns after checking history and account evidence. Neither elapsed time nor a role triggers approval. Previously verified status is unavailable when Discord did not provide the departing member’s roles. Original registration dates are unavailable in the current player schema. Match history on the review card uses exact Discord IDs. Legacy name-only matches can be absent from this view.

**Verify** opens the private review checklist. **Approve Roles** and **Review Return** open the same protected card with final approval guidance. Only the claimant can decide a claimed return. Only a [self-managing administrator](admin-self-management.md) can review their own case. Reopen the card after a decision, evidence or registration change, timeout, or restart. Claim, transfer, rename and close use the regular ticket controls. Return reviews do not receive player inactivity reminders.

1. Check current preferences, ratings, approved profile and League of Graphs. Staff can change preferences with **Update Information**. This applies the existing overall calculation to the saved lanes when preferences change. For account changes use **Submit OP.GG** and the existing **Approve Public OP.GG** workflow in **Edit Ratings**. Obtain consent and resolve conflicts first. No fresh submission is needed for a valid approved link. An unresolved ownership conflict blocks approval.
2. Use **Edit Ratings** for the existing peak preview. Compare old and proposed lanes and use **Apply Ratings** only for an intentional change. Resolve any outstanding role sync there. Use **Confirm Current Ratings** after reassessment, including when retaining the current values. A new season or evidence change can invalidate the review. The bot never restores a departure snapshot.
3. Use **Manual Review** for every return. Check the authoritative staff records for disciplinary history and participation restrictions, any unknown absence, ownership and all ticket exceptions. Record the rationale in the private field. The optional player message is visible in the ticket. Without usable account evidence, the explicit typed confirmation is `NO OP.GG`. Use it only under the existing exception policy.

| Decision | Effect |
| --- | --- |
| `clear` | Attests that staff checked the evidence and history and found no disqualifying history or active restriction. |
| `history` | Records deliberate clearance with a private rationale for previous bans or suspensions after restrictions have ended. |
| `restricted` | Blocks approval across departures. Only an administrator can record `lifted` after verifying the restriction has ended externally. This does not lift a Discord sanction. |
| `request` or `hold` | Keeps the review open. For a request, write the specific question in the player message. Resolve the hold by recording a new review. A separate Manage Ticket hold must also be changed to Waiting for Staff. |

There is no complete historical sanctions database. Discord membership excludes an active guild ban. The bot checks current timeouts and retains observed ban and timeout signals for registered members when Discord delivers events. Events can be missed during outages or because of Discord permissions. An empty signal list is never clearance. If history or an external restriction cannot be verified, keep the case on hold.

4. **Approve Return** rechecks membership, staff authority, cycle, ticket, evidence and roles. Rank and queue roles sync before Verified. Once confirmed, eligibility resumes, Missing OP.GG reconciliation is requested and the usual five-minute confirmation, cancellation, resume and archive safeguards apply. The recovery worker refreshes open tickets in place. A new return supersedes prior verification and its countdown. If an approved return loses managed roles while open, review the reason before approving again. The worker never grants access automatically.
5. **Decline Return** requires typing `DECLINE` and entering a private reason. Player feedback is separate and optional. The decision preserves the registration and ticket evidence. Use normal staff closure when ready. A new departure invalidates prior controls and follows guarded departure cleanup.

## Administrator signup sandbox

Use a Discord account with the guild **Administrator** permission. Use the native ticket configuration and bot channel permissions above. No additional environment variables or published panel are required. Test channels are in the configured Tickets category, with explicit access for the opener and bot. Discord administrators retain their platform-level channel access, but only the opener can operate their session.

| Command | Test scenario |
| --- | --- |
| `!testsignup` | Fictional TestPlayer with Mid / Bot / Jungle and one sample OP.GG link |
| `!testsignup top jungle support` | Custom roles in primary, secondary, avoided order. Role names are case-insensitive. Use Fill as a preferred role or None as the avoided role. |
| `!testsignup fresh` | Empty signup and OP.GG checklist |
| `!testsignup fill` | Registered player with secondary Fill, with automatic standard-peak suggestions |
| `!testsignup unranked` | Simulated account with no qualifying Solo/Duo history |
| `!testsignup multiple` | Two distinct fictional profiles, for manual ticket review |
| `!testsignup noopgg` | Support primary, Bot secondary, no avoided role and no OP.GG evidence |
| `!testsignup returning` | Short absence and fictional approved profile |
| `!testsignup returning90` | Exact reassessment boundary |
| `!testsignup returningreview` | Fictional prior suspension |
| `!testsignup returningmissing` | Missing profile evidence |
| `!testsignup returningunknown` | Missing departure time |
| `!testsignup clear` | Remove your own test session and channel immediately |
| `!testsignup help` | Show command usage |

Return fixtures illustrate review requirements and use the existing simulated rating controls. They do not exercise real return decisions, eligibility or role assignments.

1. Run `!testsignup`. Open the private link the bot sends, or find the channel in Tickets if your Discord DMs are closed. Check the pinned TEST MODE message. Another invocation opens the same session. Clear it before choosing another scenario.
2. Click **Set Peak Rank**, choose **Platinum**, then **I**. Expect Top **Gold I (1500)**, Jungle **Gold I (1500)**, Mid **Platinum I (1900)**, Bot/ADC **Platinum III (1700)**, and Support **Gold I (1500)**.
3. Open **Adjust Ratings**, set Top to 1600, submit, and check the new preview. Choose **Apply & Verify**. Confirm the simulated assigned ratings and completed checklist, then **Reset Test**. Reopen the calculator and click **Change Peak** to try another division, or select **Master**, enter **200 LP**, then repeat with **201 LP**. Check the primary changes from 2800 to 3000, with all other roles at 2800. Confirm that **Resolve Review** is available and **Apply & Verify** stays disabled until review. Use **Cancel** to close the calculator.
4. Open a calculator, then use **Edit Test Signup** from the pinned message to change the preferences. Interacting with the old calculator should prompt you to reopen it. A second signup menu opened before the edit should also reject stale edits.
5. Clear and run `!testsignup fresh`. Click the real **Sign Up** menu and choose roles. Paste a fictional URL such as `https://op.gg/lol/summoners/na/PCL%20Sandbox%20Fixture-TEST`. Check both checklist rows, reset, and try the opposite order. Paste the same link again and confirm one entry remains.
6. Clear and run the **fill**, **unranked**, and **multiple** scenarios individually. Check five suggestions for Fill and review notes for unranked and multiple accounts. **Claim Test** displays your claim without alerting support staff.
7. Click **Reset Test** to return to the starting scenario in the same channel. Open menus from before the reset and confirm they are stale. Restart the test bot and verify the pinned controls still work, then click **Close Test → Confirm Close Test** or run `!testsignup clear`.

The sandbox stores session state in an independent PostgreSQL table. It produces no player registrations, Discord verification roles, production ticket activity, or archive transcripts. Pending deletion is retried on restart. If a channel ID matches but its topic marker differs, the bot leaves the channel in place and asks you to restore the original marker before retrying. If the native ticket configuration is unavailable, restore it before using the sandbox to recover or clear existing test sessions. Use fictional profile URLs; account existence and ranked history are simulated.

### Test missing OP.GG and staff submission

1. Clear any existing test session, then run `!testsignup noopgg`. Open **Set Peak Rank → Platinum → IV**. Expect Top, Jungle and Mid at 1200, ADC at 1400, Support at 1600, and overall PCL at 1500. Confirm that the warning is visible and both Apply buttons are available.
2. Click **Apply Ratings**. Confirm the values were saved and Verified remains unchecked. Reopen the preview, select Platinum IV again, and click **Apply & Verify → Cancel**. Verify nothing changes. Repeat and confirm. The checklist should show the missing-evidence override and simulated verification, with OP.GG still absent.
3. Click **Reset Test**. In the preview use **Submit OP.GG** with `https://op.gg/lol/summoners/na/PCL%20Sandbox%20Fixture-TEST`. Check that staff attribution appears and the missing-OP.GG warning clears. Apply & Verify should now use the normal flow. Repeat with an invalid URL and an alternate sample to test rejection and manual review. Clear the session when finished. The sandbox does not offer public approval.
