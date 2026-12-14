# Native signup tickets

This pilot is opt-in and can run alongside Tickety. Use an isolated Discord bot application, test guild, and separate PostgreSQL database. Use fictitious player profiles. Keep credentials in private environment configuration.

## Configure the pilot

1. In the test guild, create a visible panel text channel, a **Tickets** category, and a separate staff-only archive text channel. Turn off View Channel for `@everyone` in the archive. Grant it to the two support roles and the bot. Remove unrelated role and member grants. Discord administrators retain their platform-level access.
2. Enable Developer Mode in Discord and copy the test guild, panel channel, category, archive channel, and the actual support role IDs. Set these environment variables on the test bot:

   ```dotenv
   NATIVE_TICKETS_ENABLED=true
   NATIVE_TICKETS_GUILD_ID=<test guild ID>
   NATIVE_TICKETS_PANEL_CHANNEL_ID=<panel text channel ID>
   NATIVE_TICKETS_CATEGORY_ID=<Tickets category ID>
   NATIVE_TICKETS_ARCHIVE_CHANNEL_ID=<staff-only archive text channel ID>
   NATIVE_TICKETS_SUPPORT_ROLE_IDS=<Admin role ID>,<Moderator role ID>
   ```

   Select the support roles explicitly. The native ticket permission check accepts guild administrators and members with a configured role ID. It does not alter the existing command permission rules or infer support status from a role named `Admin`, `Customs Admin`, or `Moderator`.
3. Configure the test bot's `DISCORD_TOKEN` and `DATABASE_URL`. Enable Server Members and Message Content in the test application's Developer Portal and invite the bot with the `bot` and `applications.commands` scopes. Grant it Manage Channels and Manage Roles as needed to create private channels and set overwrites. Grant View Channel, Send Messages, Embed Links, Read Message History, and Pin Messages in ticket channels, and Attach Files in the archive. Permit configured support-role mentions in the ticket category if those roles are not mentionable. Place the bot above the rank and queue roles it syncs during signup. To register `/signup` for a fresh test application, start it with `SYNC_SLASH_COMMANDS=true` for the initial sync and then restore `false`.
4. Start the test bot using `python bot.py`. As a guild administrator, run `!ticketpanel publish` in a channel the bot can read and reply to. The embed appears in the configured panel channel. Re-running the command refreshes the same panel. `!ticketpanel disable` removes the active panel controls and stops new intake while existing tickets remain usable. To disable all native ticket interactions, set `NATIVE_TICKETS_ENABLED=false` and restart. Leave Tickety in service.

## Discord acceptance walkthrough

1. Click **Create Signup Ticket** as a member with no support role. Check that the channel name begins `signup-ticket-`, the welcome message is pinned, and only the creator, bot, configured support, and guild administrators can access it. Test with a separate unrelated member. Click twice and confirm that one channel exists and the second click privately links to it. Two simultaneous requests may get a retry response until the first finishes.
2. Click **Sign Up** on desktop and mobile. Complete signup with role selections and check that the pinned checklist marks only signup complete, with a prompt to paste OP.GG. Close a partially completed signup menu and reopen the button. Test with a previously registered player, then complete a separate test using `/signup` or website signup while the ticket is open. Existing lane ratings and season gains should survive a role preference update. Verify that staff with ticket access cannot use the player's button to sign up.
3. Click **Claim** as each of two support staff members. The first claim should persist and the second should be rejected. Confirm that an unrelated role named `Customs Admin` does not grant access unless its ID was configured. Restart the test bot and exercise the existing panel and ticket controls again. Unpin or delete the welcome message and allow up to two minutes for repair. Delete a disposable test channel and verify that a subsequent click can create a replacement.
4. Post test text and an image. Click **Close**, then **Cancel**, and confirm the ticket stays open. Repeat and confirm closure. Check the staff archive for a text transcript with authors and timestamps, no copied images, and no mentions sent by the archive. Verify the original channel remains and ordinary participants cannot post. Confirm an unrelated member cannot open the archive.
5. In a separate ticket, revoke the bot's archive Attach Files permission before closing. Confirm the ticket stays recorded as pending, then restore the permission. Use **Close** again or wait for the recovery pass. Confirm that it finishes and archives each transcript part once. Test a member leaving the server with an open ticket. Staff should retain access to close and archive it.

## Storage and retention

With native tickets enabled, startup creates `native_ticket_panels`, `native_tickets`, and `native_ticket_transcript_parts`, plus the partial unique index enforcing one active ticket per guild, member, and ticket type. It does not migrate existing player or Tickety data. Signup progress is read from the existing player record. The other checklist indicators are placeholders for later phases and stay unchecked.

Closure records the actor and request time, pauses ticket posting, and archives text through that request time. A stable snapshot is staged in PostgreSQL until its files are confirmed in Discord, then removed from the staging table. The staff-only Discord archive is the durable destination. Native tickets intentionally use restricted archives even though the current Tickety setting permits anyone with the link to read a transcript. Confirm archive access and retention policy before any production cutover. Closed channels are retained. Ticket IDs, channel records, claim and close information, and archive message references remain in PostgreSQL. Neither channels nor completed transcripts are automatically deleted.
