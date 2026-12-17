# Community suggestions

## Setup

The feature starts unconfigured. Railway uses the bot's existing PostgreSQL connection, Discord credentials and PCL guild settings. The production PCL bot creates the Suggestion Alerts role as described below. It does not grant itself permissions. The worker initializes its schema after Discord readiness. Grant the database user the same schema creation privileges as for other PCL modules.

1. In the configured server run `!suggestionsetup` as Admin, native Administrator or owner. Click **Open setup** on the short-lived launcher. Alternatively open the staff dashboard's **Administration & Settings → Community Suggestions → Status & setup → Setup**.
2. Select three different existing text channels. Use the suggestions channel for the managed panel, a private staff log for reviews and an existing **#proposed-changes** for voting. Upgrading from announcements requires selecting this destination and saving again. Approved proposals wait for the panel before their voting clock starts. Verified needs View Channel and Read Message History on both public destinations. Keep the suggestions channel read-only for players if you want only the panel there.
3. Choose **Roles** and select the existing Verified, Admin and Moderator roles. The selected IDs must have the corresponding PCL names. Admin and Moderator need View Channel and Read Message History on the log. Restrict visibility to staff and the bot. Remove individual visibility grants other than the bot. Discord administrators bypass channel restrictions.
4. Give the bot View Channel, Read Message History and Send Messages on all three channels and Embed Links in the staff log. Send Polls is unnecessary. The bot posts a single voting panel and updates it in place.
5. **Cooldown** accepts 0–604800 seconds. Zero allows unlimited submissions. Review the destinations, select **Enable**, then **Save & sync**. Saving while paused creates a disabled panel. **Pause → Save & sync** closes intake without stopping existing decisions. A pause with unchanged settings remains possible during a channel outage.
6. Check `!suggestionstatus` as staff. `!suggestionpanel` opens an administrator launcher to publish or repair the managed panel. Repeated repairs reconcile the same post. Keep old channels accessible when changing destinations so the worker can retire its own old messages. Previously published native and standalone button polls finish in their original channel.

## Decisions and privacy

Only Verified members may submit. A private modal takes a title of 1–80 characters and details of 1–700 characters after trimming. Members receive a private numbered receipt. Display names are captured at submission and credited publicly only after staff approval. There are no status DMs. Submission text cannot trigger mentions.

The first private review card mentions the configured Admin and Moderator roles above the heading. Only those roles can receive a notification. Check `!suggestionstatus` for blocked roles. If needed, grant the bot **Mention @everyone, @here, and All Roles** only in the private review channel. The bot never changes permissions. Reviews still post when mentions are blocked.

The bot consumes the notification before sending. A failed attempt, restart, configuration change before delivery or pickup by another process can leave a silent review. This prevents repeated alerts after uncertain sends. Votes, repairs and migrations do not repeat the staff review ping.

Each reviewer has one changeable vote. Denials record opposition. Three affirmative staff votes close review and queue the idea on Proposed Changes. An Admin can instead confirm a veto with a required private reason while review is pending. The database serializes the deciding actions. Staff losing authorization cannot submit an old form.

In PCL production on Railway main, enable the panel in **#proposed-changes**. The bot needs Manage Roles, Add Reactions, Pin Messages and permission to mention the two target roles there. Members need access to the board and its seeded 🔔 reaction. Leave the bot-created **Suggestion Alerts** role below the bot with no permissions or channel grants. An existing role with the same name and no stored ID blocks setup.

The bot pins the voting board and sends one Verified signup announcement after setup. React 🔔 on the board to join and remove the reaction to leave. Signups are visible. Only newly opened community votes after launch notify subscribers. Database claims are consumed before sending to avoid duplicate pings, so a failed send may leave an announcement undelivered. Check channel history before any manual recovery. Reactions while the bot is offline may need to be toggled again.

The panel shows up to 12 open proposals and their deadlines. The bot needs Attach Files in #proposed-changes for PNG charts. Without it the board falls back to text. The board and private ballot show aggregate community Yes and No percentages and the current leader or tie. Staff review votes are excluded. Individual choices are never displayed to other voters. **Choose a proposal** opens the full paginated list privately. Select an idea to read its details, then choose **Yes** or **No**. Members with channel access can change their vote for 24 hours. The bot records one choice per voter and proposal. No turnout threshold applies. A No majority closes the suggestion. A tie, including zero votes, is inconclusive. A Yes majority returns the original review to Admins for confirmation with optional private notes. Approve Implementation adds to the internal backlog. Defer allows later review. Reject closes the proposal. There is no external issue creation, automation, development commitment or release date.

