# PCL Command Directory

The player channel has one teal Components V2 reference. Staff scroll through **Game Operations**, **Player Management** and **Administration**. The full normal lists are visible immediately. **Usage Examples** opens optional private examples for the current audience. The last Administration panel also contains **View Restricted Commands**, which checks the server, live Administrator permission, channel and managed message. Neither reference executes commands.

**Existing directories** migrate during the next enabled sync. No setup, channel edits, permission changes or database migration are needed. Use **!commandpreview** to inspect the same panels privately. Its directory buttons are disabled previews. Use **!commandrefresh** to apply the layout immediately, including while automatic updates are paused.

## First setup

1. Deploy with the existing PCL guild, intents, PostgreSQL and discord.py settings. No new dependency, environment variable or role is required. Verify that **Verified**, **Admin** and **Moderator** belong to their intended audiences.
2. In a writable channel, run **!commandsetup** as the server owner or a Discord Administrator. Click **Open privately** within two minutes. The setup session expires after eight minutes.
3. Choose the two existing standard text channels, for example **#commands** and **#admin-commands**. They can be in different categories or uncategorized. Check existing messages before opening a channel to a wider audience. The bot preserves unrelated posts. A missing or invalid selection blocks adoption. It never triggers channel creation.
4. Check the detected role mentions. For duplicate names, select the intended matching server role. This selection affects directory access only. Other named staff checks use role names, so audit all same-name roles before rollout.
5. Check the counts and **Review Changes** for per-channel, per-target permission transitions and category sync warnings. **Fix Permissions & Publish** approves the displayed changes for both destinations. Already safe channels use **Publish Directory**. Cancel makes no changes.
6. Run **!commandstatus** and test access with separate Verified, ordinary, Moderator, Admin and Discord Administrator accounts. **!commandrefresh** should report zero edits on an unchanged directory.

**Optional creation** requires a separate **Create new channels** action, a category and **Create & Publish**. Only use it to create a new pair. Existing-channel setup never changes names, topics, placement or category permissions.

### Bot access and migration

