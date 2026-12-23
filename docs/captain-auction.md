# Captain selection

Live Captains Draft auctions start at 30 coins and increase in multiples of 5. No bids selects the two lowest rated players. The first pick or side draw stays separate.

## Provisional draw and queues without bidding
The bot sorts the ten players by overall PCL rating, breaks ties randomly once, and draws uniformly from eligible pairs at ranks 1/2, 3/4, 5/6, 7/8 and 9/10. A pair must be at most 400 points apart and allow two complete legal teams. If none qualify, the original #9 and #10 become captains even if they miss the game minimums or exceed the 400-point gap. They must still be able to field both teams and neither can be excused. Staff can excuse an entire pair before the separate priority draw. Both players remain available to draft.

For the normal draw, both captains need 15 completed PCL games across all seasons and at least 5 confirmed games in the past 30 days. Lifetime experience uses official wins and losses. Recent games use dated match records with verified identities, including archived results. A season reset does not restart either count. The draft remembers eligibility across restarts.

Keep all ten players in their original rank slots. If fewer than two active veterans remain after staff exclusions, waive only the recent activity requirement. If two active veterans occupy different pairs, do not waive it. Only the final 9/10 fallback can bypass the lifetime minimum and rating gap. Missing ratings or failed history lookups pause the draw. All players remain draftable. A paused draft lets staff recheck eligibility or reopen the queue. Test queues bypass the history requirement.

Existing reservations and historical charges remain valid. BIDDING_PAUSED pauses new auctions independently of the coin service.

## Auction configuration

Set PCL_CAPTAIN_AUCTIONS=0 and redeploy to stop new auctions. The explicit Railway setting takes precedence. Removing the setting restores the production default. Finish active games first. Wallets start at zero, so earn at least 30 coins through normal rated games before testing a winning bid. Simulated queues bypass the auction.

## Staging setup

1. Use a separate Discord test guild, bot token and PostgreSQL database. Keep one bot worker per database. Use the existing PCL server setup and guild configuration. Never point staging at the live database.
2. In #queues give the bot View Channel, Send Messages, Embed Links and Read Message History. Keep existing launcher cleanup and external emoji permissions. Players need View Channel and Read Message History to use the buttons and must qualify for the ordinary queue. No new role or elevated permissions are required. Staff use Admin, Moderator or Discord Administrator for captain excuses.
3. Deploy this branch to the staging bot service. Keep DATABASE_URL linked to staging PostgreSQL. The database user must be able to create a table and index and read, insert and delete its rows. Set PCL_CAPTAIN_AUCTIONS=1 in Railway Variables and redeploy. No new packages, slash command sync or web service changes. The bot creates pcl_captain_coins and pcl_wallet at startup. Back up the database before production changes.
4. Record real staging 5v5 results through the existing workflow. The new guild wallet starts at zero. An original rated game earns 5, plus 3 for winning. [Rematches](rematches.md) retain captains without another auction or charge and earn 2 for a loss or 4 for a win. Mayram and simulated games are excluded. Legacy balances are untouched. Six completed original games suffice even without winning.
5. Select Captains Draft on the #queues launcher. Have ten eligible players join and pass ready check. Use Bid 30 or Custom bid, then +5, +10, +20 or a custom multiple of 5 at least 5 above the lead. My coins is private. Bids and the four latest offers are public. Outbid DMs are best effort.
6. Bidding lasts 30 seconds. A late bid leaves five seconds, capped at 60 seconds from opening. An accepted offer binds the leader until outbid, excused or canceled. No bids keeps the existing two lowest. First pick or side uses the existing independent draw.
   - Rank the ten ready players by overall PCL rating, with #1 highest. Use the saved tiebreak order. A winning #2 faces #1 and a winning #9 faces #10, even if #3 or #8 is closer. Other winners face the closest eligible rating, with random equal-distance ties.
   - Staff may excuse either captain before Start Draft. Excusing the winner releases the bid and returns to the two lowest eligible players. Excusing a required opponent (#1 for a winning #2 or #10 for a winning #9) releases the bid and excuses both from captain duty. Both stay available to draft. Other winners keep their bid and get the closest remaining eligible opponent.
7. Finish or cancel outstanding games before switching the variable off and redeploying. Keep the ledger for future use. The feature adds no commands.

## Acceptance for the live trial

- Verify concurrent clicks, stale buttons, insufficient funds, public display, private wallet, blocked DMs and timing on Discord. Check no-bid and staff paths, draft choices, role assignment and team voice rooms.
- Restart mid-auction and after teams lock. Verify the saved deadline and price, canceled drafts, duplicate result attempts and rollback followed by a corrected result. Compare player history, verification and ratings against the ordinary workflow.
- Reservations rely on exclusive roster membership. Only the official result transaction spends coins. Do not permit the same player in two simultaneous games. After integrating parallel games, verify separate panels, snapshot restoration and both orders of settlement during live testing.
- Compare captain rating gaps and resulting team rating differences in staging. Closest captains do not guarantee equal team strengths after the draft.
