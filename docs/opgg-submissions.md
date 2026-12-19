# End of the Missing OP.GG grace period

Deploy one worker during an idle queue. Verify the deployed revision independently of the merge. Leave the marker role intact. Legacy disable or sync commands can erase the marker without removing Verified.

Only marked humans with no submission or a latest rejection and no approved link lose Verified. Pending, linked and approved accounts lose only the marker. This is a one-time cutoff. Later staff decisions do not trigger a new sweep. Existing private reviews remain actionable. Locked games defer affected members.

Check worker counts and Discord role audit entries privately. Check secondary channel grants. Confirm a returning player can see signup but cannot see Verified channels or join queues. Confirm a pending player retains access and a review card. Check an unmarked player is unchanged. Require current ticket evidence, confirm preferences and compare ratings and match history after staff approval.

Cleanup removes only the configured channel with one confirmed bot panel and no threads. Unexpected contents require staff review. Preserve the staff channel and records. Repair permissions or configuration and restart to resume. Keep opgg_retired_members and opgg_sunset_done intact. Stop the worker and reconcile against the private audit log before rollback. Do not restore a legacy sync worker.

## Historical documentation only

The instructions below describe the retired service. Do not run them in production.

This opt-in workflow lets registered, verified players submit one main account for public linking after staff approval. It reuses the approved account shown in profiles, drafts, and supported leaderboards. Ratings, roles other than **Missing OP.GG**, verification, and match history are unaffected.

## Administrator setup

