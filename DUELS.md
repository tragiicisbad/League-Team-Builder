# Ranked post-game 1v1s

## Setup

In the PCL guild, create one text channel named `1v1` under Games and Bot Controls. Duplicate the private leaderboard channel to reuse its permissions. Check that Verified can view and read history, with Send Messages denied. The League Team Builder bot needs View Channel, Read Message History, Send Messages and Embed Links. No new slash commands, intents or Discord rank roles. Staff access uses the existing Admin and Moderator roles or Administrator.

Use the existing PostgreSQL DATABASE_URL and membership guild configuration. Duels start with the PCL prediction service after queue restoration. Leave the production captain auction flag unchanged. In a disposable staging guild, set PCL_MEMBERSHIP_GUILD_ID and PCL_CAPTAIN_AUCTIONS=1 with a separate database and bot. This flag also enables auctions. Startup creates duel_windows, duel_ranks, pcl_duels, duel_panels and duel_pairs. The shared wallet uses negative post keys for duels and positive keys for regular matches.

## Play

- The bot maintains a **Ranked 1v1s** rules panel in #1v1. It checks on startup and every two minutes. The bot requires Read Message History to recover the panel. Pin this post for quick access.
- Use **Challenge a player** anytime. Search by name in the private Discord member picker. Selecting sends an invitation. The server rejects bots, unverified users and self-challenges.
- Each pair can finish one ranked duel every rolling 24 hours across both entry points, starting with results recorded after this update. A declined or expired direct invitation has a ten-minute retry interval from issue for that sender and opponent. Only one pending or active duel per player.

- After a saved standard 5v5, open #1v1 within ten minutes. Test games and Mayram are excluded. Choose another verified player from that game. Each player can finish one ranked duel per source game. Invitations expire after two minutes.
- Accept opens a two-minute prediction period. Verified spectators can back one side, enter whole PCL Coins and confirm once. The existing matched pool rules release unmatched coins and cap total return at 3×. No real money.
- Wait until predictions lock. Players create their own Howling Abyss custom lobby. First kill, first tower or 100 CS wins. Take a screenshot.
- Both duelists click the winner and confirm. Matching reports settle the pool and Elo together. Conflicting reports require staff review. An uninvolved staff member who did not predict can confirm a winner after lock or void and refund. Unresolved duels expire 45 minutes after lock, including disputed games.
- Use **1v1 standings** on a card for the all-time top ten and your position. Elo starts at 1,000 with K=32 and a minimum change of one. An equal matchup moves 16 points each way. The 5v5 rollback command does not reverse separate accepted duels.

## Acceptance

In staging verify both concurrent queues, target-only invitation, member access, player bet rejection, spectator previews, timeout, restart with open picks, agreement, disagreement, staff resolution and deletion refunds. Check that ratings outside the duel ladder and the source match are unchanged. Verify the next production post separately. A failed Discord offer does not retry the 5v5 result. Removing the channel disables new offers. Keep the worker running until all holds are released before rolling back code.
