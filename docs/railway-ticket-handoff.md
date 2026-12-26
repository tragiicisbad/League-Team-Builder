# Railway native ticket configuration and troubleshooting

**Bot startup** reserves a PostgreSQL session before connecting to Discord. For a worker waiting on queue ownership, follow the [single-worker rollout checks](queue-recovery.md#railway-rollout-and-rollback) before investigating missing ticket controls.

**Administrator self-management** uses the existing Admin role and ticket setup. Startup creates the additive self-closure checkpoint table. See [permissions, recovery, rollback and isolated acceptance](admin-self-management.md). No new configuration is required.

The [ranked history handoff](ranked-history.md) describes the account links and sandbox fixtures. They need no new Railway variables. Live historical retrieval remains unconfigured pending an authorized source with adequate coverage.

Season startup also requires ALTER privileges on `season_player_history`. See [archive upgrade and interrupted confirmation](season-management.md#archive-upgrade-and-interrupted-confirmation) before a rollover retry.

For the separate seasonal standings migration, see [deployment and startup](seasonal-title-administration.md#deployment-and-startup). Stop legacy workers before switching revisions. Ticket configuration is unchanged.

## AI HANDOFF — READ THIS FIRST

League Team Builder runs a Discord bot with a native signup-ticket service and an administrator-only onboarding sandbox. Source reviewed at `8001c7d` on `main`, which includes the sandbox from [PR #11](https://github.com/tragiicisbad/League-Team-Builder/pull/11). GitHub recorded a successful Railway production deployment for this commit. That records a deployment outcome, not the effective variables, ticket readiness, or a successful Discord test.

- **[REPORTED BY USER]** In the PCL Discord server the bot replies to `!ticketpanel publish` with **Native tickets are disabled or their configuration could not be loaded.** It replies to `!testsignup` with **Native ticket testing is unavailable here.**
- **[CONFIRMED IN SOURCE]** The first reply means `native_tickets is None`. The second means that same condition **or** the command guild differs from the loaded native-ticket guild. Both together on the same running bot indicate that the core ticket service was unavailable when the panel command ran. An archive permission failure or a failed sandbox table alone does not generate the first reply.
- **[REQUIRES RAILWAY ACCESS]** Confirm the running bot service, deployment commit, effective variables, startup logs, and existing PostgreSQL reference. No live variables or logs were inspected for this handoff.
- **[REQUIRES DISCORD ACCESS]** Match the actual server, panel text channel, Tickets category, archive text channel, support role IDs, and optional private activity log. Check effective bot channel permissions, role hierarchy, privileged intents, and staff-destination privacy.
- **[OWNER ACCEPTED 2026-12-15]** [Native ticket feature sign-off](../team/CHANGELOG.md#owner-acceptance-2026-12-15) is recorded. For future regression checks, once an authorized operator has applied a verified configuration, use `!ticketpanel publish` and `!testsignup` in the configured guild. Validate the Platinum I preview, then complete the separate native-ticket acceptance checks in an isolated guild and database.
- **[RESOLVED]** No production root cause or fix is verified. Keep Tickety operational until retirement is explicitly approved.

Start with [the decision tree](#diagnostic-decision-tree). Find the code in [bot.py](../bot.py), [ticketing.py](../ticketing.py), [signup_sandbox.py](../signup_sandbox.py), [database.py](../database.py), [membership.py](../membership.py), [ticket_activity.py](../ticket_activity.py), and [ticket_intake.py](../ticket_intake.py). Use the [native tickets runbook](native-tickets.md) for full Discord acceptance. Report findings and the smallest proposed correction before applying production changes. Keep all secrets and player information private.

## Archive receipt upgrade

Ticket startup creates `native_ticket_archive_receipts` using existing schema privileges. No new variables, packages or Discord permissions are needed. Each newly archived ticket records the source channel, archive channel, part count and ordered message IDs, attachment IDs and byte counts. These metadata, the first-message reference and removal of staged text commit together. An interrupted write rolls back and recovery can reuse the existing bot uploads.

Check [departure recovery](native-tickets.md#archive-checks-after-a-departure) with an isolated guild and database before rollout. Preserve the table during rollback. Older workers lack the multipart departure check. If rollback is required, pause affected cleanup under staff supervision and reconcile pending departures before an older worker can delete a channel.

## Season readiness recovery

Startup requires permission to create the additive `rating_sync_recovery` audit table. No new credentials are needed. For unresolved role writes see [private recovery](season-management.md#unfinished-rating-writes). Existing open tickets also support **Set Peak Rank → Retry Discord Sync** when the original snapshot still matches. Check **Tickets → Role sync retry** for active tickets. Use the season panel for closed tickets or confirmed departures.

## Peak application timeout checks

Open a fresh **Set Peak Rank** after any deployment. The private preview expires after five minutes of inactivity. In an isolated guild and database, start with zero ratings, Mid / Fill / ADC, one staff-submitted OP.GG and Diamond III. Check Mid 2500, all four other roles 2300 and overall 2420.

1. Press **Apply Ratings** twice quickly. Expect a private receipt, one save, unchanged verification and no countdown.
2. On a fresh fixture press **Apply & Verify**. Expect one save, confirmed Verified and one five-minute countdown. Missing evidence still requires a separate override confirmation.
3. Simulate a denied rank role in the isolated guild. If the receipt reports a pending sync, correct role access, reopen **Set Peak Rank** and use **Retry Discord Sync**. Check saved values before repeating any action with an uncertain outcome.
4. Filter bot logs for `peak_apply` and the interaction reference. At INFO, dispatch and acknowledgement identify callback delivery and latency. Errors distinguish acknowledgement, application, save, receipt and private feedback. A receipt edit failure can follow a successful save. Check the private fallback and saved state. If no dispatch appears with INFO enabled, check the current worker and reopen the preview.

## Staff rating workflow update

Core database setup also creates `pending_rating_sync` and ensures `ticket_activity` exists. Native intake creates `ticket_ratings` and adds `review_key` to earlier pilot tables. Staff must review older proposals again if they lack this checkpoint. The same schema privileges apply. Previewing is read-only. Real staff approval requires Manage Roles above rank and Verified roles. The administrator sandbox simulates these operations using only its existing session table. See [staff ratings and recovery](native-tickets.md#staff-ratings-and-verification). Earlier deployment observations below describe the original incident.

## Verified signup countdown rollout

No new variables or Discord permissions are required. After merge and deployment approval, run the reviewed worker with the existing private destinations and schema privileges. Ticket setup creates native_ticket_completion and its due index without queuing existing tickets. Confirm the table, persistent controls and private activity delivery in the [isolated countdown walkthrough](native-tickets.md#isolated-discord-acceptance). The worker checks deadlines every five seconds. Do not diagnose an interrupted role sync as a successful verification. Check **Automatic closure blocked**, **Transcript archival failure** and **Ticket cleanup failure** in private activity.

For rollback, cancel pending countdowns in Discord while controls are available. Allow committed archives and cleanup to finish where safe. With authorization, stop the updated worker and redeploy the previous approved revision against the same database. Preserve the additive table and all archives. Older code does not process countdowns, but can still resume committed cleanup. Uncancelled timers can become overdue and will be revalidated on upgrade. Disabling only the panel does not stop recovery. For an emergency pause use the full service disable procedure below.

## Inactivity reminder rollout

Ticket setup adds `native_ticket_waits` and reuses the management checkpoint in `native_ticket_management`. No extra service or required variable is needed. See [player inactivity reminders](native-tickets.md#player-inactivity-reminders) for the four optional worker settings and isolated checks. Leave `NATIVE_TICKETS_INACTIVE_CLOSE_ENABLED=false` pending policy approval. There is no backfill. Only explicit **Await Player** actions schedule reminders.

For rollback, put active waits on hold before reverting to the prior approved worker. Preserve both tables. The previous worker does not process waits. Unpaused deadlines may be overdue on re-upgrade. Existing committed archive and deletion jobs remain independent of the reminder flag.

## From deployment to command execution

1. [Procfile](../Procfile) declares `worker: python bot.py`. Confirm the actual Railway start command, as a service setting can override the repository. [requirements.txt](../requirements.txt) pins `discord.py==2.7.1` and includes `psycopg[binary]` and `python-dotenv`. The bot loads its token and sync setting in `bot.py` and connects to Discord with `bot.run(TOKEN)`.
2. `bot.py:on_ready()` calls `database.setup_database()`, `mayram_ratings.setup()` and `riot_integration.setup()` before `start_native_tickets()`. An exception in any earlier step can leave ticket globals unset even if the Discord connection exists and prefix commands respond. The later `Logged in as …` print is a general startup marker, not a ticket readiness check.
3. `ticketing.py:TicketConfig.from_env()` enables the feature only when the enabled value lowercases to `true`. It parses IDs, checks positivity, requires distinct panel and archive IDs and explicit support IDs other than `@everyone` (whose ID equals the guild ID), and compares the ticket guild with `database.membership_guild_id()`. It does not fetch channels or roles at startup.
4. `bot.py:start_native_tickets()` constructs `TicketService`. `TicketService.start()` runs `TicketStore.setup()`, registers persistent panel and ticket controls, and schedules `TicketService.recover()`. Only then is `native_tickets` set. A caught `TicketError` or `psycopg.Error` leaves it unset and logs `Native ticket startup failed (<class>)`. A disabled flag returns silently.
5. With the core service set, `signup_sandbox.py:SignupSandbox.start()` creates its session table through `SandboxStore.setup()`, registers test controls and schedules recovery. A caught PostgreSQL error logs `Test signup startup failed (<class>)` and leaves `service.sandbox` unset while native tickets remain available. The existing-service guard in `start_native_tickets()` prevents sandbox startup retry on a later Discord Ready event. Restart after correcting the cause.
6. `bot.py:start_membership_monitor()` independently resolves the membership guild, ensures `ticket_activity` exists, and starts `membership.py:MembershipMonitor`. Its reconciliation confirms membership through Discord, refreshes active leaderboards, requests managed-ticket departure cleanup when native tickets are available, and calls `ticket_activity.deliver_activity()`. With an available guild, polling is roughly every 120 seconds plus processing time. Only Discord Unknown Member (`10007`) confirms absence from `is_present()`. Missing guild access and other lookup failures are not proof that someone left.
7. `bot.py:ticketpanel()` and `testsignup()` are `!` prefix commands requiring a guild and Discord Administrator permission. `TicketService.manage_panel()` rechecks fresh membership and validates the panel, archive, category and support roles during publish. `SignupSandbox.open()` rechecks administrator permission and uses the configured category; it does not need a published panel or use the archive. Activity delivery is separate and can be pending while ticket commands work.

## Environment variables

Use Railway variables on the **Discord bot worker service** in the intended environment. Apply changes to a new running deployment; editing staged values or reconnecting Discord does not change the environment of an existing worker. Obtain identifiers from Discord Developer Mode. Use positive decimal IDs, with no mention wrappers, spaces, or trailing comma.

| Variable | Required and default | Accepted value, source and failure behavior |
| --- | --- | --- |
| `NATIVE_TICKETS_ENABLED` | Required to enable; absent defaults to `false` | `true`, case-insensitive, no surrounding spaces. `1`, `yes` and `on` do not enable it. Disabled intake skips config parsing and core startup without a warning. |
| `NATIVE_TICKETS_GUILD_ID` | Required when enabled; no default | Server ID such as `100000000000000001`. Must equal the effective membership guild. A valid but wrong matching pair can start the service and reject commands in the actual guild. |
| `NATIVE_TICKETS_PANEL_CHANNEL_ID` | Required when enabled; no default | ID of a normal verification panel text channel, such as `100000000000000002`. Must differ from the archive. A wrong object or inaccessible channel fails during publish. |
| `NATIVE_TICKETS_CATEGORY_ID` | Required when enabled; no default | ID copied from the Tickets category itself, such as `100000000000000003`. A text-channel ID is not a category. Checked during panel publish and new ticket or sandbox channel creation. |
| `NATIVE_TICKETS_ARCHIVE_CHANNEL_ID` | Required when enabled; no default | Private transcript text channel ID such as `100000000000000004`. Must differ from panel. Staff privacy, bot permissions and Attach Files are checked at publish and archival time. |
| `NATIVE_TICKETS_SUPPORT_ROLE_IDS` | Required when enabled; no default | Comma-separated ID list such as `100000000000000005,100000000000000006`. Select actual Admin and Moderator support roles; a role name alone is not an automatic substitute. No role names, `@everyone`, empty segments or mentions. A parsed ID that refers to a deleted or foreign role is rejected by `support_roles()` at publish or ticket creation. |
| `TICKET_ACTIVITY_CHANNEL_ID` | Optional; absent or empty skips delivery | Private staff-only activity text channel ID such as `100000000000000007`. Separate destination from the archive is recommended. Bad values, privacy or permissions leave delivery pending and do not prevent ticket startup. |
| `PCL_MEMBERSHIP_GUILD_ID` | Optional explicit override; absent or empty falls back to `NATIVE_TICKETS_GUILD_ID` | Same server ID as the ticket guild when enabled. Must be decimal and in `1..2^63-1`. A nonempty malformed override prevents fallback and fails the ticket comparison. With tickets disabled, retain the intended effective guild to keep reconciliation active. |
| `DISCORD_TOKEN` | Required for the bot; absent gives no usable token | Preserve the existing secret for the correct Discord application. A missing/wrong token can fail login or select the wrong bot. Never inspect or paste its value into shared logs or this document. |
| `DATABASE_URL` | Required for bot and ticket DB; absent/empty raises `RuntimeError` in `connect()` | Preserve the existing worker-to-PostgreSQL reference. In Railway this can be `${{Postgres.DATABASE_URL}}` if the correct existing service is named `Postgres`. Missing reference, bad DSN, auth, networking or schema rights can fail before or during ticket startup. Never share the resolved URL. |
| `SYNC_SLASH_COMMANDS` | Optional; absent or `false` skips intentional sync | `1`, `true`, `yes` or `on`, case-insensitive, enables Discord slash sync on Ready. Use for deliberate slash registration such as `/signup` in a new test guild. It does not control the prefix ticket commands or buttons. Preserve the existing setting unless deliberately syncing. |

No separate sandbox enable flag or extra sandbox credentials exist in the reviewed source. [The environment example](../.env.example) defaults tickets off for an isolated pilot. Existing website, port and Riot settings are unrelated to ticket configuration and should stay intact. A failure in Riot database setup can still block startup before tickets because of the call order.

### RAW Editor template

Merge these **ticket keys only** into the bot's configuration. Replace every placeholder before saving. Use individual variables if that makes it easier to preserve existing values and references. Never replace the whole worker variable set with the snippet.

```dotenv
NATIVE_TICKETS_ENABLED=true
NATIVE_TICKETS_GUILD_ID=REPLACE_WITH_SERVER_ID
NATIVE_TICKETS_PANEL_CHANNEL_ID=REPLACE_WITH_PANEL_TEXT_CHANNEL_ID
NATIVE_TICKETS_CATEGORY_ID=REPLACE_WITH_CATEGORY_ID
NATIVE_TICKETS_ARCHIVE_CHANNEL_ID=REPLACE_WITH_ARCHIVE_TEXT_CHANNEL_ID
NATIVE_TICKETS_SUPPORT_ROLE_IDS=REPLACE_WITH_ADMIN_ROLE_ID,REPLACE_WITH_MODERATOR_ROLE_ID
TICKET_ACTIVITY_CHANNEL_ID=REPLACE_WITH_ACTIVITY_TEXT_CHANNEL_ID
PCL_MEMBERSHIP_GUILD_ID=REPLACE_WITH_SERVER_ID
```

Omit the activity line if no private activity channel is configured. The following numbers are fictional and illustrate formatting only.

```dotenv
NATIVE_TICKETS_ENABLED=true
NATIVE_TICKETS_GUILD_ID=100000000000000001
NATIVE_TICKETS_PANEL_CHANNEL_ID=100000000000000002
NATIVE_TICKETS_CATEGORY_ID=100000000000000003
NATIVE_TICKETS_ARCHIVE_CHANNEL_ID=100000000000000004
NATIVE_TICKETS_SUPPORT_ROLE_IDS=100000000000000005,100000000000000006
TICKET_ACTIVITY_CHANNEL_ID=100000000000000007
PCL_MEMBERSHIP_GUILD_ID=100000000000000001
```

### Railway setup for the authorized operator

1. Open the [Railway dashboard](https://railway.com/dashboard), select the League Team Builder project, and select the intended environment from the project environment selector. Use a separate test environment and database for acceptance. Use the production environment only for authorized diagnosis or an approved correction.
2. Select the **bot worker** service. Check its source and startup logs for the Discord bot and its `python bot.py` process. The PostgreSQL service runs a database image and supplies a connection variable; a standalone website service serves the frontend. If the worker also hosts a website API, still select the service actually running `bot.py`. [Railway services](https://docs.railway.com/services)
3. Open the worker **Settings**. Verify the linked repo is `tragiicisbad/League-Team-Builder` and confirm the trigger branch (expected `main` for production; verify on the service). In **Deployments**, open the active deployment and record its commit and time. Compare it with shared `main` and the commit containing the relevant feature. Do not change a branch or start command just to diagnose these replies. [GitHub autodeploys](https://docs.railway.com/deployments/github-autodeploys)
4. Open the worker's **Variables** tab. Check that the approved database reference resolves to the existing PostgreSQL service in this environment. Do not rotate the token, provision a new database, switch to another database, or open a public tunnel merely to fix these replies. [Railway PostgreSQL](https://docs.railway.com/databases/postgresql)
5. Compare the enabled flag and IDs with the reference above and with Discord. For an approved fix, use **New Variable** or **RAW Editor**. Keep every unrelated variable, the bot credential and database reference. Use the RAW Editor only if you can review the complete staged diff for accidental removals. [Railway variables](https://docs.railway.com/variables)
6. Review **Staged Changes** on the project canvas. The target must be the intended worker/environment, with only approved changes. Apply with **Deploy** when authorized, then watch **Deployments** for the new worker instance. Staged settings are not the current runtime settings. [Railway staged changes](https://docs.railway.com/deployments/staged-changes)
7. Open the new deployment's deploy/runtime logs. Compare its time and commit with your notes, search for the messages below, and confirm there are no early startup tracebacks. A Railway success status or `Logged in as …` marker alone is insufficient. Test the commands in the configured guild once authorized. [Railway logs](https://docs.railway.com/observability/logs)

## Discord channels, permissions and intents

Enable **User Settings → Advanced → Developer Mode**. Copy Server ID from the server icon's context menu. Right-click the verification text channel, the category header itself, the archive text channel and the optional activity text channel, then copy each ID. Open **Server Settings → Roles**, use the role's context menu to copy its Role ID, and verify the selected Admin and Moderator roles are in the same guild. Use raw digits such as those in the example. [Discord ID instructions](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID)

In the [Discord Developer Portal](https://discord.com/developers/applications), select the application running the worker. Under **Bot → Privileged Gateway Intents**, enable **Server Members Intent** for membership events and **Message Content Intent** for prefix commands, OP.GG intake and transcript message bodies. The code also requests normal Guilds, reactions and voice states through `Intents.default()` and the explicit settings in `bot.py`. Presence Intent is not required by these flows. Install the bot in the intended guild with the `bot` scope; enable application commands for slash usage. [Discord Gateway intents](https://docs.discord.com/developers/events/gateway#gateway-intents)

| Operation | Required effective permissions and access |
| --- | --- |
| Run `!ticketpanel` or `!testsignup` | Human executor needs Discord Administrator in the configured guild, and the bot must see and reply in the invocation channel. A configured support role alone does not unlock these commands. |
| Post or refresh the panel and serve controls | Bot needs View Channel, Send Messages, Embed Links and Read Message History in the panel text channel. Intended members need to see it. Also check that the stored panel message belongs to the bot being run. |
| Create, close or recover managed channels | Bot needs Manage Channels in the Tickets category and managed channels. Provide Manage Roles where needed to set or edit permission overwrites. In the ticket channels grant View Channel, Send Messages, Embed Links, Read Message History and Pin Messages. The code creates explicit overwrites rather than relying on category sync. |
| Notify configured support roles | Make those roles mentionable or grant the bot the relevant mention permission only where necessary, such as the ticket and staff log channels. The bot explicitly limits allowed mentions to the intended roles/users. |
| Deliver archive or activity events | Bot needs View Channel, Send Messages, Embed Links and Read Message History. The archive also requires Attach Files. Activity delivery does not require Attach Files. |
| Sync actual player roles | Grant Manage Roles and put the bot's highest role above the existing rank, primary queue and Verified roles it adds/removes. Match existing role names, including `Bot` for ADC. The sandbox and preview do not apply roles. Real approval synchronizes roles. Manual `Assign Verified` has its own staff check and uses the existing `Verified` role. |

Check effective permissions at each destination and on the worker's bot member, including inherited category settings and actual child-channel overwrites. Avoid granting global Administrator to the bot. See the current [Discord permissions reference](https://docs.discord.com/developers/topics/permissions) and [Pin Messages settings](https://support.discord.com/hc/en-us/articles/221421867-Pin-Messages-FAQ).

### Staff-destination privacy checks

`ticket_activity.restrict_staff_channel()` is shared by activity delivery and `TicketService.archive_channel()`.

- It evaluates effective View Channel for **every** guild role, including `@everyone`. The role loop exempts configured support role IDs, Administrator roles and the bot-managed role whose bot ID matches this bot. A custom non-managed role granted View Channel just for the bot can fail the check because any holder of that role could see the channel.
- Individual member allows are permitted for the bot itself, a resolved member with Administrator, or a resolved member with a configured support role. An unrelated or unresolved non-role overwrite with explicit View Channel is rejected. Administrators retain Discord's platform-level bypass. Support access should be checked with an authorized staff account; the validator prevents broader visibility but does not require that every configured support role can read the channel.
- The bot's own effective permissions are checked separately. The archive requires Attach Files and the activity channel does not. Category-sync changes can reintroduce access; resync only to a category with the same intended restricted access.
- Normal signup channels deny `@everyone` and allow the owner, bot and configured support roles. The sandbox uses the same overwrite helper with an empty support list, granting explicit access to the initiating administrator and bot only. Other administrators retain platform visibility but cannot operate someone else's sandbox.

Example: a synced archive shows a private lock because `@everyone` is denied, but a Helpers role inherited View Channel. Remove the role allow on the archive or on its staff-only parent if appropriate, and remove stale individual grants. Grant access to the configured support roles and the bot member or matching managed role. Verify the bot can read history, send, embed and attach files. Run `!ticketpanel publish` to recheck the archive. For an activity-only failure, fix the log channel separately and wait for the next delivery cycle. Do not weaken privacy validation or point the archive at a public channel.

## OP.GG grace period retirement

Follow [retirement checks](opgg-submissions.md) before rollout. The worker needs schema creation rights, matching membership and ticket guild, a public signup panel, Server Members intent, hierarchy above Verified and Missing OP.GG, and channel management permissions. No new variables are required.

## PostgreSQL startup and read-only checks

`database.py:connect()` uses `psycopg.connect()` with the worker's `DATABASE_URL` and tuple rows. It captures the value at module import, before `bot.py` calls `load_dotenv()`. Export it before starting a local test process; Railway runtime injection already does this when correctly configured. Confirm the database is the same existing instance, with the expected database/schema and usable app role. The role needs connection, schema usage and creation rights, ownership or equivalent authority for required migrations/index DDL, and app privileges to read, insert, update and delete its own application rows and use generated sequences. Normal startup can update schema. Do not manually create missing tables or rerun migrations against production as a diagnostic.

| Source | Objects |
| --- | --- |
| `database.setup_database()` | Core player, queue, match and other tables; `pcl_membership` keyed by guild and Discord user for active leaderboard eligibility. This phase includes additive migrations for older deployments. |
| `TicketStore.setup()` in `ticketing.py` | `native_ticket_panels`, `native_tickets`, `native_ticket_transcript_parts`, `native_ticket_departures`, `native_ticket_channel_tokens` and `native_ticket_close_cleanup`. `native_tickets_one_active` is the unique partial index on guild, owner and kind for creating/open/closing tickets. Primary and unique keys also protect channel, welcome message and token identity. |
| `ticket_intake.setup_intake()` | `ticket_intake` (including evidence revision and scan cursor), `ticket_profiles`, `ticket_profile_sources` and `ticket_review_reasons`. |
| `ticket_activity.setup_activity()` | `ticket_activity`, keyed by event, with a delivery checkpoint; called by both ticket setup and membership startup. |
| `SandboxStore.setup()` in `signup_sandbox.py` | Independent `signup_test_sessions` table keyed by guild and administrator, with unique token, channel and welcome identifiers. No fictional rows in `players`. |

Ticket and sandbox DDL uses `IF NOT EXISTS` so compatible existing objects are reused. It does not repair arbitrary schema drift or duplicates that prevent creation of a unique index. Check service-role rights, schema consistency and migration history if a table exists but initialization still fails. Do not change, truncate, or reset tables.

An authorized operator can use a read-only database connection or transaction on the intended existing database. Check catalog names without exposing any player, ticket, or credential data.

```sql
BEGIN READ ONLY;
SELECT current_schema(), has_schema_privilege(current_schema(), 'USAGE') AS schema_usage,
       has_schema_privilege(current_schema(), 'CREATE') AS schema_create;

SELECT object_name, to_regclass(object_name) IS NOT NULL AS visible_on_search_path
FROM unnest(ARRAY[
    'players', 'pcl_membership', 'pcl_return_reviews', 'pcl_moderation_signals', 'native_ticket_panels', 'native_tickets',
    'native_tickets_one_active', 'native_ticket_transcript_parts',
    'native_ticket_departures', 'native_ticket_channel_tokens', 'native_ticket_close_cleanup', 'native_ticket_completion', 'native_ticket_management',
    'native_ticket_waits', 'ticket_intake',
    'ticket_profiles', 'ticket_profile_sources', 'ticket_review_reasons',
    'ticket_activity', 'signup_test_sessions'
]) AS expected(object_name);
ROLLBACK;
```

Privilege results apply to the role used for that connection. If using a separate read-only reporting role, it is normal for its Create check to be false; ask the DBA to inspect worker-role ownership/default privileges separately. Table existence alone can reflect a previous deployment and does not prove this worker completed startup.

## Diagnostic decision tree

```text
START → verify bot worker, environment, active commit and correct Discord guild.
│
├─ No response to !ticketpanel publish or !testsignup?
│  Check Ready/runtime errors, bot identity, invocation channel access,
│  Message Content Intent, exact ! prefix, and administrator permission.
│  Compare deployed commit with PR #11 for !testsignup availability.
│
├─ "Native tickets are disabled or their configuration could not be loaded."?
│  Core unset → inspect deployed enabled value first, then all required IDs
│  and effective membership guild. Search for core startup warning.
│  If absent with flag true, inspect earlier on_ready DB/Mayrams/Riot errors.
│  If PostgreSQL warning, verify existing reference, schema and app rights.
│  Archive/role existence checks come after this branch.
│
├─ "!testsignup" says "Native ticket testing is unavailable here."?
│  If panel also reports disabled, follow the core path above.
│  Otherwise compare actual command guild ID to the loaded ticket guild ID.
│
├─ "Test signup storage is unavailable."?
│  Core active → find sandbox startup warning; verify signup_test_sessions
│  and schema rights. After correction restart the worker.
│
├─ Panel publishes unsuccessfully or a managed action fails?
│  Verify exact channel type and guild, support IDs, caller permission,
│  effective bot permissions, and archive privacy. For class-only errors,
│  use the operation and deployment timestamp to narrow the failing step.
│
└─ Panel and sandbox work?
   Verify Platinum I and cleanup. Separately test native ticket intake,
   permissions, activity, archive, restart and departure in isolation.
```

### Exact response and log lookup

| Exact response or log prefix | Trigger and next action |
| --- | --- |
| **Native tickets are disabled or their configuration could not be loaded.** (Discord) | `bot.py:ticketpanel()` exits before fetching channels when `native_tickets is None`. Check the active deployment and enabled flag first, IDs and membership match second, then earlier startup and ticket DB errors. Retry publish after any approved correction and restart. |
| **Native ticket testing is unavailable here.** (Discord) | `bot.py:testsignup()` checks core absence **or** context guild mismatch before checking sandbox storage. If the panel shows the first error, prioritize core initialization. Otherwise compare the guild IDs and use the configured guild. Verify the command returns a test-channel link or ready message. |
| **Test signup storage is unavailable.** (Discord) | `testsignup()` reached an initialized core with `sandbox is None`. Inspect the sandbox startup warning and `signup_test_sessions` permissions, then restart and try again. |
| **Native tickets are unavailable here.** (Discord) | `TicketService.manage_panel()` or `guild_for()` rejects a wrong or missing guild context. The sandbox's own `administrator()` says **Test signup is unavailable here.** for the wrong guild. Use the matching guild or correct the deployed IDs with authorization. |
| **Native ticket startup failed (TicketError)** (Railway log) | `start_native_tickets()` caught a `TicketError`. Validator reasons omitted from this warning include `Native Tickets requires valid guild, panel, category, archive and support role IDs.`, `Native Tickets requires distinct panel and archive channels and explicit support roles.` and `The configured ticket and membership guilds must match.`. Compare the table of variables against the live worker; the warning alone does not identify the input. |
| **Native ticket startup failed (<class>)** or **Test signup startup failed (<class>)** (Railway log) | Core or sandbox startup caught a `psycopg.Error`. `OperationalError` may indicate network, auth or connectivity; `InsufficientPrivilege` points to database/schema authorization; `UniqueViolation` can indicate incompatible rows or index creation constraints. Inspect a sanitized SQLSTATE when available and the earlier deployment log. Check the existing reference and database catalog, then confirm both commands and table visibility after correction. |
| **DATABASE_URL is missing. Add PostgreSQL to Railway and attach DATABASE_URL to the bot service.** (exception) | `database.connect()` raised `RuntimeError` for an empty import-time value. This falls outside the `psycopg.Error` startup catches; find the Ready-event traceback. Set the worker variable using the existing service reference before process startup. Earlier DB/Mayrams/Riot failures also appear as Ready-event exceptions rather than the native startup warning. |
| **A configured ticket support role is missing. Ask an administrator to check setup.** (Discord) | `TicketService.support_roles()` got an absent or default role during publish or creation. Recopy the actual support IDs from the configured guild, deploy the corrected values, and rerun publish. A role name or malformed list fails earlier during config parsing. |
| **A configured ticket channel has the wrong channel type.** (Discord) | `TicketService.channel()` fetched an object of the wrong type. Verify text channels versus category and recopy IDs. If the ID is inaccessible or gone, look for `Forbidden` or `NotFound` instead. A channel from a different guild can raise discord.py `InvalidData` and bubble into a command traceback instead of the friendly reply. |
| **Staff destination is visible to a non-support role**, **Staff destination grants access to an unrelated member**, **Bot permissions are incomplete in the staff destination** (Discord or source reason) | `restrict_staff_channel()` rejected the archive; `archive_channel()` forwards the reason to panel/close callers. The same reasons for activity delivery surface in Railway as `Staff ticket activity delivery pending (ValueError)`; a non-text activity destination or malformed ID can also produce this log class. Use the privacy section, validate the archive by publishing, and confirm a new event reaches the activity log. |
| **The ticket operation could not finish. Please retry or ask staff to check the bot's permissions and archive setup.** (Discord) | `TicketService.error_message()` maps caught Discord HTTP or PostgreSQL exceptions to this generic response. Runtime log `Native ticket operation failed (<class>)` can report `Forbidden` (access/permissions, often HTTP 403), `NotFound` (missing/hidden resource, often HTTP 404), or a database class. Check the failing operation's destination and rights; don't assume archive configuration when the failure was in the panel, category, or message fetch. The `!testsignup` command also uses this handler for caught failures. |
| **The test signup operation could not finish. Check bot permissions and retry !testsignup or !testsignup clear.** (Discord) | `SignupSandbox.error_message()` handles caught non-`TicketError` failures during sandbox interactions or recovery; runtime warning `Test signup operation failed (<class>)`. Check category creation and overwrites, history, embed and pin permissions or DB access. Rerun the command or current control after correction. |
| **This ticket control is no longer active.** / **Use the current signup ticket panel.** / **This test control is stale. Use the current pinned message.** (Discord) | Stored guild/channel/message or session attempt no longer matches. Use the current panel or pinned control. Re-run `!ticketpanel publish` to recover the panel or `!testsignup` as the original administrator to recover the sandbox. |
| **I could not assign that role. Check my Manage Roles permission and make sure my role is above Verified.** (Discord) | `EditRatingsView` Verified action received Discord Forbidden. Inspect bot Manage Roles, exact role and hierarchy separately from ticket startup. For Diamond and above, check the [shared Masters+ mapping and audit](season-management.md#masters-role-audit). Search logs for `Expected one Discord rank role`, legacy `Rank role not found:`, `Queue role not found:`, or `Could not update rank role: missing Manage Roles permission or role hierarchy issue.` when real signup role sync fails. |

### Log triage and what to share

- Search worker runtime output for `Native ticket startup failed`, `Test signup startup failed` and `Ignoring exception in on_ready`, or a Ready-event traceback if the library formats it differently. Use `Logged in as` only as a general startup checkpoint. `Slash command sync skipped.` is expected when sync is off.
- Later operations can log `Native ticket operation failed`, `Test signup operation failed`, `Staff ticket activity delivery pending`, `Membership observation pending`, `Membership leaderboard refresh pending` and `Membership reconciliation pending`. The observation and reconciliation messages may reflect Discord lookup failures or database failures rather than confirmed departures.
- `Transcript archival failure` and `Ticket cleanup failure` are durable **staff activity event titles**, not guaranteed Railway log lines. Failed archival retains the channel and queues a retry. Check the staff log or an aggregate pending-event count and the bot permissions on both source and archive. Staff-confirmed cleanup verifies the managed channel and each recorded transcript attachment before deletion. Check Manage Channels on the ticket. See [closure recovery](native-tickets.md#staff-confirmed-closure-and-recovery). Never delete a managed ticket manually to silence a warning.
- Class-only warnings do not show the offending variable, stage within a Discord action, SQLSTATE, or Discord error code. Some expected `TicketError` reasons handled by background recovery are returned as strings and not printed. Correlate timestamps and failing actions; do not guess root cause or paste full logs.

Example sanitized handoff:

```text
Environment/service: intended production bot worker
Deployment: <commit SHA>, <time in UTC>, Railway status <status>
Command: !ticketpanel publish | exact response: <response>
Ticket flag: true / disabled / not checked
Required IDs: present or missing by key; decimal? yes/no; guild IDs match? yes/no
Runtime excerpt: Native ticket startup failed (TicketError)
Database reference resolves to intended service: yes/no/unknown
Archive privacy check: <result>; activity delivery: <result>
Changes applied: <keys/permissions only, redacted>; acceptance: <pass/fail/pending>
```

Never send a token, resolved DSN, environment dump, private ticket URL, ticket transcript, or player details. Proposed future work: emit sanitized startup stage and reason codes, missing variable names without values, success/disabled/partial-health markers, and operation-level Discord status/code or PostgreSQL SQLSTATE where safe. Retry isolated sandbox setup or report that it requires a worker restart. Read the DB configuration at connection time or initialize dotenv before importing database consumers. Validate destination mismatches into operator-readable errors instead of allowing `InvalidData` to bubble; authorize and test these changes separately.

## Acceptance tests after an approved correction

1. As a guild administrator, run `!ticketpanel publish`. Expect `Signup ticket panel ready:` with a link to the configured public panel and **Create Signup Ticket**. Repeat once and verify the same panel message is refreshed, not duplicated.
2. Run `!testsignup`. Expect a private link, or a channel-ready notice if DMs are closed. In the configured Tickets category verify a pinned **TEST MODE** message for TestPlayer, Mid primary, Bot (ADC) secondary, Jungle third, and fictional OP.GG evidence. A second invocation reuses the same administrator session.
3. Click **Set Peak Rank → Platinum → I**. `pcl_ratings.calculate_peak_proposal()` uses a 100-point division step, with secondary minus two divisions and remaining lanes minus four, subject to the tier policies. Expect the following proposal and no official rating, role, or verification changes.

| Lane | Rank | Rating |
| --- | --- | ---: |
| Top | Gold I | 1500 |
| Jungle | Gold I | 1500 |
| Mid | Platinum I | 1900 |
| ADC | Platinum III | 1700 |
| Support | Gold I | 1500 |

4. Use these commands in the isolated test guild. Clear the previous session before starting another scenario, or use **Reset Test** to return to the original scenario within the same channel.

| Command | Expected result |
| --- | --- |
| `!testsignup help` | Shows usage; no session created. |
| `!testsignup fresh` | Empty signup and OP.GG checklist. Complete **Sign Up** and submit a fictional profile in both orders across separate attempts. |
| `!testsignup fill` | Select Platinum I with Secondary Fill. Expect Mid at 1900 and all other roles, including third-choice Jungle, at Platinum III (1700). Check all five modal defaults, override one lane and change the peak to regenerate suggestions. |
| `!testsignup unranked` | Simulated lack of qualifying Solo/Duo history triggers manual ticket review. |
| `!testsignup multiple` | Distinct fictional accounts trigger manual review. |
| `!testsignup mid bot jungle` | Custom role arguments produce Mid, ADC and Jungle. |
| `!testsignup clear` | Deletes only your test channel and sandbox record; **Close Test** can also close it via confirmation. |

5. In a separate guild/database, use a real test member to click **Create Signup Ticket** twice and confirm one private channel and no unrelated access. Check that **Sign Up** and **Submit OP.GG** disappear as each step is completed. Confirm existing pinned cards refresh after restart. Follow the [direct Verify acceptance steps](native-tickets.md#staff-ratings-and-verification) for staff permissions, stale evidence, cancellation and recovery. On a fresh test ticket, submit valid and duplicate OP.GG evidence followed by a distinct account to exercise manual review. Confirm a separate support member can claim and close. Verify the ticket channel is deleted after private archival and the owner cannot close it. Check the staff activity channel and private archive independently. Restart the isolated worker and verify persistent controls, pending archive recovery, and no duplicates. With an isolated test account, verify member departure cleanup and leaderboard eligibility changes while player history is retained. Keep Tickety in place. See [full native ticket acceptance](native-tickets.md).

The sandbox validates the shared UI and calculator with independent records. It does not create a player registration, grant verification, or deliver real ticket activity or transcripts. Sandbox success alone does not meet native-ticket acceptance.

## Emergency disable, recovery and evidence of resolution

- **Pause new intake:** In the configured guild use `!ticketpanel disable` as Administrator. It removes the panel reference and strips the current message controls if available. Existing ticket records, onboarding progress, interactions, archives, membership reconciliation, and the administrator sandbox remain available while the service is enabled. Use `!ticketpanel publish` to restore intake after checking destinations.
- **Disable native tickets entirely:** When authorized, set `NATIVE_TICKETS_ENABLED=false` on the bot worker, review staged changes, apply them with Deploy, and inspect the new deployment. Existing channels and messages may remain, but native and sandbox routes, controls and recovery will be unavailable. The flag does not erase ticket, sandbox, transcript or player data. Previously archived files remain in Discord. Pending archival or deletion waits for service recovery. Membership filtering and activity delivery can continue with a valid effective membership guild; managed ticket departure cleanup depends on the ticket service and pauses.
- **Restore:** Preserve the same database and Discord destinations, re-enable the ticket flag, deploy the approved configuration, and verify the worker and persistent controls. Republish if intake was disabled. Check pending archives and activity before declaring recovery complete. If a sandbox was left pending, reopen or clear it only through its original authorized administrator or the documented recovery behavior. Do not edit topic markers unless restoring the exact established marker after review.
- **Resolution evidence:** Record the deployment SHA and time, the actual configuration discrepancy (without values), successful panel and sandbox replies, and the remaining isolated acceptance outcomes. Mark the production error resolved only after live confirmation. Keep existing tickets and Tickety intact until an authorized retirement decision.

## Returning-player rollout and recovery

**Return review required after closure**

For an open ticket, confirm the current OP.GG and use Approve. Staff may submit evidence or approve the public profile after the cutoff. Reconfirm a pre-cutoff duplicate in the current ticket. Resolve account conflicts before approval. Closing a ticket does not grant queue access.

When no ticket is active, a Discord Administrator can run `!syncroles preview return @player` in a permitted channel. Check the DM for account, rating, flags and evidence source. If correct, run `!syncroles apply return @player` within five minutes as the same administrator in the same channel. Use a Discord ID instead of a mention if preferred. Check queue status again. This records a new return approval without changing the archive, roles, ratings or penalties. Staff can confirm the approved public account directly, even after several tickets or an edited or deleted submission. Independent staff evidence is the fallback. If neither is available and the archived submission is invalid, correct the public profile and preview again. No new ticket is required. A hold or denial cannot be overridden here.

After approval, deploy one bot worker from the reviewed revision. Use the existing matching membership and native ticket guild, published panel, private archive and activity log. No additional environment variable is required. Verify Manage Roles and bot hierarchy above Verified, rank, queue and Missing OP.GG roles. Keep the existing Server Members and Message Content intents. Discord can limit ban event delivery. Never treat absent signals as a clean moderation history or grant Administrator to work around missing events.

Startup creates `pcl_return_reviews` with a single current cycle per guild and player, plus `pcl_moderation_signals` for observed history. It does not backfill approvals or rewrite registrations. The existing private activity table retains attributed reasons. Pending returns remain blocked if native tickets are unavailable. Restore that service before handling approvals. Follow the [review guide](native-tickets.md#returning-members).

**Recovery.** Allow one ticket recovery pass (normally two minutes) to refresh old pins. Use Approve or Deny directly on the pin. Review Return is optional. Use Edit Ratings only for intentional changes. Check that Verified, the rating tier and the primary queue role each resolve uniquely. If synchronization fails, check role hierarchy, ticket privacy, database availability and the member's current join date. Reopen Review Return after service recovery. An interrupted new Verified grant is marked for removal until the approval transaction commits. The ticket worker retries compensation under the guild lock. After checking Discord, use Approve again. Do not repeat a rating edit. The final transaction records eligibility and the existing completion job together. An approved open return with incomplete roles goes back to staff review. Confirm that no deliberate restriction was imposed before retrying. If all roles are present, inspect the completion recovery queue instead. Preserve uncertain channels and prior archives. Only staff should see review reasons.

**Isolated acceptance before production.** Use a separate guild, test bot and disposable database.

1. Start with a continuous verified member, a new signup and a registered test member. Check the continuous member stays eligible. Leave and rejoin with the registered ID and a new display name. Check no automatic ticket or grant, blocked queue admission and exclusion from active standings. Verify match records are preserved.
2. Click Sign Up twice. Check pin, account links, direct staff approval and denial without a form, holds and private audit delivery. Try self-review and a non-staff click. Check the short absence, unknown departure, exactly 90 days, previously suspended, active timeout and conflicting-account cases. Use the sandbox for fictional previews and controlled test timestamps only in disposable data for the boundary.
3. Change preferences, replace an approved profile through consent, and compare rating previews. Try an old approval after a rollover and a second departure. Check administrator clearance and decline separately. Restart during review and interrupt role permissions. Confirm retry grants the correct roles once and refreshes Missing OP.GG and Discord standings.
4. Confirm one welcome and countdown. Cancel, resume, restart, block archive upload, then restore permissions. Check private archive receipt before channel deletion, one transcript on retry and untouched replacement tickets. Verify activity attribution and timestamps.

**Rollback.** Pause new panel intake, stop the worker if approvals or cleanup are unsafe, and reconcile outstanding grants in Discord. Preserve both tables, tickets and archives. A previous build lacks the new access gate. Keep queues and verification paused for unresolved returns until staff have reconciled them or a corrected worker is running. Redeploy only an authorized revision. Keep Tickety available.

## Private staff dashboard

The [staff dashboard](staff-dashboard.md) uses the existing PostgreSQL connection and configured membership guild. No additional Railway variable or service is required. Its independent ready listener initializes panel settings and the request log. Publication is opt-in after permission checks. Keep the dashboard separate from ticket, activity and archive channels.

Dashboard ticket decisions use the existing guild guard, managed channel, support and claimant restrictions. A selected ticket must still match its stored identity. Review evidence and approve verification on the original checklist. For a failed close, inspect the original archive and cleanup checkpoints and restore permissions before retrying. Never delete a channel to clear an alert. Disabling the dashboard leaves ticket processing and standalone commands running. See [permissions](staff-dashboard-permissions.md) and [isolated testing](staff-dashboard-testing.md).

For staff panel timeouts after a Railway restart, use [the delivery checks](staff-dashboard-testing.md#interaction-recovery-regression-and-smoke-test) on the existing post. Check the process-local interaction sequence in `!staffpanel diagnose`. Successful background edits alone do not establish callback delivery.

The dashboard worker upgrades an existing private staff post to Components V2 in place. No new Railway setting is required. Keep one bot worker active and follow the [V2 migration and rollback instructions](staff-dashboard.md#components-v2-migration-and-rollback) before reverting to a legacy build. Never republish to work around a failed upgrade.

### Components V2 ticket rollout

No new Railway variables. Enabled signup posts upgrade in place. Check that transcript exports include nested checklist text and that paused panels stay inactive. Retain V2-aware editing and transcript capture on rollback. See [migration and private acceptance](ui-modernization.md).
