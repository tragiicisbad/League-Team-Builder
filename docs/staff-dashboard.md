# PCL staff dashboard

One managed Discord message per configured PCL guild shows the current signup, game, ticket backlog, account coverage, recorded restrictions, season and worker status. Each click opens a personal ephemeral session. Other staff keep their place. Prefix commands and their existing workflows remain available.

## Open Queue emergency fills

When ten players cannot start, check the existing signup in **#queues**. The top of the post identifies the missing roles and eligible volunteers. A player can privately review the role, projected gap and role rating before accepting. Only that player can agree to their own off-role assignment. The offer lasts 90 seconds. Use **My fill** to withdraw while waiting. Off-role volunteers earn the existing 20 PCL Coins when they play and the result is recorded. Their saved preferences stay the same.

When all ten players can cover their roles but a lane needs more than 500 points, use **Staff · Review gap** on the signup in **#queues**. Anyone can see the button. Members with the Moderator or Admin role, Discord Administrators and the server owner can open the private review and approve the exception.

1. Compare the affected matchups, their role ratings, the smallest workable limit and the team difference. If a volunteer can keep the 500 limit, that option remains available.
2. Within 90 seconds, choose **Approve 560 · Start ready check** (the number varies by lineup) or **Cancel**. The bot rechecks the lineup and staff access before starting the ready check and logs the approval. A new lineup needs a new review.
3. Wait for all ten players to ready up. Approval applies only to the displayed matchups for this game.

The same staff can also use **Queue & Matches → Manage → Queue Diagnostics → Review lane gap** in the staff dashboard. Raising the cap cannot cover a missing role or volunteer someone for a different role.

There is one normal three-minute ready check. It shows any exception, and the bot uses exactly the reviewed teams when all ten confirm. A changed lineup, cancellation or restart invalidates the exception. Joining the waitlist after the check begins does not displace the ten. No persistent setting, new command, role, channel or migration is needed. Captains, restricted queues, substitutions and other games keep their existing rules.

For acceptance, use a separate Discord guild and database with synthetic accounts. Check the public signup and private decline, two simultaneous offers, withdrawal and the staff audit. Verify that a Moderator can approve from either route, that a player cannot open the review and that losing staff access cancels a pending approval. Verify the approved pairing on the single ready post and final teams. Recheck after a roster change and a restart. The ordinary **Test** button bypasses real ready checks and cannot validate the live interaction flow.

## First publication

1. Obtain deployment approval and finish the [isolated checks](staff-dashboard-testing.md). Confirm the [permission matrix](staff-dashboard-permissions.md). Use the existing membership guild setting, Discord intents, bot identity and PostgreSQL database. No new environment variable, package or service is required.
2. Enable DMs from the bot. As a Discord Administrator in the configured server, run `!staffpanel diagnose` and then `!staffpanel setup`. Setup sends a private channel picker. Selecting a channel does not publish.
3. Select a private text channel. To create one, choose **Create private channel**, confirm creation of **#staff-dashboard**, run setup again and select that channel. Check the name, inherited permissions and preview. Grant the permissions in the matrix if validation fails. Setup never edits other channel permissions.
4. Click **Confirm publication**. Run `!staffpanel status` and `!staffpanel`. Confirm the link points to exactly one active message. Check visibility from a nonstaff test account. Opening the link alone grants no permissions.
5. From **Settings**, choose the interval, fixed UTC offset, attention threshold and visibility preferences. Confirm changes. Defaults are 60 seconds, UTC, four nonempty attention categories for red, and visible attention, team totals and optional achievement navigation. Notifications here control the inline attention summary. There are no role pings or automatic moderator DMs.

| Command | Purpose |
| --- | --- |
| `!staffpanel` | DM the current link to authorized staff. |
| `!staffpanel setup` | Administrator destination picker, optional creation and preview. |
| `!staffpanel publish` | Re-enable or repair the configured destination after validation. |
| `!staffpanel status` | Read saved identity, revision, refresh and error state privately. |
| `!staffpanel refresh` | Run a refresh now. A disabled panel stays disabled. |
| `!staffpanel diagnose` | Independent private probe, including when configuration cannot be read. |
| `!staffpanel disable` | Stop refresh and replace the managed post with an inactive notice. The stored destination remains. |

