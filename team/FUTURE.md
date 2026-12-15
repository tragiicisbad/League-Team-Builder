# Future changes

Add, edit, reorder or remove proposals here. Move an item to [Active work](ACTIVE.md) when claimed. Describe what would count as done so another teammate can pick it up.

```md
#### task-id — Short title
- Status — Confirmed / Planned / Proposed / Investigation / Decision required / Live acceptance
- Goal — What should change for users?
- Done when — Observable result or test.
- Notes — Priority, dependencies, relevant files and open decisions.
```

Status applies to each entry. Confirmed means the requirement is agreed. Planned work still has closure or rollout decisions. Proposed work needs approval. Investigation produces evidence and a recommendation. Decision required means policy must be agreed before implementation. Deferred work awaits a later decision or dependency. Live acceptance covers functionality already merged. Claim work through [Active work](ACTIVE.md).

## Development priorities

The eight projects below are in delivery order within each priority group. Claim a project separately before starting work. The live checks and investigations below remain open. Existing matchmaking, rating calculations, historical statistics and private Wrapped progression tracking stay in place.

### High priority — next projects

#### 70xrightt-preseason-01 — Preseason Control Center
- Status — Confirmed
- Priority — High • Before the upcoming season rollover
- Goal — Prepare the entire season transition in **Staff Dashboard → Season Management → Preseason Control Center**. Use the existing dashboard and show 🟢 Ready, 🟡 Attention Required or 🔴 Blocked for each check, with a reason and next step.
- Season overview — Show the current season name, completed games, registered players, eligible competitors, active participants, current standings and provisional title holders.
- Rollover readiness — Check active queues, ready checks, matches, drafts and voice lobbies. Flag unresolved results, pending administrative actions, ticket exceptions and recovery operations. Check database readiness, archive integrity, required Discord permissions, membership availability and the Verified role.
- Wrapped readiness — Show eligible and ineligible counts, historical coverage, available statistics, rating tracking readiness, announcement destination, release status and missing configuration.
- Read-only previews — Explain the existing reset rules. Let administrators look up current and projected overall and role ratings and inspect changes to the rating distribution. Clearly label projections. Preview final title holders, qualification metrics, unavailable or unclaimed categories and archive readiness under the exclusive title rules.
- Done when — Administrators can complete a guided checklist with distinct warnings and blockers. **Production rollover requires deliberate confirmation by an authorized administrator.** Revalidate immediately before calling the existing guarded rollover once. Prevent duplicate execution, log the decision and outcome, then verify archives and new-season tracking. Keep existing authorization, recovery, rating formulas and historical records intact. Never roll over automatically or publish Wrapped automatically.
- Dependencies — Existing season rollover, [seasonal standings and archives](../docs/seasonal-title-administration.md), [Wrapped tracking](../docs/pcl-wrapped.md), membership and operational checks.
- Open decisions — Agree which unresolved conditions block execution, which allow a warning and who verifies each post-rollover check.

#### 70xrightt-staff-audit-01 — Staff Activity & Audit Center
- Status — Confirmed
- Priority — High
- Goal — Extend **Staff Dashboard → Activity → Audit Center** through the existing Activity and Action Log views. Keep administrative inspection private and all navigation inside Components V2 containers.
- Current coverage — `staff_dashboard_analytics.py` shows team activity and an administrator-only log. It pages through `pcl_staff_actions` and selected `ticket_activity` records separately. Reuse its staff, player, module and UTC date filters. Dashboard requests have outcomes. A native event marked “recorded” alone cannot establish success.
- Event coverage — Include overall and individual role ratings, peak ranks, registration changes, verification, administrative self-management, OP.GG approvals and removals, ticket claims, manual and automatic closures, queue actions, cooldowns and penalties. Include match submissions and rollbacks, historical recovery approvals, voice lobby administration, configuration changes, season rollovers, Wrapped publication and withdrawal, and command directory configuration.
- Record details — Show actor or automation, affected player, action, previous and updated values, timestamp, supplied reason, success or failure, ticket or match reference and administrative self-action indicator where recorded and authorized.
- Done when — Administrators can search references, combine staff, player, category, date range, outcome and self-action filters, page through results and inspect details privately. Preserve existing records and permissions. Deny ordinary players access. Label unknown outcomes and historical gaps. Never invent logs or expose credentials, tokens or unnecessary private information.
- Dependencies — Reuse the existing activity, dashboard and feature logs. Correlate requests with source events without counting a single operation twice.
- Open decisions — Identify missing prospective events and agree which reason fields can appear in detail views under existing permissions.

