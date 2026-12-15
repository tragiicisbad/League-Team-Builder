# Historical identity recovery

## Quick Review

Run `!historyaudit` in the configured PCL server with DMs enabled. The server owner, Discord Administrators and members of the **Customs Admin** role can complete every step alone, including approval of their own historical identity. Moderator alone grants no access. This policy applies only to historical recovery. The bot checks the requester and guild on each interaction and checks current authority again before committing changes.

1. Open **Quick Review** in the DM. **Review Suggestions** opens the same recommendations. Review each historical name, suggested member mention, current display name, season, evidence and appearance count. Mentions do not send notifications.
2. Eligible recommendations are checked by default. Use **Exclude suggestions** to hold one or more exceptions. Clear the menu to select all again. Use **View Details / Change Player** to inspect supporting evidence, match dates and roster positions.
3. Choose **Approve Page**. Review the summary, including any self-confirmation, and press **I reviewed** to attest to all checked mappings. **Hold Page** is available when all entries are excluded. Only the displayed groups are included. The page saves both decisions and holds. No historical game becomes visible at this stage.
4. The next pending suggestions appear automatically with the change in complete matches ready. Each page presents at most ten groups. The pending list shrinks as you work. Exit and run `!historyaudit` later to resume. Saved decisions survive restarts and are shared with other authorized reviewers. Unconfirmed selections are temporary.
5. Review **Held Suggestions**, **Needs Review** and **Unmatched Players**. Use **Reviewed** for earlier staged decisions. Staff may resolve their own ambiguous identity after independent evidence review. No second person is required.
6. Open **Preview Recovery** or run `!historyrecover`. Check the complete games, outstanding groups and projected coverage. Activate only when satisfied. See [activation and reversal](#activate-and-reverse).

The prefix command is visible in the server. Evidence, decisions and notes stay in DMs and private storage. Do not include credentials, ticket contents or confidential personal information in notes. Earlier DMs cannot be recalled when permissions change.

## Reading the audit

The initial audit and **Refresh Audit** are read-only. Coverage divides complete eligible matches by all saved result rows. Extra copies do not grant credit. Potential coverage also counts additional complete rosters with ten distinct single suggestions or established identities. This assumes all suggestions are verified by staff. Holds, ambiguous candidates and missing slots cannot qualify. No percentage is available with zero saved rows.

A roster occurrence is one appearance in a match. The dashboard counts aliases separately from groups. A group combines the same recorded spelling, season, account and compatible evidence. Different aliases for one account remain separate. The same name across seasons, conflicting candidates or a repeated assignment can split groups. New matches never inherit an old approval. Corrections to a source invalidate its previous link. Unrelated saved decisions survive fresh audits.

| Category | What to do |
| --- | --- |
| Verified | A unique, corroborated tournament snapshot supports missing identities. **Prepare Verified Matches** includes these and completed staff reviews in one preview. |
| Recommended | A single registered candidate with compatible evidence. Review the suggestion before page approval. |
| Needs Review | Multiple accounts, conflicting assignments, a repeated alias or insufficiently clear ownership. Resolve individual occurrences with evidence. |
| Unmatched | No reliable candidate, rejected suggestion or revoked decision. Search registrations or leave unresolved. |

Native IDs remain authoritative. The dashboard shows **Held Suggestions** separately from rejected identities. **Reviewed** groups are staged until activation. An unresolved slot disqualifies its game without blocking other complete games.

## Correct an identity

Use **View Details / Change Player** and inspect Match Previous, Next or Jump. **Change Player** selects a single occurrence. **Change Whole Group** is available only for compatible scopes. Confirm the displayed scope, especially for an alias with multiple owners. Use **Reject Candidate** or **Mark Unresolved** if identity cannot be established.

The DM picker supports paginated current members, **Search by name** and **Historical Registrations** for departed players. Select the registration directly. You never need to copy, paste or type a Discord ID. For native Discord search, **Post search button in server** explicitly posts a neutral button in the original channel for 90 seconds. Only the requester can open its ephemeral member selector. The correction preview stays in the DM. The DM registration picker works without posting a server button.

Review the correction, optionally **Add Evidence**, then choose **Save Identity**. The system checks registration, membership for guild selections, bot status where available, duplicate assignments and conflicting authoritative IDs. A matching name alone never activates an identity.

## Activate and reverse

1. Check the batch ID and coverage. Use the detail controls for individual matches. **Review Exceptions** returns to the dashboard. Cancel to leave the projection unchanged.
2. Choose **Confirm Recovery**. For 25 or more matches type the displayed phrase once, for example `CONFIRM 72`. Large individual grouped corrections and undo previews also require the displayed challenge. Page review uses its own explicit attestation and does not activate results. Confirmations expire five minutes after preview.
3. Reopen `!synergy`, `!rivals`, `!duo @player`, `!versus @player` or the profile tab. Existing messages do not update automatically.
4. Open `!historyrecoverylog` to inspect decisions, staff, timestamps, self-confirmations, affected appearances and batches. Select **Preview Undo** on an apply event, or run `!historyundo PCL-RECOVERY-XXXXXXXXXXXX` with the actual batch reference. **Confirm Undo** withdraws the remaining batch links, preserving later corrections and staged decisions. Review any mistaken decisions before reapplying.
5. For a single active correction use the undo preview, choose the affected match and **Revoke One Link**, enter its displayed roster position and choose **Confirm Revocation**. This withdraws that game's relationship credit. Correct the slot in **Unmatched Players** and preview recovery again. Official results, ratings, wins, losses and account approvals remain unchanged.

## Storage audit and safeguards

The original result writer at `7f1c833` saved JSON roster strings with role labels. Later labels include Bot for ADC. Season archival at `687edb3` copied local match numbers, which can restart. The writer at `3fd8042` added ordered Discord IDs, assigned roles and queue metadata. Historical coverage depends on what was actually retained in each database. Production contents have not been measured.

Current and archived registration names, ID-bearing rosters, scoped staff decisions, current Discord usernames, global names, server nicknames, completed tournament aliases and settled team snapshots generate suggestions. Comparisons use Unicode NFKC, case folding, whitespace normalization, selected decorative edges and bracketed rank labels such as [Gold IV]. Competing identities remain separate. Betting records lack a trustworthy result key. Membership tracks presence and return review. Current queue state is overwritten. Approved profiles establish public link consent. None proves a historical name assignment. No independent historical nickname registry was found. Private account records are never read by the audit.

The existing tournament path requires an unambiguous local number, winner, matching ordered names and assignments, ten distinct IDs, a matching time window and a single season-local use. A matching mixed roster needs explicit recovery for its missing slots. Unknown explicit modes, known synthetic players, invalid results, malformed teams, repeated identities and contradictory keys do not qualify. Mayrams and modern test games bypass regular results. Older records may lack a queue marker. Only ordinary result tables are considered. Unknown unmarked historical tests cannot always be identified. Rolled-back deleted records are absent. Coverage cannot be reconstructed from official win totals.

## Deployment, performance and troubleshooting

- Deploy only after review and authorization. Use PostgreSQL 14+ with schema, function and trigger creation privileges and the existing PCL guild setting `PCL_MEMBERSHIP_GUILD_ID` or `NATIVE_TICKETS_GUILD_ID`. A missing or incorrect setting blocks staff access. Enable Server Members intent for the guild directory. If native search cannot post, use the DM picker. Enable DMs. No additional API or service is needed.
- Startup creates `history_links` with foreign keys to current and archived physical results, a source fingerprint, scoped decisions, batch, provenance and indexed identity arrays. Rollover moves only the projection's reference. Physical deletion cascades to the projection. `history_events` stores approvals, private notes and batch details. A trigger blocks updates, deletes and truncation. Restrict database and backup access accordingly. Quick Review reuses these tables and JSON decision fields without new DDL. Startup never approves or runs recovery.
- Public reports use indexed IDs plus the existing legacy lookup and recheck source consistency. They never run the staff audit. Analytics consumers can inspect per-slot game provenance (native, snapshot, verified, confirmed), unresolved audit choices and sample sizes. No awards, matchmaking inputs or website data are generated.
- Full audits run off the Discord event loop. Page navigation reuses the session snapshot. Confirmations recheck evidence, group scope, authority and roster validity. Changes by another reviewer can invalidate an open preview. Use Refresh Audit to resume. The DM shows elapsed time during long scans. Previews can be canceled. Writes serialize via a transaction advisory lock and briefly take shared locks on evidence tables for revalidation and atomic projection plus event writes. This can delay result writers during large confirmations. Schedule large changes outside active games. If busy, interrupted or disconnected, check the log and refresh before retrying. Stale or conflicting links require source investigation and may need batch undo.
- To roll back the software, redeploy the previous approved worker while preserving both tables and the ledger. The old worker ignores recovered links. Avoid season rollover on it, since deletion of current results would detach their projections.

### Quick Review measurements

Run `python tests/postgres_quick_review.py` with the disposable setup below. A fictional fixture with 72 games, 720 appearances and 67 compatible aliases required seven pages. One Customs Admin reviewed all groups, including their own 11 appearances, resumed after the third page, activated all 72 matches in one batch and reversed it. One local run took 1.114 seconds for simulated review including restart and authorization rollback checks, and 0.094 seconds for final preview and activation. These timings exclude human review and Discord network latency. Production grouping may differ.

### Original recovery measurements

Run `python tests/postgres_history_recovery.py` and `python tests/postgres_relationships_smoke.py` with the repository root on PYTHONPATH and disposable PostgreSQL on localhost port 55479, user `opgg`. Both scripts create random schemas and drop only their own fixtures.

| Name-only games | Occurrences | Read-only audit |
| ---: | ---: | ---: |
| 1,000 | 10,000 | 0.066 s |
| 10,000 | 100,000 | 0.367 s |
| 50,000 | 500,000 | 1.770 s |

One local PostgreSQL 17 run per size with repeated fictional lineups and single name suggestions. These measure scan and classification, excluding Discord and writes. On separate structured fixtures, median pair reports including links took 62.1 ms for 200 games and 191.4 ms for 50,000 games over five timed runs. The prior documented medians were 54.5 and 177.0 ms. Both sizes used five report statements plus one link lookup. With no eligible games an extra query checks recorded season totals. Distinct names, remote latency, large event logs and concurrent workers can change these results.

## Desktop and mobile acceptance

Use only a disposable database and isolated test guild with fictional registrations. Verify owner, Administrator and Customs Admin self-approval, moderator and ordinary member denial, closed DMs, wrong guild, permission removal mid-session, expired forms, cancellation and concurrent reviewers. Exercise ten-group pages, exclusions, correction via DM and ephemeral member search, departed registrations, progress after restart and the private self-confirmation log. Review a reused name in two seasons with different IDs and a mixed verified roster. Check single and grouped previews, stale evidence, the extra large confirmation and the event log across restart. Compare source rows and ratings before and after apply, individual revocation and undo. Check four teammates and five opponents, provisional and qualified filters, role changes, links, hidden returning players and the [relationship walkthrough](player-relationships.md#desktop-and-mobile-acceptance). Record only sanitized results.