## Operations

**Home** uses the [PCL container standard](discord-ui.md). Manage opens Queue (including Matches), Tickets (including verification filters), Players (including OP.GG), or Moderation. View opens Statistics and Details opens Health. The shared post shows only operational summaries. Updated marks its last visible change. The private status command reports the latest successful check.

**Administration & Settings** contains settings, staff activity, audit logs, dashboard refresh, match management, verification, OP.GG, historical recovery and all previous quick actions. Refresh dashboard wakes the worker and opens a private overview. Private Home has Close session in its dropdown. Other personal pages have Back, Home, Refresh and Close. Reopen expired sessions from the original post. Delegated workflows keep their own views and timeouts.

**Review** appears directly under the header when attention is enabled and at least one category has work. Review opens a private list with one action per category. The shared post updates on the worker cycle. Refresh the personal list to recheck. Red follows the configured number of categories or a detected system failure. Missing optional workers alone never raise an alert.

Each signup ticket contributes to at most one category, in order of priority. Outstanding archive or cleanup failures come first, then open exceptions and active return reviews. Other verified, held or player-waiting cases are excluded. Remaining tickets count as unclaimed, waiting for staff or pending verification. OP.GG submissions, queue reviews and failing system checks are separate work items. The count measures tasks, not unique players. The linked workflows retain their full filters and permission checks, so a list can contain more or fewer rows than the summary. The original ticket checklist remains authoritative.

**Queue** shows mode, panel, timer, test mode, active and waiting rosters, lock, ready generation, confirmations and the latest recorded retention count for this panel. The recovery service records a count and preserves signup order. It does not tag particular players permanently. Choose an existing game type to open signup in #queues. Set duration accepts minutes or values like 30m and 2h. Lock and timer changes interrupt the check. Unlock uses existing FIFO refill. Refresh queue refreshes the signup post. Ready checks still require ten eligible players and fresh confirmations. Clear previews both affected counts and resets the game and bets via the existing service. See [queue recovery](queue-recovery.md).

**Queue & Matches → Rematches** shows pending votes, readiness, score and deadlines. Staff can cancel a pending check. Administrators can toggle offers or change the consecutive rematch limit. See [Instant rematches and series](rematches.md) for rules and staging checks.

**Queue & Matches → Voice Management** opens a private view of the active game, team connections, missing players, spectators and movement or recall deadline. Use Voice controls to move, cancel, restart, recall or repair. Configuration, destination changes and emergency cleanup require Discord Administrator and confirmation. The main card shows an active countdown and links voice failures through Attention. See the [setup and recovery guide](voice-lobbies.md).

**Matches** shows the live draft or generated teams, timing, totals and a link to the active #match-history post. Use **Repair result post** after restoring history access. See [result recovery](queue-recovery.md#match-handoff-and-result-recovery). Generate uses the normal ready and captain gates. Select two players to preview a swap. Same-side swaps exchange roles, cross-side swaps exchange positions. Tournament and Mayrams swaps are unavailable. Staff confirm victories on the #match-history card. Processing or disputed tournament results require review. The latest regular result can be reversed only in the same process with the idle queue or successor signup unchanged and no new check or game. Rollback restores teams through the existing result workflow. Interrupted nontransactional rating or reward updates require manual reconciliation before retrying. Never use historical identity undo to reverse a match.

**Players** offers member selection and a bounded registration name or ID search. Open the profile, roles, history, synergy, rivals, two-player comparison, account controls, verification or restrictions. Ratings & peak rank uses the existing edit view. Enter distinct lane names and optional None for avoidance in Role preferences. The existing preference calculation and role synchronization apply. Check failed role sync before retrying. Departed members have a limited read-only card. Use the dedicated return review for pending returnees.

**Tickets** and **Verification** page through five records at a time. Filter by status, claim, moderator, owner, wait state, evidence, conflict, pending verification or ratings, return review, reassessment, sync retry, countdown or recovery. Sort by creation, wait start or last recorded workflow event. Counts can include inaccessible channels. Owner search hides counts. Workflow activity excludes ordinary untracked chat. Recorded flags are triage aids. Current evidence and return fingerprints are checked by the source service.

