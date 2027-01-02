# Changelog

Add the newest entry first. Edit mistakes or remove duplicate entries. If a change is reverted, add a new entry explaining what was undone so others know the current behavior.

```md
## YYYY-MM-DD — task-id — Short title
- By — @username • PR or commit if available
- Changed — What users or developers can now do
- Public — One player-facing sentence per line, or skip for internal or disabled features. Without this line the title is announced.
- Verified — Checks run and results, including anything untested
- Follow-up — Future task ID or none
```

## 2027-01-02 — cxal-team-opgg-01 — Open both teams in OP.GG Multi-Search
- By — @cxal-dev
- Public — skip
- Changed — Link each final side on the Open Queue and Captains Draft Match Ready card in lane order. Use approved public Riot IDs and show the count on partial searches. Rebuild the links after swaps.
- Verified — 1,347 offline tests passed. Checked 2,048 profile combinations, simultaneous games, swaps, restart recovery, voice updates and 24 link checks at six widths.
- Follow-up — Confirm the links in Discord on naturally formed teams.

## 2027-01-02 — cxal-draft-names-01 — Use Discord usernames in the snake draft
- By — @cxal-dev · PR #274
- Public — skip
- Changed — Show Discord account usernames from the first pick through role confirmation on the board, in private menus and in the captain web room. Preserve native turn notifications and earlier signup, bidding and vote screens.
- Verified — 1,340 repository tests passed. Checked duplicate nicknames, cache misses, restart, long handles, paired picks and four browser widths with synthetic players.
- Follow-up — Confirm native Discord rendering in a future natural draft.

## 2026-12-28 — cxal-queue-gap-01 — Review an Open Queue lane gap from the signup
- By — @cxal-dev
- Public — skip
- Changed — Admins can open a private one-game review in #queues. Confirmation uses the existing audit and ready check. Matchmaking, volunteer consent, substitutions and Captains Draft are unchanged.
- Verified — 1,336 offline tests and three local PostgreSQL suites passed. Simulated a concurrent approval, changed lineup, volunteer acceptance and nine-player restart. Live Discord interaction untested.
- Follow-up — Verify the button when an eligible Open Queue signup naturally occurs.

## 2026-12-28 — cxal-result-help-01 — Show winner correction instructions in Game Operations
- By — @cxal-dev
- Public — skip
- Changed — List !fixresult with the Admin marker in the staff directory. Show both sides in Usage Examples. Command permissions and scoring are unchanged.
- Verified — 1,324 offline tests and two local PostgreSQL suites passed. A simulated upgrade edited only the Game Operations card and kept all four message IDs. Live Discord display unverified.
- Follow-up — none

## 2026-12-28 — cxal-result-fix-01 — Correct the latest settled winner
- By — @cxal-dev
- Public — skip
- Changed — Admins can reply to the latest eligible result with !fixresult and privately confirm a correction. Recheck records and both slots before saving. Keep the signup and waitlist in place.
- Verified — 1,323 offline tests and six local PostgreSQL suites passed, including old and new receipts, rejection and transaction rollback. Live Discord confirmation untested.
- Follow-up — none

## 2026-12-28 — cxal-draft-records-01 — Private match and draft tracking
- By — @cxal-dev
- Public — skip
- Changed — Record observed captain decisions, automatic picks, pre-match roles and ratings, swaps and results in the existing match transaction. Preserve archive evidence and unknowns. Keep draft rules intact and optional Riot measurements off.
- Verified — 1,291 offline Python tests, 11 PostgreSQL suites and 5 web scripts passed locally. No hosted staging or live acceptance was performed.
- Follow-up — Check the first eligible completed draft privately. Suspend season rollover on any older writer. Keep Draft Replay separate.

## 2026-12-27 — cxal-draft-balance-01 — Shorter Open Queue vote
- By — @cxal-dev
- Public — You have 30 seconds to vote on Open Queue. See how many players have voted above the lineups. Admins can switch to the proposed teams or skip the vote and keep Captains Draft.
- Changed — Show participation without identifying voters. Keep the six-Yes threshold and captain or staff confirmation for player votes. Limit one-click overrides to admins and preserve the original draw on Skip.
- Verified — 1,180 offline tests passed. The timer closed at 30.015 seconds in a separate simulation. Live Discord and PostgreSQL acceptance remain open.
- Follow-up — cxal-draft-balance-live-01

## 2026-12-27 — 70xrightt-stats-boards-01-history-weekly — Weekly leaderboard movement
- By — @cxal-dev · Claim #258
- Public — In #leaderboard, choose Browse Leaderboard → Current → Overall → Weekly movement to see your rank and rating changes since Monday. The first comparison needs a Monday snapshot.
- Changed — Compare the same minimum at both times using a Monday Eastern snapshot. Show green up and red down arrows with direction labels, a blue dot for held rank and separate states for new players and missing history. Preserve scoring, public standings and season archives.
- Verified — 1,168 Python tests, 13 isolated PostgreSQL 16.2 scenarios and 288 simulated preview layouts passed on the release candidate. No live game used.
- Follow-up — Verify the private view, custom arrows and first Monday observation in Discord. See docs/weekly-standings.md.

## 2026-12-27 — cxal-open-rescue-01 — Open Queue emergency fills
- By — @cxal-dev · Claim #265
- Public — When Open Queue gets stuck, check the top of the signup in #queues to see who can fill. Review your role privately before volunteering. There is only one normal ready check.
- Changed — Show compatible volunteers and multi-role progress. Admins can review the smallest working lane exception for the current ten in Queue Diagnostics. Everyone sees approved matchups before confirming. Saved roles, scoring and other queues are unchanged.
- Verified — 1,201 Python tests and 14 isolated PostgreSQL checks passed. Used synthetic Discord interactions only.
- Follow-up — Verify the mobile signup, private offer and one-game admin approval in a separate Discord guild. See docs/staff-dashboard.md.

## 2026-12-27 — 70xrightt-nato-vote-01 — Fixed voice vote controls
- By — @70xrightt
- Public — Use !mutenato in Nato’s voice channel. Five Verified Yes votes in 60 seconds trigger a three-minute mute. Neither Nato nor Travo can cancel their own vote or mute.
- Changed — Independent polls, recovery, cooldowns and statistics. Other staff retain Stop and the matching stop command.
- Verified — 12 isolated voice tests passed with simulated dependencies. Full CI and live voice acceptance pending.

## 2026-12-27 — 70xrightt-queue-substitution-01-captains — Staff restart before Captains match creation
- By — @cxal-dev · Claim #260
- Changed — Staff can record a departure and restart from a fresh ready check. Preserve the other nine and waitlist priority. Discard abandoned bids, picks, roles and confirmations. Match creation closes the control.
- Public — If you have to leave during Captains Draft, contact staff. Once a replacement joins, all ten ready up and draft again from the beginning.
- Verified — 1,135 offline tests passed against the format vote release, including 100 focused checks. Four additional pick-history simulations passed. No live Discord or PostgreSQL acceptance.
- Follow-up — 70xrightt-queue-substitution-01 for staging. Keep post-creation remakes separate.

## 2026-12-26 — cxal-draft-balance-01 — Pre-draft Discord format vote
- By — @cxal-dev · Claim #257
- Changed — Compare the projected gap with an eligible Open Queue lineup before priority is revealed. The current game changes only after six Yes votes and explicit captain or staff confirmation. Preserve the Captains waitlist and any other game.
- Public — Before first pick, a large projected gap can trigger a private ballot for the ten ready players. Compare both Open Queue teams and roles. A tie keeps Captains Draft.
- Verified — 1,104 offline tests passed, including 21 projection and format vote tests, 23 Open Queue substitution tests and 25 command directory tests. Live acceptance pending.
- Follow-up — cxal-draft-balance-live-01

## 2026-12-26 - 70xrightt-queue-substitution-01 - Pre-match Open Queue substitutions
- By - @cxal-dev
- Changed - Staff can compare lane gaps and rating changes in waitlist order. Earlier players with warnings remain available alongside the first in-range option. A confirmed exception applies only to that lineup. An off-role assignment needs separate player consent.
- Public - Open Queue substitute invites show your projected matchup and any warning. You can decline to keep your place or volunteer for a specific missing role when offered.
- Verified - 1,074 offline tests including 23 substitution tests, 200 simulated lineups and eight Discord preview states at two widths. No live Discord or PostgreSQL validation.
- Follow-up - Review substitution policy for active drafts, captains and finalized rosters separately. Verify permissions, private delivery, recovery and audit on staging.

## 2026-12-26 — 70xrightt-tickets-cutover-01-archive — Protect multipart signup archives
- By — @cxal-dev
- Changed — Record archive message and attachment references with the original checkpoint. Retain the source on incomplete evidence, recheck every part on retry and report a failed departure check privately. No legacy intake or case migration changes.
- Public — The bot keeps a departed member's signup channel when it cannot verify the complete archived transcript.
- Verified — All 1,024 Python tests passed, including nine archive regressions. Disposable PostgreSQL 16.2 checks passed for new and upgraded tables, recovery and transaction rollback. Discord interactions were simulated.
- Follow-up — 70xrightt-tickets-cutover-01 remains pending staff checks, including live Discord acceptance. Keep Tickety operational.

## 2026-12-26 — cxal-coin-predictions-acceptance-01 — Private PCL Coin receipts
- By — @cxal-dev • PCL-87b7d95b • Claim #249
- Changed — Explain how much each player risks if only one team gets picks and warn that a late opposing pick can put the full amount at risk. Show refunds, total back and net changes privately. Distinguish a one-coin win from a void. Settlement and auction rules are unchanged.
- Public — Review your potential win, loss and refund before confirming, then choose My coins for your private receipt.
- Verified — All 1,026 tests passed with local asyncio and in-process HTTP adapters, including 21 coin tests and 25 command checks. Independent payout checks matched 16,464 previews and 32,928 settled receipts. Live Discord acceptance is pending.
- Follow-up — cxal-coin-predictions-live-01

## 2026-12-26 — 70xrightt-stats-boards-01-history — Season history and leaderboard filters
- By — @cxal-dev
- Changed — Verified members can browse one finalized Season 1 archive, positive net lane points on Overall and active current streaks by role or Overall. Break ties by games, rating, then player ID. No changes to scoring, public posts, website controls or titles.
- Public — Open Browse Leaderboard in #leaderboard to revisit Season 1, see active win streaks by role or sort Overall by net lane points.
- Verified — 1,015 Python tests including 15 new regressions, 900 Discord component combinations and both website frontend and live-page Node checks passed offline.
- Follow-up — Check the private menus, rank lookup and archive against a Verified account in Discord. Weekly snapshots remain separate under 70xrightt-stats-boards-01-history-weekly.

## 2026-12-26 — 70xrightt-match-explorer-01 — Match History Explorer
- By — @cxal-dev
- Changed — Added a read-only Discord match browser with eligibility checks, player and date filters, archive navigation, team rosters, recorded role assignments and team base changes.
- Public — Use `!matches` to find a game by season, player or date. Select View to see both teams and the result.
- Verified — 1,040 offline tests, disposable PostgreSQL checks and 19 preview layouts passed. Live Discord acceptance pending.
- Follow-up — Verify the new command, search controls, roster navigation and idle timeout in Discord.

## 2026-12-22 — 70xrightt-lobby-host-01 — Volunteer lobby host
- By — @70xrightt
- Changed — First eligible participant claims the existing match card. Save host by match across swaps and refreshes. Exclude test and completed cards.
- Public — Choose Host Lobby in match history to share your Riot ID and host the custom game.
- Verified — Five isolated tests with simulated dependencies and Python compilation. Full suite and live acceptance pending.
- Follow-up — Check competing clicks and card redraw in Discord after deployment.

## 2026-12-22 — 70xrightt-captain-bids-01 — Restore captain bidding
- By — @70xrightt
- Changed — Resume live auctions, preserve historical charges and allow 5-coin increments through recovery and settlement.
- Public — Captains Draft bidding opens at 30 coins and goes up in multiples of 5.
- Verified — Local pricing, timers, environment gates, recovery, controls and SQLite ledger checks. PostgreSQL and Discord acceptance pending.
- Follow-up — cxal-auction-acceptance-01

## 2026-12-22 — 70xrightt-devhub-sync-acceptance-01 — Retire superseded acceptance claim
- By — @70xrightt
- Public — skip
- Changed — The new DevHub app supersedes the legacy site and relay acceptance plan in #152. Close the old claim at the owner's request. No changes to current reporting, app configuration or bot behavior.

