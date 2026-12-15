# Achievement operations

## Deployment and permissions

Deploy only after review and explicit approval. Test first in an isolated guild with a disposable PostgreSQL database. Use PostgreSQL 14+ with schema, index, PL/pgSQL function and trigger privileges. Back up the database and check available memory. No new environment variables, services or packages are required. The bot uses the existing `PCL_MEMBERSHIP_GUILD_ID` or `NATIVE_TICKETS_GUILD_ID`, the Server Members intent and the Verified role. A missing or incomplete guild directory blocks public collection data. Public firsts start disabled. Players separately opt in.

Startup schedules one background worker per bot process after core and Riot setup. It creates cosmetic tables and notification hooks. It never initiates historical backfill. Start with `!achievementstatus`. Verify catalog validation and the worker before confirming any import. An empty baseline is expected before the first confirmed backfill.

Commands must originate in the configured guild. Server owners and Discord Administrators receive the private console by DM. A staff role alone is insufficient. The bot verifies access again on interactions and before committing approved writes. Enable DMs. Do not paste credentials or player records into channels.

## Historical import

1. Run `!historyaudit` to check identity coverage. Use the [independent identity workflow](historical-identity-recovery.md) if necessary. Achievement commands cannot approve aliases.
2. Run `!achievementaudit`. This is a read-only snapshot. Compare eligible games and projected players, distinct unlocks, collectible titles, additions and removals. Counts describe registrations and eligible evidence. Public leaderboard participation additionally requires current active membership and verification.
3. Run `!achievementbackfill`. Inspect the fresh private preview. Use **Cancel** or **Confirm backfill** within the five-minute session. A changed source, catalog or projection can require a fresh preview. The operation recalculates all registered collections, including corrections and revocations. Historical delivery and first announcements are suppressed. No official match, rating, identity or season data is edited.
4. Check `!achievementstatus` and **Batch log** in `!achievementadmin`. Rerun the read-only audit. With unchanged records the projected new and lost counts should be zero. Check a known collection with `!achievements @player`.
5. Repeat the reviewed import after newly activated historical mappings or a version change. Standard new games enter the worker without a backfill. Source deletions and reversed mappings withdraw unsupported credit independently. Until a baseline is approved, only newly captured matches count and lifetime-prefix checks are withheld.

## Investigation and recovery

- `!achievementadmin` opens the console with status, audit, preview, event retry, batch history and announcement settings. Run it in the intended text channel and explicitly confirm **Set this channel** to opt into eligible firsts. The bot needs Send Messages and Embed Links. Use **Disable announcements** to stop them.
- `!achievementlog @player` pages through private evidence changes, actor, batch, version, new and removed goals and withdrawn match references. Long entries show a bounded summary. The database retains the underlying full event data. Check the assigned roles, queue, identity approval and time ordering before attributing a gap to the bot.
- `!achievementreconcile @player` previews an individual repair against previously processed sources that remain valid. It cannot grant arbitrary rewards or import unreviewed historical games. Confirm the repair to replace that player's projection. If a historical link was wrong, reverse or correct that link through the separate identity workflow first.
- `!achievementstatus` shows the catalog and stored versions, process health, outstanding job count, last projection, pending and failed or uncertain deliveries. Failed worker transactions roll back. Pending jobs retry every 15 seconds. **Retry events** requests a confirmed immediate attempt. If an import was interrupted, check the log and start a new preview. Batches commit atomically and a repeated import does not duplicate rewards. Review the log after any lost DM response before retrying.
- A history repair recomputes the highest supported milestone, including wins and percentage thresholds reached earlier. A falling rate alone does not revoke a milestone. Reversing a match can invalidate associated progress and title ownership. There is no blind batch deletion or arbitrary grant. Repair evidence, preview a new projection and reconcile. Revoking one title source preserves other valid sources.
- For software rollback, stop the achievement worker by returning to the previous approved bot revision. Preserve the cosmetic tables for diagnosis. The lightweight capture triggers remain and queue changes for later replay. Monitor queue size during a prolonged rollback. Before re-enabling a changed catalog, verify version and review a backfill. Restoring an incompatible schema requires a reviewed database migration.

## Persistence and concurrency

