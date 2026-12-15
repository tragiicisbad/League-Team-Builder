# Historical identity recovery

## Run a private audit

Use `!historyaudit` in the configured PCL guild as a Discord Administrator with DMs enabled. The bot checks the guild and fetches the requesting member again on each button and form submission. The prefix invocation is public. All evidence, notes, decisions and preview details stay in DMs and private database tables. Never type supporting evidence in a channel. Do not put credentials, ticket contents or sensitive personal data in notes. Existing DMs cannot be recalled after a role change.

The initial audit uses a read-only database snapshot. **Refresh Audit** repeats it. The dashboard counts saved result rows, extra copies, conflicts, unsupported or incomplete games, eligible matches and possible gains. Use the page controls for more seasons. Counts of roster occurrences include repeated appearances. Distinct linked IDs and exact historical aliases are separate measures. One alias can represent several people.

- Current coverage divides complete eligible games by all saved rows, including excluded rows. Duplicate rows cannot add credit. With no rows the percentage is unavailable.
- Potential coverage adds only complete rosters with ten distinct, individually suggested or established IDs. This scenario assumes every single suggestion is independently confirmed. It excludes ambiguous and missing slots and does not predict how many will be approved.
- Ready counts only complete, verified or explicitly confirmed additional games. A partial roster adds zero relationship games. No command in this workflow changes official results, ratings, records, registrations, account approvals or match rollback.

## Review evidence

| Classification | Meaning and action |
| --- | --- |
| Already linked | Native IDs, qualifying existing tournament records or active recovery. Native IDs cannot be edited here. |
| Verified | A unique completed tournament snapshot independently supports missing slots alongside matching native IDs. Requires batch approval. |
| Probable | A single candidate from a normalized alias. Check independent historical evidence before manual confirmation. |
| Ambiguous | Shared or reused alias, a repeated candidate, or conflicting evidence. Investigate one occurrence at a time. Contradictory result keys and conflicting tournament snapshots are quarantined. |
| Unresolved | No usable evidence or a staff rejection, hold or revocation. Excluded pending manual review. |
| Staff confirmed | An administrator explicitly chose a registered ID. The decision remains staged until an approved recovery. |

1. Choose **Review Candidates**, **Review Ambiguous** or **Review Unresolved**. Check the season, match, side, position, time range, aliases, evidence and proposed Discord IDs. Use Match Previous, Next or Jump to change the exact occurrence. Skip or Next leaves an item unchanged.
2. Corroborate identity with independently trustworthy, authorized records. If unsure, use **Mark Unresolved** or **Reject Candidate** and confirm the preview. Rejections keep the evidence available for later investigation. Never infer identity from a current nickname, preferred role, account name or spelling alone.
3. The default scope is one match slot. **Select Season Group** is available only for probable occurrences with the same saved spelling, evidence and season, once per game. Inspect every affected occurrence using the detail controls. If ownership varied, stay in single-match mode and select a different ID where justified. A decision never automatically carries to future occurrences.
4. Choose **Confirm Identity** or **Select Different Player**. Enter an immutable numeric ID from current or archived registrations and an optional private supporting note. Administrators cannot assign themselves or adjudicate a multi-candidate alias that includes them. Have a different administrator review independently.
5. Check the affected matches, target ID and scope, then choose **Save Identity**. This records a decision only. Refresh to see the new ready count. A collision with an established roster ID blocks assignment.

## Activate and reverse

1. Run `!historyrecover` or choose **Preview Recovery**. Review the batch ID, current and projected counts, roster link count and distinct players. The first match is displayed immediately. Use Details Next, Previous and Jump for the rest. If there are no eligible changes, no confirmation is offered.
2. Choose **Cancel** to leave the projection unchanged or **Confirm Recovery** to activate all ready matches. For 25 or more affected matches any write also requires typing the displayed phrase, for example `CONFIRM 25`. Confirmations expire five minutes after preview, even during navigation. Changes to results, source versions, candidates, registrations, tournament evidence or other staff decisions can invalidate a preview. Rerun the audit.
3. Reopen `!synergy`, `!rivals`, `!duo @player`, `!versus @player` or change a filter. Only complete games contribute. Existing Discord messages do not update automatically.
4. Run `!historyrecoverylog` for event pages showing staff IDs, decisions, affected matches and batch IDs. **Preview Undo** on an apply event or `!historyundo PCL-RECOVERY-XXXXXXXXXXXX` with the actual ID previews only that batch's remaining links. Choose **Confirm Undo** to withdraw them. Superseded links stay untouched. Inactive links can be withdrawn without reducing eligible coverage.
5. To correct one identity, open the undo preview, navigate to the match, choose **Revoke One Link**, enter its displayed slot number and choose **Confirm Revocation**. This withdraws that game's credit and marks the slot unresolved. Review again and issue a fresh recovery after correction. A whole-batch undo preserves prior staged decisions, so review or reject incorrect decisions before reapplying. Neither path calls the official result rollback command.

