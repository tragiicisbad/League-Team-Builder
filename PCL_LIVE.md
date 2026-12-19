# PCL Live rollout

Off by default. Use one bot instance, the existing website Discord sign-in and the configured membership guild. No Riot API key is needed. Keep this service separate from DevHub.

## Isolated acceptance

1. Use a separate test guild, bot token, OAuth clients, database and HTTPS website. Confirm WEBSITE_PUBLIC_URL, Discord sign-in, Verified membership and the test guild ID before enabling. Never run a second instance with the production bot token.
2. Register a confidential Twitch app with the exact website origin followed by /auth/twitch/callback. Save TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET in the service secret store. Avoid access logs recording callback query strings. The app uses PKCE and discards user credentials after identity verification. App-only Get Streams polls run roughly every minute. Restricted streams may be absent.
3. Create a dedicated purple (#9146FF), separately displayed 🔴 LIVE ON TWITCH role below staff and the bot but above Verified. Grant no permissions or positive channel overrides. Set PCL_LIVE_ROLE_ID to its ID. A higher colored role can override purple. The bot needs Manage Roles.
4. Temporary PCL team voice rooms are managed automatically. PCL_LIVE_VOICE_CHANNEL_IDS optionally reserves additional comma-separated channel IDs. Their statuses will be overwritten, including on restart. Allow Set Voice Channel Status and Manage Channels. Set PCL_LIVE_VOICE_NOTICES=1 for a non-pinging text warning with View Channel, Read Message History and Send Messages. A warning means a Twitch stream was detected. Audio capture cannot be determined, and status detection can lag or fail.
5. PCL_LIVE_BLOCKED_IDS accepts comma-separated Discord IDs to suppress across both surfaces on restart. Set PCL_LIVE_ENABLED=1 only once configured. Lazy setup creates pcl_live_links and pcl_live_states in PostgreSQL. The latter stores temporary proof hashes. Links persist until unlinked. No Twitch user tokens are stored.
6. Verify unauthorized, declined, duplicate and successful linking through My profile. Both sharing flags must start off. Test Discord-only and website-only choices. Check offline removal, switching rooms, restart, loss of Verified, opt-out and unlink. Verify direct mobile links and HTTPS playback. The website refreshes every 30 seconds. Status can be delayed and an old public snapshot expires after 125 seconds.
7. Use consenting testers in an isolated normal ten-person match. Synthetic queues are intentionally excluded from public POVs. While broadcasting League with website sharing enabled, check that the home and directory cards show the assigned role and match number before confirmation. Roleless games show only the number. Check the category returns after results. Confirm the specific match on two profiles to share team and grouped perspectives. Switch perspectives, then swap or finish and check old associations disappear. Confirm no private identifiers appear in /api/live. Public Twitch links cannot prevent stream sniping. Discuss delay with streamers before play.
8. Validate current CI and staging before production. Repeat checks on the deployed version and record separate evidence for merge, deployment and live behavior.

## Rollback

Disable PCL_LIVE_ENABLED and restart. Check /api/live returns enabled false. Manually clear residual dedicated roles, channel statuses and warning messages if disabling while live. Retain tables for recovery. Re-enable only after checking consent and configuration. Never paste credentials in issues or logs.