Select **Manage ticket** to claim, unclaim, reassign, rename, hold, await staff, await player, cancel or resume a countdown, or close. Post a new question inside the ticket before Await Player. Await Staff releases a hold. Closing accepts a private reason and requires confirmation of archival and deletion. A missing archive, identity mismatch or cleanup error requires inspection in the private ticket log. Never manually delete an unarchived channel. Open the original checklist for account evidence, rating preview, Apply, Apply & Verify, overrides, synchronization and Review Return. Reassessment after 90 days, moderation checks, staff approval, retained records and the five-minute countdown follow [native tickets](native-tickets.md).

**OP.GG** shows approved coverage, outstanding submissions, missing accounts, rejected counts, panel location and last sync. The Verified roster requires a complete member cache. Use Pending reviews for original private decisions, Missing for the tracker, Bulk import for paste and preview, or select a player to assign, replace or remove a public link. Admins can configure, diagnose, refresh or disable intake. Existing consent, ownership, staff checks and reconciliation locks apply. See [management](opgg-management.md) and [submissions](opgg-submissions.md).

**Moderation** displays the environment policy and recorded cases even if enforcement is disabled. Select someone else to review strikes and restrictions. Forgive changes a selected active strike. Clear removes an automatic cooldown. Resolve releases mandatory review. Each uses the native reason and confirmation controls. Clearing alone cannot resolve review.

**Activity** reports team actions today, over 7 or 30 calendar days, or retained history. Authorized staff can select one moderator. Claims and reassignments count once per recorded event for the acting moderator. Confirmed staff closures count only after a recorded close. The team mean includes automatic closures and measures creation to closure. Pending assignments are current. Verification uses completion records and eligible legacy events. Returns and OP.GG reviewer decisions are separate. System actors, unknown actors and inferred claim ownership receive no credit. A new ticket is a separate case. Dashboard operations are a separate measure and can overlap domain totals. Never sum these into a performance score. First responses, original registration dates and exact season boundaries for staff events lack reliable timestamps. Earlier periods can be incomplete.

**Activity → [Audit Center](staff-audit.md)** and **Audit logs** provide private combined search, contribution counts, details, filtered CSV and confirmed reversals of eligible player edits. See [permissions and audit](staff-dashboard-permissions.md).

**Statistics** uses current match rows, Monday weeks and the configured fixed UTC offset for calendar boundaries. Stored legacy match strings use the bot process timezone, with minute precision. No automatic daylight saving changes. Registered and leaderboard membership counts differ from the Verified role and minimum-games standings filters. Structured slots supply the participant and role sample. Approved return cycles are labelled all-time. Browse current and archived results, rating and win-rate boards, seasonal standings, comparisons and registration coverage. Refresh standings invokes the existing standings service. Open [Season Management](season-management.md) here or in Administration & Settings for readiness, reset previews, rollover, delivery retries and archives. The Attention center groups deadline and delivery problems and pages longer lists.

**History** runs an explicit administrator audit by DM. Use Quick Review for recommendations and identity groups, then inspect ambiguous, unmatched and reviewed mappings. Preview recovery separately. History & undo opens batch history. Existing solo administrator approvals and safeguards apply. The last explicit coverage check is cached in memory until restart. Routine refresh never scans identities or applies a batch. See [historical recovery](historical-identity-recovery.md).

**Health** reports connectivity, measured SQL latency, schema readability, dashboard write permissions, index presence, gateway, intents, roles, channels, registration, worker task state and optional configuration. A running task does not prove delivery. Website uptime and Railway revision are unobserved. **Settings** exposes panel preferences and read-only configuration ownership. Seasonal titles uses the [seasonal service](seasonal-title-administration.md) for read-only diagnostics. The service exposes `bot.staff_dashboard_seasonal_titles.read(guild, save=False)`. Collectible achievements were retired in PR #71. A future optional async callback `bot.staff_dashboard_achievements(interaction, guild)` must recheck feature permissions before actions and use private replies. A missing capability never starts a worker or triggers a backfill.

