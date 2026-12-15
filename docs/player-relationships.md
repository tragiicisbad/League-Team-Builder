# Synergy & Rivals

Open `!profile` or `!profile @player` in the guild and choose **Synergy & Rivals**. This changes the existing message. Only the requester can navigate it. The controls expire after five minutes of inactivity.

| Command | Opens |
| --- | --- |
| `!synergy` or `!synergy @player` | Best Teammates for you or a selected player |
| `!rivals` or `!rivals @player` | Rivals for you or a selected player |
| `!duo @player` or `!duo @first @second` | Same-team record, streaks, recent results, assigned role combinations and dates |
| `!versus @player` or `!versus @first @second` | Opposing-team record, win streaks, recent winners, opposing roles and last encounter |

Use guild mentions or numeric Discord IDs. One mention in a pair command makes you player A. With two, the first is A. Both players must be different, registered guild members eligible for Discord standings. A's roles and results come first. Opposing roles describe team assignments and do not establish lane contact.

Choose **Overview**, **Best Teammates**, **Worst Synergy**, **Rivals**, **Dominated Opponents** or **Frequent Opponents** in the relationship menu. Lists show six rows per page. Filters apply to the selected player's recorded assignment and season. Pair filters apply to player A. All Time combines current and eligible archived history. Browse older archives with the season menu arrows. Bot counts as ADC. Unknown assignments count only under All Roles, and combinations require both roles. Changing a filter or list returns to page one.

## Lane matchups

Select a role to limit opponent highlights and lists to direct matchups in the selected season range. Top requires one assigned Top on each team. ADC and Support count separately. Missing or duplicate lane assignments contribute no opponent. Records show team wins and losses in those games. Teammates, All Roles and the separate pair commands keep their existing filters.

**Most Frequent Lane Opponent** uses the most direct meetings. **Lane Rival** follows the Rivals list, using the lowest win rate among opponents with ten or more meetings. Until anyone qualifies, the provisional rival has the most meetings, then the lowest win rate. The same opponent can earn both labels.

## Provisional records

One through nine shared games display an unnumbered provisional record with progress toward ten. Use **Show · All** to cycle through Qualified, Provisional and All on lists. Qualified records appear first. Provisional rows sort by games, then the selected rate where applicable, then Discord ID. Frequency awards still start at one game. Pair details and the overview show low-sample progress. Season and assigned-role filters apply before qualification. Zero-game views distinguish recorded standings without eligible history from empty records and filters.

The server owner, Discord Administrators and Admin role can run `!historyaudit` for private, read-only coverage. Quick Review stages grouped suggestions, including audited self-confirmations. Only a separate final recovery confirmation activates complete matches. See [historical recovery](historical-identity-recovery.md) for the review, batch approval and rollback procedure, startup permissions and updated benchmarks.

## How to read the awards

| Distinction | Measure from the selected player's perspective |
| --- | --- |
| Partner in Crime | Most games on the same team |
| Dream Duo | Highest shared win rate |
| Bad Luck Charm | Lowest shared win rate |
| Arch Nemesis | Lowest win rate against an opponent |
| Most Dominated Opponent | Highest win rate against an opponent |
| Evenly Matched | Closest to 50% among qualifying opponents, even if the closest rate is far from even |
| Most Frequent Opponent | Most games on opposite teams |

Frequencies need one completed game. Rate rankings and the best duo role combination need ten games **after filtering**. Detailed pair records and most frequent combinations show smaller samples. Rates are compared as exact fractions and displayed to one decimal place. Ties favor more games, then ascending Discord ID. Role combinations use alphabetical role-pair order for the final tie. When all qualifying rates on a side are identical, only the positive distinction above 50% or the negative one below 50% is awarded. At 50% neither extreme is awarded. Counts measure shared history and make no prediction about skill or future matches.

Recent outcomes run newest first. W and L describe the duo. A and B identify the winning player on opposing teams. Streaks span consecutive eligible meetings after filters, ignoring intervening games without the pair. Missing or invalid times and unresolved cross-season minute ties suppress ordered statistics. Within a season the saved match number breaks minute ties. Dates use the recorded calendar day.

## Coverage and privacy

