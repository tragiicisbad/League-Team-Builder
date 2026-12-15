# PCL priority requeue

All standard 5v5 queues using the ready check keep their signup post, mode and original expiry. On a five-minute timeout confirmed players retain their relative signup order. The first eligible waitlisted members fill the vacancies in FIFO order. Remaining players keep their waitlist order. New joins come last. Retention gives no role, team or captain advantage.

Every full replacement roster gets a new message, identity and five-minute window after reaction setup. **All ten players must confirm again.** The old post expires. Website confirmations include the displayed check ID. Refresh older browser sessions before confirming. If removed, toggle the signup reaction off and back on or use the normal website join. With no confirmations, only eligible waitlisted members carry over. Automated recovery never extends the original queue lifetime.

A voluntary departure invalidates that check, preserves the remaining roster and fills vacancies. A reset, interrupted publication, lost Discord connection, missing check post or unreliable reaction delivery cannot produce penalties. An interrupted check is replaced after connectivity recovers. Test queues bypass automatic checks. Captains Draft starts only after unanimous confirmation and keeps its established captain policy.

## Persistence and rollout

Run one bot worker for the shared queue. PostgreSQL startup reuses bot_queue_state and ticket_activity. The text snapshot now preserves insertion order and records test mode and the ready generation, mode, roster, confirmations, message and deadline. Earlier sorted snapshots cannot reveal their original signup order. Finish any existing game before the approved rollout. Do not clear historic tables.

A restart discards previous confirmations and preserves the saved queue. An expired queue closes before any new launch. The recovery transaction locks the saved generation, records private activity and commits the new ordered snapshot together. If PostgreSQL is unavailable, restore connectivity and inspect the live panel before any staff reset.

Deploy the bot and its static website together after authorization. No changes to the reference React app are required. To roll back, pause intake, let any active game finish, stop the worker and roll back bot and website to the same approved revision. The prior build clears queues on timeout. Avoid enabling new ready checks on that build.

## Isolated Discord acceptance

Use a test guild, separate bot and disposable database. Confirm the bot can post embeds, add reactions and read history. Verify the private activity destination separately.

1. Queue ten accounts in a nonnumeric order. Confirm nine, let one time out and check the original panel shows nine retained positions. Rejoin normally and verify all ten must confirm again.
2. Repeat with three waiting, then with seven confirmations and two waiting. Check FIFO, remaining vacancies and a second independent timeout. Try zero confirmations and confirm normal expiration still wins.
3. Mix web and Discord confirmations. Replay an old web request and react on an expired check. Remove an active signup, lock or cancel a queue during publication and check the prior timer cannot change the replacement.
4. Restart during a check. Delete a check post, revoke Add Reactions and interrupt the database separately. Restore access and confirm positions survive, without duplicate panels or punishments.
5. Exercise Open, Emerald, Diamond, Mayrams and Captains. Check that a failed check starts neither team generation nor a draft. Confirm normal game and result controls after all ten respond.

## Optional enforcement

Priority recovery works with enforcement disabled. Leave `PCL_QUEUE_ENFORCEMENT=false` until the team approves the schedule, the staff actions are installed and the private activity destination is verified. Enabling requires the existing configured membership guild. Set `PCL_QUEUE_COOLDOWNS=10,30,60` for the second through fourth misses in minutes. Three nondecreasing positive whole-minute values no greater than 1440 are supported. Invalid settings disable enforcement. Restart the worker after an approved configuration change.

Only enabled, uninterrupted five-minute checks in the configured guild count. The rolling window excludes events at or before 24 hours ago. One miss earns a private warning, the next three apply the configured cooldowns, and a fifth requires a staff decision. Automatic cooldowns expire at their UTC deadline. The review remains until resolved. Disabling enforcement stops recording and gating without erasing history. Re-enabling honors still-active restrictions without reconstructing disabled checks.

Queue startup creates `pcl_queue_misses` (per generation and member, UTC time, policy, notification and forgiveness state) and `pcl_queue_limits` (per guild and member, cooldown, review and version). There is no backfill. Recovery and penalties commit together. Keep both tables on rollback. No player registration, rating, history or role is modified.

No strikes apply for a changed roster, voluntary departure, reset, cancellation, queue expiry, sandbox, test fill, missing panel, publication failure, restart, disconnect, lost reaction delivery or interrupted database write. Missing member access, active timeouts and uncertain timing also exempt participants. Permissions and the bot reaction establish an available opportunity, not proof someone read a message. Disabled DMs fall back to authenticated queue status. Delivery failures go to private activity. Do not post a player's history in public.

For isolated acceptance, test one through five misses with fictional accounts, including a closed DM inbox. Compare reaction and authenticated web admission, eligibility on restoration and waitlist promotion. Verify the private history remains absent from public queue and failed-check embeds. Never enable penalties in production for testing.
