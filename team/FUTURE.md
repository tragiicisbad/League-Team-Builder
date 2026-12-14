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

Existing baseline on `main` includes the 50/50 priority draw, first-pick versus side choice, alternating draft picks, and draft confirmation. The native ticket baseline includes shared button signup, private channels, persistent controls, claims and closure, OP.GG intake and deduplication, competitive integrity messaging, multi-account review, activity logs, transcript archival, departure cleanup, membership-filtered leaderboards, and preserved rating history. Follow-up entries below cover acceptance or remaining behavior.

### Captains Draft

#### 70xrightt-captains-03 — Select the two lowest-rated captains
- Status — Confirmed, authorized for development and unclaimed. High priority.
- Goal — In Captains Draft only, select the two eligible players with the lowest **overall PCL ratings**, replacing closely matched pair selection. Randomize equal-rating order once per draft and keep that order fixed.
- Done when — Missing or invalid queued ratings pause selection and flag staff, who can correct the rating and retry. Before the priority draw, staff can excuse a captain; the next lowest eligible player is promoted using the fixed order. Excused players remain draftable and cannot be promoted again in that draft. The 50/50 draw, first-pick versus side selection, alternating picks, role assignment, and match confirmation still work.
- Notes — [PR #1](https://github.com/tragiicisbad/League-Team-Builder/pull/1) and [PR #2](https://github.com/tragiicisbad/League-Team-Builder/pull/2) are merged. Expected files are `bot.py` and `tests/test_captains.py`. A local `70xrightt-captains-03.patch` against `167d7e338a2dbc789880c527b98b2096840e326d` was reported checked against the original source with eight focused tests passing. An earlier claim publication reportedly received HTTP 403. Reconcile the patch with current `main` and publish the claim before editing or applying it. Patch verification and test results are local reports.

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

#### 70xrightt-onboarding-peak-01 — Staff peak-rank calculator
- Status — Confirmed requirement. High priority.
- Goal — Staff select one qualifying peak from ranked Solo/Duo in the previous 12 months. Use existing PCL conversions to assign the peak to primary, two divisions lower to secondary, and four divisions lower to the other three roles, including the avoided role.
- Done when — The calculator returns all five ratings, crosses rank boundaries correctly, floors ordinary ratings at Iron IV, and keeps every rating for Master+ peaks at or above Master 0–200 LP. Master+ brackets are 0–200, then 201–400, 401–600, 601–800, 801–1000 and continuing in 200 LP increments.
- Notes — Reuse role mappings and rating conversion in `bot.py` and `database.py`. Decide Master+ deduction increments, `Fill` handling, and conflicting preferred and avoided roles before computing those cases. Staff-confirmed evidence can be used without automated history retrieval.

#### 70xrightt-onboarding-preview-01 — Show a staff rating preview
- Status — Confirmed requirement. High priority.
- Goal — Show the Discord player, submitted OP.GG profile, selected peak, primary, secondary and avoided preferences, and all five proposed ratings before writing anything.
- Done when — Staff can set or change the peak and stage individual adjustments. The preview is bound to current account evidence and preferences. Keep `!edit` available and expose **Apply & Verify** once its workflow is ready.
- Notes — Depends on `70xrightt-onboarding-peak-01`; coordinate the **Set Peak Rank**, **Edit Ratings**, and **Change Peak** flow with `ticketing.py`, `ticket_intake.py` and `EditRatingsView` in `bot.py`.

#### 70xrightt-onboarding-apply-01 — Apply and verify in one staff action
- Status — Confirmed requirement. High priority.
- Goal — Let authorized moderators apply five approved ratings and assign Verified from the preview using shared verification behavior.
- Done when — A stale preview cannot apply. Concurrent and repeated clicks cannot duplicate writes or verification. Partial Discord or database failure can be retried safely, established ratings and season gains are protected, historical records are preserved, and the checklist and staff log reflect the true result.
- Notes — Depends on the calculator and preview. Coordinate `bot.py`, `database.py`, ticket intake and activity logs. Confirm the staff approval rules for overwriting established ratings.

#### 70xrightt-onboarding-history-01 — Validate rolling 12-month ranked peak sources
- Status — Technical investigation. High priority.
- Goal — Find a reliable, permitted source for the highest Solo/Duo rank and historical Master+ LP reached within the previous 12 months.
- Done when — Document Riot, OP.GG and other provider coverage, date accuracy, Master+ LP, quotas, costs, permissions and reliability. Distinguish a current rank, a seasonal peak, and an actual rolling 12-month peak. If evidence is insufficient, document manual proof and any proposed fallback for approval.
- Notes — `riot_integration.py` resolves Riot IDs and supports tournament results; current `opgg_profiles.py` validates submitted URLs locally. Neither establishes a qualifying historical peak. Verify provider permissions before integration and obtain approval before changing the metric.

#### 70xrightt-onboarding-auto-01 — Verify eligible players automatically
- Status — Confirmed long-term objective. High priority after prerequisites.
- Goal — When reliable evidence and all eligibility conditions are met, calculate and apply the ratings and assign Verified without staff entry.
- Done when — Multiple distinct accounts, unranked players, Flex-only history, missing Solo/Duo history, and unreliable evidence always route to manual review. The single highest-rated account policy and competitive integrity warning remain visible. Automatic actions share the guarded apply workflow.
- Notes — Depends on validated rolling-year history, calculator, preview and safe application. Decide the exact evidence and eligibility gates, including any ownership proof requirement.

#### 70xrightt-onboarding-close-01 — Complete verification tickets after success
- Status — Planned. High priority.
- Goal — After verified success, show the assigned ratings, update the checklist, confirm verification to the player, archive the transcript, and record staff activity before completing closure.
- Done when — Successful verification produces one confirmation and one archival/closure outcome; partial failures leave the ticket recoverable. Existing manual closure and departure cleanup remain available.
- Notes — Depends on reliable completion from `70xrightt-onboarding-apply-01`; reuse `ticketing.py` and `ticket_activity.py`. Decide automatic closure delay, transcript retention duration, and closed-channel retention.

#### 70xrightt-onboarding-return-01 — Decide returning-player verification policy
- Status — Decision required. Medium priority.
- Goal — Recognize returning Discord members while preserving lane and overall ratings, season statistics, matches, and registration details.
- Done when — The team selects automatic verification and eligibility restoration, mandatory reverification, or one-click staff approval, with explicit behavior for existing ratings, ticket history and Discord roles.
- Notes — `membership.py` already restores active-list eligibility after confirming membership. It does not assign Verified. Evaluate whether that eligibility behavior should change under the approved policy.

### Native tickets and operational acceptance

#### 70xrightt-tickets-pilot-01 — Run isolated native ticket acceptance
- Status — Implemented on `main`, live acceptance pending. High priority.
- Goal — Prove the merged workflow with an isolated Discord guild and PostgreSQL database before a production cutover.
- Done when — Verify creation, channel permissions, button signup, OP.GG deduplication and manual-review routing, claims and closure, staff logs, transcripts, departure cleanup, and restart recovery. Exercise a transcript failure and a departing member who rejoins during recovery. Record results from the actual pilot configuration.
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

#### 70xrightt-tickets-lifecycle-01 — Add staff lifecycle controls
- Status — Proposed.
- Goal — Allow authorized staff to reopen or rename tickets, unclaim or reassign them, and record a closure reason.
- Done when — Approved controls retain history, enforce ownership and permissions, and record the correct actor and reason in activity logs. Reopening respects archival state and duplicate-ticket limits.
- Notes — Claim and confirmed close already exist. Review `ticketing.py` and `ticket_activity.py`. Decide which staff may reopen, rename, or override an assignment.

#### 70xrightt-tickets-access-01 — Add participant controls and category-specific access
- Status — Proposed.
- Goal — Let staff add or remove approved participants and route ticket types to the appropriate staff roles.
- Done when — Discord channel and action permissions match the recorded participants and category, changes are audited, and unauthorized members cannot read a ticket or its transcript.
- Notes — Depends on approved ticket types for category-specific rules. Confirm participant transcript access and who may grant it. Review `ticketing.py` and archive access checks.

#### 70xrightt-tickets-reminders-01 — Configure inactivity reminders and closure
- Status — Proposed.
- Goal — Notify players or staff of inactive tickets and close eligible inactive tickets after a configurable delay.
- Done when — Reminders and scheduling survive restarts, avoid duplicate notices, and use existing recoverable archival before closing. Pending manual reviews are handled under an explicit exception rule.
- Notes — Coordinate with the successful-verification closure task `70xrightt-onboarding-close-01`. Decide delays, notification audience, and which categories are exempt.

#### 70xrightt-tickets-admin-01 — Manage ticket settings in Discord
- Status — Proposed.
- Goal — Let authorized administrators manage panels, categories, support roles, activity destinations, transcript destinations, welcome messages, and approved reminder and closure settings where practical.
- Done when — Configuration is validated, permission-checked and auditable. Administrators can see current settings, and invalid destinations cannot expose activity or transcripts.
- Notes — `!ticketpanel publish` and `disable` already exist; settings come from `.env.example` variables. Decide which settings remain environment-managed and when Discord changes take effect.

#### 70xrightt-tickets-metrics-01 — Explore moderator activity reporting
- Status — Proposed investigation.
- Goal — Assess a staff dashboard or command for claims, completions, first response and resolution times, pending verifications, manual reviews, and per-moderator activity.
- Done when — Define measures and privacy rules, identify which events already support them, and specify any missing timestamps or events before proposing a dashboard.
- Notes — Review `ticket_activity.py`, ticket events and closure records. Decide who can see individual statistics and how reassignments affect attribution.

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

#### 70xrightt-stats-profile-01 — Add season and recent activity to player profiles
- Status — Proposed.
- Goal — Extend `!profile` with a season summary and recent-match navigation using existing records. Keep current rank, overall, lane ratings, role preferences, record, and streak displays.
- Done when — Readers can see approved season wins, losses, win rate and rating gain, and reach recent matches from a profile. Missing or opted-out data is handled clearly where public views apply.
- Notes — Review `bot.py`, `database.py` and website consent. Rating trends belong to `70xrightt-stats-progression-01`. Decide what is visible in Discord versus the website.

#### 70xrightt-stats-roles-01 — Add role-specific player statistics
- Status — Proposed.
- Goal — Show games, wins, losses, win rate, most-played roles, and available rating changes by assigned role.
- Done when — Role assignments and outcomes aggregate correctly for the selected season and queue, with reliable identity matching and a clear treatment of older records.
- Notes — Review match and season data in `database.py`; role ratings already exist independently of per-role records. Decide season filters and what to display when per-player rating deltas cannot be reconstructed.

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

#### 70xrightt-stats-history-01 — Extend match history with filters and detail
- Status — Proposed.
- Goal — Extend existing recent-match and player-history views with season/queue filters and supported rating-change details. Keep existing teams, assigned roles, results and dates.
- Done when — Users can browse or filter match records and distinguish team-level rating changes from verified individual deltas, including archived seasons where available.
- Notes — Review `!history`, `send_player_match_history`, and current and seasonal records in `database.py`. Decide how to surface legacy records and respect website consent.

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