- Each eligible game has a Blue or Red result, two teams of five and ten distinct positive Discord IDs. Each player has four teammates and five opponents. Repeated games count separately. Duplicate season-local IDs collapse and conflicting copies are excluded. Season keys combine archive name and archive time because the current sequence restarts at rollover.
- New regular Open, Emerald, Diamond and Captains Draft results retain assignments. Mayrams, test queues and unknown explicit modes are excluded. Normal PCL tables are the source for older structured 5v5 rosters with IDs. There is no reliable historical queue breakdown. Ordinary role and match history may show more games because they also accept legacy names.
- Older production results were usually saved as formatted names and roles. These alone cannot identify participants. An older tournament can qualify with a completed local-ID snapshot, the same result, ten distinct names and IDs, exact ordered names and roles on both sides, and a unique match within three hours of snapshot creation. Matching compares the recorded minute with UTC creation time, allowing for seconds truncated from the result. Clock differences can exclude games. The reader projects only roster information, result, time and local match number. Ambiguous matches, unkeyed betting windows, current name matches and unverified snapshots supply no credit.
- A player may have **zero eligible games at launch**. No production coverage percentage was measured. Names alone never grant credit. Complete staff-reviewed recovery batches supply additional scoped identities without editing result rows. New results appear on the next relationship request. Physical rollback removes the match. Reopening the filters reads fresh records.
- Rankings show currently registered people available in the guild member cache. Hidden players can reduce the displayed list without removing the selected player's eligible games. The existing Discord standings rule excludes confirmed departures and unapproved returns. Returning members with the same ID regain history after approval. These Discord views do not grant participation or alter verification. They use only public, approved OP.GG URLs. Personal links are checked again on pair navigation and when returning to the profile overview. Existing messages are not retroactively edited on revocation. No player pings, private submissions, ticket information, betting amounts or website publication are involved.

## Storage and operations

Normal `database.setup_database()` adds nullable `relationship_ids BIGINT[]`, `relationship_roles TEXT[]` and `relationship_mode TEXT` to `matches` and `season_match_history`. Arrays are ordered Blue then Red. The existing roster strings stay intact. The result insert returns its own ID for rollback. Rollover copies the added columns along with the existing match fields. Two GIN indexes cover player containment and an archive index covers duplicate checks. The separate recovery projection and append-only review log are described in the recovery guide. No aggregate tables, background jobs, cache, new environment variables or new Discord permissions are required.

Reads run off the Discord event loop. A read-only repeatable-read transaction selects candidate games, checks season-local copies and batches current registrations. The legacy text search and local tournament snapshot lookup can still scan historical data. Pair links use one fresh approval query. `summarize` exposes unique teammate and opponent maps with games and victories. `pair_stats` exposes wins, signed current streak, both longest streaks and per-role-combination records. [Seasonal titles](seasonal-titles.md) use official seasonal player counters independently of roster recovery. Relationship distinctions do not grant titles.

**Deployment.** After review and authorization, use a worker with schema and index creation rights. Allow time for startup DDL and index builds on large tables. Verify in an isolated guild with disposable PostgreSQL before production rollout. Preserve both history tables and existing queue and verification settings.

**Rollback.** Redeploy the prior approved worker and retain the additive columns and indexes. That worker continues to read the original roster strings. It does not capture IDs for new games or carry the new columns through a rollover. Avoid rollover on the old revision to preserve coverage.

### Original PR #56 measurements

Run `tests/postgres_relationships_smoke.py` with the repository root on PYTHONPATH and a disposable localhost PostgreSQL cluster on port 55479 using the test user specified in that script. The test uses a fresh random schema and drops only that schema. Never point it at production.

| Fictional games | Selected player games | Median detailed pair read |
| ---: | ---: | ---: |
| 200 | 10 | 54.5 ms |
| 50,000 | 2,500 | 177.0 ms |

PostgreSQL 17.12 on localhost, five measured runs after one warmup per size. Each fixture uses 20 rotating groups with structured current results. Timing includes local connection setup, pair and summary calculation and an approved-link lookup. It excludes Discord and rendering. Both sizes used five explicit SQL statements for the report (transaction settings, table check, tournament evidence, matches, registrations) and one for both links. This counts application statements, excluding driver transaction boundaries. Legacy-heavy databases, remote connections and larger individual histories may perform differently.

## Desktop and mobile acceptance

1. Use fictional accounts in an isolated guild. Prepare a registered pair with nine shared games, another pair with ten, opposing encounters with both winners, an archive, an unregistered member and a player with no history.
2. On desktop and mobile, check all five destinations in the profile menu, the avatar, approved OP.GG and League of Graphs links, unchanged Role Statistics and Match History, and the return to Overview. Check a private-only profile has neither link.
3. Compare all six relationship screens with the fixtures. Check six-row pagination, long names, archives, current season and a Bot assignment under ADC. Check no mentions fire. Verify that a second user cannot navigate, that rapid repeated clicks cannot double-advance and expired controls stay disabled.
4. Try every command form, invalid names, self-comparisons and missing registration. Confirm the ten-game boundary, progress at one and nine games, all three sample filters and unnumbered provisional rows across pages. Compare opponents in different roles and check that the winner letters agree with the result. Revoke an approval in the fixture and refresh the pair.
5. In the disposable environment only, record another game, undo it, then roll over the season. Refresh the view after each step. Check archive and current counts, a renamed player, a departed participant and a returning participant. Verify the source games and ratings are unchanged by viewing statistics.
