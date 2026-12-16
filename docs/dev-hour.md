# Dev Hour

Dev Hour starts disabled. Deploy the reviewed bot with its existing Railway PostgreSQL DATABASE_URL and updated requirements (tzdata supplies IANA time zones). No new secrets, slash sync, GitHub token or webhook are required. On startup the bot creates dev_hour_settings and dev_hour_posts. On an existing Dev Hour installation, the bot must own dev_hour_posts or have equivalent ALTER rights to add the shortcuts text array and pending credit_body text and merge_sources JSONB columns. Its database user needs table creation, select, insert and update access as well as read access to the existing Community Suggestions tables. Use the existing PCL guild and staff dashboard configuration.

## Discord setup

1. Use an existing text channel named **#dev-hour**. Grant the bot View Channel, Read Message History, Send Messages and Embed Links. Grant intended readers View Channel and Read Message History. Deny Send Messages to readers if the channel should be read-only. The bot never creates channels or changes permissions.
2. Notifications are optional. For opt-in, create a dedicated role such as Dev Hour Alerts with no permissions or channel overrides. Make it mentionable by the bot. In Discord Server Settings → Onboarding, add an optional notification question with that role as an answer. Members can select or remove it in Channels & Roles. Leave the role ID blank for silent posts. The bot does not assign roles, require Manage Roles, or ping members on edits.
3. Configure Community Suggestions separately for automatic poll reports. This integration reads only that system's finalized public results. It does not count reactions, private ballots or unrelated Discord polls.
4. Use the existing private staff panel. If absent, a Discord administrator can run `!staffpanel setup`. If needed run `!staffpanel refresh`. In **Administration & Settings → Dev Hour · Patch notes and polls**, an administrator chooses **Configure and enable**. Enter the existing channel ID, weekday, HH:MM in 24-hour time, IANA zone and optional opt-in role ID. Discord Developer Mode enables Copy ID. The defaults are Sunday, 18:00, America/New_York. Choose **Disable** to pause drafts and deliveries. Existing work is retained. Polls closed before first activation or while paused do not start new announcements.
5. Dashboard-authorized staff can review notes privately. Use **Add verified live change** only after checking the change is deployed and enabled for players. Enter Overhaul, Feature, Balance or Fix, a concise public description and private developer credit. Manual credits remain private. Omit private details, commits, unverified merges and minor internal changes. Use the edit menu to correct or exclude entries, including anything rolled back or disabled. Do not manually add changes already announced by the deployment feed.

## Optional feature buttons

When adding or editing a change, leave the last field blank for no shortcut or enter comma-separated keys such as `leaderboard, profile`. The private draft shows the combined buttons once each. Approval saves them with the release. Poll reports keep their original poll link.

- `leaderboard` opens the interactive **Open Leaderboard** view. Members need View Channel and Read Message History in the single #leaderboard text channel.
- `profile` opens **My Profile** for the person who clicked.
- `rivals` opens **My Lane Rivals** on Synergy & Rivals. Choose a role to filter lane opponents.

Responses are private in #dev-hour. The buttons require the Verified role in the configured PCL guild. Profile views require a registered player. No new commands or player posting rights are needed.

## Automatic publication

The active PCL production worker reads team/CHANGELOG.md from the deployed main branch on its next Dev Hour tick. All three developers share one feed. The bot groups updates by category. For each automatic change, it reads the author from the By line and appends the corresponding Discord display name from DISCORD_CREDITS in dev_hour_store.py. Missing or unrecognized authors get no byline. Credits use plain text without pings. Each new task ID above the historical cutoff is announced once. Retries reuse the existing version and delivery queue. Disable in the dashboard to pause delivery. Re-enabling catches up missed releases. Do not remove the 70xrightt-masters-role-01 history boundary when archiving the log.

### Rolling Season 2 panels

The bot adds new automatic changes under their category in the latest panel, keeping the message ID, version and developer credits. Edits are silent. When the next complete line would exceed 4,096 UTF-16 units, the bot starts a new numbered panel with the usual opt-in notification. A manual supplement or channel change starts a new automatic panel on the next release. Vote results stay separate.

