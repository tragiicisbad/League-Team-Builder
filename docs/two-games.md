# Running two PCL games

## Open the second signup

1. Start a game from **PCL | Custom Games** in **#queues**. Let all ten players pass the ready check. In Captains Draft, both captains must finish assigning roles and confirm their teams.
2. Once **Match Ready** is posted, use the new menu in **#queues** to open the next signup. Choose the same mode if anyone is waitlisted. Eligible players keep their priority. A player in an ongoing match cannot join the second roster.
3. The first match keeps its teams, result post and voice rooms. Its old signup closes. Game #43 follows the usual signup, ready check and team generation process. The bot supports one signup at a time and two games in total. A pending Riot tournament game must finish before the next signup.

Each new signup reserves a permanent number starting at Game #3. Numbers 1 and 2 are reserved for older games. The bot automatically creates the PostgreSQL table `pcl_game_counter`. Reposts, restarts and rollbacks keep the same number. Cancelled signups, test games and failed posts can leave gaps. Check the players on the match post before recording a winner.

## Staff controls

- **Staff Dashboard → Queue & Matches → Matches** shows each game's result link. Use the winning side's button on its **#match-history** post and confirm. Alternatively, reply directly to that post with `!result blue` or `!result red`. When both games are active a standalone result is ambiguous.
- Use the numbered swap menu or `!swap @first @second` for two players in the same match. Only that game's bets are refunded. For duplicate test rosters use the numbered menu. Mayrams has no role swaps.
- In Open queue, staff using `!swap @first @second` may override role eligibility and the lane MMR cap. The selected match determines the queue type. The dashboard, automatic matchmaking and other queues keep their usual restrictions. Rematches stay locked.
- Queue controls affect the numbered signup shown. **Clear** cancels that signup or game and removes its waitlist. To cancel the earlier game, reply to its exact **#match-history** post with `!clearqueue`. This takes effect immediately.
- Use **Repair result post** in Matches if a post disappears. The bot needs View Channel, Read Message History and Send Messages in **#match-history**. Refresh any dashboard preview after teams or queues change.
- Use `!vclobby`, **Open privately**, then **Open lobby** to choose the right game before moving or recalling players, repairing permissions or resetting rooms. Reset requires an administrator.

## Setup and recovery

Keep the existing **#queues**, **#match-history**, PostgreSQL database and Railway settings. No new commands, variables or Discord roles are required. Both games share the saved queue snapshot. Keep one bot process running. Finish both matches before rolling back to a bot version that only understands a single game.

With [voice lobbies](voice-lobbies.md) enabled, reserve at least four channel slots in the configured category for two pairs of Blue and Red rooms. Leave extra room if the previous pair is still closing. Check the bot's channel and movement permissions and General capacity for both rosters. Closing one lobby should leave the other pair intact.

## Isolated Discord acceptance

Use a test server, disposable database and fictional players.

1. Decline a ready check and repeat with a draft in progress. Verify a second signup cannot interrupt either step.
2. Publish teams, leave players waiting and try two menu clicks together. Confirm a single new signup, waitlist order and rejection of a player still in the first match.
3. Start both games. Verify four distinct voice channel IDs. Move and recall one game and confirm the other pair is unchanged. Restart the bot and verify both history posts and voice pairs retain their IDs.
4. Try a cross-game swap, an old queue control and an unthreaded result. Check that all three are rejected. Submit one valid result twice. Verify one rating update, one history record, and cleanup of just that game's rooms.
5. Finish the remaining game. Repeat in reverse order, including a run where Game #42 ends while Game #43 is still drafting. Confirm the next available signup and inspect both records. Test cancellation separately from scoring.
