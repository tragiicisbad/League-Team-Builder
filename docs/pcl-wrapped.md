# PCL Wrapped

A personal, opt-in Discord recap of completed standard PCL seasons. The five-game minimum uses official archived wins plus losses. Mayrams and test results use separate paths and do not contribute. No leaderboard eligibility, title ownership or rating formula changes.

## Player access

Run `!wrapped` in a writable channel of the configured PCL guild and click **Open privately** within two minutes. Alternatively use **View My Wrapped** inside a released season's permanent announcement. There is no target argument. Each interaction opens only the requesting player's own recap. The prefix launcher is neutral and requester-bound.

One ephemeral Components V2 card changes in place. Use Previous, Next, Summary, Start, Seasons and Close as available. The season selector pages through released archives in groups of 25. The newest released season opens by default. An ineligible player sees their own count and can still choose an earlier release. Sessions expire after eight minutes of inactivity.

The final page offers **Download My Wrapped**. The bot renders a 1080 × 1920 PNG in a worker thread and sends an ephemeral attachment. It fetches only the requester's Discord avatar for the image, with a PCL fallback. A bundled DejaVu font supplies consistent rendering. Some glyphs outside its coverage may render as placeholders. There is no external image host, public download page, sharing control, website route or mass DM. Players choose whether to share a downloaded copy.

## Seven pages

| Page | Fictional preview | Evidence |
|---|---|---|
| Your season | Aurora · 30 games · 18W / 12L · 60% · 2,360 · +190 earned · #6 of 84 | Archived counters, final rating and frozen placement |
| Playstyle | Most played · Mid · 13W / 6L in 19 assignments | Verified roles, archived preferences, highest lane rating and qualifying role rate |
| Your people | Better together · Comet · 12 shared games · 9W / 3L | Eligible same-team and opposing records |
| Highs and lows | Six wins in a row · best earned gain +35 | Complete streak coverage, game observations and UTC result days |
| Progression | 2,170 → 2,360 · peak 2,380 · low 2,130 | Exact stored start, observations, non-game updates and supported promotions |
| Legacy | The Climber · games #9 · wins #5 · win rate #8 | Official title holders and placement snapshots |
| Summary | Record, rating journey, main role, shared highlights, streaks and titles | Only available evidence, with optional private PNG |

[Complete synthetic PNG](wrapped-sample.png) · [Sparse synthetic PNG](wrapped-sparse.png)

The samples use invented accounts. The complete sample has a geometric demo avatar. The in-bot administrator preview uses synthetic data and a PCL avatar fallback. A sparse archive uses a record bar in place of a fabricated rating graph. No relationship names, private account information, identifiers, comparison evidence or administrative details enter the image.

## Private voice highlights

The first page includes your observed hours and minutes this season, longest continuous session, number of Eastern calendar days in voice and longest streak of consecutive days. The summary repeats the total. The seven-page layout and downloadable image remain unchanged in size. Voice figures appear only on private Discord pages. There is no voice lookup command or leaderboard.

