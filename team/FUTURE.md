# Future changes

Add, edit, reorder or remove proposals here. Move an item to [Active work](ACTIVE.md) when claimed. Describe what would count as done so another teammate can pick it up.

```md
#### task-id — Short title
- Status — Confirmed / Planned / Proposed / Investigation / Decision required / Live acceptance
- Goal — What should change for users?
- Done when — Observable result or test.
- Notes — Priority, dependencies, relevant files and open decisions.
```

## Proposed work

Status applies to each entry. Confirmed means the requirement is agreed. Planned work still has closure or rollout decisions. Proposed work needs approval. Investigation produces evidence and a recommendation. Decision required means policy must be agreed before implementation. Live acceptance covers functionality already merged. Claim work through [Active work](ACTIVE.md).

Existing baseline on `main` includes the 50/50 priority draw, first-pick versus side choice, snake draft picks (1-2-2-2-1), and draft confirmation. The native ticket baseline includes shared button signup, private channels, persistent controls, claims and closure, OP.GG intake and deduplication, competitive integrity messaging, multi-account review, activity logs, transcript archival, departure cleanup, membership-filtered leaderboards, and preserved rating history. Follow-up entries below cover acceptance or remaining behavior.

### Queue operations

#### 70xrightt-queue-recovery-acceptance-01 — Isolated queue acceptance and enforcement approval
- Status — Live acceptance and policy decision required.
- Goal — Verify priority recovery, fresh confirmations and private staff actions in a test guild. Keep enforcement off by default.
- Done when — Exercise the [queue walkthrough](../docs/queue-recovery.md) with web and Discord, confirm access and notification privacy, and record the team decision on the rolling warning, cooldown and mandatory-review schedule.

### Captains Draft

#### 70xrightt-draft-eligibility-01 — Evaluate captain availability and eligibility
- Status — Proposed investigation.
- Goal — Assess whether availability or participation rules would help staff avoid unavailable captains while preserving selection of the lowest-rated eligible players.
- Done when — Document candidate restrictions, how a player or moderator would see and resolve an exclusion, and whether any rule has enough value to approve.
- Notes — Coordinate with `70xrightt-captains-03`. Review `CaptainDraftView`, queue state, and roster selection in `bot.py`. The definition of any new eligibility rule is open.

#### 70xrightt-draft-recovery-01 — Assess disconnect and timeout recovery
- Status — Proposed investigation.
- Goal — Review the current draft timeout, cancellation, roster-change invalidation, and restart behavior for disconnects, unresponsive captains, and players leaving mid-draft.
- Done when — Distinguish cases the current flow handles from gaps and propose staff recovery controls with defined expiry, resume, and cancellation behavior.
- Notes — Review `CaptainDraftView` and queue recovery in `bot.py`. Decide whether recovering an interrupted draft is preferable to starting a new one.

### Game voice lobbies