The existing private log alerts Admin and Moderator when a panel vote closes. In **Community Suggestions** open **Results** for counts and outcomes, newest first, including ties and items with later decisions. Open a result for details. Enabled Dev Hour posts the proposal number, title and Won, Lost or Inconclusive only.

In **Community Suggestions** filter by status or search by number, submitter name or Discord ID. Open an item to inspect the submission, voting history, notes, results and message links. Staff can add notes and retry deliveries. Admins can confirm implementation of approved items. Internal notes remain private. Staff should restrict access to the log and database accordingly.

## Completed poll reviews

Open **Staff Dashboard → Community Suggestions → Filter suggestions → Review**. Open a completed poll and choose **Acknowledge & Dismiss**. Admins and Moderators share one review queue per server. The private detail and managed dashboard refresh after the change. The Review counter counts outstanding alerts, while Awaiting decision still counts every undecided pass.

Only passed polls awaiting a final decision with a confirmed close, valid totals and no delivery error qualify. New and previously completed eligible polls appear automatically. Other outcomes remain in **Results**. **Acknowledged** shows dismissed records and their history. Use **Restore to Review** while the decision is pending. Only Admins can decide or confirm implementation.

**Acknowledge All Completed** previews a server-wide count across filters. Confirm once. If eligibility or a selected record changes before confirmation, reopen the list and review the new count. The operation preserves results, votes, notes, delivery state and implementation decisions. New failures appear separately even for acknowledged items.

Startup adds nullable `acknowledged_by` and `acknowledged_at` plus `review_version` (default zero) to `suggestions`. Each change records a staff actor and timestamp in `suggestion_events`. A rollback to the prior bot can leave the columns in place. Its old counter includes all pending decisions.

## Recovery

- The dashboard tracks pending reviews, active polls and final decisions. Attention Required flags delivery failures and unacknowledged completed reviews. System Health tracks the worker. Check **Status & setup** for the panel and worker, and **Errors** for individual failed deliveries.
- PostgreSQL stores configuration and guild numbering in `suggestion_settings`, lifecycle, managed message references and results in `suggestions` (number zero manages both permanent panels), unique choices in `suggestion_votes`, and requests, actors, notes and delivery events in `suggestion_events`. Back up these tables together. Do not edit sequence numbers or clear delivery state to retry.
- Row locks protect decisions. An autocommit session advisory lock serializes Discord delivery per item without holding a transaction across network calls. The worker records intent before sending, searches bot-authored history for interrupted sends and uses a stable nonce. It reconciles pending work on startup, retries with backoff, checks open reviews periodically and restores deleted panel and review messages. Use **Retry / repair** after correcting access. Allow time for Discord to finalize results.
- Repair a deleted voting panel with **Publish / repair**. Stored votes and deadlines survive panel replacement. Missing, malformed or unfinalized legacy polls never count as zero. Restore access to the original poll and retry. A permanently deleted ballot remains flagged for investigation. The bot cannot recover a deleted native tally or safely start a second poll.
- For rollback pause submissions, finish active polls if possible, then restore the previous application image while retaining the four tables. Processing resumes on a compatible build. Do not delete managed messages during rollback.

## Acceptance in an isolated guild

1. Verify private setup, an unsafe log rejection and a single panel after repeated repairs and reconnect.
2. Verify rejection without Verified, a successful submission with attribution and harmless mention text, cooldown and a private receipt. Check only staff see pending content.
3. Change one staff vote, deny and then approve. Check three different approvals produce exactly one ballot. On another suggestion verify Moderator veto denial and a confirmed Admin veto with no public post.
4. Approve multiple ideas. Confirm one panel, private voting, changes after restart, and a 24-hour deadline per proposal. Verify a retired panel cannot accept votes.
5. After expiry check Yes, No, tied and empty outcomes. Verify one private log alert per proposal, staff-only Results, and outcome-only Dev Hour announcements. Test defer, approval, notes, implementation and rejection. Verify staff-only information stays private.
6. Remove access temporarily, confirm Attention Required, restore it and retry. Delete a review and repair it. Ensure no duplicate poll or submission panel appears.
7. As a Moderator, dismiss a passed poll. Check another staff account sees the lower Review count and the same decision backlog. Reopen Results and Acknowledged after restart, verify attribution and restore the review. Confirm the Moderator cannot decide.
8. Preview bulk dismissal, change one target from another session and verify the stale confirmation is rejected. Repeat with a fresh count. Keep an open poll and a failed delivery visible. Confirm Attention Required disappears only when all alerts clear. Check an Admin can still decide an acknowledged poll.
