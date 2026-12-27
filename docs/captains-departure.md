# Captains Draft departures · local review

Open **Staff Dashboard → Queue & Matches → Mark departure**. Select an active player, review the game number, stage, player and team, then confirm or cancel. Use this when someone has to leave. A player who only needs to step down as captain can still use the existing staff excuse process during setup. A lost voice connection alone does nothing.

The confirmation records the staff member, player, game, phase and outcome in the dashboard audit. It asks for no personal explanation. The public reset card names nobody. No new penalty, coin charge, rating change or match result is created.

## What the preview does

| When | Effect |
| --- | --- |
| Registration | Existing signup and waitlist behavior. |
| Ready check | Staff can mark a departure during an incomplete, unexpired check. Ordinary declines still work before unanimity. The retired check cannot record a missed response. |
| All ten confirmed | Entrants must contact staff to leave. Waitlist-only departures remain available. The staff control becomes available again when the draft has a published checkpoint. |
| Bidding through the first lineup confirmation | A captain, drafted player or unpicked player has the same effect. End this attempt, release its bid reservation, discard sides, turn order, manual and automatic picks, roles and confirmations. |
| Final confirmation and match generation | Refuse the change, including while a tournament code or team post is being created. The control cannot edit a running game, an earlier parallel game or a rematch. |

The remaining nine keep their order in the same signup. The first eligible waiter who can complete both five-role teams joins the new check. Skipped players keep their relative order. If nobody fits, show nine held seats and let more people join. A returning leaver can queue but cannot fill their own vacancy with the same nine. This restriction ends with that vacancy. Ordinary registration and eligibility rules still apply.

All ten must confirm within a new three-minute check. No previous readiness carries over. Once everyone confirms, start a new captain selection and auction where enabled. The original winner owes nothing for an abandoned auction. The new attempt can produce different captains and a different pick order. If the substitute declines or misses ready while the nine remain, try the next eligible fit. If more players leave, normal queue recovery applies to the changed group.

## Recovery and coordination

The staff confirmation checks current permissions and binds the action to the game, signup, ordered rosters, draft revision, auction and check. The draft mutex precedes the match and snapshot locks. The snapshot and pending staff audit update commit together before any old control stops. A stale state or missing audit reservation rejects the whole transition. The new checkpoint contains no old draft or live ready timer. A crash after commit can require a fresh ready check. Existing signup recovery retries delivery. A failed edit may leave an inert old draft card visible, so check the current signup before retrying.

Keep the Open Queue pilot's private offers and lane exceptions separate. In the proposed format vote, stopping the old draft ends that ballot. Reevaluate the new roster independently. Match History should show only the draft that produced the match. Never append the abandoned picks to the next attempt. The separate pick-recording change needs a fresh integration check when available.

## Decisions for review

- Should the staff-only period start when everyone is ready, or earlier for individual players who already confirmed?
- Is the fresh ready check sufficient consent for a waitlisted replacement, or should they receive a private offer first? Ordinary missed-check rules remain in force on a new check.
- Should staff be able to undo an accidental departure before a replacement joins? This preview has no undo.
- A draft that simply times out still follows the existing cancellation path, which can empty the waitlist. Consider a staff hold instead. No automatic emergency is inferred.
- After match creation, keep cancel/remake separate or design a staff-confirmed pregame remake with an explicit start boundary. Review predictions, captain charges, tournament codes, votes, voice rooms, final roster and match attribution together. No post-creation substitutions are implemented.

## Verification before any release

Use isolated Discord and PostgreSQL staging for staff authorization, stale controls, real message replacement, rollback on a failed audit write, a worker restart during the new check, both parallel game orders and settling one completed match. Confirm that the void draft leaves no charge or pick record. The local tests use simulated Discord and a SQLite-backed queue store.