#### 70xrightt-voice-lobbies-01 — Automated Game Voice Channels, Team Roles and Spectator Permissions
- Status — Deferred. Planned future development pending approval.
- Goal — Give confirmed Captains Draft and automatically balanced games temporary Blue and Red voice channels in a configured category. Assign reusable team roles for the match, move connected participants from General VC to their assigned channels, and let late or disconnected players join manually. Preserve permanent roles and unrelated permissions.
- Team and spectator access — Players can view, join, speak, stream, and watch streams in their own channel. Opposing players cannot join each other's channels. Eligible non-participants can view and join either channel, listen, and watch streams. Channel overrides must prevent spectators from speaking, starting streams, or using soundboards or external sounds while preserving staff moderation access.
- Cleanup — After a successfully recorded manual or automated result, or an authorized cancellation, reset, or abandonment, return anyone still in the game channels to General VC. Leave members in unrelated channels where they are. Remove only role assignments and channels managed for that match, clear resolved lobby records, and log successful cleanup or outstanding failures for staff.
- Done when — Both game paths create isolated lobbies, move connected players, and retain correct access through late joins and reconnects. Spectator restrictions and opposing-team isolation work in simultaneous games. Restarts and failed cleanup recover safely without orphaning permissions or channels. Voice failures never block valid results or alter matchmaking, drafting, or ratings.
- Reliability — Plan for restarts, disconnects, server departures, remakes and reassignments, cancellations and duplicate results. Recover from missing permissions, deleted or renamed channels, failed role or channel operations, partial cleanup, and stale role assignments. Test overlapping role overrides and Discord Administrator bypasses explicitly.
- Proposed staff controls — `!move` moves connected participants, `!recall` returns game participants to General VC, `!resetvc` runs emergency cleanup, `!vclobby` lists active match lobbies, and `!repairvc` repairs missing channels, permissions, or roles. Commands or equivalent controls require future approval.
- Configuration to investigate — Feature enablement, General VC and category IDs, Blue and Red role IDs, spectator and staff exemption roles, staff log channel, simultaneous-game capacity, and cleanup and recovery settings. Anticipated bot permissions are Manage Channels, Manage Roles, Move Members, View Channels, and Connect.
- Open decisions — Confirm spectator eligibility, voice-channel text access, whether staff may speak while spectating, and whether spectators may switch sides. Choose the lobby creation event and recovery retry window. Compare reusable role pairs per game slot with team roles plus member-specific overrides for simultaneous matches before selecting an approach.
- Related work — Coordinate game lifecycle boundaries with `70xrightt-draft-recovery-01` and the existing manual and automated result workflows.

### Player onboarding and ratings

