# PCL Coin predictions

The captain auction switch controls this feature. The production default is on after deployment. In an isolated staging guild use PCL_CAPTAIN_AUCTIONS=1 and the normal membership guild setting. Use one bot process per database. Startup creates pcl_pools, pcl_house_pools and pcl_picks plus a wallet index. No new packages, channels, commands or elevated Discord permissions. Keep the legacy COINS_ENABLED switch off. Never use real money, cashouts or purchases.

## Rules

- Match Ready opens a two-minute prediction panel for rated games. Rematches use their finalization timestamp. Test queues and Mayrams are excluded.
- Verified members choose one side once. Players can only support their own side. An unfinished captain draft temporarily blocks its participants. All In uses available whole coins after other holds and winning captain bids.
- The private preview shows net gain, net loss and refund if picks closed now. Confirmation rechecks the deadline, team and available funds. The stake is fixed at confirmation. The whole stake is held until close, when only covered or matched coins remain at risk. A canceled game or team swap voids predictions. A rollback reverses the settlement and does not reopen picks.
- **One side only.** New team panels opt in to house coverage. Each player risks up to 500 coins. A win earns half the covered amount rounded down, so a 1-coin win earns zero profit. A loss costs the covered amount. Any excess returns either way. A 1,000-coin pick returns 1,250 on a win or 500 on a loss. Older pools without house coverage and duels still refund one-sided picks in full.
- **Both sides.** Even one opposing coin switches the entire pool to player matching. Each side matches up to twice the opposite stake. Allocate whole matched coins proportionally by largest remainder, resolving ties by player ID. Winners split the losing matched amount in proportion to their matched coins. Displayed multipliers are rounded. With 1,000 on Red and 1 on Blue, 998 returns to Red regardless of the result. If Blue wins, Red loses 2 and Blue gains 2. If Red wins, Red gains 1 and Blue loses 1.
- **My coins** shows only your pick for that game and your wallet in that guild. Total back includes the refund. Net change is total back minus the stake. Public balances show settled coins. Holds reduce available captain bids. Game rewards and winning captain charges are separate.
- Avoid spending proceeds until any contested result is resolved. Reversing a result after subsequent spending can produce a negative balance. No further spending is possible until sufficient coins are earned.

## Staging acceptance

1. Verify balance parity in Discord, the web profile and current standings. Check no balance appears for the Season 1 archive.
2. Try both directions, an opponent pick, duplicate picks, invalid amounts, All In and auction holds. Check house terms with 1 and 1,000 coins. Add an opposing pick before close and verify the locked receipt switches to matched amounts. Check 950 and 50 vs 8 million produces +1,900 and +100 if the smaller pool wins.
3. Restart during the timer. Test two games, both settlement orders, a swap, a cancellation, rematch, duplicate results and rollback. Player-to-player transfers must sum to zero. Reconcile house gains and losses, game rewards and captain charges separately. Confirm a second account cannot see the private preview or receipt.
4. Finish or cancel all outstanding games before disabling auctions or reverting. Preserve all three tables. Older code cannot reflect settled prediction transfers. Reconcile before resuming captain bids.