1. Use an isolated guild and database first. The bot needs **Manage Channels**, **Manage Roles**, and **Manage Messages** for setup. Its highest role must be above **Missing OP.GG**. The existing **Verified** role and **Server Members** privileged intent are required. [Discord role hierarchy and channel permissions](https://docs.discord.com/developers/topics/permissions) · [Privileged intents](https://docs.discord.com/developers/events/gateway#privileged-intents)
2. In the target guild, run `!opggpanel setup` as an Administrator and select **Confirm Setup**. The bot creates missing resources, enables the panel, and reconciles roles. It reuses uniquely named resources only if they already pass privacy and hierarchy checks. For an incompatible existing channel or role, review it with the server administrator before renaming or correcting it. Setup leaves unrelated permissions intact.
3. Verify the response identifies `#opgg-submissions` and `#opgg-review`. The default channels are uncategorized. If you move them into a category, retain their channel-specific overwrites and rerun `!opggpanel status`. Category synchronization can replace the privacy settings.
4. Grant channel staff access via the bot's established **Admin** or **Moderator** roles. Discord Administrators bypass channel overwrites, but every review still checks current staff authority and permits self-approval only for [self-managing administrators](admin-self-management.md).

| Channel or role | Permission requirements |
| --- | --- |
| Both channels, `@everyone` | Explicitly deny View Channel and Send Messages. |
| Both channels, bot | View Channel, Send Messages, Read Message History, Embed Links, Manage Messages. |
| Both channels, staff | View Channel, Send Messages, Read Message History. |
| Submission channel, **Missing OP.GG** | Allow View Channel and Read Message History. Deny Send Messages, Create Public Threads, Create Private Threads, and Send Messages in Threads. The role itself has zero guild permissions. |
| Review channel | Restrict access to the bot, staff, and unavoidable Administrator access. Ordinary player roles and member overrides must not grant access. |

Leave **Verified** without an explicit view grant. Unrelated role and member allows can override denies, so the bot rejects unsafe configured channels. Submission and approval also verify the current guild member, registration, account state, and the relevant permissions independently of Discord's visibility.

## Troubleshoot from Discord

1. Enable bot DMs, then run `!opggpanel diagnose` as a guild Administrator. This read-only check works before setup. It checks the Discord worker, permissions, member list access, role and channel discovery, database objects, grants and locking functions. It does not take the setup lock or test writes. A private report is never reposted in the invoking channel.
2. Run `!opggpanel status` for resource discovery, the last recorded attempt and, when configured, enabled state, IDs, synchronization and aggregate progress. Missing first-run resources are expected. A saved configuration with **Enabled False** may be paused or incomplete.
3. Resolve blockers, run `!opggpanel setup` and select **Confirm Setup** once. Wait for the private response. If it fails, keep its stage, HTTP status and Discord code or SQLSTATE, completed steps and `OPGG-XXXXXXXX` reference. **Unknown** means a write could not be confirmed. Check status before retrying. Do not delete resources, change ownership, grant broad access or clear the database.
4. Run setup again after a partial attempt. It checks saved IDs and unique names, validates overwrites and searches for the bot's marked message if its ID was lost. During setup the saved panel is paused until reconciliation and publication succeed. Check status for **Enabled True**, a successful sync and one private panel. Use `!opggpanel publish` to restore a deleted panel or queue pending review message repairs. It does not enable a paused panel.
5. Use `!syncopggroles` after correcting role access and `!pendingopgg` for the staff DM queue. Use `!opggpanel disable` to pause intake and withdraw managed access while retaining reviews. Re-enable with confirmed setup.

| Result | What to do |
| --- | --- |
| ✅ Passed | The listed read or grant was verified. Actual creation and assignment still depend on Discord and database writes. |
| ⚪ Not configured or ➖ not applicable | First setup can create missing resources. Hierarchy is rechecked after role creation. Bot Administrator is optional. |
| ⚠️ Warning or ❔ unable to verify | Check the indicated dependency. A failed lookup does not prove absence. |
| ❌ Blocked | Correct the specific condition, then rerun diagnosis. |
| Worker stopped, member list unavailable or stale cache | Check startup, the Server Members privileged intent and bot membership. Wait for gateway updates and retry. |
| Channel compatibility fallback | **Succeeded** means the bulk parser failed and the bot checked a fresh inventory, including unsupported types in the channel count. Normal permission and duplicate checks still apply. **Failed** means discovery stopped before creation. Retry diagnosis and check for an unsupported destination, an incomplete list or a channel that changed during inspection. Leave unrelated channels alone. |
| Duplicate, renamed or unsafe resources | Review identity, channel type and the overwrite table above. Resolve ambiguity manually without exposing the staff channel. |
| HTTP 403 or Discord 50013 | Check channel rights and bot hierarchy even with Administrator. For capacity errors, review role or channel limits. |
| Lock busy | Let the current setup or synchronization finish. Retry once. Persistent failures need the stage and reference. |
| SQLSTATE 42P01, 42703, 42501 or 42883 | Have an operator check schema initialization, column compatibility, worker grants or PostgreSQL functions respectively. See the [Railway handoff](railway-ticket-handoff.md#opgg-panel-diagnostics). |

## Commands

- `!opggpanel diagnose` — Administrator-only DM with read-only setup checks and recovery guidance.

- `!opggpanel setup` — Administrator confirmation to provision or re-enable the workflow.
- `!opggpanel publish` — Administrator refresh of the tracked panel. Also queues pending review messages for repair.
- `!opggpanel disable` — Administrator pause for new submissions. The worker removes managed Missing OP.GG access while disabled. Pending reviews and saved approvals remain available.
- `!opggpanel status` — Administrator DM with channel and role IDs, permission checks, aggregate progress, last successful sync, and sync errors.
- `!syncopggroles` — Admin, Moderator, or Administrator reconciliation with checked, assigned, removed, correct, and failed counts.
- `!pendingopgg` — Admin, Moderator, or Administrator paginated DM with links to private review messages. Staff with closed DMs can use the review channel directly.

`!setopgg`, `!bulkopgg`, `!removeopgg`, and `!opgg` keep their existing behavior. The [missing tracker](opgg-management.md#publish-saved-links) offers a private review of eligible saved approvals and indicates whether private evidence or an outstanding self-service submission exists without exposing the URL. Account changes through existing workflows are detected from the public approval audit, normally on the next 15-second poll. Member events also trigger reconciliation, and a full check runs periodically to recover from missed events. Discord operation failures are retried or logged rather than treated as an absent account.

## Isolated acceptance walkthrough

Start with no configuration. Confirm an ordinary member cannot obtain a report. With administrator DMs closed, verify no diagnostic details appear publicly. Enable DMs, run diagnosis and status and verify neither creates resources. Temporarily remove a required permission from a non-Administrator test bot. Check the reported blocker, restore permissions and retry. In this isolated guild, verify that a partial setup and a worker restart leave one set of resources after retry. Confirm a second setup preserves pending reviews and approvals.


1. Prepare a registered verified player with no approval, a registered verified player with approval, an unverified member, a moderator, and an administrator. Run setup and confirm twice. Only one role, one panel, and one review channel should exist. Confirm ordinary users cannot post or create threads.
2. Check that the missing verified player can see the submission channel and that the linked and unverified players cannot. Submit an invalid URL and then a valid URL without consent. Both should fail. Submit a valid main-account URL, type **AGREE**, and confirm **Check My Status** reports pending. The role and channel should remain.
3. Have the moderator open the private review and reject with feedback. The player should be able to see the reason in **Check My Status** with DMs disabled. Submit a correction. Verify duplicate clicks and a second moderator reviewing the same entry do not create a second approval. Verify a Moderator cannot approve their own submission. Verify an Admin can, with consent and no account conflict.
4. Approve the corrected link. Confirm the review shows the reviewer and that the player's channel **disappears**. Verify the link appears in `!opgg` and that ratings and Verified are unchanged. Run `!removeopgg @Player`, confirm removal, and verify the channel **returns** after the next reconciliation.
5. Repeat with an external staff assignment and bulk import while submissions are pending. A valid existing public link should resolve the stale review without replacement. Test leaving and rejoining, removal of Verified, a restart during review, and a temporary role hierarchy failure. Correct the hierarchy and run `!syncopggroles`. Use `!opggpanel publish` if a pending review message was deleted.

## Storage and rollback

Normal PostgreSQL initialization creates `opgg_submission_panels` and `opgg_player_submissions` plus additive indexes. It also creates `opgg_setup_attempts` for the latest completed setup attempt per guild, independent of panel configuration. Only the guild ID, timestamp, reference and failed stage are stored. A worker keeps an in-memory fallback during database outages. Unsaved attempts cannot survive restart. The new feature starts disabled and needs no Railway variables or manual migration. The approved profile and staff audit tables are reused.

For a rollback, run `!opggpanel disable`, reconcile managed roles, and verify the ordinary player view is hidden before rolling back the code. Preserve the private review channel and submission records. If the bot lacks permissions or is offline, an administrator can temporarily deny View Channel for Missing OP.GG on the submission channel. After restoring the bot and permissions, rerun setup to re-enable the workflow. Keep existing public approvals and verification records intact.
