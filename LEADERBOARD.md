# Permanent PCL leaderboard

The designated PCL guild gets one managed top-ten message in #leaderboard. The board uses the same five-game minimum, current season, Verified membership, return-review exclusions, profile consent and approved OP.GG labels as !leaderboard. It never changes official standings or player records.

## Setup

1. Use the existing bot with Server Members and Message Content intents enabled. Keep the existing guild selection (PCL_MEMBERSHIP_GUILD_ID, then NATIVE_TICKETS_GUILD_ID, then the PCL default). Verify the guild has one Verified role.
2. Recommended for a precise audience and category — create a single standard text channel named leaderboard. Deny View Channel to @everyone. Allow View Channel and Read Message History for Verified and deny Send Messages. Allow View Channel, Send Messages, Read Message History and Embed Links for the bot. Check effective access, including overrides for other roles. The bot never rewrites existing channel permissions.
3. Alternatively, let the bot create the channel with Manage Channels and sufficient permissions to set the above overwrites. It creates a read-only Verified channel with bot access. Duplicate same-name text channels pause publication until resolved.
4. Deploy the reviewed branch with the existing PostgreSQL DATABASE_URL. The bot creates pcl_leaderboard_posts on first publication and stores guild_id, channel_id and message_id only. The database user needs table creation and read/insert/update access. Use a direct or session-pooled connection for the PostgreSQL advisory lock. No new variables, packages, commands or slash sync.
5. Existing optional player links use WEBSITE_ENABLED=true and WEBSITE_PUBLIC_URL set to the bot's public HTTPS origin, or an already running Riot web service with that origin. Players opt in with /sharehistory share:True. False revokes the card. OP.GG links require approved accounts. Unavailable ranks show N/A.

## Role filters

In Browse Leaderboard or !leaderboard, choose Top, Jungle, Mid, ADC or Support. The record, game count, win rate, sorting, minimum games and Find My Rank use confirmed current-season assignments for that role. For example, four Mid games and six Support games qualify for Support at the default five-game minimum. Lower the minimum to one to see the Mid record. Games without a reliable identity or assignment are omitted. Overall and the public top ten keep their season totals.

## Behavior and checks

- After startup, look for PCL Leaderboard in #leaderboard. Browse Leaderboard opens the existing interactive board privately. Find My Rank privately reports the viewer's position. Public buttons persist across restarts. Private browsing expires after five minutes. !leaderboard remains available.
- Record a rated game in a test guild, including one that leaves the top ten unchanged. Check the same message ID, timestamp, order and records. Roll back and verify the reversal. Check a staff rating adjustment, profile revocation and a departure. Test and Mayram results do not count toward this board.
- Restart and reconnect. Verify both buttons still work, including from another account. Delete the bot post and confirm one replacement. The worker checks every 60 seconds as a fallback, with additional requests after committed results, rollbacks and edits. Discord or database delays can extend this interval.
- Check that an unrelated message is untouched. On missing or invalid stored IDs the bot searches the latest 100 messages for its own marked post before sending. Keep the channel dedicated. If an administrator renames the channel, the bot may create a new #leaderboard and leave the old message untouched.
- An incomplete guild member snapshot pauses the update. Check Railway logs for PCL #leaderboard setup required or refresh deferred. Confirm permissions and database availability before retrying. The next scheduled check retries automatically.
- To revert, revert this feature PR and redeploy. Remove the managed Discord post manually if necessary. The unused metadata table can remain in place.

## Captain standings

Use **Captains** in the permanent Discord leaderboard, the interactive board selector or the verified website leaderboard. The default minimum is one captain game. The top three appear in current standings. Profiles and My Season show the current season record, including a baseline for players who have never captained.

Each captain starts at 1,000 per season. Use the lane rating function with each captain’s own streak. Consecutive wins earn 30, 35, 40, 45 and then 50. Losses mirror this. Reversing direction resets the change to 30. Only confirmed, rated Captains Draft results count. Matchmaking, captain selection, bids, official awards and regular player ratings never consume this value. The bot replays surviving results in database order, so a deleted or rolled-back game contributes nothing. A role swap retains the flag on the person. If the final roster lacks a single confirmed captain per side, the result is omitted.

Startup adds nullable captain_ids arrays to the live and season archive match tables. Keep existing PostgreSQL permissions and one worker. No new variables, commands or Discord permissions. Use the current verified audience and existing opt-in sharing controls. Reverting the code leaves the extra columns unused.

For pre-tracking matches, compare both final draft confirmation headers with the match card and unique names on each side. The reviewed allowlist contains only SHA-256 digests of the UTF-8 string formed by joining the Match Ready ID and the two exact stored captain names in blue/red order with a vertical bar. Keep names, IDs and raw evidence private. Only a unique pair from the matching saved roster can resolve. No update to existing results is needed. Recheck coverage for new games before deployment. Test replay, corrections, membership loss, revoked profile links and season rollover on an isolated database before accepting release.