The bot keeps one row per guild, season UUID and Discord member ID with total seconds, longest session seconds, day count, most recent date and current and best streaks. It keeps these counters for archived recaps, including for members who do not qualify for a release. Staff should disclose this before enabling the new bot version. No room lists, recordings or voice companions are saved. Sessions span moves between eligible rooms and midnight, but split at the season boundary. See [voice time rules](community-statistics.md#voice-time).

The existing requester, release revision and five-game checks apply before the private query. Seasons without observed time omit the section. Earlier seasons are never estimated from game history.

## Administrator release workflow

Only Discord Administrators in the configured server have these controls. They cannot open another player's recap. The management view contains aggregate counts only.

| Command | Action |
|---|---|
| `!wrappedsetup` | Select an existing announcement text channel and confirm it |
| `!wrappedpreview` | Navigate a fictional recap and download a synthetic example |
| `!wrappedstatus` | Inspect current tracking readiness, archive coverage, eligible count, destination and release state |
| `!wrappedpublish` | Review and confirm manual release of a finalized season |
| `!wrappedunpublish` | Confirm withdrawal without deleting the archive |

Each command first shows a temporary **Open privately** launcher. The staff dashboard also exposes **Statistics → Season Management → PCL Wrapped**. Directory metadata travels with each command registration.

### Deployment and pre-rollover checks

1. Obtain deployment approval. Back up PostgreSQL. Use one current bot instance, the configured PCL membership guild and the existing Discord intents. Install requirements including Pillow 13.0.0. Include the fonts and [redistribution notice](../assets/wrapped/LICENSE_DEJAVU). No additional secret or service is required.
2. Ensure the database role can create tables, indexes, a trigger function and a trigger on players. Use PostgreSQL supporting CREATE OR REPLACE TRIGGER. Startup initializes the schema idempotently. It does not enable collection midseason or release an archive.
3. In the target announcement channel grant the bot View Channel, Read Message History, Send Messages and Embed Links. Allow attachment delivery for download interactions. Grant the intended audience access separately. Wrapped never changes channel permissions.
4. Run `!wrappedsetup`, click **Open privately**, select the channel and choose **Confirm destination**. Changing the destination applies to new announcements. Previously reserved seasons keep their original channel and message identity.
5. Run `!wrappedpreview` and inspect the seven pages and graphic on desktop and mobile. Run `!wrappedstatus`. Before the first supported boundary, it should indicate that tracking starts at the next rollover.
6. Follow [seasonal administration](seasonal-title-administration.md). Verify complete guild membership, Verified roles, pending return restrictions, the official standings and awards. Resolve outstanding match results or rollbacks first. No queue or game should be active. A real rollover needs separate authorization. Do not roll over a production season as a test.

### After an authorized rollover

1. Run `!wrappedstatus`. Verify the newly finalized archive name and date, eligible count and placement count. The new active season should have starting records. The just-finished season may have zero per-game observations on first rollout.
2. Run `!wrappedpublish` and choose **Open privately**. Check the season and channel. Use **Cancel → Seasons** to choose another archive, then **Publish**. Select **Confirm publish** only when approved. Rollover itself never releases anything.
3. Verify exactly one generic announcement and check personal access with a consenting test account. No names, standings or individual eligibility counts appear on the public post.
4. To withdraw, use `!wrappedunpublish` and **Confirm withdraw** on the intended archive. Withdrawal invalidates the release revision before the post is edited. Stale pages, selection and download attempts fail even after republication. Already delivered messages and files cannot be recalled. Republish through the same explicit confirmation to reuse the managed post.

## Evidence, coverage and storage

- The archive key combines season name and archive stamp. Finalized title seasons use the official UUID. Unambiguous older archive groups without title records use a deterministic UUID from their exact name and stamp. Ambiguous duplicate-player groups are excluded. No history is rewritten or inferred from a current profile.
- Official wins, losses, final rating, earned season change, lane ratings and preferences come from season_player_history. The season change is earned progression. Observed final minus start is labeled separately and can differ after a role change or staff edit. Seasonal awards come only from seasonal_awards for the exact holder and season.
- Verified native assignments and already approved fingerprint-valid historical links use the existing identity resolver. No candidate matching or new recovery is performed. Conflicting totals are suppressed. Coverage is labeled and may be lower than official games. Other players must remain eligible for relationship display. Frequency starts at one shared game. Comparative rates and extremes require ten under the existing rules. Lane rates and best role require five assigned games. Equal-sample ties do not fabricate additional awards.
- The first supported rollover snapshots final places under the existing season lock before clearing counters. The cohort uses the official Verified membership snapshot, current participation checks and five-game threshold. Rating, games and wins use competition ranks with shared ties. Win rate compares the rate, games, then overall rating. No previous placements are reconstructed from current membership.
- Exact tracking starts after the rollover's rating reset, inside that transaction. Midseason registration captures the committed starting ratings. Result writes use the existing match transaction, original assignment and unique season/player/match identity. Rollback removes the corresponding current-season observations with the result. Non-game changes are separate observations. Peak and low values, lane peaks and charts use complete sequences only. Daily activity uses UTC result timestamps. There is no authoritative gameplay duration in the current result interface. Queue, lobby and voice times are never substituted.
- Existing archives may lack comparable roles, relationships, complete streaks, title evidence, dates, start ratings, timelines and placements. These are omitted or explained. In particular, the bot does not subtract an earned delta from a final rating to invent a start. No production coverage was measured during development.

| PostgreSQL object | Purpose |
|---|---|
| wrapped_cycles | Identify seasons with prospective collection |
| wrapped_observations | Start, non-game and game observations, ordered scores, deltas, assignment and UTC time |
| wrapped_places | Frozen competition ranks and cohort sizes |
| wrapped_destination | Per-guild announcement destination |
| wrapped_release | Season, channel, message, release state, revision, actor and timestamp |
| wrapped_changes / pcl_wrapped_observe | Capture registration and non-game updates in the player transaction |

## Recovery and rollback

A PostgreSQL advisory lock serializes release actions. A reserved season remains inaccessible until the announcement is verified. After a lost send receipt, repeat the confirmed publication. The bot looks for its own season marker and author before sending. Startup and resume restore active announcements only. Restore missing bot permissions before retrying. An ownership mismatch requires inspection, never deletion of an unrelated post. If the original destination is deleted, retain the archive and investigate the saved destination before attempting recovery.

Withdrawal remains effective if the Discord edit fails. Verify with status and repair channel access. Before rolling back application code, withdraw active releases, pause results and back up the new tables. Prefer a forward repair. An older writer lacks observation and rollover hooks, so operating it through games or rollover can leave gaps. Keep the schema and trigger with compatible writers. Never fabricate missing observations after an interruption.

## Isolated Discord acceptance

- Use fictional players and a disposable guild and database. Check a four-game and a five-game player, a sparse legacy archive and a second released season with the same name.
- Verify a second member and an Administrator cannot use someone else's launcher. Try a target argument. Verify the only shared messages are generic launchers or announcements.
- Navigate, select an older season, close, expire and reopen. Inspect thumbnail, role coverage, titles, chart and private PNG on both clients. Verify missing avatars, Unicode, mobile wrapping and no cross-player image data.
- Remove an administrator's permission before confirmation. Test duplicate publication, reconnects, a deleted managed message, interrupted publication and withdrawal during a download. Check stale sessions after republication.
- Validate an isolated rollover, late registration, a standard result twice, its rollback, administrative edits and a Mayrams result. Check official totals against the archives and verify no production access.
- Run `python -m unittest discover -s tests`, the Node frontend regression, compileall and diff checks. The dedicated `tests/postgres_wrapped.py` fixture uses an isolated schema on disposable localhost port 55532 with the repository and tests on PYTHONPATH.
