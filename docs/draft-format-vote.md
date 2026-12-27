# Captains Draft format vote

Approved pilot · cxal-draft-balance-01

## Decision for the lobby

After all ten players are ready and the captain pair is settled, **Start Draft**
checks the balance before revealing first pick or side priority. An eligible
lobby sees the comparison in the existing public Discord post. The board shows
a projected Captains Draft gap and the actual Open Queue alternative with both
teams, roles, assigned MMR and totals. It never ranks draft picks or identifies
a favored captain. During the vote the website cannot accept a pick.

| Rule | Behavior |
| --- | --- |
| Eligibility | The ten ready players, including both captains. No spectators, waitlisted players or staff proxies. |
| Ballot | **Yes, switch** or **No, keep draft**. One private ballot per player. A later choice replaces the earlier one. |
| Closing | All ten have responded or 60 seconds have elapsed, whichever happens first. Outstanding votes abstain. Only the final totals are public. |
| Threshold | Six Yes votes out of ten. Five Yes votes, including a tie, retain Captains Draft. |
| Confirmation | Either captain or a staff member must press **Confirm Open Queue** within 30 seconds of passage. The tally alone cannot switch formats. |
| Fallback | With insufficient support, no confirmation, a changed lineup or failed tournament setup, continue Captains with the existing draw. A canceled signup stays canceled. |
| Restart | A pending vote or unconfirmed result expires. Recover the original captain pair and priority. No individual votes persist. |
| Scope | The current game only. An approved switch uses the displayed teams under normal Open Queue rules. No captain price or captain result. Any waiting players retain Captains Draft priority. |

## Projection and trigger

Fix the two actual captains on opposite sides. Enumerate all legal five-player
teams from the eight remaining players, at most 70 splits. Each split counts
once, irrespective of possible pick orders and forced picks. For each, maximize
the number of players in an explicitly named first or second role. Among those
assignments use the smallest absolute difference between the team sums of
assigned-role MMR. The displayed projection is the median of those gaps.
This conservative scenario estimate does not model player behavior or predict
the winning side.

Propose the vote only when more than half the legal splits reach a 500 MMR
gap, and the normal Open Queue solver for the same ten finds a gap below
500 MMR that is at most half the projected gap. The solver keeps the existing
role restrictions and 400/500 lane limits. No substitution exception applies.
Missing required ratings, an unavailable Open lineup, an unsupported legacy
or simulated lobby, or a comparison taking over 1.5 seconds leaves the draft
unchanged. Individual ballot changes never extend the deadline.

## Local checks and remaining acceptance

Run `python -m unittest discover -s tests -p "test_draft*.py"` and the full
suite from the repository root. Coverage includes ordered role lineups, both
first-pick orders, auction reservations, a restart, vote changes, expiry,
concurrent confirmations, waitlist order, match isolation and setup failures.

For live acceptance, verify the Discord layout and relative times on desktop
and mobile. Check permissions and vote privacy as a seated player, a spectator
and staff. Confirm a tie resumes the same priority draw and an explicitly
confirmed switch publishes exactly the displayed lineup. Check the game mode,
waitlist, voice channels, auction and captain MMR after staging recovery with
PostgreSQL.