Give the bot View Channel, Read Message History, Send Messages and Embed Links. Existing-channel changes require Manage Roles (Manage Permissions) in each affected destination. Discord limits which permissions bots can edit. If prompted, grant the bot an explicit Manage Roles overwrite there. Creating channels additionally needs Manage Channels and the applicable permissions at creation. The bot does not require Administrator. See [Discord channel permissions](https://docs.discord.com/developers/resources/channel#edit-channel-permissions).

The **Admin** role replaces the former named admin role for staff operations, OP.GG management, voice staff, dashboard access, historical recovery and seasonal administration. Moderator keeps ordinary staff access. Owner and native Administrator checks stay in force for setup, restricted references and protected actions. Native ticket access still requires configured support IDs or native Administrator. The bot never creates, renames, deletes or assigns server roles during directory setup.

Renaming a role while keeping its ID preserves directory identity. If the role ID changed, reopen setup and review the new staff role and old access grants before publishing. The journal retains channel and message IDs. Other systems retain their own ID-based settings. Review obsolete grants on unrelated private channels separately if a server changed IDs.

## Access and controls

| Audience | Player channel | Staff channel | Restricted viewer and settings |
|---|---|---|---|
| Ordinary member | No | No | No |
| Verified | Read | No | No |
| Moderator or Admin | Read | Read | No |
| Discord Administrator or owner | Yes | Yes | Private |

The planner evaluates guild grants, the channel's inherited or independent overwrites, overlapping roles, member exceptions and the bot's own access. Neutral settings can stay neutral. Conflicting visibility, posting, thread, reaction, poll, application command and management permissions are corrected only after confirmation. Denying channel and thread sending also prevents attachments. Discord can allow reuse of an existing reaction, so the directory never seeds reactions. Administrators bypass channel denies.

Only the selected child channels receive writes. Editing a synced channel can disconnect its category synchronization. Bot access is protected first. The service rechecks the live plan and both destinations before publication. The worker detects unsafe changes and attempts to withdraw managed cards without rewriting permissions.

| Discord Administrator command | Behavior |
|---|---|
| `!commandsetup` | Create, resume interrupted setup or change destinations |
| `!commandpreview` | Privately page through the generated content before publishing |
| `!commandrefresh` | Recompute both channels immediately |
| `!commandstatus` | Check permissions and open configuration, counts, exclusions requiring review, latest sync and failures |
| `!commandrepair` | Reconcile owned cards, including missing cards, without creating deleted channels |

**Staff Dashboard → Settings → Command Directory** provides the same private console, including **Review permissions**, **Fix permissions**, **Repair**, **Pause updates** and **Resume updates**. Pausing leaves cards in place. Safety checks and manual refresh still run. A directory failure contributes one category to Attention Required under dashboard notification preferences. The bot also attempts to notify the guild owner by DM. Moderators cannot access the settings or private viewer.

## Inventory and access decisions

With tickets and Riot linking enabled, the offline registry contains 110 invocation forms. The directory shows **25 player entries** on one panel and **58 staff entries** across three panels. The other **17 restricted entries** stay private. Feature availability can reduce these totals.

- Player sections cover profiles, [match history](match-explorer.md), signup queue and games, standings, relationships, accounts and seasonal features. Ticket registration, ping and standalone help stay available outside the directory. Their omission removes the empty Utilities section. The numbered leaderboard shortcuts use the same paging function as **!leaderboard [page]**.
- Equivalent hybrid commands prefer their registered prefix form. Slash-only commands remain visible when enabled. Aliases share their command's line. A slash registration with a different purpose remains separate. Hidden forms are classified in the audit and do not inflate the published counts or trigger unknown-command warnings.
- Game Operations covers team generation, results, queues, voice and queue moderation. Player Management covers editing, ratings, tickets and OP.GG. Administration includes standings, seasonal tools, Wrapped, Riot integration, the dashboard and directory settings.
- A lock marks native Administrator access. A diamond marks Admin role or Discord Administrator access. Queue posting and team generation still disclose their existing lack of a staff check. A fresh `!queuepost` announces only its queue role; refreshing an existing signup is silent. Private entries preserve impact, confirmation and undo guidance. None of these labels change execution checks.

The public season countdown and administrative setup and readiness checks link to [Season Management](season-management.md). All three restricted season transition entries open the same typed confirmation wizard.

### Correct a winner after a new queue opens

In **#admin-commands → Game Operations → Queue & Match Management**, the diamond marks `!fixresult` for the Admin role, Discord Administrators and the server owner. Moderators can read the instructions. **Usage Examples** on the last staff panel shows both sides.

1. Wait until both game slots are idle and any rematch offer has closed. Signups and the waitlist can stay in place.
2. In **#match-history**, reply directly to the bot’s latest completed result. Use its **Game #** (the short number). For Game #42, send `!fixresult 42 blue` for Blue or `!fixresult 42 red` for Red.
3. Enable bot DMs. Check the game number, winner and rating changes in the private preview. Click **Confirm Blue win** or **Confirm Red win** within 90 seconds. Cancel or let it expire to leave the result alone.

One confirmation corrects the game in place, including records, streaks, ratings, coins and any linked series score. Only one correction is allowed per game. If the bot cannot verify the original records, stop and review the reason in the DM. Avoid re-scoring or clearing the new queue.

### Compact examples

    PCL | Player Commands
    👤 Profiles & Statistics
    !profile [@player] — View player statistics
    🎮 Queue & Games
    !queue — View current signup
    !waitlist — View waiting players

    PCL | Game Operations
    Queue & Match Management
    !result blue — Record Blue or Red victory in #match-history
    Voice Management
    🔒 !vcsetup — Configure voice lobbies

## Synchronization and recovery

The guild-scoped PostgreSQL table **pcl_command_directory** stores a JSONB journal, revision, pending plan, role and destination IDs, category ordering, opaque card identities, Discord IDs, content hashes, last successful sync and safe failure information. The bot initializes it idempotently. No player table or credential is copied. A local lock and a dedicated PostgreSQL session advisory lock serialize operations across workers. The persistent viewer registers on the running event loop.

Startup and reconnect trigger reconciliation. The worker evaluates local registration and feature changes about every 45 seconds, wakes for relevant Discord changes and performs a full integrity check every 15 minutes. It compares actual nested component content while ignoring Discord-assigned IDs. It reuses managed messages in reading order, including across category changes. Moved or newly restricted invocations are withdrawn before republishing. During consolidation the worker first updates or creates the required panels, then fetches all replacements and verifies their author, channel, marker and rendered contents. Only then does it remove surplus owned messages, checking identity and saving progress after each deletion. A mismatch stops cleanup. A retry resumes from actual Discord state and the journal. Unrelated posts remain untouched. Mentions are suppressed.

- **Interrupted permission changes** — The PostgreSQL journal stores the preview, original overwrite masks, proposed masks and attempted targets. An application error stops publication and triggers reverse-order rollback where the target still matches the proposal. Concurrent edits are left for review. Discord has no atomic cross-channel lock. Avoid simultaneous manual edits during setup. After a crash or partial rollback, check **!commandstatus**, reopen setup and confirm the fresh review. Background sync never replays permission writes.
- **Missing cards** — Refresh or repair. A checkpointed token allows the bot to locate an acknowledged or interrupted send without matching unrelated posts by text.
- **Missing channel or interrupted setup** — Run setup, review the saved choices and confirm. A temporary unique creation topic helps recover a lost response. The worker never recreates a deleted channel on its own.
- **Unsafe access** — Secure channel visibility immediately. The bot suspends publication and attempts to redact its own affected posts. It cannot retract already viewed information or edit where Discord denies access. Open **Fix permissions**, check the proposed corrections and confirm. A replacement role requires renewed confirmation.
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

Keep descriptions short enough for one line before wrapping. Supply argument examples only. The first nonempty argument example informs compact syntax. Multiple nonempty examples also appear in the audience's optional private guide. The category maps in command_catalog.py determine ordering and placement. New categories fall back to the end of the player list or Administration. The layout packs whole entries within a conservative text budget, prefers category boundaries and balances continuations. Keep entries short and test with Unicode. The directory adds the canonical invocation. Use PLAYER, STAFF, NAMED_ADMIN, ADMIN, PRIVATE or OMIT. PRIVATE requires an impact note with actual execution scope, prerequisites, reversibility and confirmations. Mark disabled, development and deprecated features explicitly. Add and test a feature predicate for new optional integrations. Unclassified references and ambiguous public checks stay hidden and appear in administrator diagnostics. Register before directory binding or attach extras on dynamic registration. Test both variants of a hybrid command.

Run `python -m unittest discover -s tests -p test_command_directory.py` for the registration coverage report. It loads the actual bot with gateway startup patched. Run the full repository checks before merging. The isolated journal integration script expects a disposable local PostgreSQL server on port 55479 with user opgg.

## Discord acceptance checklist

Use an isolated server, fictional accounts and a disposable database. No destructive command needs to be run.

1. Use two existing test channels in different categories. Check a safe neutral permission, a conflicting member grant and a category-synced destination. Confirm the preview matches only the necessary child-channel edits. Repeat with a missing destination and confirm no creation. Test explicit creation separately. Preview from a writable channel. Confirm another member cannot open the session. Confirm setup twice and compare IDs and card counts.
2. Start with legacy managed cards and unrelated test posts. Compare retained IDs, channel permissions and unrelated messages after sync. Confirm the one player and three staff panels, no signup, ping, help or numbered leaderboard entries, prefix preference for hybrid commands and continued slash registration in Discord. Inspect both channels on mobile and desktop. Verify scroll-only command visibility, labels, examples and no actual pings. Check the four permission cases above, overlapping roles, threads, reactions and uploads.
3. Click the staff viewer as a Moderator and then as an Administrator. Verify ephemeral delivery, no execution controls and rejection after removing administrator access.
4. Restart twice and reconnect. Verify the existing viewer still works. Refresh twice and confirm no extra edits. Remove a managed test card, then check recovery and unrelated message preservation.
5. Change a fictional registration, alias and access tier. Check the old reference leaves before the replacement appears. Try an unclassified command and inspect diagnostics.
6. In the isolated guild, introduce an unsafe override. Check withdrawal, private alerts and recovery after access is corrected. Delete a test destination and verify recreation requires explicit setup.
7. Open Settings, verify, pause and resume. Simulate a publication interruption and check recovery without duplicate posts. Record client rendering, delivery and permission results before enabling production.

## Community Statistics

Staff can run `!communitystatus`. Admins can use `!communitysetup`, `!communitypanel` and `!communityrefresh`. Players use Explore Statistics. See [configuration and recovery](community-statistics.md).

## PCL-019 voice vote

**!mutetravo** and **!mutenato** each open a 60-second poll for Verified members in the named player's voice channel. The starter must vote separately. Five distinct Yes votes trigger a three-minute server mute. Each player has independent votes, cooldowns and counts. Only staff other than the target can end a poll or mute early with **Stop** or the matching command followed by **stop**.

The bot needs Mute Members in the voice channel and View Audit Log. It refuses an existing server mute. It records intent before applying the mute, checks Discord's audit record before releasing it and retries after a disconnect. Missing audit evidence requires staff review. Do not remove a separate moderation mute. Cooldowns run for 15 minutes from a successful vote and five minutes after an unsuccessful vote.

Statistics show successful community mutes from rollout onward, using Eastern days and Monday weeks. Only the participant's eligible Wrapped story shows the seasonal count. Verify a fresh vote, early stop, timeout and automatic release with the participant's consent.
