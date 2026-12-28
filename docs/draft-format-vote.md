# Captains Draft format vote

Open Queue vote · cxal-draft-balance-01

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
| Turnout | The top of the post shows how many of the ten players have voted and when voting closes. The bot batches updates and keeps individual choices private. Changing a vote does not increase turnout. |
| Closing | All ten have responded or 30 seconds have elapsed, whichever happens first. Outstanding votes abstain. Yes and No totals appear only after the ballot closes normally. |
| Threshold | Six Yes votes out of ten. Five Yes votes, including a tie, retain Captains Draft. |
| Confirmation | For a normal player vote, either captain or a staff member must press **Confirm Open Queue** within a separate 30 seconds of passage. The tally alone cannot switch formats. |
| Admin · Switch | During voting, one click starts the displayed Open Queue lineup for this game. No player votes or separate confirmation are required. The decision is labeled as an admin action. |
| Admin · Skip | End the ballot or pending confirmation immediately. Keep the original captain pair, priority draw and bid. Old buttons stop working. |
| Fallback | With insufficient support, no confirmation, a changed lineup or failed tournament setup, continue Captains with the existing draw. A canceled signup stays canceled. |
| Restart | A pending vote or unconfirmed result expires. Recover the original captain pair and priority. No individual votes persist. |
| Scope | The current game only. An approved switch uses the displayed teams under normal Open Queue rules. No captain price or captain result. Any waiting players retain Captains Draft priority. |

The player buttons appear above the proposed teams. The separate admin row
appears below both lineups on the same public post. Only the server owner,
members with Discord Administrator, and members with the exact PCL Admin role
can use the overrides. Other clicks receive a private denial. Captains and
moderators retain ordinary confirmation access after a successful vote.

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
and staff. Check both override paths with and without administrator privileges.
Confirm a tie resumes the same priority draw and either switch path publishes
exactly the displayed lineup once. Check the game mode,
waitlist, voice channels, auction and captain MMR after staging recovery with
PostgreSQL.
