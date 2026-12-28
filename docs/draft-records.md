# Private Captains Draft records

This change collects evidence for completed, rated drafts. It leaves selection, role guarantees, rewards, result voting, public cards and leaderboards alone. There is no new Discord command.

## Where the evidence comes from

| Stage | Evidence |
|---|---|
| Existing match | Winner, side totals, ordered member and role arrays, queue mode, final captain IDs, result message. The existing captain table replay also recognizes two reviewed legacy confirmations. |
| After the priority and side choices, before slot one | Original Blue and Red captains, draw winner, choice, side chooser, actual first picker, first side, eligibility order, participation snapshot if present, excused members, auction and fallback context. The roster preserves the three choices, eligible roles including emergency restrictions, overall and role ratings, and available Solo/Duo label. |
| Accepted Discord or web pick | One timestamped decision. Store one entry per allocated player in decision order, each with its 1-based snake slot, side, player, decision number, source and automatic flag. Only the manual choice has a picker. The source of a reservation identifies the click that triggered it. |
| Confirmed teams | Add original role and side for all ten. Reject inconsistent sequences. Attach one private copy to a match-only player dictionary so the two independent live slots, restart, rollback and staff swaps use their existing serialization. |
| Rated settlement | Compare confirmed and settled lineups. Save the game number, history message ID, report time and draft in the existing result transaction. A duplicate result still uses the existing message key. A rollback removes the row and its evidence together. |
| Season change | Copy the JSONB exactly into the archived match row. |

A captain can win the draw, choose Blue and give first pick to Red. One click can allocate a second player into a later slot. Neither the color nor the order of the final five players establishes pick order. The action path saves published state only. The live checkpoint includes the new optional fields, which participate in the same action rollback as the teams.

The setup migration adds a nullable `draft_record` with `IF NOT EXISTS` to both match tables. It does no historical update. SQL NULL means no draft record. A pre-upgrade checkpoint with explicit draw and first-picker fields may have a partial record with no starting roster or pick sequence. Unverifiable orders stay null. A rematch is marked separately and has no new picks. Open, Mayram and test games create no draft sequence. In-progress or abandoned drafts have no rated record. Existing membership and game evidence must never be overwritten with a projected lineup.

The schema stores private member identifiers. The new fields contain no display names, account URLs, private planning marks, bid amount or message content. Never serve the raw record in public projections. The existing rank lookup is optional. Missing data stays absent, including revoked or unavailable rank data at lookup. Submitted choices and server-side timestamps cannot establish actual in-game lanes or playing duration.

## Audit after review

Use an authorized read-only copy of the current season with the repository's existing community, series and Wrapped tables. The exporter also reads the pre-change schema. Set the connection outside the shell history. The exporter creates a new private directory, refuses to replace one and never runs setup.

```sh
python draft_analysis_export.py /private/new-export --after-post TEAMS_OR_HISTORY_ID --original /private/original-matches.csv
```

Prefer the original anchor post. A season-specific UTC boundary with `--after-utc` also requires the original CSV. It uses the creation time of the saved post. Concurrent games can post and finish in a different order. The multiset of mode, winner and team totals for all comparable rows through the cutoff must equal the original. A signature check alone cannot identify an individual game. Check all exclusions and season identity before comparing.

* Inspect `coverage.json` for missing or duplicate post keys, modes, rematches, captain evidence, missing first sides, changed teams and complete pick orders.
* `matches.csv` reports direct and reviewed sources separately. `DraftFirstSide` follows the draft. `FirstPickSide` is scored only with verified final captains and an unchanged confirmed lineup. An absent rematch link leaves series status unknown. Do not interpret these cases as proof of a fresh draft.
* `players.csv` reports complete assigned ratings only if the role values reconcile to both posted sums. A draft snapshot, a community game record and pre-settlement Wrapped data have different meanings. No missing player is filled by subtraction or by looking up a current profile. `currentPrimary` and `currentSolo` are compatibility headers for the captured snapshot.
* `picks.csv` contains eight entries per verified order. Sort by decision to replay clicks, by slot to examine the snake. Pseudonyms only link within this export. Protect even coded exports as private data.

## Local acceptance

Run Python unit discovery and the offline web room suite. Run `PYTHONPATH=.:tests python tests/postgres_draft_record.py PORT` only against a disposable PostgreSQL instance listening on IPv4 localhost, with a test postgres account. It creates its own schema. Also exercise the existing match lifecycle, rematch, community, Wrapped and upgrade fixtures.

Before integration, recheck the latest claims, shared result hooks and schema. Test one complete fresh draft in a non-production environment with both clients, an automatic reservation, a restart and one swapped result. Verify all eight slots and the actual first side in the private export. Review historical nulls, rematch exclusions and retention permissions. A code rollback can leave the additive columns intact. Keep the data and use the new archive path before any subsequent rollover.

## Shared match evidence

The existing result transaction is the only writer. A second optional JSONB column, `match_snapshot`, sits alongside `draft_record` in both live and archive tables. Open, Emerald, Diamond and Captains lock ten players on copies before posting. A rematch receives its own snapshot and a parent-post link, without a new order. Mayram follows its own unassigned path. Canceled drafts never become results.

* Store queue preferences in priority order, effective eligible roles, emergency status, overall and five raw role ratings, assigned sides and roles, available swap limits, approved substitution cap and elapsed queue seconds at generation. The available Solo/Duo labels can be cached or missing. Queue wait and post-to-report time are separate from playing duration.
* A pre-pick read freezes the two current captain standings and prior credited game counts. This uses the existing captain replay, with a one-second wait limit. Incomplete historical credit can bias the ratings. Compare them only when both captains have prior credited games. These values are different from overall player MMR and role MMR.
* Replay approved slot exchanges in sequence. Preserve both boards, staff override flags and times. Reversals still count as interventions. Blue minus Red gives the signed gap for each role and the five-role sum. A missing role rating stays missing. Settlement checks all ten identities and roles. An inconsistent trail cannot establish a verified snapshot.
* A quorum, staff action and verified tournament callback have separate result sources. Optional [performance measurements](lane-performance.md) remain off by default. Store no raw game payload in the new columns.
* A separate tournament recovery copy retains mode and game number. Only retain private evidence on restart when queue and tournament copies agree on the post, channel, guild, players, ratings, roles and mode where known. Losing the entire queue checkpoint can lose decision detail. A legacy tournament copy can lack mode.
* SignupMode records the mode entering generation and Mode records the settled mode. The tracker understands the format vote's ten-player switch marker during tournament setup. An Open game that began as Draft has no invented first pick. The report separates qualifying switches. Ballots and proposed teams stay out of the writer.
* SubstitutionCap is the approved over-limit allowance supplied to balancing. An empty value cannot establish absence of a substitution. Preserve the final accepted roster, never reasons for leaving. A Captains restart must create a fresh draft object and clear the abandoned history. An identity-changing replacement after lock requires a separate rule.

## Private handoff

Pass `draft_history.project(row)` one already authorized native match dictionary with relationship_ids, relationship_roles, relationship_mode, captain_ids, draft_record and match_snapshot. Live rows can include result_message_id, blue_team and red_team for reviewed pairs. Resolve its 1-based roster positions **before sorting** using only permitted labels. Keep the Explorer's current identity, guild, revocation and anonymity checks. The adapter grants no access, does not publish anything and does not modify the Explorer.

Follow the [private workflow](rating-gap-analysis.md) for active and archived evidence. No new credentials are needed for offline report generation.
