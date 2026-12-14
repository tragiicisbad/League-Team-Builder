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

   Select the support roles explicitly. The native ticket permission check accepts guild administrators and members with a configured role ID. It does not alter the existing command permission rules or infer support status from a role named `Admin`, `Customs Admin`, or `Moderator`.
3. Configure the test bot's `DISCORD_TOKEN` and `DATABASE_URL`. Enable Server Members and Message Content in the test application's Developer Portal and invite the bot with the `bot` and `applications.commands` scopes. Grant it Manage Channels and Manage Roles as needed to create private channels and set overwrites. Grant View Channel, Send Messages, Embed Links, Read Message History, and Pin Messages in ticket channels, and Attach Files in the archive. Permit configured support-role mentions in the ticket category if those roles are not mentionable. Place the bot above the rank and queue roles it syncs during signup. To register `/signup` for a fresh test application, start it with `SYNC_SLASH_COMMANDS=true` for the initial sync and then restore `false`.
4. Start the test bot using `python bot.py`. As a guild administrator, run `!ticketpanel publish` in a channel the bot can read and reply to. The embed appears in the configured panel channel. Re-running the command refreshes the same panel. `!ticketpanel disable` removes the active panel controls and stops new intake while existing tickets remain usable. To disable all native ticket interactions, set `NATIVE_TICKETS_ENABLED=false` and restart. Leave Tickety in service.

## Discord acceptance walkthrough

1. Click **Create Signup Ticket** as a member with no support role. Check that the channel name begins `signup-ticket-`, the welcome message is pinned, and only the creator, bot, configured support, and guild administrators can access it. Test with a separate unrelated member. Click twice and confirm that one channel exists and the second click privately links to it. Two simultaneous requests may get a retry response until the first finishes.
2. Click **Sign Up** on desktop and mobile. Check the one-account instruction and competitive integrity warning. Submit a fixture URL such as `https://op.gg/lol/summoners/na/Example%20Player-NA1` in a private test ticket. Test signup and submission in both orders. Confirm the checklist updates without a final confirmation button. Close a partially completed signup menu and reopen it. Repeat with existing signup, `/signup`, and website signup. Existing lane ratings and season gains should survive a preference update. Verify staff cannot use another owner's Sign Up button or submit a profile on their behalf.
3. Click **Claim** as each of two support staff members. The first claim should persist and the second should be rejected. Confirm that an unrelated role named `Customs Admin` does not grant access unless its ID was configured. Restart the test bot and exercise the existing panel and ticket controls again. Unpin or delete the welcome message and allow up to two minutes for repair. Delete a disposable test channel and verify that a subsequent click can create a replacement.
4. Post test text and an image. As the owner and then as a non-staff member, confirm that **Close** cannot start a closure. As separate staff, click **Close → Cancel** and confirm the ticket stays open. Repeat with **Confirm Close**. Check the private archive for the text transcript with authors and timestamps, no copied images and no mentions. Confirm the original channel disappears and the staff log identifies the moderator and closure time. Reopen a fresh ticket and submit the sample URL again before the next check.
5. Post a duplicate URL as `https://www.op.gg/summoners/NA/example%20player%23na1/?view=ranked` and check there is one profile. Post another fictitious profile and check **View Profiles**, the pinned review notice, and the staff log. Edit or delete a submitted message and verify the prior evidence remains. Test that an invalid OP.GG page followed by a valid link does not count as two accounts, and that submitting an identity matching another test player's linked Riot ID triggers private review.
6. Verify activity logs for creation, claim, submission, manual review, and closing. Keep the activity destination separate from the transcript archive and restrict both to support roles and the bot. The activity channel needs View Channel, Read Message History, Send Messages, and Embed Links. Temporarily revoke its Send Messages permission, perform a ticket action, restore access, and verify the pending event arrives exactly once. Use **Assign Verified** through the existing editor to test the verification activity hook.
7. With an isolated member's open ticket, remove the test member from the test guild or have them leave. Verify the transcript is uploaded before deletion. Repeat with a retained closed ticket, a leaderboard-only member, a member with both, a member with neither, and the claiming moderator. A departing moderator's claims must not delete tickets owned by others. Confirm logs show actual outcomes and that rankings move up without any changes to stored player ratings or history.
8. Repeat with archive Attach Files revoked, then with channel deletion unavailable. Confirm the appropriate pending failure is logged, the channel is retained if archive fails, and permission restoration leads to deletion without re-uploading the transcript. Repeat with the bot offline during departure and restart it. Have another test member rejoin while cleanup is pending and verify the delayed deletion is cancelled. Run the leaderboard-only case with native tickets disabled and `PCL_MEMBERSHIP_GUILD_ID` explicitly set.

## Staff ratings and verification

Use a second account for staff. A player cannot approve their own real ratings. The ticket uses configured support access and the player editor uses its existing staff rules.