#### 70xrightt-onboarding-acceptance-01 — Exercise staff ratings and role recovery
- Status — Live acceptance pending for 70xrightt-onboarding-preview-01, 70xrightt-onboarding-apply-01, 70xrightt-edit-peak-01 and the staff OP.GG override.
- Goal — Verify private previews, adjustments, manual review, editor refresh, sandbox isolation and ticket completion in an isolated guild with a disposable database.
- Done when — Follow the [runbook](../docs/native-tickets.md#staff-ratings-and-verification), including role hierarchy failure, retry after restart, simultaneous staff actions, checklist recovery, private activity, the missing-OP.GG override and an active draft with unchanged eligibility order.
- Notes — Keep ticket closure manual. Master+ deductions, automatic Fill policies and history retrieval remain undecided.

#### 70xrightt-onboarding-auto-01 — Verify eligible players automatically
- Status — Deferred pending reliable ranked history, account identification and approved verification rules.
- Goal — When reliable evidence and all eligibility conditions are met, calculate and apply the ratings and assign Verified without staff entry.
- Done when — Multiple distinct accounts, unranked players, Flex-only history, missing Solo/Duo history, and unreliable evidence always route to manual review. The single highest-rated account policy and competitive integrity warning remain visible. Automatic actions share the guarded apply workflow.
- Notes — Depends on `70xrightt-onboarding-history-provider-01`, calculator, preview and safe application. Decide the exact evidence and eligibility gates, including any ownership proof requirement.

#### 70xrightt-onboarding-history-provider-01 — Qualify an authorized ranked-history feed
- Status — Blocked pending provider access and coverage evidence.
- Goal — Establish an approved provider for exact rolling 12-month Solo/Duo peaks with timestamped Master+ LP and account continuity.
- Done when — Written access, quotas, cost and retention terms, a supported API or export, and tested full-window coverage are documented. Resolve boundary and cross-tier policy before enabling live suggestions. Incomplete snapshots remain observational.
- Notes — [Provider findings and manual fallback](../docs/ranked-history.md). Ask League of Graphs for a supported interface and written permission. No existing source was verified for the required peak.

#### 70xrightt-riot-rank-snapshots-01 — Investigate observed Solo/Duo rank tracking
- Status — Proposed technical investigation.
- Goal — Evaluate timestamped current rank and LP snapshots for explicitly linked accounts through authorized Riot API access. Show progression and the highest observation in a rolling 12-month window.
- Done when — Document account identity and region continuity, opt-in or retention decisions, polling cadence, quotas, history gaps, and whether the API access terms permit the design.
- Notes — Reuse `riot_integration.py` and the [provider findings](../docs/ranked-history.md). Polling can miss short-lived peaks and cannot backfill the period before collection began. A highest observed rank does not satisfy the confirmed-peak gate for automatic verification.

### Native tickets and operational acceptance

#### 70xrightt-tickets-pilot-01 — Run isolated native ticket acceptance
- Status — Implemented on `main`, live acceptance pending. High priority.
- Goal — Prove the merged workflow with an isolated Discord guild and PostgreSQL database before a production cutover.
- Done when — Verify creation, channel permissions, button signup, OP.GG deduplication and manual-review routing, claims, staff-only closure, automatic channel deletion after private archival, staff logs, transcripts, departure cleanup, and restart recovery. Exercise transcript and deletion failures across restarts, verify a replacement ticket survives recovery, and test a departing member who rejoins. Include the [return review acceptance checks](../docs/railway-ticket-handoff.md#returning-player-rollout-and-recovery) for eligibility, reassessment, staff checks and interrupted role grants. Record results from the actual pilot configuration.
- Notes — [PR #3](https://github.com/tragiicisbad/League-Team-Builder/pull/3), [PR #4](https://github.com/tragiicisbad/League-Team-Builder/pull/4) and [PR #5](https://github.com/tragiicisbad/League-Team-Builder/pull/5) are merged. Local PostgreSQL 17 smoke checks passed, including the upgrade from the PR #4 schema. Live Discord acceptance remains outstanding. Follow the [native tickets runbook](../docs/native-tickets.md). Keep Tickety operational.

#### 70xrightt-tickets-cutover-01 — Complete the Tickety cutover after acceptance
- Status — Pending operational verification and explicit retirement approval.
- Goal — Switch new ticket intake to native tickets while existing Tickety cases and transcripts remain accessible.
- Done when — The isolated pilot has passed, the team approves migration or completion in place for open cases, staff validate archive access and retention, and rollback is ready. Retire Tickety only after explicit approval.
- Notes — Depends on `70xrightt-tickets-pilot-01` and cutover sign-off. Decide treatment of old transcripts, staffing during cutover, and who can switch intake back. Use the [rollback checkpoint](https://github.com/tragiicisbad/League-Team-Builder/tree/rollback/pre-ticket-system-2026-12-13).

#### 70xrightt-tickets-types-01 — Define additional ticket categories
- Status — Proposed.
- Goal — Scope rating review, player reports, general support, and moderation appeals as distinct ticket types.
- Done when — Each approved type has a defined welcome message, permissions, staff routing, workflow and retention policy. Split approved types into independently claimable implementation tasks.
- Notes — Build on `ticketing.py` and native pilot findings. Decide which type to launch first and how to handle sensitive reports or appeals.

#### 70xrightt-tickets-access-01 — Add participant controls and category-specific access
- Status — Proposed.
- Goal — Let staff add or remove approved participants and route ticket types to the appropriate staff roles.
- Done when — Discord channel and action permissions match the recorded participants and category, changes are audited, and unauthorized members cannot read a ticket or its transcript.
- Notes — Depends on approved ticket types for category-specific rules. Confirm participant transcript access and who may grant it. Review `ticketing.py` and archive access checks.

#### 70xrightt-tickets-admin-01 — Manage ticket settings in Discord
- Status — Proposed.
- Goal — Let authorized administrators manage panels, categories, support roles, activity destinations, transcript destinations, welcome messages, and approved reminder and closure settings where practical.
- Done when — Configuration is validated, permission-checked and auditable. Administrators can see current settings, and invalid destinations cannot expose activity or transcripts.
- Notes — `!ticketpanel publish` and `disable` already exist; settings come from `.env.example` variables. Decide which settings remain environment-managed and when Discord changes take effect.

#### 70xrightt-staff-dashboard-acceptance-01 — Private dashboard acceptance
- Status — Pending integration and authorized isolated Discord acceptance.
- Goal — Validate mobile navigation, permissions, recovery, audit and cross-feature controls using fictional operations.
- Done when — Complete [the dashboard walkthrough](../docs/staff-dashboard-testing.md), record redacted results and obtain separate production approval.
- Notes — The dashboard covers the reporting investigation in 70xrightt-tickets-metrics-01. First response, original registration dates and moderator activity season boundaries lack authoritative timestamps. Agree on prospective measurement before adding them.

### Matchmaking quality

#### 70xrightt-balance-01 — Evaluate match-quality displays
- Status — Proposed investigation.
- Goal — Assess whether generated match posts should show total and average rating gaps, individual lane gaps, or a team balance estimate.
- Done when — Distinguish existing team scores from new indicators and propose a readable display that explains what each metric measures. Any prediction has a validation plan.
- Notes — `bot.py` already optimizes team/lane differences. Algorithm or rating changes require separate approval. Coordinate with `70xrightt-balance-history-01` on shared metrics.

#### 70xrightt-balance-history-01 — Evaluate historical match-quality tracking
- Status — Proposed investigation.
- Goal — Determine whether rating gaps, match duration, repeat lineups, role performance and historical win rates could help assess balance.
- Done when — Define a minimal set of reliable measures, identify unavailable or unreliable fields, and propose comparisons that account for queue type and season.
- Notes — Review `database.py` match and season history, team generation and `riot_integration.py`; external duration depends on verified game data coverage. Decide data retention and access before adding collection.

### Player profiles, statistics, and progression

#### 70xrightt-achievements-acceptance-01 — Verify collection rollout in Discord
- Status — Isolated desktop and mobile acceptance pending.
- Goal — Check historical preview, private notifications, approved firsts, equipped titles, eligibility and reconciliation with fictional data.
- Done when — Complete the [achievement walkthrough](../docs/achievement-administration.md#isolated-discord-acceptance). Production import and announcements require separate approval.

#### 70xrightt-achievements-evidence-01 — Competitive progression evidence
- Status — Deferred pending an approved evidence model.
- Goal — Evaluate an earned-only rating ledger, archived eligibility, final standing rules and explicit captain assignments.
- Done when — Confirm provenance and correction handling before enabling any of the [deferred goals](../docs/achievement-catalog.md#deferred). Keep existing ratings and captain policies unchanged.

#### 70xrightt-stats-history-acceptance-01 — Validate private recovery and provisional relationships
- Status — Isolated Discord acceptance pending.
- Goal — Exercise staff DMs, Quick Review, solo self-confirmation, exclusions, private player selection, staged corrections, batch confirmation, revocation, rollover and provisional navigation with fictional data.
- Done when — Complete the [recovery walkthrough](../docs/historical-identity-recovery.md#desktop-and-mobile-acceptance) on desktop and mobile. Production audit and approval remain separate.

#### 70xrightt-stats-relationships-acceptance-01 — Verify Synergy & Rivals in Discord
- Status — Isolated desktop and mobile acceptance pending for 70xrightt-stats-relationships-01.
- Goal — Verify four profile buttons, all relationship views, filters, low samples, historical exclusions, membership and public-link changes.
- Done when — Complete the [relationship walkthrough](../docs/player-relationships.md#desktop-and-mobile-acceptance) using fictional history. Preserve the separate profile comparison and progression proposals.

#### 70xrightt-opgg-setup-acceptance-01 — Verify setup recovery in an isolated guild
- Status — Live acceptance pending for 70xrightt-opgg-setup-fix-01.
- Goal — Verify private diagnostics, partial setup recovery and member access in Discord with a disposable database.
- Done when — Complete the [isolated walkthrough](../docs/opgg-submissions.md#isolated-acceptance-walkthrough), including denied access, closed DMs, restart and repeated setup. Record sanitized evidence for any remaining live blocker.

#### 70xrightt-stats-progression-01 — Chart rating progression
- Status — Proposed.
- Goal — Visualize available overall, lane and seasonal rating changes over time or per match.
- Done when — Charts use trustworthy match deltas or snapshots, label gaps or season resets, and reconcile with stored ratings.
- Notes — Review season snapshots, match change data and rating mutations in `database.py` and `bot.py`. Decide whether to backfill only reconstructible data or begin tracking from an approved date.

#### 70xrightt-stats-compare-01 — Compare two player profiles
- Status — Proposed.
- Goal — Offer a side-by-side comparison of approved ratings, preferences, season statistics, and historical performance.
- Done when — Players can select two profiles, understand shared filters, and compare available data without exposing private records or implying confidence from too few games.
- Notes — Depends on stable profile and statistic definitions; optional role statistics depend on `70xrightt-stats-roles-01`. Decide surfaces, visibility, and minimum sample guidance.

#### 70xrightt-stats-season-01 — Produce end-of-season summaries
- Status — Proposed.
- Goal — Build player and server summaries from final standings, rating gains, participation, improvement, and supported role achievements.
- Done when — A completed season can be summarized from preserved records with clear rules for ties, minimum games, and missing metrics.
- Notes — `season_standings.py` already publishes current accolades; `database.py` archives player and match history at rollover. Decide publication timing, improvement criteria, and whether to show opt-in public summaries.

#### 70xrightt-stats-boards-01 — Scope leaderboard filters and snapshots
- Status — Proposed investigation.
- Goal — Identify useful additions to current rating, win-rate and seasonal boards, such as per-role rankings, season filters, configurable minimums, progression indicators, historical snapshots or sorting.
- Done when — Inventory existing boards, propose the smallest useful additions with reliable data, and show how active views continue to exclude departed members without changing historical records.
- Notes — Review `bot.py`, `season_standings.py`, `membership.py`, and the paused website standings endpoint. Decide metrics, eligibility, and consent before publishing new views.

### Riot API and game integration

#### 70xrightt-riot-results-01 — Investigate result detection for ordinary customs
- Status — Technical investigation; implementation requires approval.
- Goal — Determine whether ordinary custom games can be reliably associated with the correct bot match and a winner suggested or confirmed automatically.
- Done when — Document supported game types, roster and side matching, duplicate and incomplete results, and a moderator correction path. Keep the existing tournament-code result flow and manual fallback.
- Notes — `riot_integration.py` already creates tournament-code games and resolves supported results through callbacks and polling. `!result` remains available. Ordinary custom game availability and approval for removing manual confirmation are open.

#### 70xrightt-riot-live-01 — Investigate live custom-game tracking
- Status — Technical investigation; implementation requires approval.
- Goal — Determine whether supported Riot services can expose a linked game's start, participants, teams and completion for PCL customs.
- Done when — Document verified data by game type, registration requirements, custom-game visibility and cases that must remain manual.
- Notes — Extend evidence from the existing tournament-code and result integration rather than building a parallel integration. Decide which status, if any, should be visible to players.

#### 70xrightt-riot-champions-01 — Investigate champion statistics
- Status — Technical investigation; implementation requires approval.
- Goal — Assess access to champion selections and enough matched PCL games to compute picks, pick rates, win rates, and most-played champions.
- Done when — Document coverage, missing results, aggregation rules and supported consent boundaries. Define what is defensible with incomplete custom-game records.
- Notes — Coordinate with `70xrightt-riot-history-01` and existing Riot account links. Decide queue/season scope and minimum sample sizes.

#### 70xrightt-riot-postgame-01 — Investigate post-game performance summaries
- Status — Technical investigation; implementation requires approval.
- Goal — Identify supported post-game metrics such as champion, KDA, CS, gold, damage, vision and duration for matched PCL games.
- Done when — Provide a coverage matrix and propose a summary that omits unavailable metrics, with safe fallback to existing match results.
- Notes — Depends on reliable match association and approved data collection. Decide who can view individual performance and how long to retain it.

#### 70xrightt-riot-history-01 — Investigate external match history enrichment
- Status — Technical investigation; implementation requires approval.
- Goal — Identify permitted external match data that can supplement existing PCL records while preserving the bot's authoritative match results.
- Done when — Document provider permissions, authentication, rate limits, costs, custom-game gaps and a repeatable association method. Identify fields that cannot be recovered reliably.
- Notes — Review `riot_integration.py`, `database.py` and website sharing controls. External data and any backfill require separate approval.
