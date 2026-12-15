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

When every listed criterion ties, an eligible version 2 incumbent keeps the title. Otherwise the lowest numeric Discord ID wins. No historical timestamps are inferred. An inferior primary statistic always loses.

## Official season records

Current standings, winrates, leaderboards, profile season totals, title diagnostics and rollover use the same PostgreSQL player records. GP is `players.wins + players.losses`. Win rate is the exact fraction wins / GP. The Champion uses `players.rating`. The Climber and The Freefall use `players.season_rating_change` directly. A 25–24 record is 49 GP and beats 24–24 for The Grinder, even with zero identified match rosters. Total player appearances on the board sum individual GP across eligible contenders.

Competitors must be registered, present, human, Verified and clear of pending return restrictions. Known test IDs are excluded. If PCL membership or the Verified role is unavailable, live rankings pause and the last reliable managed posts remain. Ordinary winrate and rating boards retain their five-game minimums. A player profile can show stored statistics even when the player cannot compete for a title.

## Streaks going forward

The signed current streak still appears on profiles. Each official result also saves the highest winning and losing runs observed this season. Ending a run preserves its peak. Rollback restores both earlier maxima. The two streak titles stay unclaimed for the season already underway at upgrade because earlier peaks are unknown. The next rollover starts complete tracking from zero.

No title calculation depends on historical names, identity recovery, match rosters, tournament snapshots or rating replay. [Relationship analytics](player-relationships.md) retain their separate evidence rules.

See the [Hall of Fame](hall-of-fame.md) and [administrator guide](seasonal-title-administration.md).

The [Season Management Center](season-management.md) supplies the public schedule. A deadline leaves ownership provisional until staff commits the transition. The ten categories, eligibility and tiebreakers are unchanged.
