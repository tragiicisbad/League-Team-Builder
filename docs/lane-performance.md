# Optional private tournament observations

A manual result, a vote or a staff override tells PCL which **team won**. The roster supplies assigned roles. Neither the team result nor a rating gap shows who won a lane. The existing player profile history and Wrapped rating snapshots do not contain in-game performance.

## Capture scope

Both options default to **off**. Keep them off until service access, permitted use, participant permissions, private review access and retention have been reviewed. A website login, Discord role or linked account alone does not establish consent to publish custom-game data. This code adds no public route or Discord display. No backfill or ordinary-custom lookup is attempted.

| Option | Observation | Availability |
|---|---|---|
| `PCL_RIOT_PERFORMANCE=true` | Game duration in seconds, reported team position, champion ID, kills, deaths, assists, end gold, CS and damage to champions | From the existing verified Match-V5 response for a tournament-code result. No additional lookup. |
| Both the above and `PCL_RIOT_TIMELINE=true` | Gold, XP, CS and frame timestamp near 10 and 15 minutes | Optional lookup for that same match only. Uses the existing Riot request path with a 1.5-second time budget. Missing, mistimed or invalid samples remain unavailable. |

Only the existing tournament service can attach these observations. The service first checks tournament identity, platform, Rift map, custom type, ten linked accounts on the expected teams and one winning side. Callback metadata alone is insufficient. A manual result on a tournament code also lacks this evidence. The reducer does not store raw payloads, account identifiers, names, keys or tournament codes. It associates the metrics with existing private PCL member IDs and team sides for settlement. A lookup error never supplies or reverses a winner.

## Reading an observation

- The reported position comes from `teamPosition`. It is unavailable for a whole side if its five reported positions do not cover the five roles exactly once. It is separate from PCL's assigned role and cannot prove actual time spent in a lane.
- End CS adds `totalMinionsKilled` and `neutralMinionsKilled`. Frame CS adds `minionsKilled` and `jungleMinionsKilled`. If either component is unavailable the sum stays null. The same principle applies when subtracting opponents' values. A supplied numeric zero remains zero.
- Timeline match ID and all ten participant-number-to-account links must agree with the verified result. Use the single nearest frame within 15 seconds of each target, preserving its millisecond timestamp. Ties, distant frames and targets beyond the observed game are skipped. There is no interpolation or substitution from the scoreboard.
- Timeline status records `disabled`, `too_short`, `unavailable`, `invalid`, `partial` or `observed`. Only the final state includes all three measurements on all ten players at both times. Partial results must be counted separately for each metric. Shorter matches may have a 10-minute observation alone.
- An in-game gold difference between two reported positions describes their relative resources. Team play, roaming, swaps, objectives and shared resources can all affect the number. There is no authoritative lane-winner field. End-game numbers are influenced by the final result.

## Offline checks and launch limits

Run `PYTHONPATH=.:tests python -m unittest -v test_lane_performance test_verified_settlement test_riot_integration` from the bot checkout with project dependencies installed. The fixtures cover opt-in, disabled requests, reordered linked participants, ambiguity, invalid timeline associations, missing values, short games, explicit zero, timestamps, request timeout, and settlement fallback. No real linked game, API permission, live performance coverage or provider configuration has been verified.

Before considering any activation, use an approved private tournament test and confirm field availability, clock alignment, privacy controls and that settlement still works when the timeline is unavailable. The existing API settings are unchanged. This does not implement ordinary-custom detection or public post-game summaries.

References include Riot's [League developer policy and tournament guidance](https://developer.riotgames.com/docs/lol), [Match-V5 reference](https://developer.riotgames.com/apis#match-v5/GET_getTimeline) and [reported frame irregularity](https://github.com/RiotGames/developer-relations/issues/1129).
