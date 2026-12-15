# Community suggestions

## Setup

The feature starts unconfigured. Railway uses the bot's existing PostgreSQL connection, Discord credentials and PCL guild settings. No new variables, roles, channels, permissions or external services are provisioned. The worker initializes its schema after Discord readiness. Grant the database user the same schema creation privileges as for other PCL modules.

1. In the configured server run `!suggestionsetup` as Admin, native Administrator or owner. Click **Open setup** on the short-lived launcher. Alternatively open the staff dashboard's **Administration & Settings → Community Suggestions → Status & setup → Setup**.
2. Select three different existing text channels. Use the suggestions channel for the managed panel, a private staff log for reviews and announcements for voting. Verified needs View Channel and Read Message History on both public destinations. Keep the suggestions channel read-only for players if you want only the panel there.
3. Choose **Roles** and select the existing Verified, Admin and Moderator roles. The selected IDs must have the corresponding PCL names. Admin and Moderator need View Channel and Read Message History on the log. Restrict visibility to staff and the bot. Remove individual visibility grants other than the bot. Discord administrators bypass channel restrictions.
4. Give the bot View Channel, Read Message History and Send Messages on all three channels and Embed Links in the staff log. For native polls use a regular text channel with Send Polls. Announcement-type channels or missing Send Polls use the two-button ballot in the selected channel. Setup reports which path is expected. A definitive Discord rejection of a native send can also trigger fallback.
5. **Cooldown** accepts 0–604800 seconds. Zero allows unlimited submissions. Review the destinations, select **Enable**, then **Save & sync**. Saving while paused creates a disabled panel. **Pause → Save & sync** closes intake without stopping existing decisions. A pause with unchanged settings remains possible during a channel outage.
6. Check `!suggestionstatus` as staff. `!suggestionpanel` opens an administrator launcher to publish or repair the managed panel. Repeated repairs reconcile the same post. Keep old channels accessible when changing destinations so the worker can retire its own old messages. Published polls stay in their original channel.

## Decisions and privacy

Only Verified members may submit. A private modal takes a title of 1–80 characters and details of 1–700 characters after trimming. Members receive a private numbered receipt. Display names are captured at submission and credited publicly only after staff approval. There are no status DMs. Submission text cannot trigger mentions.

The first private review card mentions the configured Admin and Moderator roles above the heading. Only those roles can receive a notification. Check `!suggestionstatus` for blocked roles. If needed, grant the bot **Mention @everyone, @here, and All Roles** only in the private review channel. The bot never changes permissions. Reviews still post when mentions are blocked.

The bot consumes the notification before sending. A failed attempt, restart, configuration change before delivery or pickup by another process can leave a silent review. This prevents repeated alerts after uncertain sends. Votes, repairs, migrations, polls and older submissions stay silent.

Each reviewer has one changeable vote. Denials record opposition. Three affirmative staff votes close review and queue a public poll. An Admin can instead confirm a veto with a required private reason while review is pending. The database serializes the deciding actions. Staff losing authorization cannot submit an old form.

Voting is single choice for 24 hours in the selected channel. The button fallback permits changing the choice until the deadline. Discord handles participation for native polls. No turnout threshold applies. A No majority closes the suggestion. A tie, including zero votes, is inconclusive. A Yes majority returns the original review to Admins for confirmation with optional private notes. Approve Implementation adds to the internal backlog. Defer allows later review. Reject closes the proposal. There is no external issue creation, automation, development commitment or release date.

In **Community Suggestions** filter by status or search by number, submitter name or Discord ID. Open an item to inspect the submission, voting history, notes, results and message links. Staff can add notes and retry deliveries. Admins can confirm implementation of approved items. Internal notes remain private. Staff should restrict access to the log and database accordingly.

## Recovery

- The dashboard tracks pending reviews, active polls and final decisions. Attention Required flags delivery failures and outstanding final decisions. System Health tracks the worker. Check **Status & setup** for the panel and worker, and **Errors** for individual failed deliveries.
- PostgreSQL stores configuration and guild numbering in `suggestion_settings`, lifecycle, managed message references and results in `suggestions` (number zero manages the permanent panel), unique choices in `suggestion_votes`, and requests, actors, notes and delivery events in `suggestion_events`. Back up these tables together. Do not edit sequence numbers or clear delivery state to retry.
- Row locks protect decisions. An autocommit session advisory lock serializes Discord delivery per item without holding a transaction across network calls. The worker records intent before sending, searches bot-authored history for interrupted sends and uses a stable nonce. It reconciles pending work on startup, retries with backoff, checks open reviews periodically and restores deleted panel and review messages. Use **Retry / repair** after correcting access. Allow time for Discord to finalize results.
- Missing, malformed or unfinalized polls never count as zero. Restore access to the original poll and retry. A permanently deleted ballot remains flagged for investigation. The bot cannot recover a deleted native tally or safely start a second poll.
- For rollback pause submissions, finish active polls if possible, then restore the previous application image while retaining the four tables. Processing resumes on a compatible build. Do not delete managed messages during rollback.

## Acceptance in an isolated guild

1. Verify private setup, an unsafe log rejection and a single panel after repeated repairs and reconnect.
2. Verify rejection without Verified, a successful submission with attribution and harmless mention text, cooldown and a private receipt. Check only staff see pending content.
3. Change one staff vote, deny and then approve. Check three different approvals produce exactly one ballot. On another suggestion verify Moderator veto denial and a confirmed Admin veto with no public post.
4. Test a native channel and a fallback channel separately. Confirm two choices, 24-hour deadlines and a working poll link. Restart during voting. Confirm fallback vote changes replace the prior choice.
5. After expiry check Yes, No, tied and empty outcomes. Test defer, approval, notes, implementation and rejection. Verify staff-only information stays private.
6. Remove access temporarily, confirm Attention Required, restore it and retry. Delete a review and repair it. Ensure no duplicate poll or submission panel appears.
