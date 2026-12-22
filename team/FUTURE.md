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

#### 70xrightt-match-result-vote-acceptance-01 — Player result confirmation acceptance
- Status — Live acceptance after implementation merges
- Goal — Verify that seven distinct match participants can record a result without staff, without affecting independent predictions.
- Done when — Complete the [isolated Discord checks](../docs/match-result-voting.md#isolated-discord-acceptance), including restart and simultaneous games, existing staff override, and expected PCL Coin settlement. Record the deployed revision and owner acceptance separately.

#### 70xrightt-pcl-live-acceptance-01 — PCL Live rollout
- Status — Planned
- Goal — Verify independent opt-ins, Twitch playback, two live perspectives, Discord warnings and offline cleanup per PCL_LIVE.md.
- Done when — Staging evidence, production deployment and live behavior separately verified. Coordinate any match-card work with the predictions owner. VODs, multiview, broadcaster priority and Riot telemetry remain future proposals.

#### 70xrightt-return-verify-live-01 — Returning player Discord acceptance
- Status — Live acceptance after review and integration
- Goal — Confirm the running Railway revision separately from GitHub. Follow the [return runbook](../docs/railway-ticket-handoff.md#returning-player-rollout-and-recovery).
- Done when — A human confirms direct Approve and Deny on old and new tickets without forms, staff-only decisions, saved data, rating edits, rank and primary queue roles plus Verified, permission failure and restart recovery, private logs, cancellation, archive before deletion and unchanged new signup. Exercise failures in isolation only.

#### 70xrightt-rematch-acceptance-01 — Instant rematch staging acceptance
- Status — Live acceptance after implementation merges
- Goal — Validate PCL-1a79810d in an isolated Discord guild with eligible accounts.
- Done when — Complete the [acceptance checklist](../docs/rematches.md#isolated-discord-acceptance) including parallel signups, series totals, restart, voice, settlement and rollback. Record deployment and acceptance evidence separately.

#### 70xrightt-missingopgg-acceptance-01 — Saved OP.GG publication
- Status — Live acceptance after implementation merges
- Goal — Verify saved ticket publication without separate consent, skipped unreviewed evidence and tracker refresh after approved deployment.
- Done when — Complete the [isolated walkthrough](../docs/opgg-management.md#isolated-saved-link-acceptance) and record deployment and Discord evidence without player data.

#### 70xrightt-proposed-changes-acceptance-01 — Proposed Changes live checks
- Status — Live acceptance after implementation merges
- Goal — Verify the shared voting panel and staff Results in an isolated guild.
- Done when — [Suggestion checks](../docs/suggestions.md) confirm private ballots, one alert per result, shared review dismissal and restoration, recovery and outcome-only Dev Hour announcements.

The projects below are in delivery order within each priority group. Claim a project separately before starting work. See the [owner acceptance record](CHANGELOG.md#owner-acceptance-2026-12-15) for signed-off features. Existing matchmaking, rating calculations, historical statistics and private Wrapped progression tracking stay in place.

### High priority — next projects

#### 70xrightt-tickets-cutover-01 — Complete Tickety retirement
- Status — Native ticket functionality accepted. Operational cutover remains open.
- Priority — High
- Goal — Fully replace Tickety with native PCL tickets. The owner approved retirement. Staff still need to account for open cases and transcript retention before closing the cutover.
- Operational checklist
  - [ ] Confirm native registration intake, staff verification and administrator self-management.
  - [ ] Confirm five-minute verification closure, private transcript archival before automatic channel deletion, and recovery across restarts and failed operations.
  - [ ] Preserve existing Tickety transcripts and verify staff access and retention. Resolve or migrate every outstanding case.
  - [ ] Confirm rollback readiness and staffing. Switch intake and retire remaining Tickety intake panels.
  - [ ] Verify native ticket operation independently. Only after successful cutover, remove remaining Tickety dependencies and repeat the independent checks.
- Done when — Staff record successful independent intake through closure and recovery, account for every outstanding case and confirm continued access to old transcripts.
- Dependencies — [Owner sign-off recorded](CHANGELOG.md#owner-acceptance-2026-12-15). Preserve the [rollback checkpoint](https://github.com/tragiicisbad/League-Team-Builder/tree/rollback/pre-ticket-system-2026-12-13). Additional ticket categories are optional.
- Open decisions — Assign cutover and rollback operators and choose migration or completion in place for each remaining case.

### Medium priority


#### 70xrightt-stats-boards-01-history — Leaderboard history and additional views
- Status — Planned follow-up to 70xrightt-stats-boards-01
- Goal — Add season selection, reliable previous-season snapshots, weekly changes, most improved and current win streaks. Agree on improvement, tie rules and snapshot timing first.
- Done when — Use authoritative stored history only. Preserve membership, privacy, official standings and title eligibility. Label or omit unavailable data.

#### 70xrightt-queue-substitution-01 — Player Substitution System
- Status — Planned
- Priority — Medium
- Goal — Let staff replace a departing player **before the match begins** from **Staff Dashboard → Queue & Matches** while keeping the rest of the lobby registered.
- Workflow — Select the departure, show eligible waitlisted replacements in queue priority order with role compatibility and relevant rating differences, then request private confirmation with a configurable timeout. Recheck eligibility and roster state before applying the accepted substitution.
- Done when — Authorized changes update team assignments, supported draft or roster state, existing team announcements and temporary voice permissions. Remove obsolete access and audit each substitution. Prevent duplicate participants, incorrect rating attribution and unnecessary resets. Recover safely from declines, expired offers and restarts while preserving valid offers and eligible participants.
- Dependencies — Queue recovery, waitlist eligibility, draft state, match attribution and voice synchronization. Coordinate with `70xrightt-draft-eligibility-01` and `70xrightt-draft-recovery-01`.
- Open decisions — Captain substitutions, draft interruption behavior, replacement rating restrictions, additional ready checks, response timeout and tournament lobby compatibility.

#### cxal-dev-hour-acceptance-01 — Dev Hour isolated Discord acceptance
- Status — Live acceptance
- Goal — Validate PCL-5249b52a with an isolated guild and database before production activation.
- Done when — [Dev Hour acceptance checks](../docs/dev-hour.md#isolated-acceptance) pass for private preview, approval, opt-in alerts, restarts and final poll decisions.

#### 70xrightt-community-stats-acceptance-01 — Community Statistics
- Status — Live acceptance
- Goal — Validate private exploration and prospective activation in an isolated Discord guild before rollout.
- Done when — [Community dashboard checks](../docs/community-statistics.md#isolated-discord-acceptance) pass for permissions, lifecycle, chart attachments and delivery recovery.
- Notes — See DevHub 70xrightt-community-stats-01. No production rollover for testing.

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

## Investigations, policy and other proposals

Existing baseline on `main` includes the 50/50 priority draw, first-pick versus side choice, snake draft picks (1-2-2-2-1), and draft confirmation. The native ticket baseline includes shared button signup, private channels, persistent controls, claims and closure, OP.GG intake and deduplication, competitive integrity messaging, multi-account review, activity logs, transcript archival, departure cleanup, membership-filtered leaderboards, and preserved rating history. Follow-up entries below cover remaining work.

### Queue operations

#### cxal-game-numbers-acceptance-01 — Verify permanent numbering
- Status — Planned
- Goal — Verify fresh, simultaneous and promoted queues against PostgreSQL and Discord.
- Done when — Confirm both game numbers on signup, draft, room pairs and result cards. Restart and repost, then finish one game and check the next signup receives a fresh number.
- Notes — PCL-10c6a52f. Use isolated testing. Leave historical records unchanged.

#### cxal-two-games-acceptance-01 — Verify two games in Discord
- Status — Planned
- Goal — Verify both result orders and four separate voice rooms on a dedicated test server.
- Done when — Run docs/two-games.md with two rosters, complete each game first in turn, retry stale actions, restart, cancel one match and check independent ratings, history and recall. Verify the deployment separately.
- Notes — PCL-3c7581d7. Run the PostgreSQL lifecycle check in an isolated schema. Coordinate captain auction result hooks with cxal-auction-01.

#### cxal-voice-spectators-acceptance-01 — Talk and watch both team streams in Discord
- Status — Live acceptance
- Goal — Verify spectator access in an isolated balanced match and Captains Draft after deployment.
- Done when — Members with and without Verified can speak and watch streams in either room. Spectators cannot post, broadcast or use soundboards. Players cannot join the other side. Confirm repair, swap and empty-room cleanup, including a spectator denied General.
- Notes — PCL-75191f30. Follow docs/voice-lobbies.md. Verify staff log and website privacy.

#### 70xrightt-queue-panel-acceptance-01 — Verify signup delivery and worker ownership
- Status — Live acceptance pending deployment
- Goal — Confirm a single bot gateway, durable registration and agreement between the signup and JOIN receipts.
- Done when — Follow the [rollout checks](../docs/queue-recovery.md#railway-rollout-and-rollback). Exercise stale or deleted Discord posts in staging and confirm one ready generation across all queue modes.
- Notes — Check the bot service, session-compatible PostgreSQL and prior deployment shutdown. Avoid active-game restarts.

#### 70xrightt-queue-stability-acceptance-01 — Verify queue and draft recovery
- Status — Live acceptance pending deployment
- Goal — Confirm Game #3 incident conditions and test the Staff Dashboard recovery controls in isolation.
- Done when — Verify one current ready panel, disabled older posts, acknowledged captain edits and exactly one match after simultaneous confirmations. Follow the [queue walkthrough](../docs/queue-recovery.md).
- Notes — Check Railway bot logs and worker overlap around 2026-12-16 21:57 UTC. Preserve the paused rematch branch. No active-game restarts.

#### 70xrightt-queue-recovery-acceptance-01 — Verify production ready penalties
- Status — Production activation requested 2026-12-19. Live acceptance pending.
- Done when — Staff confirm the enabled policy via private `!queuestatus @member`, verify private activity routing and check the first eligible miss. See the [queue walkthrough](../docs/queue-recovery.md).

### Captains Draft

#### cxal-auction-acceptance-01 — Verify captain bidding in live Discord
- Status — Live acceptance
- Goal — Check [auction behavior](../docs/captain-auction.md) on the PCL bot, including balance, shared game isolation and leader notifications.
- Done when — Staff verify the auction after ready check, check awards and winning charges against both games, and record balance feedback. Keep legacy coins, betting and leaderboard off.

#### cxal-draft-ready-acceptance-01 - Restart during Captains Draft
- Status - Live acceptance
- Goal - Keep one draft and one match through a bot restart.
- Done when - In an isolated guild, ready ten players, restart mid-pick, during role assignment and after one confirmation. Reopen private menus. Verify the same post resumes with no extra check, one match starts and a changed roster requires fresh consent.
- Notes - Check Railway restart timestamps against the reported incident. Deployment unverified.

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

### Native tickets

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

## Ticket verification follow-up

#### 70xrightt-rollover-acceptance-01 — Verify archive compatibility and receipt state
- Status — Live acceptance
- Goal — Confirm the original exception and transaction state with authorized read-only Railway access.
- Done when — Compare logs and archive metadata with the ending season, verify the additive migration and private Archives access, then check one receipt after the owner performs the authorized transition.
- Notes — [Recovery checks](../docs/season-management.md#archive-upgrade-and-interrupted-confirmation). Never submit a live rollover as a test.

#### 70xrightt-rating-sync-acceptance-01 — Confirm private recovery
- Status — Awaiting production access and Discord verification.
- Before recovery — Run the [private Masters+ audit](../docs/season-management.md#masters-role-audit) in the configured service. Check historical evidence privately and reconcile affected accounts. No live access during 70xrightt-masters-role-01.
- Goal — Follow [rating sync recovery](../docs/season-management.md#unfinished-rating-writes) with an authorized administrator. Keep individual details private.
- Done when — Confirm the specific operation, check the audit outcome and verify zero rating blockers with a fresh readiness check. Do not initiate rollover.

#### cxal-ticket-peak-acceptance-01 — Check Master+ peak autofill in Discord
- Goal — After deployment, run `!testsignup master` in isolation and check the [staff preview](../docs/native-tickets.md).
- Done when — Confirm five proposed ratings and review gating. Check Master 200 and 201 LP, adjustment and cancellation with fictional data only.

#### 70xrightt-voice-time-acceptance-01 — Verify community voice hours and private Wrapped
- Status — Pending review and Discord acceptance.
- Goal — Notify members about private counters before rollout. Follow [voice acceptance](../docs/community-statistics.md#voice-time) in isolation.
- Done when — Confirm ordinary voice, AFK, moves, reconnects and rollover, aggregate-only panel and requester-only Wrapped. Never trigger a production rollover for testing.

#### cxal-captain-mmr-acceptance-01 — Confirm captain standings after rollout
- Owner — @cxal-dev
- Goal — Verify scoreboard parity, replay of reviewed drafts, membership and sharing guards, and result correction in isolation.
- Done when — Staff check deployment separately and compare confirmed draft counts with all captain surfaces. Review any additional games played before deployment.

#### 70xrightt-web-hero-acceptance-01 — Opera GX desktop overlay check
- Status — Live acceptance
- Goal — Verify the animated homepage in desktop Opera GX with Video Popout and Video Skip enabled.
- Done when — Hover the top edge and click Home and Leaderboard repeatedly at wide and narrow widths. Confirm no video toolbar covers the links, motion resumes after navigation and reduced motion shows still artwork.
- Notes — Headless checks cover Opera GX playback and link clicks. Browser chrome needs a desktop check after deployment.

#### cxal-coin-predictions-acceptance-01 — Validate PCL Coin predictions
- Status — Planned · PCL-87b7d95b
- Goal — Verify the new guild wallet views and matched predictions in staging.
- Done when — Follow docs/coin-predictions.md with two simultaneous games, a rematch, restart, reversal and rejected picks.
- Notes — Preserve disabled legacy betting and the independent captain auction.
