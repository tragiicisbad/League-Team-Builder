# Staff Activity & Audit Center

Open **Staff Dashboard → Administration & Settings → Staff activity → Audit Center**. The **Audit logs** shortcut opens the same search. Everything opens privately in the current interaction. Expired sessions must be reopened. No new channel, command or configuration is required.

The configured server owner, Discord Administrators, Admin and Moderator can inspect summaries, details and staff totals. The dashboard rechecks the requesting account, current staff membership, guild, enabled panel, channel and visibility. Audit access grants no ticket access, source evidence access or additional editing permission. No transcript, private submission, Wrapped recap, credentials or raw exception text belongs in an audit field.

## Find an operation

- Choose Today (UTC), Last 24 hours, Last 7 days, Last 30 days or Full history. The last option covers the retained window only. Category buttons, self-actions and outstanding operations open filtered results.
- In **Search history**, combine category and outcome with **People & dates** selectors. Use **Search** for an action substring, exact audit reference, ticket number or match number. Match references use the saved match ID for results and the message or game ID for earlier lobby controls. Use **UTC range** with YYYY-MM-DD dates and an exclusive end. Clear resets all filters.
- The newest five events appear first, ordered by time then reference. Inspect a row and go Back to retain filters and offset. Refresh reruns the query. Deleted members may appear as unresolved mentions. Mentions do not ping.
- Player cards link to **View activity** and **Rating history**. Ticket management links to **Ticket history**. Moderation links to **Administrative history**. Season Management links to **Season activity**.
- **CSV** delivers at most 500 filtered rows in an ephemeral attachment generated in memory. Narrow larger searches. The file contains summary identifiers, attribution, time, action, outcome and reference fields. It excludes reasons, values and source details. Formula prefixes are escaped. Treat the download as confidential.
- **Staff activity** groups attributed events by moderator. Select a moderator for action counts by category and outcome. Successful, failed, pending, recorded, unconfirmed and reversed are separate. Self-actions and undo attempts are overlapping indicators. The original changes to Reversed and the successful reversal has its own event. Automated and unattributed events receive no staff credit. A staff member's recorded volume does not measure performance or time worked.

## Example views

These condensed text previews use fictional counts. Each action appears inside the private Components V2 card.

~~~text
PCL · Audit Center
Last 7 days · 24 events · 3 recorded staff
Players · 6 events                         [View]
Verification · 4 events                    [View]
Tickets · 9 events                         [View]
Matches · 5 events                         [View]
Self-actions · 2                         [Review]
1 failed · 0 pending · 1 unconfirmed     [Inspect]
[Reporting period]
[Search history] [Staff activity] [Retention]
~~~

~~~text
PCL · Staff activity
Last 7 days · selected staff member
1 staff · 8 attributed events
7 success · 1 failed · 0 pending · 0 recorded · 0 unconfirmed · 0 reversed
1 self-action · 0 undo attempts
Matches · Match result · success 2
Players · Rating updated · success 2
Tickets · Ticket claimed · success 3
Tickets · close · failed 1
[Select staff member] [Reporting period] [Events]
~~~

## Coverage and evidence

| Source | What appears | Evidence limits |
| --- | --- | --- |
| Player editor | Overall rating, rank and rating, individual lane ratings, role preferences and avoided role, with before and after values | New editor transactions only. Earlier self-edit events may have only a label. |
| Registration and verification | Registration, verification, override, saved ratings, synchronization outcome, removal of Verified during cleanup, reset, deletion, return reviews and reassessments | Native event metadata plus prospective observations. A combined verify and rating application is one operation. |
| OP.GG | Staff submissions, approvals, replacements, removals, rejections, imports and panel administration | No URLs or evidence. A submission approval and corresponding account approval in the same transaction collapse into one decision. |
| Tickets | Creation, claim, unclaim, reassignment, rename, wait state, verification, countdown controls, staff closure, automatic closure, transcript and cleanup outcomes, recovery and panel changes | A staff confirmation needs a matching closed receipt for closure credit. Archival and deletion are distinct system steps. Private reasons stay with the source. |
| Queue and moderation | Publication, timer, lock, unlock, clear, recovery, website removal, misses, cooldowns, forgiveness and mandatory review decisions | A removal request without a confirmed roster change is Recorded. Enforcement stays under the existing policy. |
| Matches | Generated teams, swaps, cancellations, manual and automated results, Mayrams and rollback | Results and rollbacks have transactional receipts going forward. Test matches ignored by result handlers produce no result receipt. |
| Voice | Configuration, movement, countdowns, recall, repair and emergency cleanup | Existing reservations establish an attempt only. Inspect Voice Management for final state. |
| System and history | Dashboard settings, command directory publication, toggles and repair, role maintenance, resets, history approvals, mapping changes and undo | Historical recovery action labels come from its own ledger. No private mapping evidence. |
| Season | Settings, title actions, rollover and Wrapped release or withdrawal | Season Management owns permanent receipts and calls the audit hook. Older Wrapped state can show only its latest saved revision. No personal Wrapped data. |

