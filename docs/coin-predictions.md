# PCL Coin predictions

The captain auction switch controls this feature. The production default is on after deployment. In an isolated staging guild use PCL_CAPTAIN_AUCTIONS=1 and the normal membership guild setting. Use one bot process per database. Startup creates pcl_pools and pcl_picks plus a wallet index. No new packages, channels, commands or elevated Discord permissions. Keep the legacy COINS_ENABLED switch off. Never use real money, cashouts or purchases.

## Rules

- Match Ready opens a two-minute prediction panel for rated games. Rematches use their finalization timestamp. Test queues and Mayrams are excluded.
- Verified members choose one side once. Players can only support their own side. An unfinished captain draft temporarily blocks its participants. All In uses available whole coins after other holds and winning captain bids.
- The private preview estimates a return. Confirmation rechecks the deadline, team and available funds. The stake is fixed at confirmation. Odds lock at the deadline. Displayed multipliers are rounded. A canceled game or team swap voids predictions. A rollback voids the earlier settlement and does not reopen picks.
- Each side matches up to twice the opposite stake. Allocate whole matched coins proportionally by largest remainder, resolving ties by player ID. Winners split the losing matched amount in proportion to their matched coins. A 1 vs 1,000 pool matches 1 vs 2. The excess 998 returns either way. No opposing picks means a full refund.
- Public balances show settled coins. My coins gives a private receipt. Held stakes reduce available captain bids. Game rewards and winning captain charges are separate.
- Avoid spending proceeds until any contested result is resolved. Reversing a result after subsequent spending can produce a negative balance. No further spending is possible until sufficient coins are earned.

## Staging acceptance

1. Verify balance parity in Discord, the web profile and current standings. Check no balance appears for the Season 1 archive.
2. Try both directions, an opponent pick, duplicate picks, one-sided bets, invalid amounts, All In and auction holds. Check 950 and 50 vs 8 million produces +1,900 and +100 if the smaller pool wins.
3. Restart during the timer. Test two games, both settlement orders, a swap, a cancellation, rematch, duplicate results and rollback. Verify total transfers sum to zero excluding standard rewards and bid spending. Confirm that My coins stays private.
4. Finish or cancel all outstanding games before disabling auctions or reverting. Preserve both tables. Older code cannot reflect settled prediction transfers. Reconcile before resuming captain bids.
