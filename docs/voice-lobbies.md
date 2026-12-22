# PCL game voice lobbies

The owner verified the original voice lobbies in Discord on 2026-12-15 after [PR #115](https://github.com/tragiicisbad/League-Team-Builder/pull/115).

Voice starts disabled. Deploying this code only initializes storage and starts the worker. A Discord Administrator must confirm an enabled configuration. Only teams finalized after that confirmation can start new lobbies. Current games keep their saved destinations through cleanup. No team roles, audio capture, streaming capture or voice chat archiving are involved.

## Talking and watching as a spectator

Any Verified member outside the match can open **Blue Team** or **Red Team**, join, and select a player's live stream. Spectators can talk using voice activity or push-to-talk, listen and watch streams. They can switch between rooms and may see new messages while connected. They do not need a place in the queue. Players and non-admin staff also need Verified. Losing Verified hides both rooms and the next permission check disconnects affected occupants. Discord owners and Administrators bypass channel restrictions. The bot never moves spectators into a game automatically.

This change applies to balanced games and Captains Draft. On deployment, the bot also updates existing active rooms on its next permission check. Let players know that spectators can hear and join team conversations. To refresh permissions sooner, staff can run `!repairvc` on the active game. Leave the category, General, server roles and private staff log unchanged. Verified is still used in General access checks.

## Before enabling

Use the existing PCL membership guild setting and PostgreSQL connection. The bot needs its existing Guilds, Server Members and Voice States intents and normal prefix command access. Use the pinned discord.py. No voice connection, audio library, new role or external service is needed.

- Give the bot View Channel, Connect, Move Members, Manage Channels and Manage Roles (Manage Permissions). Check the destination category and General separately. General must also allow Verified members to view and connect. Leave space for everyone returning. An unlimited General is simplest.
- Discord restricts which permission bits a bot can set in overrides. Grant the individual permissions reported by the setup preflight at server level, including Speak, Stream, Use Voice Activity, Soundboard, External Sounds and the communication permissions the bot restricts. Check the [permission list](../voice_access.py) when diagnosing a missing bit. Administrator is unnecessary. Grant View Audit Log to support automatic recovery if creation succeeds without a saved receipt.
- Choose a category with bot access and two free channel slots per game. Leave at least four slots in both the category and the server for two simultaneous games, plus space for any rooms still closing. Each new channel receives a complete explicit override set at creation. Do not sync it to the category or move unrelated channels into its place.
- Choose a private text log. Deny View Channel to everyone except authorized staff and the bot. Allow the bot View, Send Messages, Embed Links and Read Message History. Keep ordinary member grants off. Ensure the bot can read and edit its own game announcements.
- The current staff roles are Admin and Moderator. At least one must exist. Discord owners and Administrators always bypass channel restrictions. Check for elevated permissions or duplicate staff role names before rollout. The bot cannot provide opponent isolation against administrators.

## Setup

1. In the configured guild, run `!vcsetup` and press **Open privately**. Alternatively open the existing staff dashboard → **Queue & Matches** → **Voice Management** → **Configuration**.
2. Select the existing General voice channel, destination category and Verified role. Confirm the suggested role or use the picker. Choose **Continue**.
3. Select the private staff log. Use **Timing** for movement and recall delays in seconds, from 1 through 3600. Defaults are 60 and 15. Leave Balanced and Draft on for a normal game night.
4. Choose **Preview enabling**. Review the destinations, roles, delays and preflight. Fix any warnings before **Confirm enable**. Reopen `!vcstatus` and inspect **Diagnostics**. No channels are created by setup.
5. To pause new games use **Preview disabling** → **Confirm disable**. Existing games remain managed. After correcting a deleted destination, confirm the new configuration, then explicitly choose **Apply confirmed destinations to this lobby** on the affected game and confirm the preview. Saved deadlines stay unchanged.

## During play

Open, Emerald and Diamond balanced queues create **🔵 Blue Team • Game #42** and **🔴 Red Team • Game #42** when teams are finalized. A second game gets its own **Game #43** pair. Captains Draft adds the captain’s name after the game number, for example **🔵 Blue Team • Game #43 • Optical**. Both captains must confirm. Mayrams and incomplete games are excluded.

Opening the next signup leaves the first game’s rooms, players, permissions and countdown in place. Each game keeps its original number until it ends. An older game already in progress can keep its original unnumbered rooms. Use the links on the correct team post to join. Members outside a given game, including players in the other game, have spectator access to that pair. A move timer only picks up that game’s players from General or shared voice channels. A result recalls and closes only that game’s rooms, even if Game #43 finishes first.

### Test-filled games

With voice management enabled for the chosen mode, staff can use **Test** or `!addtestplayers` on a signup. The bot validates all ten slots and creates both real channels even when one or both teams have no human players. Only real participants receive member overrides and automatic movement from General. Simulated captains use the label **Test Captain**. Staff can finish a test draft through the existing test controls.

Test results in #match-history start the configured recall timer without saving a competitive result. The queue snapshot retains the deadline until the worker can resume cleanup after a restart. Test games leave competitive ratings, standings, match history and Riot results unchanged. Test games use the same spectator and cleanup rules as regular games.

### Movement and recall

The same team post and dashboard show the movement deadline. Players can join their own room early. At movement, normal games include current participants in General and other voice channels that Verified can view and join. AFK, Stage, private and managed team channels are excluded. Test games stay General-only. The bot rechecks the source before each move. Disconnected players can join later. Returning to General or joining late does not trigger another move. Same-team role swaps leave voice assignments alone. Cross-team swaps revoke former grants and transfer affected occupants between the two managed rooms.

Players can speak, stream and use chat on their own team. A player cannot view or connect to the other side, even with a non-admin staff role. Spectators can speak in either room. They cannot broadcast, use soundboards, post or read chat history. Owners and Administrators bypass these restrictions. No server mute or deafen state changes. The website omits managed room IDs and channels with individual visibility overrides, including while Discord creation is being reconciled.

A committed standard result starts recall. Staff use #match-history buttons or `!result` there. The dashboard links to that post. Automated tournament results also start recall. The result card and dashboard show the deadline. Failed and duplicate results do not start a new recall. The worker locks both rooms, then returns players and spectators to General. During final cleanup only, a spectator who cannot view or connect to General is disconnected from the closing room. A full or missing General, failed move or blocked player still triggers a retry. The bot deletes only empty managed rooms. A confirmed queue termination or replacement starts cleanup without waiting for a result. Unlocking an active queue alone is not a termination. A rating rollback does not reopen finished rooms.

## Staff reference

| Command | Action |
| --- | --- |
| `!vcsetup` | Administrator preview and enable or disable |
| `!vclobby` | Private roster, missing players, spectators, countdown and controls |
| `!vcstatus` | Worker, configuration, open games, failures and Diagnostics |
| `!move` | Move eligible players from General and shared calls now |
| `!recall` | Cancel pending movement, return occupants and leave rooms open |
| `!repairvc` | Recheck ownership and permissions, recreate confirmed missing rooms for an active game or retry cleanup |
| `!resetvc` | Administrator preview of game, rooms and destination, then confirmed emergency cleanup. Spectators denied General disconnect. |

When several games are open, including rooms awaiting cleanup, use `!vclobby` → **Open privately** → **Open lobby**. Check the game number and original team message ID, then choose an action under **Voice controls**. Direct `!move`, `!recall` and `!repairvc` requests require a single target. With multiple games, `!resetvc` also requires choosing a lobby before previewing cleanup.

The dashboard uses the same actions. **Cancel countdown** keeps rooms open for manual joining. **Restart countdown** schedules a new full delay. **Move now** consumes the pending timer. Interactive controls recheck current membership and permissions. Expired or changed previews require refreshing. Commands open private guild interactions so channel and role pickers work. Only the launcher or a brief acknowledgement appears in the invoking channel.

## Recovery and troubleshooting

- Check **Attention required**, then **Voice Management**, **Diagnostics** and the private log. Use the VC reference to correlate a sanitized failure. Check the bot's effective permissions in General, both rooms, the category and the log. A timed-out member can remain restricted.
- If movement fails for one player, others continue. Fix access and use `!move` or have the player join manually. If General is full or unavailable, free capacity or explicitly correct the destination. Do not delete occupied channels. Retry **Repair**. Cleanup retries back off up to five minutes between attempts.
- Restart recovery waits for the gateway and queue/tournament restoration. It checks committed result receipts, active game identity, roster and persisted absolute deadlines. Movement attempts are consumed before each request. A crash may skip a single pending move rather than pull a player twice. Verify missing players after a restart.
- Each creation records a unique reason before the Discord request. If receipt storage fails, recovery requires exactly one matching bot-authored channel creation among the latest 200 matching audit entries. Grant View Audit Log and retry repair. If ownership remains uncertain, leave the channel alone, retain the reference and have the operator inspect the audit trail and database before any corrective work. Neither matching names nor a missing receipt authorize adoption, duplicate creation or deletion.
- Discord has no atomic move-if-still-in-source or delete-only-if-empty operation. The service checks live voice state before moves, blocks normal new joins on cleanup and rechecks gateway occupancy before deletion. Avoid manual overrides and administrator joins during teardown.

## Storage and rollback

`voice_config` stores per-guild settings. `voice_games` stores one record per guild and original team message ID, with mode, rosters, captain IDs, delivery destination, channel receipts, overrides source configuration, timestamps, retries and lifecycle state. A partial index covers unresolved games. Completed rows prevent replay. `voice_actions` deduplicates staff requests and records the actor, time, target and operation. The existing queue JSON carries the original message key and captain identities. No changes to ratings, results or registration tables are required.

One service starts after queue restoration. A per-guild PostgreSQL session advisory lock serializes workers and commands without holding a SQL transaction across Discord calls. Use a direct connection or session pooling. Voice failures are independent of result commits. Both games share the existing voice settings. Each uses its original team message ID for recovery, including during cleanup. The permanent display number comes from the automatically created PostgreSQL counter `pcl_game_counter`. No additional voice setup, roles or environment variables are required.

Before reverting, disable new lobbies, finish or reset all outstanding lobbies and confirm zero open games. Stop the new worker before running the previous build. Preserve the tables and queue state. Resolve pending cleanup before rolling back website filtering.

## Isolated Discord acceptance

Use a separate bot, test guild, disposable database and consenting accounts. First run a mixed test. Join General and the Open signup as a registered administrator. Click **Test**, confirm nine synthetic players were added and press **Generate Teams**. Check both rooms and the countdown. At the default 60 seconds only the administrator should move. Confirm a victory in #match-history. Check the no-ratings notice and recall countdown. After the default 15 seconds verify return to General, deletion of both empty rooms and a fresh launcher. Repeat with ten test players and verify nobody moves out of General. Then use ten registered players for normal ready checks.

1. Verify default-off behavior, setup denial for a moderator and missing-permission diagnostics. Confirm settings as an Administrator. Inspect desktop and mobile dashboard controls.
2. Finalize balanced teams. Check both names, the single existing countdown post, staff panel and result buttons in #match-history only. Check that the public voice response has neither team nor spectators.
3. With Verified, spectate both rooms. Without Verified, confirm both are hidden and direct joins fail. Remove Verified from a connected player and check disconnection on repair. Verify spectators can speak with both voice activity and push-to-talk, including in a room created before deployment. Confirm they cannot broadcast, post, use soundboards or retrieve chat history. Test a staff player denied the opposing room. Confirm a spectator denied General disconnects only when the rooms close. Use non-Administrator accounts for restriction tests.
4. Cancel, restart and let movement fire. Include an early join, one disconnected player and one player in another channel. Return someone to General and verify no second automatic move.
5. Swap roles, then sides. Restart during a countdown. Verify one pair, original deadlines and correct access. Try manual recall, repair and a confirmed cancellation.
6. Repeat with a confirmed Captains Draft. Verify the captain labels. Confirm Mayrams creates nothing. Record one manual result, then an isolated tournament result where configured. Verify one recall, spectator return and empty-only deletion.
7. Start a second game with different players. Verify four separate rooms and two independent countdowns. Restart, confirm the same four IDs, then swap players and repair only the selected game. Check that all four rooms stay off the public website. Finish Game #43 first and verify Game #42 remains playable. Repeat with Game #42 finishing first.
8. Block General access, restart during cleanup, restore access and confirm recovery. Test a missing room and unrelated similarly named room. Confirm duplicate results and rollback cannot recreate a finished lobby. Disable and drain before ending the pilot.