1. From the pinned message select **Set Peak Rank**. Alternatively, run `!edit @player` and select **Set Peak Rank**. The editor works without a ticket or public profile. A pending signup ticket requires an identifiable submission. Only **Manage OP.GG** changes the public association.
2. Review the submitted accounts, any warnings and the saved preferences. Select the highest qualifying Solo/Duo tier and division in the last 12 months across all accounts. Staff confirm history and ownership manually. Use **No Qualifying Peak** for unranked, Flex-only or missing history.
3. Inspect the five proposed ratings and overall. **Adjust Ratings** opens five numeric inputs. Use the existing staff scale of 0 through 4800. Master+ requires at least 2800 in every lane. Enter all five manually for Fill, unresolved preferences, Master+ or no qualifying peak. Correct invalid registration first. Use **Resolve Review** only after resolving every flagged exception. Record the reason without sensitive details. Adjustments reset review. **Change Peak** starts over and **Cancel** discards the proposal.
4. **Apply Ratings** replaces all five ratings and syncs rank roles while leaving Verified unchanged. **Apply & Verify** also confirms the Verified role. Both are private staff actions. Verify the updated editor or pinned checklist and staff activity. The ticket stays open for manual closure. The existing standalone **Assign Verified** action does not itself confirm a peak.
5. To exercise recovery in isolation, temporarily move Verified above the bot. Expect saved ratings and a pending event without completed verification. Restore the hierarchy, reopen **Set Peak Rank**, then use **Retry Discord Sync**. Confirm a single completion event. A changed player or evidence snapshot requires new review. After restart reopen expired private views. Never treat a pending operation as completed.

The core schema creates `pending_rating_sync` and the staff activity table. Ticket setup adds `ticket_ratings`. The pending record stores the saved snapshot fingerprint and action details until synchronization succeeds or a new review replaces a stale action. Failed checklist delivery uses existing ticket recovery. No additional environment variables are required.

## Staff-confirmed closure and recovery

Only a guild administrator or a member with a configured support role can use **Close → Confirm Close**. The ticket owner cannot close their own ticket, even with staff permissions. Confirmation belongs to the initiating moderator and expires after two minutes. **Cancel** leaves the ticket open. Verification alone never starts a closure. The separate **Close Test** flow for `!testsignup` is unchanged.

The bot records the moderator and request time, restricts posting and archives the transcript in the configured private archive. It checks each saved attachment, the original channel ID, guild and managed topic before deletion. Legacy channels without a token also require the original bot welcome. A channel name, category or copied topic alone is insufficient. No historical closed channels are queued by this update.

- **Archive pending.** The ticket stays active and the channel is retained. Check Read Message History on the ticket and privacy, View Channel, Read Message History, Send Messages, Embed Links and Attach Files on the archive. Check Manage Roles for the ticket permission changes.
- **Deletion pending.** The archived ticket is closed and no longer occupies the player's active slot. Check Manage Channels on that ticket. The recovery loop retries the recorded channel after restart and roughly every two minutes while enabled. A replacement ticket has a different ID and is left alone. The saved transcript is reused.
- **Identity or archive mismatch.** Preserve the channel. Check the original managed topic, archive destination, transcript messages and permissions. Missing or altered proof blocks deletion. Do not substitute another channel or fabricate a marker. Staff can use the activity log to distinguish closure, cleanup failure and deletion.

For isolated acceptance, repeat the close with archive Attach Files denied and then restored. Separately deny Manage Channels on a disposable ticket while leaving the archive usable. After archival, open a replacement ticket, restart the bot and restore deletion permission. Confirm exactly one transcript per part, one deletion event, and that the replacement channel and player records remain intact.

## Storage and retention

With native tickets enabled, startup creates the panel, ticket, transcript staging, profile, source-message, intake, review reason, and departure tables. The existing one-active-ticket constraint continues to apply. The independent `pcl_membership` table stores last confirmed eligibility. Unknown membership is initially eligible, so migration does not hide existing players. `ticket_activity` persists delivery state for staff events. Signup progress is derived from the existing player record. The peak and rating boxes reflect staff approval. A manual exception without qualifying history is labeled separately. The Verified box advances after Discord role confirmation and the database checkpoint.

Closure records the actor and request time and pauses posting. The staff-only Discord archive keeps the text transcript without copied images. Staged text is removed from PostgreSQL after archival. New staff confirmations create a `native_ticket_close_cleanup` record with the source and archive IDs, transcript message references and cleanup status. Deleting a channel preserves the ticket, staff activity, registration, ratings, verification and OP.GG evidence. For departure cleanup, the bot checks the recorded managed-channel marker, validates the staff archive, checks membership again immediately before deletion, and retains ticket records and transcripts. A random marker token recorded before channel creation allows recovery of newly created channels if the channel ID could not be saved. A legacy channel with no recorded ID and only a predictable topic requires staff review. A transcript failure leaves the channel intact; deletion failures retry against the saved archive. An externally deleted channel is reported missing. Set archive retention and access before production cutover.

## OP.GG and membership rules