The original v1 recap stays intact. Once, in the configured PCL Dev Hour channel, the worker combines the three original v2, v3 and v4 entries into v2. It checks saved versions, authorship and live text, reads back the combined v2 before each removal, then retires the old v3 and v4. Links to those two messages stop working. The next new panel after the combined v2 is v3. If live content conflicts, check delivery errors before retrying. The worker can resume after a partial cleanup.

### Existing patch credits

On the first enabled production tick with release notes, Dev Hour queues a one-time update for delivered automatic patches. Season 2 v1 uses per-bullet credits from the feature history, including shared work. Later patches use exact, unambiguous matches to public changelog lines. Unmatched lines, manual supplements, polls, the retired launch post, failed or pending deliveries and edits exceeding Discord's description limit are excluded.

The worker checks the original bot, message ID and saved description before editing the embed. It preserves buttons and versions and sends no notifications for edits. A missing or conflicting message appears as a delivery error and is never reposted. Check the existing message and permissions before retrying. A successful edit with a lost acknowledgement is recognized on retry.

### Writing automatic notes

For each new feature, write a short player-facing title and a Changed line using the team template. Add one or more `- Public —` lines for specific player instructions (180 characters per line, no mentions, links, private details or credentials). With no Public line, the title is used for ordinary player-facing changes. Use `- Public — skip` for staff work, disabled features and infrastructure. Each standalone release needs a unique task ID. Unlogged changes and branches outside production are not announced.

## Extra weekly notes and polls

Each weekly cutoff groups up to ten queued entries into one private draft visible in Dev Hour. Times follow local daylight saving changes. Missed windows catch up in order on restart. Empty weeks produce nothing. An unapproved draft stays private and blocks the next draft until reviewed. Later entries wait in the queue. Reopen or refresh the dashboard to see the latest preview.

Check the channel, role, credits, release status and preview, then choose **Approve and publish**. Approval queues a frozen copy. A stale preview cannot approve another revision. In PCL, Season 2 starts with a single unpinged Patch Notes v1 post. The bot verifies the replacement before retiring only the original v0.1.0 message. Automatic changes fill the latest automatic panel starting with v2. Approved manual supplements keep their own version and message. Publish corrections as new entries. Internal versions start at 0.0.0. Overhauls increment major, features and balance changes increment minor, and substantial fixes increment patch. The highest category wins. Retries reuse the exact approved copy and version.

For shared Proposed Changes ballots, Dev Hour posts the proposal number, title and **Won**, **Lost** or **Inconclusive** once. Ties and empty ballots are inconclusive. Vote totals and later staff decisions stay private. Previously published standalone polls retain their original winning-vote announcements and decision edits. Polls never become patch notes automatically.

Delivery runs on wake and checks every ten seconds. The dashboard flags failed deliveries. Restore access to the original channel and let the worker retry. An interrupted send is reconciled against bot-authored history by guild, destination and unique version or poll heading (legacy footers are also recognized) before another send. If a known post is deleted or its identity cannot be verified, delivery fails closed. Inspect the original post before intervening. A message already in flight may finish when paused.

## Isolated acceptance

Use a test guild and separate database. Verify staff-only access, no backfill, a near-term cutoff, a missed cutoff after restart, the private draft hold, edit and exclusion, stale approval rejection, stable versions and one public post. Test both native and button polls, including wins, ties, incomplete counts, negative outcomes, deferral and a later decision. Compare message IDs. Remove and restore Send Messages and Read Message History. Confirm only the opt-in role is notified once, even with mentions in titles. Check a release with and without buttons, then restart and click again with two different accounts. Verify private results, role filters and denial without Verified or leaderboard access. Confirm existing versions keep their message IDs, buttons and original text after one silent credit edit and another restart. Verify the original three entries remain on v2 after a restart and an interrupted cleanup. Check that overflow creates one new panel. Verify automatic bylines match each developer without pinging them and manual credits stay private. Verify desktop and mobile presentation. Production release requires independent verification.
