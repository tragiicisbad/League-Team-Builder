# Dashboard validation

Use fictional players, an isolated Discord guild and disposable PostgreSQL. Do not connect a fixture bot or the scripts to production. Disable dotenv loading, supply a dummy token and point the default database connection at an unused localhost port. Run from the repository root with the project dependencies.

```text
python -m unittest discover -s tests
node tests/test_website_frontend.cjs
python -m compileall -q .
git diff --check
```

## Database and offline route tests

Use a fresh local PostgreSQL cluster on 127.0.0.1 port 55471 with a disposable fixture role, postgres database and schema creation rights. Include the repository root and tests directory on PYTHONPATH. Run `python tests/postgres_dashboard_smoke.py`. The script uses a random schema and drops it in a finally block. It only targets the hardcoded localhost fixture. Stop the disposable cluster after testing.

The script applies setup twice, exercises competing publishers, configuration persistence, audit request deduplication, moderator attribution, all ticket filters, partial schema failure and offline route rendering. Bot startup is mocked before import. It measures ten iterations each of aggregate and approved-profile reads, one five-ticket query and staff metrics with 5,000 fictional registrations, 10,000 matches, 200 tickets and 10,000 synthetic activity records. Timings include local connection overhead and exclude Discord, real role retrieval, Railway latency and delivery.

One local Windows fixture run measured median values of 80.0 ms for the overview plus account lookup, 39.6 ms for a ticket page and 36.5 ms for moderator totals. Maximums were 88.6, 140.8 and 140.0 ms respectively. These are observations from a disposable database.

Additional suites cover queue generation and penalties, result buttons, history, rating overrides, returning players, ticket cleanup and transcript failure, OP.GG setup and recovery, profile navigation, relationships and achievement administration. Use the documented local fixtures for each suite. Dashboard tests simulate lost access, changed identity, concurrent publication, stale roles, stale rosters, simultaneous results, ticket claims, countdown generation, alternate channel access, failed archive and disabled recovery. Simulated HTTP errors exercise retry boundaries. They do not validate real Discord rate limits.

## Discord acceptance still required

1. In a separate test guild, create Moderator, Admin, configured support, Verified and ordinary test roles. Use two staff accounts and one ordinary account. Check that ordinary members cannot open the dashboard and nonadministrators cannot run setup commands.
2. Try a public destination, a category-synced public channel, a nonstaff role override, a direct member allow and each missing bot permission. No sensitive content should appear. Test private creation, existing selection, cancellation and replacement. Validate the destination before confirming.
3. Publish twice, refresh concurrently, reconnect and restart. Check one live panel with working controls. Delete the managed post and observe recovery. Delete a fixture channel and confirm no fallback. Temporarily expose a fictional channel and check redaction. Remove and restore bot permissions. Disable, restart and republish.
4. Navigate simultaneously on desktop and mobile. Test DM refusal, modal expiry, loss of staff role during confirmation, revoked channel visibility, cross-server denial and repeated clicks. Confirm private navigation leaves the shared post unchanged.
5. Exercise all game types in isolation. Set duration, lock, unlock, fill, waitlist, confirm nine, recover FIFO and require ten fresh confirmations. Test a stale clear after roster replacement. Check captain draft gates, swaps, competing winners, result-source mismatch, eligible rollback and rejection after a new signup. Use no live tournament codes.
6. Select members, search aliases, open the rating editor, compare two players, change roles and inspect current eligibility. Test existing ticket assignment, hold, request, wait, account conflict, missing evidence, reassessment, [administrator self-management](admin-self-management.md), Moderator self-review denial and failed role synchronization. Cancel and resume the five-minute timer. Simulate denied archive access and ensure the source survives. Restore access and verify a single complete private transcript before deletion.
7. Test OP.GG ownership, consent, bulk preview, review, tracker and panel diagnostics. Verify private queue moderation preview, mandatory reasons and self-review denial. Leave enforcement off outside the authorized fixture.
8. Check date boundaries, actor attribution, automated exclusions and admin-only event filters. Run history audit explicitly, inspect preview and cancel. Confirm no mappings, season changes or achievement backfill on refresh. Test optional achievement status, absent workers, disconnected database, safe diagnostics and rollback per the [operations guide](staff-dashboard.md).

Record environment, date and pass/fail per step. Keep screenshots and sensitive records private. An automated pass is not live acceptance.

## Interaction recovery regression and smoke test

`test_staff_dashboard_dispatch.py` registers the bot before an event loop exists, then runs startup on the loop. The pinned discord.py 2.7.1 dispatcher reproduced zero acknowledgements from 13 registered controls before the correction. The tests exercise the actual ViewStore, Message.edit serialization with offline HTTP, concurrent selectors, stale sessions, dropped dispatch, delayed authorization, acknowledgement failure and restart. Direct callback tests alone miss the silent dispatcher failure.

The V2 suite also exercises the conditional Review accessory, every original route, generated component IDs, ownership mismatches, in-place migration retries, private ViewStore dispatch, content limits, hidden notifications and disabled redaction. The PostgreSQL fixture checks that overlapping review reasons count once.

After deployment approval, use fictional data and an existing private legacy panel in the isolated guild.

1. Save the message link and settings. Run `!staffpanel diagnose`. Deploy the reviewed build. Wait one refresh interval without setup or publish. Open the saved link and check one teal container, no raw marker, no legacy embed and no detached controls on desktop and mobile.
2. Select **Administration & Settings → Refresh dashboard**. Expect a private overview. Run diagnose again and check receipt, dispatch, acknowledgement and completion. Check the logs for one acknowledgement per reference.
3. Open each Manage button, View and Details. From Queue open Matches, from Tickets select Verification and from Players open OP.GG. Exercise every dropdown choice including Settings, Staff activity, Audit logs, Historical recovery and Diagnostics with an authorized account. Cancel consequential previews.
4. With two moderators, open different menus simultaneously. Test Back, Home and Close. Remove a fixture role and retry an open menu. Expect private denial. Restore the role.
5. Start with no alerts. Add two review reasons to one fictional ticket through supported test workflows. Confirm Review counts it once, opens the correct private category and respects ticket permissions. Resolve all tasks and wait for the section to disappear. Repeat with attention hidden, then restore the preference.
6. Trigger a queue change. Wait for an automatic edit and run `!staffpanel refresh`. Verify the original link and one active post. Repeat steps 2 and 3 after a gateway reconnect and a Railway restart or redeployment. Check fresh process diagnostics after clicking.
7. Run `!staffpanel disable`. Verify only an inactive notice remains. Run `!staffpanel publish` and verify the same link and settings. Record version, times and redacted references. See [recovery](staff-dashboard.md#components-v2-migration-and-rollback) before rolling back.

## Voice management

Exercise the [isolated voice checklist](voice-lobbies.md#isolated-discord-acceptance). Verify an idle panel shows no voice counts. Confirm that active timers appear in Queue & Matches and unresolved failures open the private Voice Management route through Attention. Revoke a staff role before confirming and verify access is denied.

## Audit Center

Use the [isolated audit acceptance checklist](staff-audit.md#isolated-discord-acceptance). Run the Python suite including test_staff_audit and run tests/postgres_staff_audit.py with the repository on PYTHONPATH against a disposable localhost PostgreSQL cluster on port 55471 as fixture. It creates and drops a unique schema. Never point the script at shared data.