## 2026-12-22 — 70xrightt-ticket-sync-02 — Signup sync review and owner acceptance
- By — @70xrightt
- Public — skip
- Owner verified — Queue opening pings (#239), player result confirmation (#237), returning player repairs (#234 and #235), house predictions (#240), rank badges (#241) and the Travo vote (#242). This records the owner's sign-off separately from Railway deployment evidence. Deployment of #242 remains unconfirmed at review time.
- Reviewed — New signup already acknowledges both rating actions, saves a checkpoint and retries Discord work without rewriting ratings. No runtime change. See #120 and the existing PostgreSQL signup tests.
- Verified offline — [Run 51226657698](https://github.com/tragiicisbad/League-Team-Builder/actions/runs/51226657698) passed 994 Python tests and the PostgreSQL rating smoke and recovery scripts. Five additional isolated checks with simulated Discord and database boundaries covered both actions, rank failures on each, and a Verified failure. Each retry saved ratings only once.
- Follow-up — 70xrightt-ticket-sync-02-live for fresh signup confirmation. Other developers' work remains separate.

## 2026-12-22 — 70xrightt-travo-01 — PCL-019 voice vote
- By — @70xrightt
- Changed — Restore the vote and mute deadline after restart. Check audit ownership before release. Count successful community mutes on Statistics and in the participant's Wrapped.
- Public — Use !mutetravo in Travo’s voice channel. Five Verified Yes votes in 60 seconds start a three-minute voice mute. Travo or staff can stop it.
- Verified — Offline vote, recovery and PostgreSQL checks. Live acceptance pending.
- Follow-up — Check Mute Members, View Audit Log and a consented voice test after deployment.

## 2026-12-22 — 70xrightt-rank-icons-01 — Distinct Emerald and Platinum badges
- By — @70xrightt
- Changed — Use dedicated application emojis for PCL rating displays, including Match Ready team rows. Discord roles and rating calculations are unchanged.
- Public — Emerald now uses a green badge and Platinum uses a blue badge.
- Verified — Tests cover Match Ready payloads, artwork, reuse and lookup failures. Live acceptance pending.
- Follow-up — Check both badges in a fresh profile, draft and Discord member list after deployment.

## 2026-12-22 — 70xrightt-house-predictions-01 — One-sided team predictions
- By — @70xrightt
- Changed — New team pools opt in at creation. Existing pools, duels and two-sided matching keep their rules.
- Public — If only one team has picks at close, the house covers up to 500 PCL Coins per person. Wins earn 50% profit rounded down. Losses cost the covered amount. Excess coins return at lock.
- Verified — Ten isolated SQLite tests with simulated Discord embeds, compilation and diff checks. Full suite and PostgreSQL pending.
- Follow-up — Verify house and two-sided panels in staging alongside cxal-coin-predictions-acceptance-01.

## 2026-12-22 — 70xrightt-acceptance-review-02 — Record December 19 owner sign-off on merged work
- By — @70xrightt
- Changed — Recorded the 13 historical acceptance decisions from [PR #219](https://github.com/tragiicisbad/League-Team-Builder/pull/219). Removed 12 completed historical checklists; kept the returning-player checklist open for fixes merged after the sign-off. Other developers’ work, unmerged claims and future proposals remain separate.
- Public — skip
- Verified — PR #219 records @70xrightt’s December 19 confirmation of testing and completion. Rechecked all 28 linked PRs as merged. This is historical owner-reported acceptance, not independent live verification, new test results, or certification of any later release.
- Follow-up — Independent reporting acceptance in #152 and new signup rating sync remain open; returning-player repair acceptance remains pending for #234 and #235, as does the new participant result-voting acceptance (#237).

### Owner acceptance 2026-12-19

The [original checklists](https://github.com/tragiicisbad/League-Team-Builder/blob/f56e5186f61634c348d9043b1b660df0a548e8ee/team/FUTURE.md) remain available for regression testing.

- `70xrightt-pcl-live-acceptance-01` — PCL Live rollout ([#210](https://github.com/tragiicisbad/League-Team-Builder/pull/210), [#214](https://github.com/tragiicisbad/League-Team-Builder/pull/214), [#218](https://github.com/tragiicisbad/League-Team-Builder/pull/218))
- `70xrightt-return-verify-live-01` — Returning player Discord acceptance ([#203](https://github.com/tragiicisbad/League-Team-Builder/pull/203), [#205](https://github.com/tragiicisbad/League-Team-Builder/pull/205)); later repairs [#234](https://github.com/tragiicisbad/League-Team-Builder/pull/234) and [#235](https://github.com/tragiicisbad/League-Team-Builder/pull/235) still require separate acceptance.
- `70xrightt-rematch-acceptance-01` — Instant rematch staging acceptance ([#179](https://github.com/tragiicisbad/League-Team-Builder/pull/179))
- `70xrightt-missingopgg-acceptance-01` — Saved OP.GG publication ([#162](https://github.com/tragiicisbad/League-Team-Builder/pull/162), [#164](https://github.com/tragiicisbad/League-Team-Builder/pull/164), [#211](https://github.com/tragiicisbad/League-Team-Builder/pull/211), [#213](https://github.com/tragiicisbad/League-Team-Builder/pull/213), [#215](https://github.com/tragiicisbad/League-Team-Builder/pull/215))
- `70xrightt-proposed-changes-acceptance-01` — Proposed Changes live checks ([#158](https://github.com/tragiicisbad/League-Team-Builder/pull/158), [#196](https://github.com/tragiicisbad/League-Team-Builder/pull/196))
- `70xrightt-community-stats-acceptance-01` — Community Statistics ([#132](https://github.com/tragiicisbad/League-Team-Builder/pull/132))
- `70xrightt-queue-panel-acceptance-01` — Verify signup delivery and worker ownership ([#184](https://github.com/tragiicisbad/League-Team-Builder/pull/184))
- `70xrightt-queue-stability-acceptance-01` — Verify queue and draft recovery ([#181](https://github.com/tragiicisbad/League-Team-Builder/pull/181), [#216](https://github.com/tragiicisbad/League-Team-Builder/pull/216))
- `70xrightt-queue-recovery-acceptance-01` — Verify production ready penalties ([#217](https://github.com/tragiicisbad/League-Team-Builder/pull/217))
- `70xrightt-rollover-acceptance-01` — Verify archive compatibility and receipt state ([#147](https://github.com/tragiicisbad/League-Team-Builder/pull/147))
- `70xrightt-rating-sync-acceptance-01` — Confirm private recovery ([#145](https://github.com/tragiicisbad/League-Team-Builder/pull/145))
- `70xrightt-voice-time-acceptance-01` — Verify community voice hours and private Wrapped ([#157](https://github.com/tragiicisbad/League-Team-Builder/pull/157))
- `70xrightt-web-hero-acceptance-01` — Opera GX desktop overlay check ([#177](https://github.com/tragiicisbad/League-Team-Builder/pull/177))

Other merged work covered by the same owner confirmation includes GitHub reporting ([#131](https://github.com/tragiicisbad/League-Team-Builder/pull/131)), staff alerts ([#134](https://github.com/tragiicisbad/League-Team-Builder/pull/134)), Masters+ roles ([#148](https://github.com/tragiicisbad/League-Team-Builder/pull/148)), Dev Hour ([#159](https://github.com/tragiicisbad/League-Team-Builder/pull/159), [#160](https://github.com/tragiicisbad/League-Team-Builder/pull/160)) and staff undo and test queue repairs ([#212](https://github.com/tragiicisbad/League-Team-Builder/pull/212)).

## 2026-12-22 — 70xrightt-queue-ping-01 — First queue opening role notification
- By — @70xrightt
- Changed — Reconcile the original #220 against current main; allow only the resolved Chuds role on Emerald and Below openings and only Verified on each other mode. Keep automatic promotion, recovery and reposts silent; preserve existing simultaneous games and predictions.
- Public — New queue openings notify the intended role once in the signup card; missing or ambiguous roles do not prevent signup or notify a different group.
- Verified — 972 Python tests (four new lifecycle tests), 29 disposable PostgreSQL scripts, all five JavaScript checks including both browser checks, command metadata, compilation and diff checks. No Discord or Railway changes or live validation.
- Follow-up — 70xrightt-queue-ping-acceptance-01

## 2026-12-22 — 70xrightt-match-result-vote-01 — Participant result confirmation
- By — @70xrightt
- Changed — Use the existing match-history buttons for seven distinct actual players to agree on the winner; persist and recover votes per roster revision, retain staff confirmation and delegate to the unchanged result transaction. Prevent player voting before prediction lock.
- Public — Seven players from the game can confirm the winner in #match-history, even without staff. You can change your vote until the result is recorded.
- Verified — 968 Python tests, 29 isolated PostgreSQL scripts (including separate prediction pools and held coins), three non-browser JavaScript checks, compilation and diff checks. Two unchanged frontend browser checks blocked by unavailable Chromium. Discord and deployment not verified.
- Follow-up — 70xrightt-match-result-vote-acceptance-01

## 2026-12-21 — 70xrightt-return-repair-02 — Return approval without reopening tickets
- By — @70xrightt
- Changed — Use independent account evidence in admin return previews. Ignore withdrawn messages and stale archive bindings when staff confirm the current public account.
- Public — Staff can review a verified return without asking for another ticket.
- Verified — Added a four-ticket PostgreSQL regression. See PR checks for results.
- Follow-up — 70xrightt-return-verify-live-01

## 2026-12-21 — 70xrightt-return-repair-01 — Returning player verification
- By — @70xrightt
- Changed — Accept fresh staff and public evidence, guard undecided closes and add targeted Administrator return approval with a private preview.
- Public — Staff can now check a closed return without resetting your ratings or queue penalties.
- Verified — Added PostgreSQL and command regressions. See PR validation for results.
- Follow-up — 70xrightt-return-verify-live-01

## 2026-12-21 — 70xrightt-voice-verified-01 — Verified team voice access
- By — @70xrightt • #233
- Changed — Keep opponent denies, remove public and staff grants, and disconnect unverified occupants on reconciliation. Discord Administrator and owner bypass applies.
- Public — You need Verified to see and join match voice rooms. Players still see only their team’s room.
- Verified — Python compilation, 48 simulated permission cases and simulated occupant cleanup passed. Full suite blocked locally by missing discord.py.
- Follow-up — Run full suite and check balanced and draft rooms after deployment. No live verification.

## 2026-12-21 — cxal-duels-04 — Visible 1v1 waiting list and idle timer
- By — @cxal-dev
- Changed — Persist the shared waiting deadline and display one roster with Elo, join times, queue controls and an expiry link. Preserve ready checks and duels.
- Public — See who is waiting in #1v1 and join from the roster. The list clears after an hour without signup activity.
- Verified — 960 offline tests passed including 23 duel tests. Simulated Discord join and expiry passed.
- Follow-up — Observe the next live queue and expiry.

## 2026-12-21 — cxal-duels-03 — Queue for a 1v1 and confirm before predictions
- By — @cxal-dev
- Changed — Match the oldest eligible pair in #1v1. Require both players to ready up in every new duel. Restore priority for a ready queue player when the opponent declines or times out.
- Public — In #1v1, tap Join queue to find an opponent or Challenge a player to choose one. Both players must click Ready within two minutes before predictions open.
- Verified — 955 offline tests passed including 18 duel tests. Simulated Discord queue to prediction transition passed.
- Follow-up — Verify the updated Discord panel and observe a live two-player match.

## 2026-12-21 — cxal-duels-02 — Challenge a player directly in #1v1
- By — @cxal-dev
- Changed — Maintain a single bot rules panel with a private member picker. Keep post-game challenges and share a 24-hour ranked pair limit across both paths.
- Public — Open #1v1 and tap Challenge a player to duel any verified member without a 5v5. Each pair can finish one ranked duel every 24 hours.
- Verified — 948 offline tests passed including 11 duel tests. Live Discord acceptance pending.
- Follow-up — Verify the bot panel, direct picker, first live result and restart recovery.

## 2026-12-21 — cxal-duels-01 — Ranked 1v1 challenges after games
- By — @cxal-dev
- Changed — Add an independent Elo ladder, verified spectator predictions and confirmed results in #1v1.
- Public — After a standard 5v5, open #1v1 within ten minutes to challenge someone from that game or check the standings.
- Public — Spectators can back either player with PCL Coins for two minutes after acceptance. Wait for predictions to lock before playing.
- Verified — 944 offline tests passed including seven duel tests. Live Discord and PostgreSQL acceptance pending.
- Follow-up — Check the first post-game offer, prediction lock and settlement.

## 2026-12-21 — cxal-queue-results-01 — Recover missing match scoring buttons
- By — @cxal-dev
- Changed — Save locked teams before publication and the Discord message ID before any further network calls. Recover a unique matching team post and retry missing result cards independently for each game. Protect pending matches from timer and unlock changes.
- Public — If scoring buttons are missing, leave the game active. The bot will retry in #match-history automatically.
- Verified — 937 offline tests including 26 two-game lifecycle cases and 25 directory checks. Isolated PostgreSQL match, queue and worker handoff checks passed.
- Follow-up — Observe the next live Open Queue match for a single scoring card.

## 2026-12-20 — cxal-recover-result-01 — Temporary cleared match recovery
- By — @cxal-dev
- Changed — Time-limited, administrator-only preview and confirmation for a single cleared match. Verify the original Discord post, cancellation, roles and current ratings. Record once with automatic audit. Preserve active games and refunded predictions.
- Public — Skip
- Verified — 927 offline tests, frontend regression and isolated PostgreSQL checks for duplicates, concurrent saves, rollback, streaks and rewards. Live verification pending.
- Follow-up — For an interrupted handoff without a cancellation receipt, require the reporting administrator to match the original Blue top ID and verify a newer signup in both persistent records. Reject any live or pending reference. All seven focused tests and the no-receipt PostgreSQL simulation passed. Remove the temporary controls after recovery.

## 2026-12-20 — cxal-admin-roles-01 — Set another player's queue preferences
- By — @cxal-dev
- Changed — `!setroles @player Mid Jungle Top` and `!editroles` let PCL admins update three distinct preferences in order. Recheck access on save, audit the change, recalculate overall Elo and sync the queue and Discord roles. Lane ratings and match history stay intact.
- Public — Admins can now correct your three queue preferences with `!setroles`.
- Verified — 921 offline tests passed, including 10 new command tests and 25 directory tests. No live Discord or production database actions.
- Follow-up — Confirm the command with a test account after deployment.

## 2026-12-19 — 70xrightt-live-card-01 — Automatic role and match number on PCL Live
- By — @70xrightt
- Changed — Use existing website sharing for active League stream cards. Only confirmed perspectives expose team and match grouping. No relinking, new permissions or database changes.
- Public — Your live card now shows your assigned role and match number during a PCL game when you share your League stream on the website.
- Verified — See PR for simulated bot and browser checks. Live acceptance pending.
- Follow-up — 70xrightt-pcl-live-acceptance-01

## 2026-12-19 — 70xrightt-staffopgg-recovery-01 — Recover Verified from staff OP.GG evidence
- By — @70xrightt
- Changed — Administrators can run !syncroles recover for a private bulk preview, then !syncroles apply recover in the same channel within five minutes. This scope skips unrelated removals. Ordinary sync also recognizes eligible cutoff errors. The bot checks the same membership, prior Verified status, pre-cutoff staff evidence and untouched review, then confirms Verified before closing the retirement record. No private links are published.
- Public — skip
- Verified — See PR for isolated command, Discord simulation and PostgreSQL checks. Production acceptance pending.
- Follow-up — Run a recovery-only preview again after applying. Review held or conflicting cases separately.

## 2026-12-19 — 70xrightt-queue-recovery-acceptance-01 — Production ready penalties
- By — @70xrightt
- Changed — Enable the existing policy by default on the PCL production worker only. Explicit overrides, guild validation and interruption exemptions still apply.
- Public — A missed ready check starts with a private warning. Repeated misses within 24 hours can trigger cooldowns and staff review.
- Verified — Isolated policy tests. Staff confirmation of the live setting and private delivery remains pending.

## 2026-12-19 — 70xrightt-ready-expiry-01 — Ready timeout recovery
- By — @70xrightt
- Changed — Sample delivery independently of signup latency and retry FIFO selection if the waitlist changes during expiry. Preserve outage exemptions and existing opt-in enforcement.
- Public — Ready checks now last three minutes. Players who confirm keep their places when the check expires, even if someone joins the waitlist during recovery.
- Verified — Python compilation and isolated before/after timeout simulations with mock Discord and storage. CI and live acceptance pending.
- Follow-up — 70xrightt-queue-recovery-acceptance-01 for policy activation.

## 2026-12-19 — 70xrightt-twitch-entry-01 — Discord Twitch shortcuts
- By — @70xrightt
- Changed — Own profile cards keep Twitch links across tab changes. The !twitch reply uses the same website and reports when PCL Live is unavailable.
- Public — Link or manage Twitch from your own !profile card or use !twitch for a shortcut.
- Verified — See PR for command inventory, profile navigation, privacy and full suite results. Live Discord acceptance pending.
- Follow-up — 70xrightt-pcl-live-acceptance-01. Test !twitch and a fresh !profile card in Discord.

## 2026-12-19 — 70xrightt-pcl-live-01 — PCL Live
- By — @70xrightt
- Changed — Opt-in Twitch linking, live directory and homepage, confirmed match POVs, Discord roles and voice awareness behind a disabled flag. See PCL_LIVE.md.
- Public — skip
- Verified — Run 50525079468 passed 892 Python tests, 28 PostgreSQL scripts, five JS scripts, browser checks and build with simulated services. See #210 for the post-#213 rerun. Live acceptance pending.
- Follow-up — 70xrightt-pcl-live-acceptance-01

## 2026-12-19 - 70xrightt-syncroles-01 - Administrator role recovery
- Compatibility - The old !syncroles queue alias moves to private Verified previews. Use !syncqueueroles or !syncprimaryroles for queue maintenance.
- By - @70xrightt
- Changed - Run !syncroles preview or !syncroles @player for a private plan. Use !syncroles apply with the same optional target in the same channel within five minutes. Only Verified and the retired marker are in scope. Staff and active players are protected. Discord audit reasons identify the operator.
- Public - skip
- Verified - Eight isolated policy and role-operation tests passed locally. See PR for full CI and PostgreSQL results. Live Discord testing is owner-run.
- Follow-up - Check preview, single-player repair and repeat preview in Discord.

## 2026-12-19 - 70xrightt-opgg-sunset-01 - End the Missing OP.GG grace period
- By - @70xrightt
- Changed - Retired intake and role sync. Marked players without submissions or with a latest rejection enter return review. Pending and approved accounts retain access. Staff can resolve existing reviews.
- Public - The OP.GG grace period has ended. If you lost access, open a signup ticket and submit your current profile. Your ratings and history are saved.
- Verified - Seven SQLite migration checks, four simulated role checks and three isolated ticket checks passed. Live acceptance pending.
- Follow-up - 70xrightt-return-verify-live-01
## 2026-12-19 - 70xrightt-baseline-repair-01 - Staff undo and test queue recovery
- By - @70xrightt
- Changed - Include the legacy avoided role in preference undo. Adjust one synthetic test player to allow valid pairing. Use explicit third preferences and current team rows in PostgreSQL checks.
- Public - skip
- Verified - Compared against four failures on unchanged main in Actions run 50520228956. Full suite required before merge.
- Follow-up - Confirm test-filled voice flow in Discord.

## 2026-12-18 - cxal-draft-tools-01 - Private captain tools
- By - @cxal-dev
- Changed - Local trial picks, side-by-side comparison, same-role results and eligible role swap previews. Existing pick and confirmation flow retained.
- Public - Open Draft Room to compare two players by lane, check their head-to-head record, try consecutive picks privately and preview lineup swaps before saving.
- Verified - 844 Python tests and Chromium at 320, 390, 810 and 1360 pixels. Live two-captain acceptance pending.

## 2026-12-18 - cxal-draft-icons-01 - Assign roles by player in Draft Room
- By - @cxal-dev
- Changed - Select eligible lanes in preference order, show lane Elo and approved Solo/Duo links, and keep the separate save and confirm steps.
- Public - Captains can click Open Draft Room in Discord after side selection, then tap each player's role to see their lane Elo and Solo/Duo rank before saving.
- Verified - Browser fixtures passed at 320, 390, 810 and 1360 pixels. Live two-captain acceptance pending.

## 2026-12-18 — 70xrightt-return-review-02 — Direct return decisions
- By — @70xrightt
- Changed — Approve and Deny decide directly on the existing pin without a form. Approval accepts current evidence and ratings while preserving active holds, restrictions, staff checks and full role confirmation. Review Return remains available for details.
- Public — Staff can now approve or deny a return directly in the existing ticket.
- Verified — 842 unit tests and an isolated PostgreSQL return lifecycle with simulated Discord passed, including unknown absence, edited evidence, permission failures, duplicate actions, recovery, denial and archival.
- Follow-up — 70xrightt-return-verify-live-01 for separate Discord acceptance.

## 2026-12-18 - cxal-draft-room-01 - Optional website Draft Room
- By - @cxal-dev
- Changed - Both interfaces share the draft mutex, pick rules, recovery and match creation. Plans stay in the browser.
- Public - Captains can open Draft Room after side selection, compare lanes, plan privately, pick, save roles and confirm. Discord controls remain available.
- Verified - Local API, Discord concurrency, rollback, automatic pick, phone and desktop checks passed.
- Follow-up - Check the next live mixed-interface draft and voice room handoff.

## 2026-12-18 — 70xrightt-return-verify-01 — Repair returning player verification
- By — @70xrightt
- Changed — Restore staff verification, rating edits and role approval on existing pins. Confirm unique Verified, rank and primary queue roles before committing eligibility and scheduling closure. Reopen incomplete returns for staff review and record failures privately.
- Public — Returning players can finish verification in their existing open ticket without repeating signup.
- Verified — 834 unit tests and isolated PostgreSQL return, completion and onboarding checks passed with simulated Discord. Covered missing roles, interrupted grants, concurrent retries, preservation, cancellation and transcript archival. Deployment and live behavior remain unverified.
- Follow-up — 70xrightt-return-verify-live-01

## 2026-12-18 - cxal-fill-preview-01 - Preview Emergency Fill roles
- By - @cxal-dev
- Changed - Bind Open Queue consent to the previewed lane and reject outdated offers. Keep Captains unchanged.
- Public - Tap Emergency Fill to see your role privately before accepting. Earn 20 coins for playing outside your saved roles when the result is recorded.
- Verified - 830 local tests, 100 simulated two-volunteer lobbies and six desktop and phone renders passed.
- Follow-up - Verify the private preview and result payout in Discord after deployment.

## 2026-12-18 - cxal-web-third-01 - Standings and player seasons
- By - @cxal-dev
- Changed - Added the third preferred role and viewer-specific season links with fresh membership checks.
- Public - Click a player in Standings to see their season stats and lane matchups. My season still opens your own stats. Public profiles remain optional.
- Verified - Standings API tests, frontend checks and phone and desktop previews passed locally.
- Follow-up - Check signed-in current and archived pages after deployment.

## 2026-12-18 - cxal-captain-fallback-01 - Captain fallback
- By - @cxal-dev
- Changed - Preserve the original bottom pair on recovery and respect staff exclusions and role coverage.
- Public - If no pair qualifies, lobby ranks #9 and #10 captain even if they fall short of the game minimums or exceed the 400-point gap.
- Verified - 825 tests, 59,049 participation cases, six layouts and four reconstructed fallback lobbies passed locally.
- Follow-up - Verify the next live fallback after deployment.

## 2026-12-18 - cxal-captain-eligibility-01 - Captain experience requirements
- By - @cxal-dev
- Changed - Check both candidates at setup and preserve eligibility on redraw and recovery.
- Public - Captains need 15 lifetime PCL games including 5 in the last 30 days. Only the recent activity rule can be waived when fewer than two active veterans remain.
- Verified - 822 local tests, 59,049 participation combinations and six layout previews passed.
- Follow-up - Verify live history and the next Discord draft after deployment.

## 2026-12-18 - cxal-open-swap-01 - Staff lane overrides in Open queue
- By - @cxal-dev
- Changed - Only the staff swap command bypasses both lane guards on the selected Open match. Keep dashboard checks and refund only that match's bets.
- Public - In Open queue, staff can now use !swap to override role eligibility and the lane MMR cap. Automatic balancing is unchanged.
- Verified - 814 local tests passed including swap and directory coverage. Also checked all 90 player pairs across both game slots.
- Follow-up - Confirm the updated match card in Discord during the next intended staff swap.

## 2026-12-17 - cxal-captain-draw-01 - Random captain pairs
- By - @cxal-dev
- Changed - Pause new captain auctions, preserve existing settlements, and draw from fixed rating pairs that can field both teams.
- Public - Captains are drawn at random from lobby ranks 1/2, 3/4, 5/6, 7/8 or 9/10. Pairs must be within 400 PCL points. Bidding is paused.
- Verified - 810 local tests passed, all 32 gap combinations and 50,000 simulated draws checked.
- Follow-up - Verify the next live Captains Draft after deployment.

## 2026-12-17 — 70xrightt-suggestion-review-01 — Dismiss completed poll reviews
- By — @70xrightt
- Changed — Admins and Moderators can acknowledge one or all eligible completed reviews, inspect history and restore pending reviews. Separate delivery alerts and Admin decisions remain intact.
- Public — skip
- Verified — 807 Python tests passed. Disposable PostgreSQL covered suggestions, dashboard routes and Dev Hour. Frontend, compilation and diff checks passed.
- Follow-up — 70xrightt-proposed-changes-acceptance-01 for isolated Discord checks.

## 2026-12-17 - cxal-profile-network-01 - Player connections
- By - @cxal-dev
- Changed - Add teammate network, sortable records, role matchups and player comparisons to My season. Restrict private comparisons to verified peers from the signed-in member's games.
- Public - Verified PCL members can now see their records with teammates and against lane opponents in My season. Public profiles remain optional.
- Verified - 803 local tests passed. Browser checks covered five widths and three games with public profiles disabled. Frontend tests and reference build passed.
- Follow-up - Check a signed-in member session after deployment.

## 2026-12-17 - cxal-draft-ui-01 - Simpler Captains Draft
- By - @cxal-dev
- Changed - Show the current turn and compact role counts. Replace the five role lookup buttons with one draft action and keep confirmation inside the private picker.
- Public - Use Draft a player, choose a name and press Confirm in the same menu. You can change your selection and see automatic picks before confirming.
- Verified - 794 local tests passed. Reviewed desktop and phone previews including paired picks.
- Follow-up - Verify the private picker in Discord.

## 2026-12-17 - cxal-role-streaks-01 - Independent role streak bonuses
- By - @cxal-dev
- Changed - Track five lane streaks from zero, retaining overall records and supporting rollback and season reset.
- Public - Winning on Mid, Top and Support earns +30 on each. Win on Mid again for +35. Loss streaks also stay with the role you played.
- Verified - 798 tests passed locally and 10,000 simulated results matched expected changes including 1,124 reversals.
- Follow-up - Check startup migration and real cross-role results after deployment.

## 2026-12-17 - cxal-scarce-picks-01 - Captains Draft Fill counts and role locks
- By - @cxal-dev
- Changed - Count each eligible role once, check complete roster splits before confirming picks, and show forced roles during the draft.
- Public - Drafting a Fill player lowers all five role counts by one. A player's role shows as locked as soon as every valid lineup puts them there.
- Verified - 793 local tests passed. Checked 136,723 pick actions against independent lineup enumeration and 2,207 lock decisions. Desktop and mobile previews reviewed.
- Follow-up - Verify the Fill countdown and forced labels in a live draft.

## 2026-12-17 - cxal-daily-notes-01 - Daily Dev Hour patch notes
- By - @cxal-dev
- Changed - Group automatic PCL notes by Eastern date, split December 16 and 17 after delivery, and show dated panels on the website.
- Public - skip
- Verified - Tested winter and summer midnight, delayed sends, real changelog migration, repeat processing, quiet days, long days and website ordering locally.
- Follow-up - Check both dated posts after the production worker runs.

## 2026-12-17 - cxal-three-roles-01 - Three-role preferences in Open Queue and Captains
- By - @cxal-dev
- Changed - Added private registration, weighted Elo, role coverage checks, queue priority, optional emergency Fill, paired picks, locked assignments and updated profiles. Existing two-role profiles retain their Elo until the third choice is saved.
- Public - Save three roles in order. All three count toward Elo (50%, 40%, 10%). Your first two get priority and the third is a backup. Choose Fill to allow all five.
- Public - Open Queue checks lane matchups. When a lobby needs help, volunteer for one game to earn 20 coins for playing outside your choices.
- Public - Captains can track available roles during the draft. Paired picks protect scarce roles and required assignments lock automatically.
- Verified - 786 automated tests passed locally, plus all 120 ordered preference combinations, desktop and mobile previews, and website profile script syntax. Live Discord, PostgreSQL and Railway acceptance pending.
- Follow-up - Confirm registration, draft recovery, rank links and one-game volunteer payouts after deployment.

## 2026-12-17 — cxal-chuds-01 — Emerald and Below Discord role
- By — @cxal-dev
- Changed — Production membership sync manages a permission-free Chuds role. Queue checks and rank roles are unchanged.
- Public — Verified players below Diamond IV in PCL automatically receive the Chuds role for Emerald and Below.
- Verified — Five role tests and five membership tests passed locally.
- Follow-up — Confirm the role and assignments in Discord.

## 2026-12-17 — cxal-captain-pairing-01 — Captain auction matchups
- By — @cxal-dev · PCL-87b7d95b · Claim #187
- Changed — Use the saved lobby order for winning bidders ranked second and ninth. Excusing the required opponent releases the bid and replaces both captains. Both remain draftable.
- Public — If you win the captain auction at #2 in your lobby, you face #1. At #9, you face #10. Other winners still face the closest eligible PCL rating. With no bids, the two lowest eligible players captain.
- Verified — 768 Python tests, frontend regression and 11,000 simulated selections passed. Live Discord draft verification pending.
- Follow-up — cxal-auction-acceptance-01.

## 2026-12-16 — cxal-coin-predictions-01 — PCL Coins and match predictions
- By — @cxal-dev · PCL-87b7d95b · Claim #180
- Changed — Show settled captain wallet balances on current standings and profiles. Reserve predictions independently and settle within the result transaction.
- Public — Back your team with 1 coin or go All In within two minutes. Spectators can pick either side. Up to 3× your matched coins come back on a win. Unmatched coins return automatically.
- Verified — 747 offline tests, frontend regression, syntax checks and reference build. No production wallet operations.
- Follow-up — cxal-coin-predictions-acceptance-01.
## 2026-12-16 — cxal-proposal-alerts-01 — Live proposal results and opt-in alerts
- By — @cxal-dev
- Changed — Added graphical community vote charts with text fallback, a pinned board, one Verified signup announcement and reaction-based alerts for future votes.
- Public — See live Yes and No percentages without voter names. React 🔔 on the pinned Proposed Changes board for new votes and remove it to unsubscribe.
- Verified — 19 local suggestion tests passed. PostgreSQL 16 checks covered changed votes, staff exclusion and duplicate notification claims.
- Follow-up — Verify production permissions, the pinned signup, notification delivery and role changes in Discord.

## 2026-12-16 — 70xrightt-pcl-crest-01 — PCL crest homepage background
- By — @70xrightt
- Changed — Replace the opening video and remote fallback with the eight-second PCL crest loop and matching local still. Keep the Opera canvas path and update signup guidance across the FAQ, queue and profile. Separate the ready-check label, headline and instructions. DevHub v10 deployed separately.
- Public — The homepage now features the PCL crest, with matching still artwork when reduced motion is enabled. New players can follow the Discord signup ticket instructions in the FAQ.
- Verified — 43 website Python tests, frontend regression, script syntax and diff checks passed. Live website and Opera GX checks pending.
- Follow-up — 70xrightt-web-hero-acceptance-01

## 2026-12-16 — 70xrightt-queue-panel-01 — Verify signup delivery before confirming registration
- By — @70xrightt
- Changed — Serialize signup edits, verify persisted and displayed positions, retry failures and recover missing panels. Guard Discord startup with one PostgreSQL session lock. Queue Diagnostics shows delivery and worker status.
- Public — If signup synchronization is pending, press JOIN again to check the current panel without losing your place.
- Verified — 753 Python tests, Node frontend, compilation, diff checks, disposable PostgreSQL queue recovery, simulated gateway handoff and match lifecycle. Live Discord and Railway worker count unverified.
- Follow-up — 70xrightt-queue-panel-acceptance-01

## 2026-12-16 — 70xrightt-rematch-01 — Instant rematches and roster-based series
- By — @70xrightt • [PR #179](https://github.com/tragiicisbad/League-Team-Builder/pull/179) • PCL-1a79810d
- Changed — Persist rematch voting, side swaps, ready checks and final scores. Added staff settings and cancellation, half coin settlement, rollback and season guards. Integrated queue recovery from #181.
- Public — All ten players can choose Rematch within 60 seconds in match history, then ready up to swap sides with the same teams, roles and captains. Rematches count for full MMR and half the usual eligible coins.
- Verified — 742 Python tests, six disposable PostgreSQL checks, frontend regression, Chrome and Firefox hero checks, compilation, Ruff on new files and diff checks. Live Discord acceptance remains open.
- Follow-up — 70xrightt-rematch-acceptance-01

## 2026-12-16 — cxal-web-season-one-01 — Archived Season 1 standings
- By — @cxal-dev
- Changed — Verified members can select Season 1 on the website standings. PCL-5a6e69aa.
- Public — Switch between current standings and Season 1 to compare final ratings, wins and confirmed lane results.
- Verified — 727 Python tests and frontend checks passed. Tested the season switch using synthetic browser data.
- Follow-up — Compare the deployed board with the Season 1 archive. Captain MMR remains current only.
## 2026-12-16 — 70xrightt-queue-stability-01 — Keep captain controls responsive and retire old ready checks
- By — @70xrightt
- Changed — Keep captain controls stable through role edits, revalidate queued confirmations, move frequent checkpoint writes and eligibility reads off the event loop, retry final ready edits and add guarded Staff Dashboard repairs.
- Public — Captains can reopen Assign Roles and see missing roles on the draft. Staff can repair interrupted queue panels without repeating picks.
- Verified — 731 Python tests, frontend regression, compilation, diff checks, disposable PostgreSQL queue and match lifecycle, and 63 isolated compatibility tests with the paused rematch checkpoint. No live Discord test or Railway bot log access.
- Follow-up — 70xrightt-queue-stability-acceptance-01

## 2026-12-16 — 70xrightt-web-hero-01 — Keep homepage navigation clear in Opera GX
- By — @70xrightt
- Changed — Opera draws the existing decorative animation without an on-page video. Native playback elsewhere suppresses optional media controls. Both paths ignore pointer input and pause outside the visible hero.
- Public — The animated homepage keeps Home and Leaderboard clear of the background video.
- Verified — Headless Opera GX 142, Chrome for Testing 159, Edge 159 and Playwright Firefox 162 passed playback, navigation, reduced motion and failure fallback checks. 724 Python tests, frontend regression, compilation and diff checks passed.
- Follow-up — 70xrightt-web-hero-acceptance-01 for visible desktop browser controls.

## 2026-12-16 — cxal-web-minimum-01 — Website standings after one game
- By — @cxal-dev
- Changed — Default the website minimum to 1+ and preserve higher filters. PCL-5a6e69aa.
- Public — You now appear on the website leaderboard after one qualifying game.
- Verified — Website regression and browser checks for initial load and higher thresholds.
- Follow-up — Confirm first load on Railway.

## 2026-12-16 — cxal-captain-profiles-01 — Captain Stats on player profiles
- By — @cxal-dev · PCL-6ad2cc86
- Changed — Separate captain records on Discord, signed-in and shared web profiles. Handle a failed Mayrams lookup independently.
- Public — Check your Captain Stats for MMR, games, record, win rate, streak and change from 1,000. If Mayrams is unavailable, the rest of your Discord profile still opens.
- Verified — 724 offline tests passed on top of #168, plus frontend checks and the reference build.
- Follow-up — cxal-captain-mmr-acceptance-01. Verify live Discord profiles and the next streak.

## 2026-12-16 — cxal-web-emblems-01 — League emblems and preferred lanes
- By — @cxal-dev
- Changed — Website standings show PCL emblems, preferred roles and cached Solo/Duo ranks for approved profiles. PCL-5a6e69aa.
- Public — See each player's preferred lanes and click their Solo/Duo rank to open OP.GG on the PCL leaderboard.
- Verified — All 709 Python tests, frontend checks, build and synthetic desktop and mobile layout checks passed.
- Follow-up — Check live approved links, rank freshness and mobile scrolling after deployment.
## 2026-12-16 — cxal-game-numbers-01 — Permanent game numbers (PCL-10c6a52f)
- By — @cxal-dev • PR #142
- Changed — Assign a permanent number to each new signup. Preserve existing live games, results and shared voice movement.
- Public — Follow the same game number from signup through ready check, draft, team calls and final result. New signups no longer reuse Game 1 and Game 2.
- Verified — 257 targeted tests passed. PostgreSQL returned 3, 4 and 5 across separate starts. Live Discord and parallel database sessions remain unverified.
- Follow-up — cxal-game-numbers-acceptance-01.

## 2026-12-16 — cxal-captain-mmr-01 — Captain standings and season records
- By — @cxal-dev · PCL-6ad2cc86
- Changed — Capture confirmed draft captains with results. Recompute independent season streaks and MMR using the lane formula from surviving results for Discord and website boards and profiles.
- Public — Compare captain records on the Captains leaderboard. Everyone starts at 1,000 captain MMR. Captain wins and losses follow the lane streak bonuses and never affect matchmaking.
- Verified — 711 local Python tests passed using an offline asyncio loop. Frontend tests and Vite build passed. No production migration or live feature test.
- Follow-up — cxal-captain-mmr-acceptance-01

## 2026-12-16 — cxal-voice-move-01 — Fix team movement from shared calls
- By — @cxal-dev
- Changed — Check live voice membership before moving rostered players. Skip AFK, private calls and managed team rooms. Keep test games General-only.
- Public — Match Ready now moves players from General and other voice calls open to Verified members. The card reports how many moved.
- Verified — 36 voice tests and 25 command directory tests passed. Includes Game 2 Captains Draft from a different call.
- Follow-up — Verify automatic split and Move now on Discord after deployment.
## 2026-12-16 — cxal-web-standings-01 — Website leaderboard and season analytics
- By — @cxal-dev • PR #161
- Changed — Verified members can explore Discord standings by role and their personal season. Public updates use delivered Dev Hour panels. PCL-5a6e69aa.
- Public — Sign in on the PCL website to compare players, explore your season and check your results by lane.
- Verified — 704 of 704 Python tests, website checks, frontend build and synthetic browser tests passed. Updated two older Captains Draft tests to require both role labels. Draft behavior is unchanged.
- Follow-up — Verify Discord sign-in, membership, live game records and published updates on the deployed site.

## 2026-12-16 — 70xrightt-missingopgg-evidence-01 — Include reviewed ticket profiles in the missing tracker
- By — @70xrightt
- Changed — Allow staff to publish a single verified and reviewed ticket profile without a separate public consent record. Keep conflicting, stale, pending and rejected accounts out of publication.
- Public — skip
- Verified — Isolated PostgreSQL publication and setup, directory, frontend, compilation and diff checks passed. 690 of 692 Python tests passed with the two known Captains Draft display failures.
- Follow-up — 70xrightt-missingopgg-acceptance-01. Deployment and Discord checks pending.

## 2026-12-16 — 70xrightt-missingopgg-publish-01 — Publish saved OP.GG links
- By — @70xrightt
- Changed — Added a private, consent-checked publication preview to the missing tracker. Revalidate before saving and retain individual audits and a batch summary.
- Public — skip
- Verified — Isolated PostgreSQL publication, setup, directory and relationship checks, frontend regression, compilation and command metadata passed. Full suite had two Captains Draft display failures reproduced on main.
- Follow-up — 70xrightt-missingopgg-acceptance-01. Deployment and Discord checks pending.

## 2026-12-16 — 70xrightt-dev-hour-panels-01 — Rolling Dev Hour panels
- By — @70xrightt
- Changed — Consolidate the original Season 2 v2 through v4 into v2 after checking the messages. Append new automatic changes until capacity.
- Public — skip
- Verified — 26 Dev Hour tests and disposable PostgreSQL checks passed including restart, verified cleanup, append and overflow. Live Discord unverified.
- Follow-up — cxal-dev-hour-acceptance-01.

## 2026-12-16 — 70xrightt-dev-hour-credits-01 — Dev Hour developer credits
- By — @70xrightt
- Changed — Add automatic patch bylines and silently credit existing Season 2 patch messages. Preserve private staff credits.
- Public — New Dev Hour patch notes show who developed each change.
- Verified — 25 Dev Hour tests and disposable PostgreSQL checks passed including silent edits, privacy, batching and retries. Live Discord unverified.
- Follow-up — cxal-dev-hour-acceptance-01.

## 2026-12-16 — 70xrightt-proposed-changes-01 — Shared voting panel
- By — @70xrightt
- Changed — Select #proposed-changes in suggestion setup. Staff get a Results view and a log alert when each vote closes.
- Public — Choose an idea in Proposed Changes and vote privately. You can change your vote for 24 hours. Dev Hour announces whether each proposal won, lost or tied.
- Verified — 684 of 686 unit tests passed including the command directory. Both Captains Draft display failures reproduced on unchanged fcad63e. Disposable PostgreSQL Suggestions and Dev Hour simulations passed. Live Discord unverified.
- Follow-up — 70xrightt-proposed-changes-acceptance-01.

## 2026-12-16 — 70xrightt-voice-time-01 — Community voice time and private Wrapped highlights
- By — @70xrightt
- Changed — Count observed human voice time from deployment, including solo, muted and deafened members. Exclude the designated AFK room and bots. Show community totals on the panel and individual highlights only in eligible private Wrapped recaps.
- Public — The community panel now counts time in voice, including solo and deafened time. Your personal totals, longest session, active days and streak are saved for private PCL Wrapped. Bots and the server AFK room are excluded.
- Verified — 58 focused tests, three disposable PostgreSQL scenarios, frontend checks and compilation passed. Full suite 683/685. Two Captains Draft display failures also reproduced on unchanged 99cfa6a. No live Discord or deployment test.
- Follow-up — 70xrightt-voice-time-acceptance-01.

## 2026-12-16 — cxal-draft-roles-01 — Role preferences before picking
- By — @cxal-dev
- Changed — Show primary and secondary preferences after Solo/Duo in the available pool. Use role names for compact rows.
- Public — Captains can now see both preferred roles beside each available player before making a pick.
- Verified — Eight draft rank tests and local ten-player embed checks passed. Live Discord verification pending.
- Follow-up — None

## 2026-12-16 — cxal-season-notes-01 — Season 2 patch history
- By — @cxal-dev
- Changed — Publish a single Season 2 recap with shortcuts. Confirm delivery before retiring the original announcement. Assign each later release a new number and preserve previous posts.
- Public — skip
- Verified — 22 Dev Hour tests passed including ownership checks, one-time enqueue and consecutive releases.
- Follow-up — cxal-dev-hour-acceptance-01 for Discord verification.

## 2026-12-16 — cxal-recap-repair-01 — Verify the original shared recap
- By — @cxal-dev
- Changed — Reconcile the original embed against the deployed release using the existing edit-only path and ownership checks.
- Public — skip
- Verified — Tested a stale announcement, disabled settings, duplicate checks and no replacement sends.
- Follow-up — cxal-dev-hour-acceptance-01.

## 2026-12-16 — cxal-team-notes-01 — Shared Dev Hour recap
- By — @cxal-dev
- Changed — Include updates contributed by all three developers without public bylines. Correct the first release in place.
- Public — skip
- Verified — 676 tests passed including 21 Dev Hour tests covering all three contributors, private credits, scoped correction and duplicate handling.
- Follow-up — cxal-dev-hour-acceptance-01.

## 2026-12-16 — cxal-auto-releases-01 — Automatic Dev Hour updates
- By — @cxal-dev • Codex
- Changed — Announce newly deployed features from the bundled changelog. Preserve private staff notes and poll delivery.
- Public — Two games can run at once. After Match Ready, open a second queue with its own team voice rooms and result post.
- Public — Captains Draft now opens with a 20-coin minimum bid. Raise by 2 or more in even steps. The winner faces the closest eligible PCL rating.
- Public — Earn 5 coins per completed rated game, plus 3 for a win. Only the winning bidder pays. Check My coins during bidding.
- Public — Spectators can watch streams and talk in either team room. Players still cannot enter the opposing room.
- Public — A bot restart can now resume Captains Draft on the original message with picks and role assignments intact.
- Public — Master+ signup tickets can prefill editable ratings for all five roles using verified peak LP.
- Public — Match Ready puts Blue and Red side by side so you can compare ratings and open Solo/Duo profiles from one card.
- Public — Verified members can submit community suggestions. When a vote passes, Dev Hour shows the result and tracks the admin decision.
- Public — Players above Diamond now share the Masters+ Discord role. Your PCL rating stays the same.
- Public — Signup tickets can find the right channel again when Discord returns an unfamiliar channel type.
- Public — Dev Hour now posts new feature updates when they go live. Staff can still add extra notes to the weekly recap.
- Verified — 673 tests passed, including 18 Dev Hour tests for deployment detection, duplicate prevention, delivery recovery and existing poll and approval paths.
- Follow-up — cxal-dev-hour-acceptance-01.

## 2026-12-16 — 70xrightt-masters-role-01 — Shared Masters+ Discord role
- By — @70xrightt • Codex
- Changed — Rank writes and recovery share Masters+ above Diamond. Diagnostics require only the shared role. Added a private account audit and targeted role repair. PCL calculations and rank display are unchanged.
- Verified — 667 unit tests, command directory, compilation and two isolated PostgreSQL suites passed. Reproduced an unfinished write with the former lookup and recovered without rewriting ratings. Historical production cause remains unconfirmed.
- Follow-up — 70xrightt-rating-sync-acceptance-01 for live audit and recovery.

## 2026-12-16 — 70xrightt-rollover-repair-01 — Season archive compatibility
- By — @70xrightt • Codex
- Changed — Startup adds missing player archive counters without backfilling unknown history. Readiness checks both columns. Season Management links directly to Archives. Interrupted confirmations check the original receipt and report a sanitized phase and SQLSTATE.
- Verified — 663 Python tests, frontend checks, compilation, diff and six isolated PostgreSQL suites passed, including a legacy schema upgrade and rollback after receipt insertion. Production logs, receipt state and Discord acceptance remain unverified.
- Follow-up — 70xrightt-rollover-acceptance-01.

## 2026-12-16 — 70xrightt-rating-sync-01 — Private readiness recovery
- By — @70xrightt • Codex
- Changed — Admins can inspect pending rating operations and confirm a guarded Discord retry or archive a superseded request. The original operation and outcome remain auditable. New failures include the stage.
- Verified — 660 Python tests, compilation, diff checks and disposable PostgreSQL rating recovery, rating application and season center simulations passed. No live verification.
- Follow-up — 70xrightt-rating-sync-acceptance-01.

## 2026-12-16 — 70xrightt-devhub-sync-01 — GitHub milestone reporting
- By — @70xrightt • [PR #131](https://github.com/tragiicisbad/League-Team-Builder/pull/131)
- Changed — Publish public engineering milestones independently of source branches. Check the signed branch history against GitHub identity, ancestry and report files. Normalized the separators on the existing draft handoff entry for board import.
- Verified — 657 Python tests, frontend tests and build, compilation, signed history validation and diff checks passed. All seven overnight merges mapped once in the local import preview. Independent editor reports and production refresh remain pending.
- Follow-up — 70xrightt-devhub-sync-acceptance-01

## 2026-12-15 — cxal-live-bids-01 — PCL captain bidding live test
- By — @cxal-dev • cxal-dev/cxal-live-bids-01
- Changed — The PCL bot service in its production environment defaults to captain bidding. Explicit PCL_CAPTAIN_AUCTIONS settings take priority. No balance grants, legacy coins or betting changes.
- Verified — 652 local tests passed, including service and environment separation and the explicit off switch. Discord acceptance pending.
- Follow-up — cxal-auction-acceptance-01.

## 2026-12-15 — cxal-two-games-01 — Two simultaneous games (PCL-3c7581d7)
- By — @cxal-dev • Codex
- Changed — After Match Ready, reopen the menu for a second signup. Keep the first match, waitlist order, four numbered team rooms, result cards, swaps and betting independent. Staff can reply to a specific match card to select it. Reject cross-game players and stale controls. Restore both matches from the existing snapshot.
- Verified — 634 discovery tests passed including 25 command directory checks. Static website JavaScript syntax and frontend smoke tests passed. The deployed site uses static files. The reference React build was skipped because npm is unavailable. No local PostgreSQL server, production Discord games or Railway deployment were used for acceptance.
- Follow-up — cxal-two-games-acceptance-01. Keep Riot tournament codes single-game and check captain auction integration separately.

## 2026-12-15 — cxal-auction-01 — Opt-in captain auctions (PCL-87b7d95b)
- By — @cxal-dev • cxal-dev/cxal-auction-01
- Changed — Live 20-coin auctions in steps of 2, closest eligible rating, private wallet, draft recovery and result-linked earnings. Default off. See [setup and acceptance](../docs/captain-auction.md).
- Verified — 650 tests passed with PR #141, including six cross-game auction tests. Frontend build passed. PostgreSQL 16 single-user checks covered duplicate settlement, correction and rollback. No live Discord or Railway checks.
- Follow-up — cxal-auction-acceptance-01.

## 2026-12-15 — cxal-spectator-talk-01 — Let spectators talk in team rooms (PCL-75191f30)
- By — @cxal-dev • Codex
- Changed — Spectators can speak in either active team room using voice activity or push-to-talk. Opposing players stay blocked. Spectator broadcasting, chat and soundboards stay disabled.
- Verified — All 586 tests passed, including 25 voice tests covering room upgrades, repairs, substitutions and cleanup. Live microphone testing pending.
- Follow-up — cxal-voice-spectators-acceptance-01.

## 2026-12-15 — cxal-voice-spectators-01 — Watch team voice streams (PCL-75191f30)
- By — @cxal-dev • Codex
- Changed — Members outside a match can listen and watch either team without Verified. Opposing players stay blocked. Closing rooms disconnect spectators who cannot enter General, while player failures still retry.
- Verified — 585 tests passed, including 24 voice lobby and 25 command directory tests. Live Discord acceptance pending.
- Follow-up — cxal-voice-spectators-acceptance-01.

## 2026-12-15 — cxal-draft-ready-01 — Resume a published Captains Draft
- By — @cxal-dev / Codex
- Changed — Release the completed ready timer before draft setup and recover picks, roles and confirmations on the original message from the existing queue snapshot.
- Verified — 582 unit tests passed including signup panel replacement, timer handoff and six simulated restarts in one draft. No production Discord test.
- Follow-up — cxal-draft-ready-acceptance-01.

## 2026-12-15 — cxal-ticket-peak-01 — Master+ peak LP autofill (PCL-06e930c8)
- By — @cxal-dev • Codex
- Changed — Prefill all five editable role ratings from confirmed Master+ peak LP. Preserve review, the Master floor, existing ticket evidence checks and manual handling for ambiguous roles.
- Verified — 579 unit tests passed including 25 directory checks, Master 429 LP modal, bracket boundaries, Secondary Fill and sandbox review. No live player changes.
- Follow-up — cxal-ticket-peak-acceptance-01 for isolated Discord verification after deployment.

## 2026-12-15 — 70xrightt-suggestion-alerts-01 — Staff suggestion notifications
- By — @70xrightt • Codex • 60d5d6b
- Changed — New private review cards mention the configured Admin and Moderator roles once. Diagnostics identify blocked roles. Repairs and subsequent edits remain silent.
- Verified — 577 Python tests including 12 suggestion checks, disposable PostgreSQL Suggestions and Dev Hour simulations, Ruff, compile and diff checks passed. Live notification delivery awaits Discord acceptance.
- Follow-up — Check both role notifications and silent edits in an isolated guild using [Suggestions](../docs/suggestions.md).

## 2026-12-15 — cxal-dev-hour-01 — Dev Hour announcements (PCL-5249b52a)
- By — @cxal-dev • Codex
- Changed — Private weekly drafts from staff-confirmed live changes, credits, stable versioning, approval, opt-in role notifications and separate winning poll results with same-message decisions. Optional private leaderboard, profile and rivals buttons. Removed public tracking footers. Disabled until configured.
- Verified — 575 unit tests passed including 25 command directory checks. Disposable PostgreSQL Dev Hour and Suggestions suites passed with simulated Discord. Live Discord and Railway unverified.
- Follow-up — cxal-dev-hour-acceptance-01. See [setup and acceptance](../docs/dev-hour.md).

## 2026-12-15 — 70xrightt-community-stats-01 — Community Statistics
- By — @70xrightt • Codex • [Claim #128](https://github.com/tragiicisbad/League-Team-Builder/pull/128)
- Changed — Added a managed Verified overview, ten private reports, local charts, staff settings and recoverable community milestones. Tracking starts at the next authorized rollover after setup. No legacy import.
- Verified — 563 Python tests, 25 directory checks, Node frontend, compile, feature lint and diff checks. Disposable PostgreSQL passed community, match lifecycle, staff dashboard, directory, season center, titles and Wrapped simulations. No live Discord or Railway verification.
- Follow-up — 70xrightt-community-stats-acceptance-01.

## 2026-12-15 — cxal-lane-rivals-01 — Profile lane rivals
- By — @cxal-dev
- Changed — Selecting a role in Synergy & Rivals limits opponent lists and highlights to unique matching assignments on opposite teams. Lane Rival follows the Rivals list with provisional progress below ten meetings. All Roles, teammates and separate pair commands retain their filters.
- Verified — All 552 unit tests passed, including 23 relationship and 25 command directory tests. Live Discord and PostgreSQL checks pending. DevHub tools unavailable.
- Follow-up — Check a known mixed-role matchup in !profile on desktop and mobile.

## 2026-12-15 — cxal-role-records-01 — Role records on the Discord leaderboard
- By — @cxal-dev
- Changed — Role boards use confirmed current-season assignments for wins, losses, game counts, win rate, minimum games and rank lookup. Overall and the public top ten retain season totals.
- Verified — All 549 unit tests passed with a writable temp directory, including 11 interactive board and 25 command directory tests. Live Discord and production PostgreSQL checks pending.
- Follow-up — Compare a mixed-role player's record at minimums of one and five, then return to Overall. DevHub tools unavailable during development.

## 2026-12-15 — 70xrightt-match-ready-01 — Compact Match Ready comparison
- By — @70xrightt • [Claim #124](https://github.com/tragiicisbad/League-Team-Builder/pull/124)
- Changed — New queue announcements pair Blue and Red in one native embed, preserving assigned ratings, Solo/Duo links, roleless Mayrams and voice status. Existing split V2 announcements consolidate in place on recovery. Result controls stay in #match-history.
- Verified — 547 Python tests, frontend checks, compilation and diff checks passed. Disposable PostgreSQL match lifecycle, test voice, voice and relationship suites passed with simulated Discord.
- Follow-up — [Desktop and mobile checks](../docs/ui-modernization.md#match-ready-in-queues). DevHub write tools unavailable.

## 2026-12-15 — 70xrightt-suggestions-01 — Community suggestions
- By — @70xrightt • Codex • PCL-95abe4de • [Claim #121](https://github.com/tragiicisbad/League-Team-Builder/pull/121)
- Changed — Added Verified intake, private staff votes and vetoes, 24-hour native or button polls, implementation decisions, backlog and delivery recovery in the dashboard. Disabled until configured.
- Verified — 543 Python tests including 25 directory checks, Node frontend, compile and diff checks. Disposable PostgreSQL passed dashboard, directory and suggestions simulations including concurrent decisions and lost publication responses.
- Follow-up — 70xrightt-suggestions-acceptance-01 closed. @70xrightt confirmed live acceptance of [Community Suggestions #123](https://github.com/tragiicisbad/League-Team-Builder/pull/123) on 2026-12-15. No new tests were run for this board update. DevHub sync remains unavailable.

## 2026-12-15 — cxal-leaderboard-post-01 — Permanent Discord leaderboard
- By — @cxal-dev • Claim 49ab851
- Changed — A single managed #leaderboard shows current overall standings with private Browse Leaderboard and Find My Rank controls. Committed games, rollbacks and rating edits trigger background refreshes. A periodic check recovers missed changes and deleted posts. See [setup and verification](../LEADERBOARD.md).
- Verified — 533 Python tests passed including 13 focused tests, plus command directory, compilation, frontend and whitespace checks. No production deployment verified.
- Follow-up — Test PostgreSQL lock and startup, permissions, reconnect, deletion and private controls in an isolated guild.

## 2026-12-15 — 70xrightt-peak-apply-01 — Peak preview interaction recovery
- By — @70xrightt • Claim #116
- Changed — Both apply actions, sync retries and manual verification confirmations acknowledge before waiting for preview work. Database saves and recovery checkpoints run off the event loop. Added private receipt fallback and sanitized diagnostics. Rating policy unchanged.
- Verified — 511 Python tests, frontend checks, compilation, diff validation and disposable PostgreSQL rating, completion and return tests passed. Reproduced late acknowledgement under contention. Production trigger unconfirmed.
- Follow-up — [Isolated Discord checks](../docs/railway-ticket-handoff.md#peak-application-timeout-checks) before live sign-off.

## 2026-12-15 — 70xrightt-acceptance-review-01 — Owner sign-off

### Owner acceptance 2026-12-15

@70xrightt marked all 14 pending feature acceptance items valid. This records owner acceptance. No new live tests were run or individual test outcomes asserted. The [original checklists](https://github.com/tragiicisbad/League-Team-Builder/blob/0c0b25bb68511a66040a61ca0dfbc0f78e5e7500/team/FUTURE.md#cross-feature-acceptance) remain available for regression testing.

- Staff tools — Audit Center, administrator self-management and staff dashboard.
- Discord experience — Command Directory and Components V2.
- Queue operations — Queue recovery, draft interactions and result delivery.
- Registration — Onboarding ratings and role recovery, native ticket pilot and OP.GG setup.
- Seasons and statistics — Season Management, Wrapped, seasonal titles, historical recovery and Synergy & Rivals.

Accepted task IDs (including the feature portion of the queue policy item)

- `70xrightt-staff-audit-acceptance-01`
- `70xrightt-preseason-acceptance-01`
- `70xrightt-admin-self-acceptance-01`
- `70xrightt-command-directory-acceptance-01`
- `70xrightt-discord-ui-acceptance-01`
- `70xrightt-queue-recovery-acceptance-01`
- `70xrightt-onboarding-acceptance-01`
- `70xrightt-tickets-pilot-01`
- `70xrightt-staff-dashboard-acceptance-01`
- `70xrightt-stats-season-acceptance-01`
- `70xrightt-seasonal-titles-acceptance-01`
- `70xrightt-stats-history-acceptance-01`
- `70xrightt-stats-relationships-acceptance-01`
- `70xrightt-opgg-setup-acceptance-01`

Queue enforcement policy and operational Tickety retirement remain open. This sign-off changes no player verification, production settings, release permissions or active development claims.

## 2026-12-15 — 70xrightt-voice-lobbies-acceptance-01 — Voice lobbies verified
- By — @70xrightt • #115
- Verified — The project owner confirmed live Discord voice lobby operation after the test-fill update.
- Changed — Closed the pending voice acceptance item. The [voice checklist](../docs/voice-lobbies.md#isolated-discord-acceptance) remains available for future regression checks. No runtime or configuration changes.

## 2026-12-15 — 70xrightt-stats-boards-01 — Interactive leaderboard V1
- By — @cxal-dev • Board claim d6f94fd
- Changed — !leaderboard [page] and existing shortcuts show current overall or role ratings. Record filters use all season games. Requester controls, private rank lookup, approved OP.GG Solo/Duo labels and opt-in PCL player cards. No changes to official title calculations or automatic standings posts.
- Setup — Keep DATABASE_URL and the existing PCL guild, Verified role and intents. Startup adds nullable players.pcl_profile_key. For links set WEBSITE_ENABLED=true and WEBSITE_PUBLIC_URL to the bot HTTPS origin. Sync the updated /sharehistory description once with SYNC_SLASH_COMMANDS=true. Players use /sharehistory share:True to publish name, rating, season record and role ratings, or False to invalidate the link. Existing sharing flags alone do not publish profiles.
- Verified — 516 unit tests, including nine new tests, compilation and website frontend regression passed. Check PostgreSQL startup, Discord desktop/mobile rendering and published links on a test deployment.
- Follow-up — 70xrightt-stats-boards-01-history

## 2026-12-15 — 70xrightt-voice-test-01 — Test-filled game voice lobbies
- By — @70xrightt • Claim #114
- Changed — Enabled balanced and confirmed draft lobbies now create both rooms for test fills. Only real players receive team overrides and movement. Ignored results trigger recall and empty-room cleanup with a restart-safe deadline. No schema or competitive statistics changes.
- Verified — 507 Python tests, frontend regression, compilation and diff checks passed. Disposable PostgreSQL test voice, standard voice, match lifecycle and relationship scripts passed. Simulated one administrator plus nine test players and ten synthetic players with 60-second movement and 15-second recall.
- Follow-up — 70xrightt-voice-lobbies-acceptance-01 for live Discord checks.

## 2026-12-15 — 70xrightt-secondary-fill-01 — Secondary Fill peak suggestions
- By — @70xrightt • Claim #112
- Changed — Voluntary Secondary Fill keeps primary at peak and places all four other roles two divisions lower, including the avoided role, with an Iron IV floor. Staff can adjust before applying. Master+ and conflicting preferences still require review. Existing ratings and matchmaking are unchanged.
- Verified — 505 Python tests, frontend checks, compilation and diff checks passed. No live Discord testing.
- Follow-up — 70xrightt-onboarding-acceptance-01

## 2026-12-15 — 70xrightt-match-card-01 — Unified match history card
- By — @70xrightt • Claim #108 • Builds on #109
- Changed — One teal Components V2 container holds the match reference, mode, time, both rosters and victory buttons. The same post shows the winner, applicable signed changes and recorder after confirmation. Test matches and automatic results are labeled. Retries verify the match marker and protect finalized cards. The shared layout helper and unrelated panels are unchanged.
- Verified — 503 Python tests after integrating #109 and #110, frontend regression, compilation and diff checks passed. Disposable PostgreSQL match lifecycle and relationship tests passed, including interrupted delivery, concurrent results, swaps and rollback. Discord and Riot were simulated.
- Follow-up — 70xrightt-queue-recovery-acceptance-01, including the [history card checks](../docs/ui-modernization.md#match-history-acceptance).

## 2026-12-15 — 70xrightt-queue-buttons-01-history — Post-match launcher and history-only results
- By — @70xrightt • Follow-up to #106 and #107
- Changed — Staff confirm results in #match-history. The managed roster becomes the final card there, including test notices and rank changes. Matches links to the result and can repair delivery. Idle queues get a new five-option launcher. Waiting players retain priority. Restart recovery uses the existing queue snapshot and Mayrams result records.
- Verified — 497 Python tests after syncing #110, 25 directory checks within that suite, frontend regression, compilation and diff checks passed. All 17 isolated PostgreSQL scripts passed, including simulated balanced, draft, Mayrams, test, Riot, cancellation, interrupted delivery and waitlist paths. No live Discord or Riot verification.
- Follow-up — 70xrightt-queue-recovery-acceptance-01. The separate match-card work can reuse the result marker and controller.

## 2026-12-15 — cxal-queue-ranks-01 — Linked Solo/Duo on signup and Match Ready
- By — @cxal-dev
- Changed — Display approved Solo/Duo profiles after PCL ratings on the active roster and both assigned teams. Recheck approvals, cache ranks for five minutes and preserve plain labels for oversized links. Waitlist, Mayrams and match history are unchanged.
- Verified — Compilation and 14 offline rank tests passed with Windows event loop sockets mocked. Full Discord suite unavailable because dependencies could not be installed.
- Follow-up — Test ten linked profiles, swaps, revocation, timeouts and mobile wrapping in an isolated environment. Coordinate with #109 before merging. No deployment verified.

## 2026-12-15 — 70xrightt-queue-buttons-01 — Captains Draft and button-only Discord queues
- By — @70xrightt • Claims #104 and #105
- Changed — Draft interactions defer before waiting for the lock. Rating and approved-link lookups run off the event loop. Edits preserve callback delivery and failed transitions can be retried. All modes use JOIN, LEAVE, READY and DECLINE. Recovery verifies enabled controls and persisted confirmations, exempts uncertain checks and retains FIFO priority. Website participation remains available.
- Verified — 490 Python tests, frontend checks and build, compilation, whitespace checks and disposable PostgreSQL queue and dashboard smoke tests passed. No live Discord test.
- Follow-up — 70xrightt-queue-recovery-acceptance-01. The separate post-match work from #106 remains active.

## 2026-12-15 — 70xrightt-staff-rank-01 — Staff leaderboard rank display
- By — @70xrightt • Claim #102
- Changed — Staff leaderboard rows derive the rank and emoji from the current overall rating using the public leaderboard helpers. Sorting, membership filters, pagination and stored peak ranks are unchanged.
- Verified — Both new regression tests failed before the fix and passed afterward. All 479 Python tests, disposable PostgreSQL dashboard smoke, frontend checks, compilation and whitespace checks passed. Other dashboard rank displays reviewed. No live Discord test.
- Follow-up — Existing 70xrightt-staff-dashboard-acceptance-01

## 2026-12-15 — 70xrightt-staff-audit-01 — Staff Activity & Audit Center
- By — @70xrightt • Claim #99
- Changed — Added [private audit search](../docs/staff-audit.md), individual staff activity, filtered CSV, silent self-action records, linked editor reversals and two-calendar-month retention. Connected Season Management receipts and existing operational sources.
- Verified — 477 Python tests, frontend checks, compilation, whitespace, focused Ruff and 16 isolated PostgreSQL scripts passed. Fixtures covered all five reversal types, replay, stale and competing edits, silent delivery, calendar boundaries and the season hook. No production reversals, data changes or live Discord acceptance.
- Follow-up — 70xrightt-staff-audit-acceptance-01

## 2026-12-15 — 70xrightt-preseason-01 — Season Management Center
- By — @70xrightt • Claim #98
- Changed — Added private dashboard readiness, schedule setup, standings countdown, four rating policies and paged previews. Unified season reset commands behind one typed rollover, preserved title and Wrapped evidence, and added receipts, delivery repair and optional ceremonies. Wrapped remains manual.
- Verified — 470 unit tests, 25 command-directory checks within that suite, frontend checks, compilation, whitespace and 15 disposable PostgreSQL scripts passed. Four synthetic transitions covered all reset modes, delivery interruption, repeated names and Mayrams isolation. No live rollover, announcement or Wrapped release.
- Follow-up — 70xrightt-preseason-acceptance-01

## 2026-12-15 — 70xrightt-roadmap-02 — Development priorities and approved Tickety retirement
- By — @70xrightt • Documentation claim #96
- Changed — Ordered eight roadmap projects, consolidated existing proposals and removed rejected ideas. Tickety retirement awaits operational verification. All feature work remains unclaimed.
- Verified — Checked task IDs, priority order, retained acceptance and research entries, links, Markdown scope and whitespace. No runtime tests or live operations for this documentation-only edit.
- Follow-up — See [development priorities](FUTURE.md#development-priorities).

## 2026-12-15 — 70xrightt-admin-self-01 — Administrator account self-management
- By — @70xrightt • Claim #91
- Changed — Guild owners, Discord Administrators and Admin role members may manage their own registration, tickets, ratings, return and OP.GG reviews. Private activity marks self-actions. Confirmed owner closures have a durable recovery checkpoint. See [policy and recovery](../docs/admin-self-management.md).
- Verified — 461 Python tests after syncing #95, frontend regression, compileall and diff checks passed. All 14 disposable PostgreSQL suites passed before sync and the directory suite passed again after sync. Discord interactions simulated. No deployment or production changes.
- Follow-up — 70xrightt-admin-self-acceptance-01

## 2026-12-15 — 70xrightt-directory-layout-01 — Compact command references
- By — @70xrightt • Claim #93
- Changed — Grouped the full inventory into one player and three staff cards. Kept normal commands scrollable, added optional private examples, hid registration and utility entries, combined equivalent variants and retained private restricted access. Existing managed posts migrate on sync. See [directory guide](../docs/command-directory.md).
- Verified — 453 Python tests including 34 directory checks, 14 disposable PostgreSQL suites, frontend regression, compileall and diff validation passed. Simulated Discord, including interrupted replacement and deletion. No live Discord acceptance.
- Follow-up — 70xrightt-command-directory-acceptance-01

## 2026-12-15 — 70xrightt-directory-setup-01 — Reviewed command channel permissions and Admin role
- By — @70xrightt • Claim #89
- Changed — Existing channels are the default, including across categories. Review effective permission changes, confirm once and reuse managed cards. Admin and Moderator are the named staff roles in pcl_roles.py. Native Administrator checks and ticket support IDs remain separate. See [setup and recovery](../docs/command-directory.md).
- Verified — 444 Python tests including 25 directory checks, 14 isolated PostgreSQL suites, frontend regression, compileall and diff checks passed. Simulated Discord only.
- Follow-up — 70xrightt-command-directory-acceptance-01

## 2026-12-15 — 70xrightt-stats-season-01 — PCL Wrapped
- By — @70xrightt • Claim #87
- Changed — Added private seven-page recaps and downloadable graphics, manual release management, frozen final placements and prospective tracking at the next rollover. See [setup, migration and samples](../docs/pcl-wrapped.md).
- Verified — 433 Python tests, 14 disposable PostgreSQL suites, Node frontend checks, compilation and diff validation. Synthetic graphics inspected. No live Discord, deployment or production rollover.
- Follow-up — 70xrightt-stats-season-acceptance-01

## 2026-12-15 — 70xrightt-registration-card-01 — Progressive registration ticket
- By — @70xrightt • Claim #86
- Changed — The pinned registration card hides completed instructions, offers private OP.GG intake, keeps account links inline and adds a green staff Verify action for reviewed ratings. Existing ticket and countdown controls remain available. See [native ticket acceptance](../docs/native-tickets.md).
- Verified — 419 Python tests including 14 command directory checks, 13 isolated PostgreSQL suites, Node frontend regression, compileall and diff checks passed. The return fixture passed on isolated retry after competing for the same mock guild lock. Simulated Discord only.
- Follow-up — 70xrightt-tickets-pilot-01

## 2026-12-15 — 70xrightt-command-directory-01 — Self-maintaining command references
- By — @70xrightt • Claim #84
- Changed — Added administrator setup, two read-only Components V2 directories, private restricted references, permission monitoring, PostgreSQL recovery, dashboard settings and command metadata coverage. See [setup and contributor instructions](../docs/command-directory.md).
- Verified — 417 Python tests, 13 isolated PostgreSQL suites, Node frontend regression, compileall and diff validation passed. Simulated Discord only. No production channel changes.
- Follow-up — 70xrightt-command-directory-acceptance-01

## 2026-12-15 — 70xrightt-voice-lobbies-01 — Automated game voice lobbies
- By — @70xrightt • Claim #81
- Changed — Opt-in team voice for balanced and confirmed draft games. Individual permissions, integrated timers, staff controls, durable recovery, website exclusions and empty-only cleanup. See [setup and rollback](../docs/voice-lobbies.md).
- Verified — 403 Python tests, 12 isolated PostgreSQL suites, frontend regression, compileall and diff validation passed. Simulated Discord only. No production configuration or live voice actions.
- Follow-up — 70xrightt-voice-lobbies-acceptance-01

## 2026-12-15 — 70xrightt-discord-ui-01 — Integrated Discord game and registration interfaces
- By — @70xrightt • Claim #79
- Changed — Shared native layouts for queue signup, ready checks, drafting, results, standings, accounts, tickets, moderation, editing, history and help. Preserve nested transcript text, old message ownership and profile navigation. See [inventory and recovery](../docs/ui-modernization.md).
- Verified — 384 Python tests, 11 disposable PostgreSQL suites, Node frontend checks, compileall and diff checks passed. Simulated Discord interactions only.
- Follow-up — 70xrightt-discord-ui-acceptance-01

## 2026-12-15 — 70xrightt-profile-v2-01 — Integrated player profiles
- By — @70xrightt • Claim #78
- Changed — One Components V2 card carries five profile destinations, approved inline links, seasonal records, recent form, filters and pagination. Player shortcuts open in place. See the [offline preview](../docs/profile-preview.html).
- Verified — 376 Python tests, frontend regression, compilation, diff checks, five preview routes and disposable PostgreSQL checks for titles, dashboard, relationships and recovery passed. No live Discord or deployment verification.
- Follow-up — 70xrightt-stats-relationships-acceptance-01 covers desktop and mobile.

## 2026-12-15 — 70xrightt-staff-dashboard-v2-01 — Integrated staff dashboard
- By — @70xrightt
- Changed — Upgrade the managed message in place to Components V2. Group controls inside the panel, add private attention review and preserve existing dispatch, permissions and administrative routes. Added the [PCL UI standard](../docs/discord-ui.md).
- Verified — 369 Python tests, frontend regressions, compilation, diff validation and disposable PostgreSQL checks passed. Discord HTTP and restart behavior simulated.
- Follow-up — 70xrightt-staff-dashboard-acceptance-01. Run the [isolated walkthrough](../docs/staff-dashboard-testing.md#interaction-recovery-regression-and-smoke-test) before production rollout.

## 2026-12-15 — 70xrightt-staff-dashboard-fix-01 — Restore dashboard interaction delivery
- By — @70xrightt
- Changed — Construct the persistent handler only on the running loop. Preserve existing component IDs, keep edits independent of registration, repair stale controls and report receipt, dispatch, acknowledgement and completion separately.
- Verified — Reproduced 0/13 acknowledgements before the fix and 13/13 after through discord.py dispatch. Passed 361 Python tests, frontend checks, compilation, diff validation and disposable PostgreSQL dashboard checks. Discord HTTP simulated.
- Follow-up — 70xrightt-staff-dashboard-acceptance-01. Run the [existing post checks](../docs/staff-dashboard-testing.md#interaction-recovery-regression-and-smoke-test) after approved deployment.

## 2026-12-15 — 70xrightt-seasonal-stat-fix-01 — Official seasonal counters and prospective streaks
- By — @70xrightt
- Changed — Replaced seasonal roster reconstruction with official PostgreSQL player statistics and shared competitive eligibility. Added private individual audits, version 2 title refresh, prospective streak maxima and duplicate-safe result recording with transactional rollback. Retired seasonal backfill. Preserved finalized titles and independent relationship recovery.
- Verified — 353 Python tests, frontend regressions, compilation and diff checks passed. Disposable PostgreSQL verified 49 GP beating 48 without recoverable matches, three rollovers, duplicate results, rollback, dashboard routes, relationships, recovery and quick review. No production access or live Discord acceptance.
- Follow-up — 70xrightt-seasonal-titles-acceptance-01. Check the [transition season and rollover guide](../docs/seasonal-title-administration.md).

## 2026-12-15 — 70xrightt-staff-dashboard-01 — Private Discord operations panel
- By — @70xrightt • 70xrightt-staff-dashboard-01
- Changed — Added opt-in staffpanel setup and recovery, private queue and match controls, member and ticket management, verification and account handoffs, moderation, history, statistics, audit, diagnostics and settings. Preserved original ticket and game service checks.
- Verified — 351 Python tests after seasonal title integration, frontend, compilation, diff checks and disposable PostgreSQL fixtures including 5,000 fictional players and simulated Discord routes. No live publication or deployment.
- Follow-up — 70xrightt-staff-dashboard-acceptance-01. See [operations](../docs/staff-dashboard.md), [permissions](../docs/staff-dashboard-permissions.md) and [testing](../docs/staff-dashboard-testing.md).

## 2026-12-15 — 70xrightt-seasonal-titles-01 — Exclusive seasonal titles and Hall of Fame
- By — @70xrightt
- Changed — Intentionally superseded PR #68. Retired collectible commands, workers and capture triggers while preserving legacy data. Added ten exclusive standings, automatic profile records, a permanent Hall of Fame, private evidence review, confirmed transactional rollover, archived corrections and controlled ceremony publication. See [administration](../docs/seasonal-title-administration.md).
- Verified — 313 Python tests, frontend regressions, compilation and diff checks passed. Disposable PostgreSQL covered three seasons with 30 winners, concurrent and interrupted rollover, stale previews, identity reversal, legacy retirement, archived corrections, ceremony reservations, relationships, OP.GG, queue, returns, tickets and ratings. No live Discord or production changes.
- Follow-up — 70xrightt-seasonal-titles-acceptance-01

## 2026-12-15 — 70xrightt-achievements-01 — Cosmetic achievements and collectible titles
- By — @70xrightt • 70xrightt-achievements-01
- Changed — 115 goals, 101 titles, a fifth profile tab, private unlocks, an active-member board and guarded historical import. Public firsts default off. No changes to competitive rules or official results.
- Verified — 322 Python tests, frontend regression, compilation, diff and disposable PostgreSQL checks. Tested identity reversal, concurrent backfill, season rollover, firsts, delivery failure and 50,000 fictional matches. Discord simulated only.
- Follow-up — 70xrightt-achievements-acceptance-01 and 70xrightt-achievements-evidence-01. See [operations](../docs/achievement-administration.md) before deployment.

## 2026-12-15 — 70xrightt-history-bulk-recovery-01 — Quick Review and solo historical recovery
- By — @70xrightt • 70xrightt-history-bulk-recovery-01
- Changed — Added grouped recommendations, page approval, durable holds, private player search and audited self-confirmation for the server owner, Administrators and Customs Admin. Final recovery remains separate. Existing recovery tables are reused.
- Verified — 304 Python tests, frontend, compilation and diff checks. Simulated Discord and disposable PostgreSQL covered seven pages, 67 fictional aliases across 72 games, permission removal, restart, concurrent review, undo and relationship regression. No live recovery.
- Follow-up — 70xrightt-stats-history-acceptance-01. See the [private review guide](../docs/historical-identity-recovery.md).

## 2026-12-15 — 70xrightt-queue-recovery-01 — Staff decisions and private queue status
- By — @70xrightt
- Changed — Add private player status, reasoned strike forgiveness, timer removal, dedicated review resolution, a staff dashboard and fresh authorization at confirmation.
- Verified — 301 Python tests, website regression, frontend build, JS syntax, compilation, diff validation and all eight PostgreSQL integration scripts passed with isolated data and simulated Discord.
- Follow-up — 70xrightt-queue-recovery-acceptance-01 covers Discord acceptance and final enforcement policy approval.

## 2026-12-15 — 70xrightt-queue-recovery-01 — Optional progressive enforcement
- By — @70xrightt
- Changed — Record one missed opportunity per player per valid generation with a rolling UTC window. Default off. Gate admission and FIFO promotion, send private notifications and keep an authenticated fallback.
- Verified — 283 Python tests, PostgreSQL queue smoke including duplicate and rolling expiry tests, website tests and frontend build passed. No live validation.
- Follow-up — Add staff actions and private status before any policy activation.

## 2026-12-15 — 70xrightt-queue-recovery-01 — Priority requeue
- By — @70xrightt
- Changed — Preserve signup and waitlist order on ready timeout, bind web and Discord confirmations to one generation and restore interrupted checks without carrying readiness forward.
- Verified — 279 Python tests, disposable PostgreSQL queue smoke, website checks, frontend build, compilation and diff checks passed. Discord simulated.
- Follow-up — Stack disabled-by-default enforcement and private commands separately. Preserve historical recovery work.

## 2026-12-15 — 70xrightt-stats-history-recovery-01 — Historical identity review and provisional relationships
- By — @70xrightt • 70xrightt-stats-history-recovery-01
- Changed — Private read-only audit, scoped staff decisions, confirmed recovery and independent rollback. Added an analytics projection and append-only ledger. One through nine games now show provisional progress. Official rate awards still require ten games.
- Verified — 276 Python tests, frontend, compilation and diff checks. Disposable PostgreSQL 17 covered concurrent decisions, interruption, stale evidence, archive rollover, revocation, source preservation, 50,000 fictional matches, OP.GG, tickets, returning-player eligibility and ratings. Discord simulated only.
- Follow-up — 70xrightt-stats-history-acceptance-01. Review [startup and recovery requirements](../docs/historical-identity-recovery.md) before rollout. Production coverage unknown.

## 2026-12-15 — 70xrightt-stats-relationships-01 — Player synergy and rivalries
- By — @70xrightt • 70xrightt-stats-relationships-01
- Changed — Added the Synergy & Rivals profile tab and `!synergy`, `!rivals`, `!duo` and `!versus`. Regular results now keep IDs, roles and mode beside the original display strings. Older history requires verifiable IDs. No name-based backfill.
- Verified — After syncing #55, 266 Python tests, frontend, compilation and diff checks passed. Disposable PostgreSQL 17 covered the result writer, rollback deletion, rollover, duplicate and ambiguous history, concurrent access, pair benchmarks, OP.GG, ticket management, returning-player visibility, verification and ratings. Discord was simulated.
- Follow-up — 70xrightt-stats-relationships-acceptance-01. Follow the [desktop and mobile walkthrough](../docs/player-relationships.md#desktop-and-mobile-acceptance) before production rollout.

## 2026-12-15 — 70xrightt-onboarding-return-01 — Returning player review
- By — @70xrightt
- Changed — Track each guild return and withhold queue and Discord standings access until another staff member confirms eligibility. Reuse signup tickets, current ratings, approved links, private activity and five-minute completion. Require recorded moderation checks and rank reassessment at 90 days. Add five isolated sandbox examples and recovery instructions.
- Verified — 246 Python tests, website frontend checks, compilation and diff validation passed. Disposable PostgreSQL 17 passed the return, completion, rating and closure scripts with simulated Discord. No live guild or production validation.
- Follow-up — 70xrightt-tickets-pilot-01 covers isolated Discord acceptance, including role failures and restart recovery.

## 2026-12-14 — 70xrightt-profile-embed-links-01 — Embed approved player profile links
- By — @70xrightt • 70xrightt-profile-embed-links-01
- Changed — Show approved OP.GG and League of Graphs links beneath the Overview title. Keep the three navigation buttons and the existing unlinked fallback.
- Verified — 233 Python tests after syncing #51, frontend regression, compilation and diff checks passed. Coverage includes single-link and unapproved cases, navigation and timeout.
- Follow-up — Check link rendering and destinations in an isolated Discord guild. Live Discord remains unverified.

## 2026-12-14 — 70xrightt-opgg-channel-discovery-01 — Recover OP.GG discovery from unknown channel types
- By — @70xrightt • 70xrightt-opgg-channel-discovery-01
- Changed — On discord.py InvalidData, inspect the authenticated guild inventory and fetch OP.GG matches individually. Count all channels, stop on unsafe or incomplete results and report fallback outcomes privately.
- Verified — 231 Python tests, frontend regression, compilation and diff checks passed. Used discord.py 2.7.1 with simulated HTTP for unknown types, missing and duplicate destinations, incomplete responses, capacity, privacy and repeated setup.
- Follow-up — 70xrightt-opgg-setup-acceptance-01. Confirm discovery and resource reuse in Discord after deployment approval.

## 2026-12-14 — 70xrightt-tickets-reminders-01 — Player inactivity reminders
- By — @70xrightt • 70xrightt-tickets-reminders-01
- Changed — Claimants can request a player response, pause for staff or hold a ticket. Durable 24-hour and 48-hour reminders check for replies and review blockers. The optional 72-hour closure remains disabled by default.
- Verified — After syncing #47, 222 Python tests, frontend regression, compilation and diff checks passed. Disposable PostgreSQL exercised restart recovery, reminder deduplication, review blocking and private archival with simulated Discord.
- Follow-up — Run [isolated reminder acceptance](../docs/native-tickets.md#isolated-reminder-acceptance). Obtain team approval before enabling inactivity closure.

## 2026-12-14 — 70xrightt-opgg-setup-fix-01 — Diagnose and resume OP.GG panel setup
- By — @70xrightt • 70xrightt-opgg-setup-fix-01
- Changed — Added private administrator diagnosis and status, stage-specific failures with log references and independent attempt history. Serialize setup with synchronization, recheck private resources and keep intake paused until reconciliation and publication succeed.
- Verified — 212 Python tests, frontend, compilation and diff checks passed. Disposable PostgreSQL 17 and simulated Discord covered lock contention, read-only grants, schema failures, interrupted publication, restart, preservation of pending and approved accounts, ticket lifecycle, countdown and ratings.
- Follow-up — 70xrightt-opgg-setup-acceptance-01. Production cause remains unconfirmed. No live Discord or Railway tests.

## 2026-12-14 — 70xrightt-tickets-lifecycle-01 — Staff ticket management
- By — @70xrightt • 70xrightt-tickets-lifecycle-01
- Changed — Current claimants can release, transfer or rename a ticket. Confirmed closures can include a staff-only reason. Recovery reconciles interrupted renames without repeating them.
- Verified — 198 Python tests, frontend regression, compilation and diff checks passed. Disposable PostgreSQL tested assignments, rename, private reason, verification countdown and cleanup recovery with simulated Discord.
- Follow-up — Run [isolated management acceptance](../docs/native-tickets.md#isolated-management-acceptance). Archived case recovery and abandoned assignment overrides need policy approval.

## 2026-12-14 — 70xrightt-onboarding-close-01 — Complete verified signup tickets
- By — @70xrightt • 70xrightt-onboarding-close-01
- Changed — Confirm reviewed ratings privately, schedule closure five minutes after verification and let staff cancel, resume or confirm immediate closure. Revalidate before using the guarded transcript and deletion workflow. No backfill or sandbox changes.
- Verified — 194 Python tests, frontend regression, compilation and diff checks passed. Disposable PostgreSQL covered ratings, override, countdown, lost confirmation acknowledgement, contention, restart, review blocking, archive failure and deletion retry with simulated Discord.
- Follow-up — Run [isolated Discord acceptance](../docs/native-tickets.md#isolated-discord-acceptance) before rollout. Live Discord and Railway remain unverified.

## 2026-12-15 — cxal-draft-ranks-01 — Captains Draft player rows
- By — @cxal-dev
- Changed — Bold captain names, plain PCL ranks and linked Solo/Duo labels from approved OP.GG profiles. Draft-only snapshot with a three-second network budget and N/A fallback. No changes to stored ratings, approvals or team selection.
- Verified — Python compilation and eight offline draft rank tests passed using a socket-free Windows event loop harness. Package downloads were unavailable, so the discord.py regression suite still needs to run.
- Follow-up — Check real English OP.GG responses, link revocation, full rosters, mobile wrapping and both confirmations in an isolated guild before rollout.
## 2026-12-14 — 70xrightt-opgg-submissions-01 — Collect OP.GG submissions from verified players
- By — @70xrightt • 4fa6ba9
- Changed — Added opt-in consent-based submissions, private staff review, progress and status views, and recovery of Missing OP.GG access from verified membership and approved public accounts.
- Verified — 180 Python tests, frontend regression, compilation, diff checks, and isolated PostgreSQL schema, concurrent review, approval invalidation and audit checks passed.
- Follow-up — Run the [isolated Discord walkthrough](../docs/opgg-submissions.md) before enabling the feature in production.

## 2026-12-14 — 70xrightt-winrates-links-01 — Link approved OP.GG profiles in #winrates
- By — @70xrightt • 75e9c83
- Changed — Player names in the automatic Top Winrates pages link to approved public OP.GG accounts. Ordering, stats and existing message refreshes are unchanged.
- Verified — All 172 Python tests, frontend regression, compilation and Git diff validation passed.
- Follow-up — Check the masked player links and in-place refresh in Discord desktop and mobile.

## 2026-12-14 — 70xrightt-opgg-management-01 — Manage approved OP.GG accounts and link draft ranks
- By — @70xrightt • edba091
- Changed — Added staff assignment, replacement and removal confirmations, private bulk import and missing-account tracking. Captains Draft links the rank label to the approved OP.GG profile.
- Verified — 169 Python tests, frontend regression, compilation, diff validation and isolated PostgreSQL ownership, concurrency, bulk apply and audit checks passed.
- Follow-up — Run the [isolated Discord walkthrough](../docs/opgg-management.md), including CSV upload and desktop and mobile hyperlinks.

## 2026-12-14 — 70xrightt-captains-07 — Show ranks without raw ratings in Captains Draft
- By — @70xrightt • 974c4d6
- Changed — Hide raw PCL ratings in draft player rows and menus while retaining rank labels, emoji and approved OP.GG links. Exact ratings still drive captain eligibility and the draft snapshot.
- Verified — 161 Python tests, including 20 Captains Draft tests, frontend regression, compilation and Git diff validation passed.
- Follow-up — Confirm draft rendering on desktop and mobile in an isolated Discord guild.

## 2026-12-14 — 70xrightt-captains-06 — Link approved OP.GG profiles in Captains Draft
- By — @70xrightt • cc51c4e
- Changed — Captains and available or drafted players show their publicly approved OP.GG profile alongside the draft rating. Each refresh rechecks approvals in one query. Lookup failures leave the draft usable.
- Verified — 161 Python tests, including 20 Captains Draft tests, frontend regression, compilation and Git diff validation passed.
- Follow-up — Use the PR walkthrough to confirm that hyperlinks open the correct profiles on Discord desktop and mobile.

## 2026-12-14 — 70xrightt-captains-05 — Show overall ratings during Captains Draft
- By — @70xrightt • 20ef531
- Changed — The available-player embed and pick menu show overall PCL rank and rating from the draft snapshot. Player order and draft controls are unchanged.
- Verified — 158 Python tests, including 18 Captains Draft tests, frontend regression, compilation and Git diff checks passed.
- Follow-up — Verify the embed and menu on desktop and mobile Discord in an isolated guild.

## 2026-12-14 — 70xrightt-stats-profile-01 / 70xrightt-stats-roles-01 / 70xrightt-stats-history-01 — Discord player analytics
- By — @70xrightt
- Changed — Added season and recent form to profiles, assigned-role statistics and paginated match history with season and role filters. Existing records are read without a database migration.
- Verified — 157 Python tests, frontend regression, compilation, Git diff validation and isolated PostgreSQL analytics checks. Live Discord acceptance remains pending.
- Follow-up — [Discord walkthrough and data limits](../docs/player-analytics.md). Keep comparisons, graphs, advanced leaderboards and season summaries on the roadmap.

## 2026-12-14 — 70xrightt-onboarding-history-01 — Link ranked accounts and evaluate sample history
- By — @70xrightt • [PR #24](https://github.com/tragiicisbad/League-Team-Builder/pull/24)
- Changed — Added League of Graphs links, private account review, and fictional ranked history scenarios. Real peaks remain staff-confirmed.
- Verified — 151 Python tests, frontend regression, compilation, Git diff checks, and isolated PostgreSQL 17 rating and closure smoke checks passed. Live Discord acceptance remains pending.
- Follow-up — Qualify an authorized ranked history source under `70xrightt-onboarding-history-provider-01`.

## 2026-12-14 — 70xrightt-verification-override-01 — Allow staff verification overrides
- By — @70xrightt • [PR #22](https://github.com/tragiicisbad/League-Team-Builder/pull/22)
- Changed — Staff can save ratings without OP.GG, confirm a logged manual verification override, and submit private OP.GG evidence without publishing it. Added the noopgg sandbox scenario.
- Verified — 146 Python tests, frontend regression, compilation and Git diff validation passed. Isolated PostgreSQL 17 verified onboarding, override retry, staff evidence and closure. Live Discord acceptance is pending.
- Follow-up — Run the isolated native tickets walkthrough.

## 2026-12-14 — 70xrightt-captains-04 — Restore snake draft picks
- By — @70xrightt • [PR #19](https://github.com/tragiicisbad/League-Team-Builder/pull/19)
- Changed — New Captains Drafts use A-B-B-A-A-B-B-A regardless of map side. The draft displays the full order and highlights consecutive picks. Captain selection, priority, side choice and confirmation keep their existing rules.
- Verified — 137 Python tests including 17 draft tests, frontend regression, compilation and Git diff checks passed. Live Discord testing remains pending.
- Follow-up — Run the isolated walkthrough in the PR.

## 2026-12-14 — 70xrightt-onboarding-preview-01, 70xrightt-onboarding-apply-01 and 70xrightt-edit-peak-01 — Staff rating review
- By — @70xrightt • [PR #15](https://github.com/tragiicisbad/League-Team-Builder/pull/15)
- Changed — Share private previews and adjustments across ticket staff, the player editor and simulated signups. Save all ratings together, retry Discord operations separately, record staff activity and refresh ticket progress. Reject stale signup menus after verification, require fresh review for changed account associations and suppress duplicate verification logs. Preserve manual closure and public profile approval.
- Verified — 136 Python tests, frontend regression, compilation and diff checks passed. Isolated PostgreSQL 17 covered rollback, concurrent lock rejection, stale evidence, preserved season data, pilot schema upgrade, account conflicts, retry after unrelated coin changes and completion. Discord was simulated.
- Follow-up — `70xrightt-onboarding-acceptance-01` and the native ticket pilot remain open.

## 2026-12-14 — 70xrightt-tickets-close-01 — Delete manually closed ticket channels after archival
- By — @70xrightt • [PR #20](https://github.com/tragiicisbad/League-Team-Builder/pull/20), recovering [PR #17](https://github.com/tragiicisbad/League-Team-Builder/pull/17)
- Changed — Require staff other than the owner to confirm closure. Check every transcript attachment in the private archive before deleting the original managed channel. Retry pending work across restarts, keeping history and replacement tickets intact. Verification and test sessions remain separate.
- Verified — Combined with the snake draft change, 145 Python tests, frontend regression, compilation and Git diff checks passed. Isolated PostgreSQL 17 checked failed deletion, restart, preserved records, new ticket creation and onboarding. Discord interactions were simulated.
- Follow-up — Run the [isolated closure checks](../docs/native-tickets.md#staff-confirmed-closure-and-recovery) under `70xrightt-tickets-pilot-01`.

## 2026-12-14 — 70xrightt-profile-opgg-01 — Show staff-approved OP.GG links in profiles
- By — @70xrightt • [PR #9](https://github.com/tragiicisbad/League-Team-Builder/pull/9)
- Changed — Profiles show one explicitly approved OP.GG link, independent of ticket evidence. Authorized staff link and correct it through `!edit`. Staff changes are audited, and account collisions are rejected.
- Verified — After syncing main, all 125 Python tests, frontend regression, compilation and diff checks passed. PostgreSQL 17 smoke tested schema setup and approval readback. Discord was simulated.
- Follow-up — Complete isolated Discord and concurrent account acceptance before merge.

## 2026-12-14 — john-tickets-20 — Handle unknown Discord channels
- By — @tragiicisbad • codex/john-tickets-20
- Changed — Native tickets and administrator signup tests recover matching text channels when discord.py rejects a guild listing containing channel type 20.
- Verified — All 121 Python unit tests passed, including recovery, duplicate checks and inventory failure. Live Discord commands untested.
- Follow-up — Recheck the internal HTTP client fallback when upgrading discord.py.

## 2026-12-14 — 70xrightt-railway-handoff-01 — Document Railway ticket configuration
- By — @70xrightt • [PR #13](https://github.com/tragiicisbad/League-Team-Builder/pull/13)
- Changed — Added the Railway and Discord troubleshooting handoff and linked it from AGENTS.md, the native tickets runbook, and the team guide.
- Verified — Checked source references, command replies, sample configuration, official documentation, internal links, and the documentation diff.
- Follow-up — An authorized operator must verify the actual production configuration, logs, and Discord acceptance before closing the reported incident.

## 2026-12-13 — 70xrightt-testsignup-01 — Add administrator test signup sessions
- By — @70xrightt • [PR #11](https://github.com/tragiicisbad/League-Team-Builder/pull/11)
- Changed — Guild administrators can open a private test ticket, register or edit simulated preferences, submit fictional OP.GG evidence, and use the shared peak-rank calculator. Sessions and cleanup persist separately from player and production ticket records.
- Verified — All 118 Python tests, frontend regression, compilation, and Git diff checks passed. Isolated PostgreSQL verified initialization, locking, persistence, cleanup, and isolation. Live Discord testing is pending.
- Follow-up — Run the administrator sandbox walkthrough in the native tickets runbook.

## 2026-12-13 — 70xrightt-chatbbc-01 — Add the ChatBBC GIF Easter egg
- By — @70xrightt • [PR #10](https://github.com/tragiicisbad/League-Team-Builder/pull/10)
- Changed — ChatBBC replies directly with the bundled GIF, without pinging the author. Existing GIF triggers, ticket intake, and command processing continue to work.
- Verified — All 109 Python tests, the frontend regression check, Python compilation, and Git diff validation passed. Verified the bundled GIF matches the downloaded file. Live Discord testing is pending.
- Follow-up — Verify the attachment reply in an isolated Discord channel.

## 2026-12-13 — 70xrightt-onboarding-peak-01 — Staff peak-rank calculator
- By — @70xrightt • [PR #8](https://github.com/tragiicisbad/League-Team-Builder/pull/8)
- Changed — Authorized ticket staff can enter a qualifying peak and calculate all five proposed standard-role ratings using the shared PCL scale. Master+ deductions, Fill and ambiguous preferences route to manual review. Calculations do not apply ratings or verification.
- Verified — All 104 Python tests, frontend regression, compilation and Git diff checks passed. Live Discord testing is pending.
- Follow-up — `70xrightt-onboarding-preview-01`, then `70xrightt-onboarding-apply-01`.

## 2026-12-13 — 70xrightt-captains-03 — Select the two lowest-rated captains
- By — @70xrightt • [PR #7](https://github.com/tragiicisbad/League-Team-Builder/pull/7)
- Changed — Captains Draft selects the two lowest overall PCL ratings using a fixed, randomized tie order. Staff can retry a draft paused for invalid ratings or excuse a captain and promote the next eligible player before the independent priority draw.
- Verified — All 16 Captains Draft tests, all 97 Python tests, the frontend regression check, Python compilation and Git diff checks passed. Live Discord verification remains pending in an isolated guild.
- Follow-up — Run the isolated Discord walkthrough in the PR.

## 2026-12-13 — 70xrightt-tickets-02 — OP.GG intake, activity logs and departure cleanup
- By — @70xrightt • [PR #5](https://github.com/tragiicisbad/League-Team-Builder/pull/5)
- Changed — Collect the ticket owner's highest-account OP.GG submission, preserve review evidence, and deliver staff activity logs. Confirm guild departures before archiving and deleting managed ticket channels or filtering active leaderboards. Preserve ratings and history.
- Verified — All 88 Python tests, frontend regression, Python compilation and diff checks passed. Tests used simulated Discord and SQLite. Native PostgreSQL and live Discord remain pending.
- Follow-up — Pilot in an isolated guild, then add the staff peak-rank calculator and rating preview.

## 2026-12-13 — 70xrightt-tickets-01 — Native Discord signup tickets
- By — @70xrightt • [PR #4](https://github.com/tragiicisbad/League-Team-Builder/pull/4)
- Changed — Add an opt-in ticket panel, private signup channels, shared Sign Up controls, staff claims, confirmed closure, and recoverable text transcripts in a staff-only archive.
- Verified — All 8 ticket tests, all 74 Python tests, frontend regression and Python compilation passed. Ticket SQL was exercised through temporary SQLite with a simulated advisory lock. Isolated Discord and PostgreSQL verification remain pending.
- Follow-up — Profile intake, account deduplication, and manual-review handoff.

## 2026-12-13 — 70xrightt-signup-01 — Shared Discord signup and safe registration
- By — @70xrightt • [PR #3](https://github.com/tragiicisbad/League-Team-Builder/pull/3)
- Changed — `/signup` and the reusable Sign Up button open the same player-bound menu. Concurrent Discord and website signup preserves existing lane and season ratings while saving role preferences and recalculating overall rating.
- Verified — All 3 signup tests, all 66 Python tests, and the frontend regression check passed. The storage test used SQLite. Live PostgreSQL and Discord were not tested.
- Follow-up — Native ticket panel and lifecycle.

## 2026-12-13 — 70xrightt-captains-02 — Random priority and side selection
- By — @70xrightt • [PR #2](https://github.com/tragiicisbad/League-Team-Builder/pull/2)
- Changed — After captain replacements close, a 50/50 draw gives one captain the choice of first pick, Blue Side, or Red Side. The opposing captain receives the remaining decision, and whichever side has first pick starts the alternating draft.
- Verified — All 7 Captains Draft tests, all 63 Python tests, and the frontend regression check passed. Live Discord verification is pending and the PR includes staff test steps.
- Follow-up — None.

## 2026-12-13 — 70xrightt-captains-01 — Alternating Captains Draft picks
- By — @70xrightt • [PR #1](https://github.com/tragiicisbad/League-Team-Builder/pull/1)
- Changed — Captains take one player per turn, alternating until each team has five players. Draft controls reject selections submitted from an earlier turn.
- Verified — All 3 Captains Draft tests, all 59 Python tests, and the frontend regression check passed. Live Discord was not tested.
- Follow-up — None.

## Recent history before the board

From Git commit summaries, newest first. These changes have not been retested for this log.

- `ea6beb0` Released the queue after Mayrams results and added recovery for completed matches after restart.
- `02911e8` Added persistent winner confirmation buttons for all queue types.
- `1ac9fd0` Refreshed website assets for the moderator player directory.
