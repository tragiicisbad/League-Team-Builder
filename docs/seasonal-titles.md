# PCL seasonal titles

Run `!titles` or `!title` to see the ten current records. Try **Title Requirements**, **Previous Seasons**, **Hall of Fame** or **Refresh**. Use `!titles @Player` for one player's record. The same provisional winners appear in #standings. The existing worker refreshes roughly every minute. A fresh board or profile checks for changes immediately.

A player can lead several categories. Each category has at most one holder. A vacant category says **Unclaimed**. Missing evidence says **Historical data unavailable**. Titles never affect play, queue position, roles or nicknames. There is no manual selection, purchase, reward for losing or transfer announcement. This design supersedes the collectible system in PR #68.

## Rules in comparison order

All titles require at least one eligible game. Read each row from left to right. Higher values win unless marked lowest. Rates compare exact fractions before display rounding. The 20-game minimum only affects the two rate titles. Ordinary leaderboard and win-rate thresholds are unchanged.

| Title | Qualification and tiebreakers |
| --- | --- |
| 👑 The Champion | Overall rating, wins, win rate, games |
| 🏆 The Conqueror | Wins (at least one), win rate, overall rating |
| 📈 The Prodigy | Win rate over at least 20 games, games, wins, overall rating |
| 🎮 The Grinder | Games, wins, overall rating |
| 📉 The Liability | Lowest win rate over at least 20 games, games, losses |
| 💀 The Inter | Losses (at least one), lowest win rate, games |
| 🚀 The Climber | Positive net earned change, win rate, wins |
| 🪦 The Freefall | Lowest negative net earned change, losses, lowest win rate |
| 🔥 The Unstoppable | Longest winning run (at least one), wins, win rate |
| 🥶 The Cursed | Longest losing run (at least one), losses, lowest win rate |

The saved season holder keeps a complete tie if still eligible. Otherwise the earliest reliable attainment among all tied players wins. Remaining ties use the lowest numeric Discord ID. Overall rating lacks a trustworthy attainment timeline. For records reached in the same recorded minute, the ID breaks any remaining tie.

## Who and what counts

Live contenders are registered, present, Verified non-bot members visible in the PCL standings with no outstanding return approval. Departures and return reviews can change live winners. Final records stay attached to the original Discord ID.

Only completed, supported PCL 5v5 results with ten distinct resolved identities count. The shared [recovery projection](historical-identity-recovery.md) handles native records, corroborated tournament snapshots, approved mappings, duplicates and conflicts. Display names alone never assign a title. Known tests, unsupported modes and Mayrams do not count. Older records without mode tags inherit the PCL history rules. The bot cannot recover missing mode information.

The Champion uses the official stored overall rating. Change titles use the signed season result counter, which tracks earned assigned-role changes. The engine checks it against the recorded results and existing streak formula. A placement, staff rating edit, difference between two overall ratings or unsupported old formula cannot provide that evidence. Streaks use each player's season-local match order with timestamp validation. Incomplete evidence can withhold a category pending review.

See the [Hall of Fame](hall-of-fame.md) and [administrator guide](seasonal-title-administration.md).
