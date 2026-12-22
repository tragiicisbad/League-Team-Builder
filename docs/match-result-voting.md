# Participant result confirmation

In the existing `#match-history` card for an active real 5v5, choose **Blue Victory** or **Red Victory**. Seven different players from that specific match must choose the same winner before the normal result writer runs. You may change your vote before recording. A split vote leaves the match open. The card displays totals, not individual ballots. Staff retain the existing immediate confirmation and result commands; staff do not have to be offline for voting to work.

Votes are stored in the existing queue checkpoint with the Match Ready message identity and roster revision. They remain separate for concurrent games. Changes to the roster or a rollback invalidate old votes. Synthetic test rosters are staff-only. A restart restores pending votes and retries a durable quorum once per process. If recording is blocked or fails, staff can inspect the existing scorecard and normal recovery path rather than independently awarding ratings or coins.

## Predictions and ratings

Voting is gated until the match's PCL Coin prediction deadline has passed (or the pool is no longer open). For a rematch, wait for publication and any prediction window to finish. No vote creates, locks, refunds or settles a pool. The existing result writer owns all rating adjustments, predictions, coin awards, rollback, rematch state, history publication and voice cleanup. The result lock serializes voting, staff scoring and prediction actions. A participant quorum edits the existing history card, labeled with the confirmation source; it does not create another result post.

## Isolated Discord acceptance

Use an isolated guild and database for the following; synthetic test queues are not eligible for player voting.

1. Start a real ten-person 5v5. Confirm there is one match-history card with both totals and the existing winner buttons. A spectator or a player from a different game cannot vote.
2. While predictions are open, try a player vote and verify it is rejected privately without adding a ballot. Confirm prediction placement remains unchanged.
3. After the window, vote with six distinct participants. Repeat one vote and change another to the opposite side; verify the totals and no rating or coin settlement yet.
4. Reach seven matching votes. Confirm the existing card finalizes once, with the proper winner and confirmation source. Ratings, statistics, coin rewards, matched predictions and voice cleanup must match an ordinary staff-confirmed game.
5. Start two matches together. Verify the second match's votes and prediction pool remain independent. Try concurrent seventh and eighth votes for one match; verify no duplicate result or payout.
6. Restart with a pending six-vote match. Verify the totals persist; the seventh matching vote completes normally. Check durable quorum recovery after a restart in a simulated fail-before-commit case.
7. With a disputed result, staff may confirm immediately. A subsequent vote on the completed card must not score again.
8. Verify a staff swap or rollback discards votes for the old roster revision, and synthetic test queues remain staff-only. Repeat with supported tournament and rematch paths.

## Automated validation

- Python unit discovery: 968 passing. Command directory: 25 passing (included in discovery).
- Isolated PostgreSQL: all 29 scripts passed, including `tests/postgres_result_votes.py`. This fixture verifies an open prediction blocks voting, six votes make no changes, the seventh records once, matched deltas are +4/-4, exactly ten participants receive existing reward rows, and a separate prediction's open state and held stake are preserved.
- Three non-browser JavaScript checks passed. Two existing frontend browser checks could not launch Chromium in the test environment. No frontend files changed.
- Git diff whitespace check and Python compilation passed. No live service or production database was accessed. Railway deployment and Discord acceptance remain pending.