## Deployment and recovery

After authorization, back up PostgreSQL, check migration privileges, drain active matches and deploy the reviewed bot revision with one active game worker. The independent ready listener creates the two panel tables and index idempotently. No default channel or post is created. Multiple publishers coordinate through a PostgreSQL advisory lock. This does not turn the existing in-memory game engine into a distributed match processor.

Queue snapshot changes, signup events, role/channel changes and dashboard actions wake the worker with a five-second debounce. A digest avoids edits for unchanged data. Verified coverage can be cached for 30 seconds. Slow or failed SQL sections degrade independently. Deep checks and expensive reports only run on request.

A lost post is replaced in the validated destination. A neutral marker reserves the identity before publication. Interrupted first publication can require repeating setup. A changed or missing channel never triggers a public fallback. Correct private overrides, grant missing permissions, then diagnose and refresh. If an exposed post cannot be redacted, restrict access immediately and restore bot access before retrying disable. A busy publisher, partial operation or failed response warrants a status check using the reference before retrying.

### Components V2 migration and rollback

The first refresh verifies the stored guild, private channel, message, bot author and legacy guild marker. It clears legacy content, embeds and attachments in the same edit that sets the V2 flag. Updated posts use a reserved numeric container ID invisible in Discord. New publications reserve an inert container before adding data. A returned edit must match the expected identity and nested structure. No settings, schema or dependency migration is required.

If migration fails, leave the original message in place. Check private overrides, bot permissions, the configured identity and the failure reference with `!staffpanel diagnose` and `!staffpanel status`. The worker retries automatically. After correcting access, use `!staffpanel refresh` and compare the original link. An ownership mismatch requires inspection, never forced adoption. A genuinely deleted post can be replaced in its validated channel.

Discord makes the V2 flag permanent. To roll back, use `!staffpanel disable` on the V2 build and verify the inert post. Drain active work, roll back the bot and leave the dashboard disabled on pre-V2 builds. Use standalone commands until a compatible build is restored. Keep the tables and audit records. After verifying privacy and deployment, `!staffpanel publish` on a V2 build reuses the reserved post.

### Interaction delivery and restoration

On connect, ready and resume the bot registers the shared controls inside the running event loop. Existing `pcl:staff:v1:` IDs remain valid. One persistent handler serves the managed post. Message edits serialize the controls without binding an additional message-specific handler. The worker checks for missing, disabled or stale controls independently of the content digest and repairs them on the validated post. An enabled, intact panel needs no setup or publication command after an upgrade.

Run `!staffpanel diagnose` from the configured server. Shared panel delivery reports the last receipt, callback dispatch, successful acknowledgement, completed interaction and last failure observed in this process. These timestamps reset on restart. Choose Refresh dashboard once and repeat diagnose before drawing conclusions. Health opened from the panel can only report completions before that click. A registration count, healthy workers or a recent message edit cannot establish delivery.

Structured events in the bot logs use the interaction reference to correlate stages. Receipt is observed separately by a passive listener and deduplicated if the callback runs first. A receipt with no callback after one second produces `dispatch_missing`. Check the active worker and component IDs. For `ack_failed`, check Discord error code and timing. For `authorization_failed`, check the current staff role, managed post and destination privacy. For `callback_failed`, inspect the affected operation before retrying. Registration and restoration failures have independent references. Durations are local elapsed milliseconds from observed receipt or callback start. No interaction token, message contents, staff identity, form input or raw exception text is logged.

## Command Directory

Discord Administrators can open **Settings → Command Directory** to review permissions and command counts, preview private and published cards, configure destinations, synchronize, repair or pause automatic updates. A directory failure appears in Attention Required when alerts are enabled. See [directory setup and recovery](command-directory.md).

## Community Suggestions

Choose Community Suggestions in Administration & Settings for private review, polls, final decisions, delivery repair and the approved backlog. Open Status & setup to configure intake. See [setup, permissions and recovery](suggestions.md).

## Community Statistics

Open Administration & Settings → Community Statistics. Configure the panel, inspect announcements and test fictional private previews. See [configuration and recovery](community-statistics.md).
