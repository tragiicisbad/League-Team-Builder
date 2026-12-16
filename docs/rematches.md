# Instant rematches and series

## Running a series

After a real Open, Emerald, Diamond, Captains Draft or Mayram result, the existing **#match-history** result shows each side’s count and a 60-second deadline. All ten original players must choose **Rematch**. Anyone on that roster can select **Decline** to end the offer, even after confirming. Responses are private. Test-filled and simulated games never qualify.

A unanimous vote opens a fresh five-minute **Ready Check** in **#queues**. Everyone must choose **READY** again. Declines and timeouts end the attempt without queue penalties. The offer and check reserve no places. Joining a different signup or waitlist cancels the attempt. Ordinary signups keep their order. If a slot is unavailable or eligibility changes, staff can start a normal game instead.

The ready card becomes **Match Ready**. Each game gets its own permanent number, match-history controls and eligible voice rooms under the existing voice settings. Cancelled checks can leave gaps in numbering. Teams exchange sides every game. Roles and confirmed captains stay fixed. Rematches skip balancing, swaps, drafting and bidding. Mayram retains separate MMR, without role assignments, coins or team voice automation.

Team A started Blue and Team B started Red. The score follows those rosters on both panels. Two consecutive rematches are allowed by default, including after 2–0. The final result shows the series winner and roster or a tie, plus game numbers. No series conclusion is announced for a single game.

## Staff Dashboard → Queue & Matches → Rematches

- Staff can refresh the private view to check game numbers, score, confirmation counts and deadlines. **Cancel** ends the selected pending offer or check. Once teams are active, use the existing exact-match controls.
- The guild owner, Discord administrators and designated Admin role can **Disable**, **Enable** or **Set limit** from 1 to 99 consecutive rematches. The default is enabled with a limit of two. Disabling closes pending checks. Lowering the limit closes attempts already over it. Neither change cancels an active game. Changes and staff cancellations are audited.
- Record results only in **#match-history**. With two games active, use the winner buttons or reply to the exact post. The existing latest-result rollback safeguards apply. A correction replaces the reversed score and settlement. Old vote controls cannot confirm a corrected result.
- Eligible standard matches award normal MMR and statistics. With captain coins active, the original awards 8 for winning and 5 for losing. Each rematch awards 4 and 2 after rounding down. Only the original game spends a winning bid. No series bonus applies.

## Operations and recovery

Use the existing single bot worker, PostgreSQL connection, member access and channel permissions to view, read history and send messages in both channels. No new credentials or packages. Deploy between games. Startup creates **pcl_rematch_settings**, **pcl_series_games** and **pcl_retired_checks**. The captain wallet migration expands its existing reward constraint when auctions are enabled. Use a database owner that can alter that constraint. Existing rewards stay intact.

Series rows use the active title season, guild and teams message. Result settlement and series progression commit together. Pending votes survive restart against their absolute deadlines. The next game and queue checkpoint commit together. Season rollover retires pending offers. A different season cannot extend a series. The worker retries edits, looks for existing bot-owned posts and retires interrupted ready controls. Restore channel access first if edits fail. Use **Matches → Repair result posts** for an active game. If Riot setup is delayed, check the provider and linked accounts. The bot checks for a saved code before retrying. Never repeat a result to repair a message.

For a code rollback, disable rematches, let active matches finish, verify outstanding panels have closed and revert the application in an idle window. Keep the additive database records and expanded ledger constraint. Do not reset the queue, delete results or reverse earned coins as a deployment step.

## Isolated Discord acceptance

1. Use a staging bot with ten eligible accounts and one outside observer. Verify a test-filled result has no offer. Record a real staging game and check one integrated offer with no repeated mentions.
2. Try an outsider, a duplicate click, a decline and an expired offer. Verify private feedback, closed controls and no penalty. Confirm staff cancellation works and a Moderator cannot change settings.
3. Reach ten votes, restart staging during readiness and confirm the same deadline and counts. Decline or miss readiness. Check that an unrelated signup remains intact. Repeat while one participant joins another signup.
4. Complete both checks. Confirm a new game number, flipped sides, unchanged roles and captains, fresh result controls and correct voice rooms. Verify no second bid or charge. Try a parallel signup and settle both games independently.
5. Finish three games including a third after 2–0. Verify one final summary, full MMR and 4/2 coins where enabled. Set the limit to one and finish tied. Check a corrected latest result and reject the superseded buttons.
6. Repeat for both ranked queues, Captains Draft and Mayram. Verify rank changes can disqualify players. Check Mayram isolation and the existing tournament flow if configured. Verify pending controls expire at a disposable season transition.
