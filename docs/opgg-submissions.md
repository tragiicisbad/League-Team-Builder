# Verified-player OP.GG submissions

This opt-in workflow lets registered, verified players submit one main account for public linking after staff approval. It reuses the approved account shown in profiles, drafts, and supported leaderboards. Ratings, roles other than **Missing OP.GG**, verification, and match history are unaffected.

## Administrator setup

1. Use an isolated guild and database first. The bot needs **Manage Channels**, **Manage Roles**, and **Manage Messages** for setup. Its highest role must be above **Missing OP.GG**. The existing **Verified** role and **Server Members** privileged intent are required. [Discord role hierarchy and channel permissions](https://docs.discord.com/developers/topics/permissions) · [Privileged intents](https://docs.discord.com/developers/events/gateway#privileged-intents)
2. In the target guild, run `!opggpanel setup` as an Administrator and select **Confirm Setup**. The bot creates missing resources, enables the panel, and reconciles roles. It reuses uniquely named resources only if they already pass privacy and hierarchy checks. For an incompatible existing channel or role, review it with the server administrator before renaming or correcting it. Setup leaves unrelated permissions intact.
3. Verify the response identifies `#opgg-submissions` and `#opgg-review`. The default channels are uncategorized. If you move them into a category, retain their channel-specific overwrites and rerun `!opggpanel status`. Category synchronization can replace the privacy settings.
4. Grant channel staff access via the bot's established **Customs Admin** or **Moderator** roles. Discord Administrators bypass channel overwrites, but every review still checks current staff authority and forbids self-approval.

| Channel or role | Permission requirements |
| --- | --- |
| Both channels, `@everyone` | Explicitly deny View Channel and Send Messages. |
| Both channels, bot | View Channel, Send Messages, Read Message History, Embed Links, Manage Messages. |
| Both channels, staff | View Channel, Send Messages, Read Message History. |
| Submission channel, **Missing OP.GG** | Allow View Channel and Read Message History. Deny Send Messages, Create Public Threads, Create Private Threads, and Send Messages in Threads. The role itself has zero guild permissions. |
| Review channel | Restrict access to the bot, staff, and unavoidable Administrator access. Ordinary player roles and member overrides must not grant access. |

Leave **Verified** without an explicit view grant. Unrelated role and member allows can override denies, so the bot rejects unsafe configured channels. Submission and approval also verify the current guild member, registration, account state, and the relevant permissions independently of Discord's visibility.

## Commands

- `!opggpanel setup` — Administrator confirmation to provision or re-enable the workflow.
- `!opggpanel publish` — Administrator refresh of the tracked panel. Also queues pending review messages for repair.
- `!opggpanel disable` — Administrator pause for new submissions. The worker removes managed Missing OP.GG access while disabled. Pending reviews and saved approvals remain available.
- `!opggpanel status` — Administrator view of channel and role IDs, permission checks, aggregate progress, last successful sync, and sync errors.
- `!syncopggroles` — Customs Admin, Moderator, or Administrator reconciliation with checked, assigned, removed, correct, and failed counts.
- `!pendingopgg` — Customs Admin, Moderator, or Administrator paginated DM with links to private review messages. Staff with closed DMs can use the review channel directly.

`!setopgg`, `!bulkopgg`, `!missingopgg`, `!removeopgg`, and `!opgg` keep their existing behavior. The missing tracker indicates whether private evidence or an outstanding self-service submission exists without exposing the URL. Account changes through existing workflows are detected from the public approval audit, normally on the next 15-second poll. Member events also trigger reconciliation, and a full check runs periodically to recover from missed events. Discord operation failures are retried or logged rather than treated as an absent account.

## Isolated acceptance walkthrough

1. Prepare a registered verified player with no approval, a registered verified player with approval, an unverified member, a moderator, and an administrator. Run setup and confirm twice. Only one role, one panel, and one review channel should exist. Confirm ordinary users cannot post or create threads.
2. Check that the missing verified player can see the submission channel and that the linked and unverified players cannot. Submit an invalid URL and then a valid URL without consent. Both should fail. Submit a valid main-account URL, type **AGREE**, and confirm **Check My Status** reports pending. The role and channel should remain.
3. Have the moderator open the private review and reject with feedback. The player should be able to see the reason in **Check My Status** with DMs disabled. Submit a correction. Verify duplicate clicks and a second moderator reviewing the same entry do not create a second approval. Verify a staff player cannot approve their own submission.
4. Approve the corrected link. Confirm the review shows the reviewer and that the player's channel **disappears**. Verify the link appears in `!opgg` and that ratings and Verified are unchanged. Run `!removeopgg @Player`, confirm removal, and verify the channel **returns** after the next reconciliation.
5. Repeat with an external staff assignment and bulk import while submissions are pending. A valid existing public link should resolve the stale review without replacement. Test leaving and rejoining, removal of Verified, a restart during review, and a temporary role hierarchy failure. Correct the hierarchy and run `!syncopggroles`. Use `!opggpanel publish` if a pending review message was deleted.

## Storage and rollback

Normal PostgreSQL initialization creates `opgg_submission_panels` and `opgg_player_submissions` plus additive indexes. The new feature starts disabled and needs no Railway variables or manual migration. The approved profile and staff audit tables are reused.

For a rollback, run `!opggpanel disable`, reconcile managed roles, and verify the ordinary player view is hidden before rolling back the code. Preserve the private review channel and submission records. If the bot lacks permissions or is offline, an administrator can temporarily deny View Channel for Missing OP.GG on the submission channel. After restoring the bot and permissions, rerun setup to re-enable the workflow. Keep existing public approvals and verification records intact.