| PostgreSQL object | Purpose |
| --- | --- |
| `ach_config` | Catalog version, historical baseline, approved announcement destination and health |
| `ach_jobs` | Durable transaction-local change signals and native result fingerprints |
| `ach_facts` | Rebuildable, season-keyed game projection with ordered IDs, roles and provenance, indexed by player |
| `ach_profiles` | One collection per immutable ID with per-definition and per-season versions, progress, source references, award metadata, one equipped title and preferences |
| `ach_events` | Versioned audit events, batch references, source deltas and changes to unlocked instances |
| `ach_firsts` | Unique high-rarity claims or silent reservations, with tied owners |
| `ach_outbox` | Pending, claimed, suppressed, failed and delivered messages |

Title inventory is the distinct union of valid persisted reward sources. Definitions live in `achievement_catalog.py`. Keep IDs stable and bump the catalog version and changed definition versions for rule changes. Review criteria changes against historical fixtures before deploying. Restrict database and backup access. No ticket records, private profile links or moderator notes feed achievement calculations.

The `enqueue_achievement` trigger function only writes a small change signal. It catches errors and warns if a signal cannot be captured. After trigger failures run a fresh audit and reviewed import. Hooks cover match inserts, updates, deletions and truncation, archives, activated history links and completed tournament snapshots. No changes are made to original rows. Routine processing looks up affected players through the indexed projection. Complex source changes and rollover require a full consistency pass. Replays and approvals use a repeatable-read transaction and PostgreSQL advisory lock. New commits outside the snapshot remain queued. No expensive work runs in the Discord result handler.

Only an unambiguous new live event after a completed baseline can establish an announced non-secret Legendary or Mythic first. Multiple workers share one claim per definition. Historical, mixed or uncertain events reserve the distinction silently. Co-winners from the same game share the claim. If any tied winner is unavailable or opts out the entire public announcement is suppressed. Disabling notifications also suppresses public delivery. Existing messages cannot be recalled. A claimed message interrupted by a crash is treated as uncertain and never blindly resent.

## Measurements on fictional data

Run `python tests/postgres_achievements.py` with the repository and tests directories on PYTHONPATH, using the fixed disposable localhost PostgreSQL 17 fixture on port 55479, user `opgg`. Each run creates and removes its own random schema. Never change the fixture to production. For each benchmark start a new process with player and game counts as arguments, for example `python tests/postgres_achievements.py 1000 50000`.

| Players | Games | Audit | Confirmed import | Profile | Dashboard | Background event | Peak process memory |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 1,000 | 0.332 s | 0.432 s | 25.8 ms | 32.2 ms | 83.1 ms | 70.7 MiB |
| 500 | 10,000 | 2.010 s | 2.705 s | 26.7 ms | 55.4 ms | 120.8 ms | 119.4 MiB |
| 1,000 | 50,000 | 10.437 s | 13.736 s | 139.0 ms | 97.4 ms | 207.0 ms | 279.4 MiB |

Profile and dashboard are medians of five local lookups including new connections. Other stages are single runs. Peak working set includes Python and fixtures, excluding PostgreSQL. Measurements exclude Discord and human input. The synthetic inserts used rotating registered groups. Median same-connection result insert cost with / without capture was 0.159 / 0.089 ms, 0.121 / 0.083 ms and 0.130 / 0.081 ms respectively across 30 samples. These figures isolate the insert, not the entire official rating workflow.

Direct connection execute calls were 7 for preview, 14 / 16 / 19 for confirmed import, 2 for the profile, 3 for a dashboard, 1 for official result insertion and 12 for ordinary worker processing. This instrumentation excludes driver boundaries, trigger internals, one COPY stream and batched cursor writes. A full first import also sends one profile upsert and one log insert per changed player through executemany. Large historical imports need memory headroom beyond the measured working set.

## Isolated Discord acceptance

1. Use fictional accounts and disposable data. Check administrator versus ordinary member access, closed DMs, permission removal mid-preview, cancellation, expiry and restart during import. Confirm unchanged official statistics and zero historical messages.
2. On desktop and mobile check all five profile tabs, avatar, existing links, role and history controls, title line, long names and page navigation. Verify a second requester cannot use the controls and expired controls stop working.
3. Try every player command in the [player guide](achievements.md). Filter collections, inspect a discovered secret privately, equip and remove a title, check denied locked or third-party equipment and confirm the next profile reflects the selection.
4. Record and roll back a fictional game. Check consolidated notifications, preferences, suppressed closed DMs, firsts disabled by default and a tied opt-in announcement in an isolated channel. Exercise departure, return approval and season rollover. Check leaderboards and title retention.
5. Reverse a fictional recovery mapping. Check the event log, preview a player repair and verify independent title sources. Rerun the audit and record only sanitized results.