- Accept `op.gg`, `www.op.gg`, and region-matching `<region>.op.gg` hosts with `/lol/summoners/<region>/<name>-<tag>` or `/summoners/<region>/<name>-<tag>`. Supported region codes are `na`, `euw`, `eune`, `kr`, `br`, `jp`, `lan`, `las`, `oce`, `tr`, `ru`, `me`, `ph`, `sg`, `th`, `tw`, and `vn`. Percent-encoded names and `%23` separators are supported. Casing, query strings, and trailing slashes do not create a second record. The bot stores the original link separately from its canonical URL and region/Riot ID key. No profile URL is fetched.
- One supported, identifiable profile satisfies submission. Ambiguous slugs, multiple identities, a Riot ID matching another player's stored association, and changes to previously recorded submission messages go to review. Existing Verified members also go to review. A format error does not count as an account. A submitted URL cannot establish account existence, ownership, or rank. **View Profiles** exposes all retained profiles to the owner and staff. Evidence is retained on edits and deletions; a message deleted before the bot ever observed it cannot be reconstructed.
- Leave `TICKET_ACTIVITY_CHANNEL_ID` unset to keep activity pending in PostgreSQL without posting it. Configure `PCL_MEMBERSHIP_GUILD_ID` explicitly for leaderboard eligibility independent of native ticket enablement. With native tickets configured, both guild IDs must match. Enable Server Members and Message Content intents. Discord API `Unknown Member` in that guild is the confirmation used for absence. A cache miss, a different 404, rate limits, and guild outages do not authorize removal. Reconciliation checks up to ten tracked IDs per two-minute cycle, even if a raw departure event was missed. It does not enumerate the entire guild. A successful member lookup restores active-list eligibility, without assigning Verified or resetting any data. A returning player may need a new ticket if the previous one was already archived or deleted.

## Administrator signup sandbox

Use a Discord account with the guild **Administrator** permission. Use the native ticket configuration and bot channel permissions above. No additional environment variables or published panel are required. Test channels are in the configured Tickets category, with explicit access for the opener and bot. Discord administrators retain their platform-level channel access, but only the opener can operate their session.

| Command | Test scenario |
| --- | --- |
| `!testsignup` | Fictional TestPlayer with Mid / Bot / Jungle and one sample OP.GG link |
| `!testsignup top jungle support` | Custom roles in primary, secondary, avoided order. Role names are case-insensitive. Use Fill as a preferred role or None as the avoided role. |
| `!testsignup fresh` | Empty signup and OP.GG checklist |
| `!testsignup fill` | Registered player with secondary Fill, for manual rating review |
| `!testsignup unranked` | Simulated account with no qualifying Solo/Duo history |
| `!testsignup multiple` | Two distinct fictional profiles, for manual ticket review |
| `!testsignup clear` | Remove your own test session and channel immediately |
| `!testsignup help` | Show command usage |

1. Run `!testsignup`. Open the private link the bot sends, or find the channel in Tickets if your Discord DMs are closed. Check the pinned TEST MODE message. Another invocation opens the same session. Clear it before choosing another scenario.
2. Click **Set Peak Rank**, choose **Platinum**, then **I**. Expect Top **Gold I (1500)**, Jungle **Gold I (1500)**, Mid **Platinum I (1900)**, Bot/ADC **Platinum III (1700)**, and Support **Gold I (1500)**.
3. Open **Adjust Ratings**, set Top to 1600, submit, and check the new preview. Choose **Apply & Verify**. Confirm the simulated assigned ratings and completed checklist, then **Reset Test**. Reopen the calculator and click **Change Peak** to try another division, or select **Master**, enter **200 LP**, then repeat with **201 LP**. The view shows the respective brackets and flags the unresolved lane deductions for manual review. Use **Cancel** to close the calculator.
4. Open a calculator, then use **Edit Test Signup** from the pinned message to change the preferences. Interacting with the old calculator should prompt you to reopen it. A second signup menu opened before the edit should also reject stale edits.
5. Clear and run `!testsignup fresh`. Click the real **Sign Up** menu and choose roles. Paste a fictional URL such as `https://op.gg/lol/summoners/na/PCL%20Sandbox%20Fixture-TEST`. Check both checklist rows, reset, and try the opposite order. Paste the same link again and confirm one entry remains.
6. Clear and run the **fill**, **unranked**, and **multiple** scenarios individually. Check the review note in the pinned message or calculator as appropriate. **Claim Test** displays your claim without alerting support staff.
7. Click **Reset Test** to return to the starting scenario in the same channel. Open menus from before the reset and confirm they are stale. Restart the test bot and verify the pinned controls still work, then click **Close Test → Confirm Close Test** or run `!testsignup clear`.

The sandbox stores session state in an independent PostgreSQL table. It produces no player registrations, Discord verification roles, production ticket activity, or archive transcripts. Pending deletion is retried on restart. If a channel ID matches but its topic marker differs, the bot leaves the channel in place and asks you to restore the original marker before retrying. If the native ticket configuration is unavailable, restore it before using the sandbox to recover or clear existing test sessions. Use fictional profile URLs; account existence and ranked history are simulated.