## Storage audit and safeguards

The original result writer at `7f1c833` saved JSON roster strings with role labels. Later labels include Bot for ADC. Season archival at `687edb3` copied local match numbers, which can restart. The writer at `3fd8042` added ordered Discord IDs, assigned roles and queue metadata. Historical coverage depends on what was actually retained in each database. Production contents have not been measured.

Current and archived player names, ID-bearing rosters, completed tournament aliases and settled team snapshots generate candidates using Unicode NFKC, case folding and whitespace normalization. Betting records lack a trustworthy result key. Membership tracks presence and return review. Current queue state is overwritten. Approved profiles establish public link consent. None proves a historical name assignment. No independent historical nickname registry was found. Private account records are never read by the audit.

The existing tournament path requires an unambiguous local number, winner, matching ordered names and assignments, ten distinct IDs, a matching time window and a single season-local use. A matching mixed roster needs explicit recovery for its missing slots. Unknown explicit modes, known synthetic players, invalid results, malformed teams, repeated identities and contradictory keys do not qualify. Mayrams and modern test games bypass regular results. Older records may lack a queue marker. Only ordinary result tables are considered. Unknown unmarked historical tests cannot always be identified. Rolled-back deleted records are absent. Coverage cannot be reconstructed from official win totals.

## Deployment, performance and troubleshooting

- Deploy only after review and authorization. Use PostgreSQL 14+ with schema, function and trigger creation privileges and the existing PCL guild setting `PCL_MEMBERSHIP_GUILD_ID` or `NATIVE_TICKETS_GUILD_ID`. A missing or incorrect setting blocks staff access. Enable DMs. No additional API or service is needed.
- Startup creates `history_links` with foreign keys to current and archived physical results, a source fingerprint, scoped decisions, batch, provenance and indexed identity arrays. Rollover moves only the projection's reference. Physical deletion cascades to the projection. `history_events` stores approvals, private notes and batch details. A trigger blocks updates, deletes and truncation. Restrict database and backup access accordingly. Startup never approves or runs recovery.
- Public reports use indexed IDs plus the existing legacy lookup and recheck source consistency. They never run the staff audit. Analytics consumers can inspect per-slot game provenance (native, snapshot, verified, confirmed), unresolved audit choices and sample sizes. No awards, matchmaking inputs or website data are generated.
- Full audits run off the Discord event loop. The DM shows elapsed time during long scans. Previews can be canceled. Writes serialize via a transaction advisory lock and briefly take shared locks on evidence tables for revalidation and atomic projection plus event writes. This can delay result writers during large confirmations. Schedule large changes outside active games. If busy, interrupted or disconnected, check the log and refresh before retrying. Stale or conflicting links require source investigation and may need batch undo.
- To roll back the software, redeploy the previous approved worker while preserving both tables and the ledger. The old worker ignores recovered links. Avoid season rollover on it, since deletion of current results would detach their projections.

### Fictional measurements

Run `python tests/postgres_history_recovery.py` and `python tests/postgres_relationships_smoke.py` with the repository root on PYTHONPATH and disposable PostgreSQL on localhost port 55479, user `opgg`. Both scripts create random schemas and drop only their own fixtures.

| Name-only games | Occurrences | Read-only audit |
| ---: | ---: | ---: |
| 1,000 | 10,000 | 0.066 s |
| 10,000 | 100,000 | 0.367 s |
| 50,000 | 500,000 | 1.770 s |

One local PostgreSQL 17 run per size with repeated fictional lineups and single name suggestions. These measure scan and classification, excluding Discord and writes. On separate structured fixtures, median pair reports including links took 62.1 ms for 200 games and 191.4 ms for 50,000 games over five timed runs. The prior documented medians were 54.5 and 177.0 ms. Both sizes used five report statements plus one link lookup. With no eligible games an extra query checks recorded season totals. Distinct names, remote latency, large event logs and concurrent workers can change these results.

## Desktop and mobile acceptance

Use only a disposable database and isolated test guild with fictional registrations. Verify closed DMs, wrong guild, non-admin denial, permission removal mid-session, expired forms, cancellation and two administrators racing. Review a reused name in two seasons with different IDs and a mixed verified roster. Check single and grouped previews, stale evidence, the extra large confirmation and the event log across restart. Compare source rows and ratings before and after apply, individual revocation and undo. Check four teammates and five opponents, provisional and qualified filters, role changes, links, hidden returning players and the [relationship walkthrough](player-relationships.md#desktop-and-mobile-acceptance). Record only sanitized results.
