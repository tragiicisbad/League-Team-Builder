# PCL Command Directory

Two read-only channels provide scrollable native Components V2 references. Each command category has a teal card. Only the staff Administration card has a permanent control, **View Restricted Commands**. It opens a private reference after a fresh Administrator, server, channel and managed post check. It cannot invoke any listed command. The underlying commands, existing help system and their execution permissions are unchanged.

## First setup

1. Deploy the reviewed bot with the existing PCL membership guild, member and message content intents, PostgreSQL and discord.py configuration. No new environment variables or packages are needed. Use an existing category. Verify that the server has one Verified role, one Admin role and one Moderator role. Duplicate or missing roles block setup.
2. Give the bot View Channel, Read Message History, Send Messages, Embed Links, Manage Channels and Manage Roles. It needs the permissions it sets in overrides, including those it denies. Check bot role hierarchy and category permissions if Discord refuses channel creation. Do not grant Administrator.
3. As a Discord Administrator, run **!commandsetup** in a writable server channel. Click **Open privately** within two minutes. The transient launcher contains no directory details. Discord prefix commands need a component interaction before they can open an ephemeral wizard.
4. Select the category. Leave both optional destinations blank to create **📘・player-commands** and **🔒・staff-commands**. To adopt channels, explicitly select two separate compatible text channels in the chosen category, or select one and create the other. A name match alone blocks creation. Setup never edits existing channel permissions. Use the existing selections on repeated setup. Changing the category clears destination picks.
5. Review the detected role mentions, command counts, categories, destinations and permission summary. Use **Confirm roles & publish**. The wizard confirms the bot's existing role policy and cannot delegate staff privileges to another role. Private sessions expire after eight minutes.
6. Run **!commandstatus** and check both channels as a Verified member, ordinary member, Moderator and Administrator. A second refresh should report zero updates.

## Access and controls

| Audience | Player channel | Staff channel | Restricted viewer and settings |
|---|---|---|---|
| Ordinary member | No | No | No |
| Verified | Read | No | No |
| Moderator or Admin | Read | Read | No |
| Discord Administrator or owner | Yes | Yes | Private |

For adoption, deny View Channel, sending, sending in threads, creating public and private threads, adding reactions, polls, file attachments, application commands and management of channels, messages, roles, webhooks and threads on @everyone. Grant View Channel and Read Message History to both staff roles in both channels, and to Verified in the player channel only. Allow the bot separately. Use no extra role or member overwrites. The validator checks resolved channel overrides including category-synced permissions and rejects conflicting grants even on an overlapping role. Discord Administrators bypass channel denies. Discord can allow reuse of existing reactions despite Add Reactions denial, so the bot does not seed reactions.

| Discord Administrator command | Behavior |
|---|---|
| `!commandsetup` | Create, resume interrupted setup or change destinations |
| `!commandpreview` | Privately page through the generated content before publishing |
| `!commandrefresh` | Recompute both channels immediately |
| `!commandstatus` | Check permissions and open configuration, counts, exclusions requiring review, latest sync and failures |
| `!commandrepair` | Reconcile owned cards, including missing cards, without creating deleted channels |

**Staff Dashboard → Settings → Command Directory** provides the same private console, including **Verify permissions**, **Pause updates** and **Resume updates**. Pausing leaves cards in place. Safety checks and manual refresh still run. A directory failure contributes one category to Attention Required under dashboard notification preferences. The bot also attempts to notify the guild owner by DM. Moderators cannot access the settings or private viewer.

## Inventory and access decisions

The offline audit at introduction counted 86 prefix registrations plus five slash registrations, including three hybrid pairs. There are ten prefix aliases. Alias names appear beneath their canonical invocation. With native tickets and the Riot key available there are 27 player and 46 staff invocation forms, 16 restricted entries and two excluded testing commands. Without those features, the corresponding ticket panel and Riot account link are omitted. Slash registration describes the local tree. Discord's existing slash synchronization setting still controls propagation to clients.

| Audience | Categories |
|---|---|
| Player | Account Management, Profiles & Statistics, Queue & Games, Rankings & Standings, Seasonal Titles, Synergy & Rivals, Utilities |
| Staff | Administration, Native Tickets, OP.GG Management, Player Management, Queue & Match Management, Queue Moderation, Riot Integration, Roles & Standings, Season Administration, Voice Management |
| Private | Restricted Administration |

Normal administrative operations carry **Administrator Only** where appropriate. Seasonal tools use the narrower Admin role or Discord Administrator label. Queue posting and team generation are grouped with staff operations and explicitly disclose the absence of a staff check. They keep their existing runtime checks. Bulk account changes, identity recovery with apply or undo aliases, destructive cleanup, rollback, reset, deletion and migration references are private by design. Some existing commands allow named staff to execute them independently of this viewer. This feature makes no change to that policy.

Testing-only signup and queue population stay excluded. Retired coin and betting commands are removed before discovery. Ordinary prerequisites such as a full queue, current game, voice setup or pending submission do not delete documentation.