#### 70xrightt-tickets-cutover-01 — Complete Tickety retirement
- Status — Retirement approved. Operational completion pending verification.
- Priority — High
- Goal — Fully replace Tickety with native PCL tickets. The project administrator approved retirement. Production removal remains unverified.
- Operational checklist
  - [ ] Confirm native registration intake, staff verification and administrator self-management.
  - [ ] Confirm five-minute verification closure, private transcript archival before automatic channel deletion, and recovery across restarts and failed operations.
  - [ ] Preserve existing Tickety transcripts and verify staff access and retention. Resolve or migrate every outstanding case.
  - [ ] Confirm rollback readiness and staffing. Switch intake and retire remaining Tickety intake panels.
  - [ ] Verify native ticket operation independently. Only after successful cutover, remove remaining Tickety dependencies and repeat the independent checks.
- Done when — Staff record successful independent intake through closure and recovery, account for every outstanding case and confirm continued access to old transcripts.
- Dependencies — `70xrightt-tickets-pilot-01`, `70xrightt-onboarding-acceptance-01`, `70xrightt-admin-self-acceptance-01` and the [rollback checkpoint](https://github.com/tragiicisbad/League-Team-Builder/tree/rollback/pre-ticket-system-2026-12-13). Additional ticket categories are optional.
- Open decisions — Assign cutover and rollback operators and choose migration or completion in place for each remaining case.

### Medium priority

#### 70xrightt-stats-boards-01 — Interactive Leaderboard Overhaul
- Status — Planned
- Priority — Medium to high • First in the medium group
- Goal — Modernize overall rating and individual Top, Jungle, Mid, ADC and Support boards. Include highest win rate, most wins, most games played, most improved players and current winning streaks.
- Views — Integrate season selection, configurable minimum-game filters, sorting and pagination inside each Components V2 leaderboard container. Show weekly ranking movement and previous-season snapshots only where reliable stored snapshots support them.
- Done when — Rankings use authoritative statistics and consistent active membership requirements. Filters leave official standings, title eligibility and ownership unchanged. Omit or label missing history without reconstructing it. Keep historical records intact.
- Dependencies — Coordinate `season_standings.py`, `membership.py`, the existing Discord boards, seasonal archives and Wrapped tracking. Preserve private recap boundaries.
- Open decisions — Define improvement, default minimums, ties for new views and the weekly snapshot schedule.

#### 70xrightt-queue-substitution-01 — Player Substitution System
- Status — Planned
- Priority — Medium
- Goal — Let staff replace a departing player **before the match begins** from **Staff Dashboard → Queue & Matches** while keeping the rest of the lobby registered.
- Workflow — Select the departure, show eligible waitlisted replacements in queue priority order with role compatibility and relevant rating differences, then request private confirmation with a configurable timeout. Recheck eligibility and roster state before applying the accepted substitution.
- Done when — Authorized changes update team assignments, supported draft or roster state, existing team announcements and temporary voice permissions. Remove obsolete access and audit each substitution. Prevent duplicate participants, incorrect rating attribution and unnecessary resets. Recover safely from declines, expired offers and restarts while preserving valid offers and eligible participants.
- Dependencies — Queue recovery, waitlist eligibility, draft state, match attribution and voice synchronization. Coordinate with `70xrightt-draft-eligibility-01` and `70xrightt-draft-recovery-01`.
- Open decisions — Captain substitutions, draft interruption behavior, replacement rating restrictions, additional ready checks, response timeout and tournament lobby compatibility.

#### 70xrightt-community-stats-01 — Server-Wide Community Statistics Dashboard
- Status — Planned
- Priority — Medium
- Goal — Give verified PCL members a permanent **PCL | Community Statistics** panel with integrated Components V2 filters and an administrator-selected destination supporting existing channels.
- Community and activity — Show verified players, active players, new registrations, completed games, total player appearances and games today, this week and this season.
- Trends and season — Include the most active day and time period, most played roles, average games per participant, average server rating and participation trends. Show the current season, unique participants, completed matches and season-over-season growth where records support it.
- Done when — Background updates edit the managed message in place and recover after restart without duplicate posts or channel spam. Use authoritative aggregates, exclude test matches, separate Mayrams from standard PCL and omit or label gaps. Protect individual privacy and preserve standings and rating calculations.
- Dependencies — Membership, eligible match records, season archives and existing persistent panel recovery.
- Open decisions — Define active-player windows, reporting timezone, refresh interval and minimum reporting groups for privacy.

### Low priority — future consideration

#### 70xrightt-match-explorer-01 — Match History Explorer
- Status — Proposed
- Priority — Low
- Goal — Browse completed PCL matches in a Components V2 card. Show match date, winner, Blue and Red rosters, assigned roles where available and reliable rating changes.
- Done when — Players can filter by player, season or date, page through matches and move between individual games inside the card. Use authoritative match records and approved recovered identities under existing privacy and historical eligibility rules. Omit missing details without guessing. Baseline browsing requires no external Riot API.
- Dependencies — Match and season archives, identity recovery and existing player history navigation.
- Open decisions — Consider `!matches` as an entry point and decide the default season and date range.

#### 70xrightt-tickets-types-01 — Additional specialized ticket categories
- Status — Deferred
- Priority — Low
- Goal — Consider rating reassessment tickets, player reports, moderation appeals, general support and other specialized cases separately from Tickety retirement.
- Done when — Each approved type has defined intake, welcome text, permissions, staff routing, workflow and retention. Split approved types into separate tasks before implementation.
- Dependencies — Native pilot findings, `ticketing.py` and category-specific access planning. No additional category is required to retire Tickety.
- Open decisions — Whether to add any categories, which to prioritize and how to protect sensitive reports and appeals.

## Existing acceptance, investigations and other proposals

Existing baseline on `main` includes the 50/50 priority draw, first-pick versus side choice, snake draft picks (1-2-2-2-1), and draft confirmation. The native ticket baseline includes shared button signup, private channels, persistent controls, claims and closure, OP.GG intake and deduplication, competitive integrity messaging, multi-account review, activity logs, transcript archival, departure cleanup, membership-filtered leaderboards, and preserved rating history. Follow-up entries below cover acceptance or remaining behavior.

### Cross-feature acceptance

#### 70xrightt-admin-self-acceptance-01 — Isolated administrator self-management
- Status — Live acceptance
- Goal — Validate [administrator self-management](../docs/admin-self-management.md) in a test guild with disposable data.
- Done when — Owner, Administrator and Admin can finish their own registration. Revoked roles and non-admin self-actions fail. Confirm private audit, countdown, archive failure and recovery before any live use.

#### 70xrightt-command-directory-acceptance-01 — Discord directory pilot
- Status — Live acceptance
- Goal — Confirm separate-category adoption, reviewed repairs and rollback, explicit channel creation, desktop and mobile rendering, read-only permissions and private access in an isolated guild.
- Done when — Complete the [directory acceptance checks](../docs/command-directory.md) and record compact layout, legacy card migration, private examples, restart, redaction, reclassification and repair results without player data.
- Notes — A Discord Administrator must explicitly confirm setup after deployment.

#### 70xrightt-discord-ui-acceptance-01 — Components V2 Discord acceptance
- Status — Live acceptance
- Goal — Verify an isolated upgrade with desktop and mobile clients.
- Done when — Complete [the checklist](../docs/ui-modernization.md) including repeated reconnects, private permission checks and archival. Record results without player data.
- Notes — Keep real queues and tickets untouched. No rollout during active games.

### Queue operations

#### 70xrightt-voice-lobbies-acceptance-01 — Isolated game voice pilot
- Status — Live acceptance pending. Leave production disabled.
- Goal — Validate balanced and draft games, voice permissions, timers, recovery and empty-only cleanup in an isolated guild.
- Done when — Complete the [voice checklist](../docs/voice-lobbies.md#isolated-discord-acceptance), including staff bypass limitations and website privacy. Record results without player information.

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

### Player onboarding and ratings

#### 70xrightt-onboarding-acceptance-01 — Exercise staff ratings and role recovery
- Status — Live acceptance pending for 70xrightt-onboarding-preview-01, 70xrightt-onboarding-apply-01, 70xrightt-edit-peak-01 and the staff OP.GG override.
- Goal — Verify private previews, adjustments, manual review, editor refresh, sandbox isolation and ticket completion in an isolated guild with a disposable database.
- Done when — Follow the [runbook](../docs/native-tickets.md#staff-ratings-and-verification), including role hierarchy failure, retry after restart, simultaneous staff actions, checklist recovery, private activity, the missing-OP.GG override and an active draft with unchanged eligibility order.
- Notes — Check manual closure as well as the five-minute verification countdown. Master+ deductions, automatic Fill policies and history retrieval remain undecided.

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
- Done when — Verify creation, channel permissions, progressive signup in both orders, private OP.GG form, direct Verify and countdown cancellation on restored tickets, OP.GG deduplication and manual-review routing, claims, staff-only closure, automatic channel deletion after private archival, staff logs, transcripts, departure cleanup, and restart recovery. Exercise transcript and deletion failures across restarts, verify a replacement ticket survives recovery, and test a departing member who rejoins. Include the [return review acceptance checks](../docs/railway-ticket-handoff.md#returning-player-rollout-and-recovery) for eligibility, reassessment, staff checks and interrupted role grants. Record results from the actual pilot configuration.
- Notes — [PR #3](https://github.com/tragiicisbad/League-Team-Builder/pull/3), [PR #4](https://github.com/tragiicisbad/League-Team-Builder/pull/4) and [PR #5](https://github.com/tragiicisbad/League-Team-Builder/pull/5) are merged. Local PostgreSQL 17 smoke checks passed, including the upgrade from the PR #4 schema. Live Discord acceptance remains outstanding. Follow the [native tickets runbook](../docs/native-tickets.md). Keep Tickety available through pilot verification and follow `70xrightt-tickets-cutover-01` for approved retirement.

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
- Status — Pending authorized isolated Discord acceptance.
- Goal — Validate mobile navigation, permissions, recovery, audit and cross-feature controls using fictional operations.
- Done when — Include interaction recovery for 70xrightt-staff-dashboard-fix-01 and the in-place upgrade, mobile layout, Review counts and redaction checks for 70xrightt-staff-dashboard-v2-01. Complete [the dashboard walkthrough](../docs/staff-dashboard-testing.md), record redacted results and obtain separate production approval.
- Notes — The dashboard covers the reporting investigation in 70xrightt-tickets-metrics-01. First response, original registration dates and moderator activity season boundaries lack authoritative timestamps. Agree on prospective measurement before adding them.

### Player profiles, statistics, and progression

#### 70xrightt-stats-season-acceptance-01 — Private Wrapped pilot
- Status — Live acceptance
- Goal — Validate owner-only stories, admin-only synthetic preview and manual release on Discord desktop and mobile.
- Done when — Complete the [isolated checks](../docs/pcl-wrapped.md), including prior releases, withdrawal, redeployment, permission changes, attachment privacy and coverage checks before an authorized rollover.
- Notes — No automatic release or historical backfill. Production rollout, rollover and announcement need separate authorization.

#### 70xrightt-seasonal-titles-acceptance-01 — Verify seasonal standings and archives
- Status — Isolated desktop and mobile acceptance pending.
- Goal — Compare official GP across winrates, profiles, titles and private player audit. Check incomplete membership, peak streak rollback, rollover, archive integrity, publication permissions and dashboard integration.
- Done when — Complete the [isolated walkthrough](../docs/seasonal-title-administration.md#acceptance-in-an-isolated-guild). Deployment, live rollover, ceremony publication and legacy data cleanup require separate approval.

#### 70xrightt-stats-history-acceptance-01 — Validate private recovery and provisional relationships
- Status — Isolated Discord acceptance pending.
- Goal — Exercise staff DMs, Quick Review, solo self-confirmation, exclusions, private player selection, staged corrections, batch confirmation, revocation, rollover and provisional navigation with fictional data.
- Done when — Complete the [recovery walkthrough](../docs/historical-identity-recovery.md#desktop-and-mobile-acceptance) on desktop and mobile. Production audit and approval remain separate.

#### 70xrightt-stats-relationships-acceptance-01 — Verify Synergy & Rivals in Discord
- Status — Isolated desktop and mobile acceptance pending for 70xrightt-stats-relationships-01.
- Goal — Verify [five integrated profile destinations](../docs/player-analytics.md#desktop-and-mobile-acceptance) for 70xrightt-profile-v2-01, all relationship views, filters, low samples, historical exclusions, membership and public-link changes.
- Done when — Complete the [relationship walkthrough](../docs/player-relationships.md#desktop-and-mobile-acceptance) using fictional history.

#### 70xrightt-opgg-setup-acceptance-01 — Verify setup recovery in an isolated guild
- Status — Live acceptance pending for 70xrightt-opgg-setup-fix-01.
- Goal — Verify private diagnostics, partial setup recovery and member access in Discord with a disposable database.
- Done when — Complete the [isolated walkthrough](../docs/opgg-submissions.md#isolated-acceptance-walkthrough), including denied access, closed DMs, restart and repeated setup. Record sanitized evidence for any remaining live blocker.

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