The read model uses **pcl_staff_actions**, **ticket_activity**, **voice_actions**, **history_events**, **title_events**, **wrapped_release** and dedicated events. Unscoped historical and title events appear only in the configured membership guild. Optional absent tables contribute no records. Older coverage is partial. No reconstruction from current ratings or player records. A missing entry cannot establish inactivity. Recorded means a source documents the event without proving completion. Unconfirmed indicates uncertain completion or supersession. Failed external operations may have partial effects.

Request IDs correlate dashboard and domain receipts. Native operation keys combine saved ratings and later sync outcomes, rename stages and self-edit mirrors. Older sources without a shared identifier may overlap. Do not sum legacy Activity measures with Audit Center totals. Administrative self-actions stay searchable and silent. Independent operational failures still need normal incident handling.

## Correct a mistake

1. Inspect a successful player editor receipt. **Undo change** requires current editor authority. Self-targets require the existing administrator exception. Review the original actor, time, reference, current and proposed values and dependent changes. **Add reason** is optional. Cancel makes no change.
2. **Confirm undo** rechecks membership, authorization, queue recovery, ready check, draft, teams, pending verification and return state. The service locks the original and player, checks the active season UUID, PostgreSQL row version and exact current values, then uses the existing editor methods. Even an intervening update that restores the same number invalidates a stale receipt. A derived rating that cannot be reproduced safely aborts the transaction.
3. Supported changes are manual overall rating, rank with overall rating, one role rating, role preferences and avoided role. The service never restores a whole player row. It cannot undo a peak verification package, website bulk lane edits, OP.GG ownership, penalties, match results, season transitions, deleted resources, historical cleanup or external publication. Use the dedicated match rollback, queue moderation or historical recovery workflow where available.
4. Each committed attempt links to its original. A savepoint preserves a failed attempt without applying its edit. A successful undo and its audit record commit together. Database outages can prevent recording an attempt. Check current state and the original before retrying. An authorization denial before execution makes no edit.
5. After commit, the service refreshes queued copies and synchronizes rank and primary role. If interrupted, open **Role sync** in the applicable period or search for the linked reversal and use **Retry role sync**. This rereads current state without repeating the rating edit. Check role hierarchy, membership and pending return review first.

Optional reasons are available on dashboard role preferences, the editor's next role rating change and undo. Text is normalized, capped at 120 characters and filtered for sensitive patterns. Only the acting account and Discord Administrators see these reasons. Keep confidential evidence in the dedicated feature. Existing mandatory reasons for moderation remain mandatory.

## Operations

Startup creates **pcl_audit_events** and **pcl_audit_retention** with indexes for guild-scoped timeline, actor, player, category, action, outcome, self-action, request, match and ticket lookup. The primary key deduplicates references. A partial unique index allows only one successful reversal per original. No backfill or environment variable is required. Allow normal schema creation, reads, inserts, updates and deletion of expired dedicated history.

The read boundary is the current UTC time minus two calendar months, including month-end adjustment. The dashboard worker attempts an advisory-locked cleanup hourly in batches of up to 2,000, even with the panel disabled. Pending, unresolved and sync-pending rows stay protected. Referenced originals wait until their linked rows are removed. Visibility still expires. Source workflows retain their own records, including deduplication keys, cases, player records, transcripts, identity decisions, archives, delivery state and permanent season receipts.

**Retention** shows the oldest visible event, last successful cleanup, last batch size and outstanding failure time. If checks stall, inspect dashboard worker readiness, schema rights, database connectivity and sanitized log classifications. A lost connection can prevent a failure checkpoint too. After external changes, best-effort observations may be missing during an outage. Check the authoritative feature before repeating any action. Never delete business records to repair audit history.

Deploy only through the approved release process. Verify the existing managed post and test privately. Roll back by draining confirmations and pending role work, then restoring the prior compatible build. Preserve both tables and all source records. Older builds lack the new silent delivery filter, so pause activity delivery before rolling back to such a build.

## Isolated Discord acceptance

Use only a test guild, disposable PostgreSQL and fictional registrations. Never run these actions against production.

1. With a configured private staff panel, run **!staffpanel diagnose**. Open Activity and Audit Center as Moderator, Admin, native Administrator and owner. Verify a Verified-only member cannot enter.
2. Open simultaneous desktop and mobile sessions. Search by actor and target, then category, reference and UTC dates. Check pagination, Back, Refresh, Home and Close. Confirm the permanent post stays unchanged.
3. Edit a fictional account's role rating with a reason. Check one receipt, correct delta and a silent admin self-edit. Confirm a Moderator cannot edit themselves. Inspect staff totals and a filtered ephemeral CSV.
4. Cancel a reversal. Reopen it and remove the reviewing role before confirmation. Verify denial. Restore access, make a later adjustment and verify the old receipt cannot overwrite it.
5. On a fresh isolated adjustment, race two confirmations. Check one restoration, linked history and roles. Simulate a Discord role failure, restart and retry sync only. Verify no duplicate edit or public notification.
6. Follow ticket, moderation and season links. Check missing evidence is labeled honestly and no transcript, private reason or individual Wrapped appears. Check retention diagnostics and reopen the existing post after reconnect. Record only sanitized acceptance results.