### Illustrative cards

    PCL | PLAYER COMMANDS
    Profiles & Statistics

    !profile [member]
    View your profile or another player's ratings and statistics.
    Examples   !profile   !profile @player

    PCL | STAFF COMMANDS
    Administration

    !commandsetup · Administrator Only
    Preview permissions and publish the command directories.

    Restricted Administration       [View Restricted Commands]
    Private reference for Discord Administrators.

## Synchronization and recovery

The guild-scoped PostgreSQL table **pcl_command_directory** stores a JSONB journal, revision, pending plan, role and destination IDs, category ordering, opaque card identities, Discord IDs, content hashes, last successful sync and safe failure information. The bot initializes it idempotently. No player table or credential is copied. A local lock and a dedicated PostgreSQL session advisory lock serialize operations across workers. The persistent viewer registers on the running event loop.

Startup and reconnect trigger reconciliation. The worker evaluates local registration and feature changes about every 45 seconds, wakes for relevant Discord changes and performs a full integrity check every 15 minutes. It compares actual nested component content while ignoring Discord-assigned IDs. It retires obsolete managed references before publishing replacements. New categories append, continuations stay adjacent and a missing middle post can require shifting later cards to restore reading order. Mentions are suppressed.

- **Missing cards** — Refresh or repair. A checkpointed token allows the bot to locate an acknowledged or interrupted send without matching unrelated posts by text.
- **Missing channel or interrupted setup** — Run setup, review the saved choices and confirm. A temporary unique creation topic helps recover a lost response. The worker never recreates a deleted channel on its own.
- **Unsafe access** — Secure channel visibility immediately. The bot suspends publication and attempts to redact its own affected posts. It cannot retract already viewed information or edit where Discord denies access. Fix the roles and overrides, verify permissions and repair. A replacement role requires renewed confirmation.
- **Ownership mismatch** — Check channel, bot author and managed card identity. The bot refuses to edit an unrecognized message. Choose a validated replacement destination if necessary. Never delete unrelated posts.
- **API or database interruption** — Restore access and retry. Check the dashboard and owner DM. Avoid concurrent deployments with different command catalogs. If a busy operation holds the journal, wait for it to finish before retrying.
- **Rollback** — Pause automatic updates. Secure both channels before rolling back to a build without the permission monitor. Keep the table and managed message IDs for a forward repair. Removing this code does not remove Discord posts or permissions.

## Contributor contract

Use a typed reference in command extras for new commands. The centralized binder in [command_catalog.py](../command_catalog.py) supplies metadata to older registrations. It does not create commands. Registration order, names, aliases, group paths, slash options and signatures come from discord.py. The description, real examples, safety classification and feature conditions are reviewed metadata because arbitrary Python callback behavior cannot be inferred reliably. Keep these current when changing behavior. A renamed command retaining metadata updates automatically. A new callback without metadata is withheld.

```python
from command_catalog import PLAYER, Reference

@bot.command(extras={"directory": Reference(
    "Profiles & Statistics", PLAYER, "View a player's profile.", ("", "@player")
)})
async def example(ctx, member: discord.Member = None):
    ...
```

Supply example arguments only. The directory adds the canonical invocation. Use PLAYER, STAFF, NAMED_ADMIN, ADMIN, PRIVATE or OMIT. PRIVATE requires an impact note with actual execution scope, prerequisites, reversibility and confirmations. Mark disabled, development and deprecated features explicitly. Add and test a feature predicate for new optional integrations. Unclassified references and ambiguous public checks stay hidden and appear in administrator diagnostics. Register before directory binding or attach extras on dynamic registration. Test both variants of a hybrid command.

Run `python -m unittest discover -s tests -p test_command_directory.py` for the registration coverage report. It loads the actual bot with gateway startup patched. Run the full repository checks before merging. The isolated journal integration script expects a disposable local PostgreSQL server on port 55479 with user opgg.

## Discord acceptance checklist

Use an isolated server, fictional accounts and a disposable database. No destructive command needs to be run.

1. Preview from a writable channel. Confirm another member cannot open the session. Confirm setup twice and compare IDs and card counts.
2. Inspect both channels on mobile and desktop. Verify scroll-only command visibility, labels, examples and no actual pings. Check the four permission cases above, overlapping roles, threads, reactions and uploads.
3. Click the staff viewer as a Moderator and then as an Administrator. Verify ephemeral delivery, no execution controls and rejection after removing administrator access.
4. Restart twice and reconnect. Verify the existing viewer still works. Refresh twice and confirm no extra edits. Remove a managed test card, then check recovery and unrelated message preservation.
5. Change a fictional registration, alias and access tier. Check the old reference leaves before the replacement appears. Try an unclassified command and inspect diagnostics.
6. In the isolated guild, introduce an unsafe override. Check withdrawal, private alerts and recovery after access is corrected. Delete a test destination and verify recreation requires explicit setup.
7. Open Settings, verify, pause and resume. Simulate a publication interruption and check recovery without duplicate posts. Record client rendering, delivery and permission results before enabling production.
