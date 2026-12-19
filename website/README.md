# PCL Website

The deployed site adapts the supplied PCL concept into static HTML, CSS and
JavaScript served by the existing Python bot. No Node build is required on
Railway. The original React concept is retained in ../frontend as a reference;
it is not the deployed entry point.

- index.html: structure and copy.
- static/design.css: original concept styling.
- static/integration.css: responsive and live-data adaptations.
- static/app.js: routing, live voice and queue, standings and animation.
- previous-design.html: retained previous website.

The bot serves /, /standings, /static/*, /api/voice, /api/standings, /riot.txt
and //riot.txt. Both existing hash links and /standings work.
Queue and voice refresh every 15 seconds; standings every 30 seconds.
Sample players and rank names from the concept are not published.
Public standings stay paused according to the API's stats_hidden flag.

For a visual-only local preview:

    python -m http.server 8092 --bind 127.0.0.1 --directory website

This static preview has no bot connection and shows unavailable states.
For live data, run the actual bot with WEBSITE_ENABLED=true and DATABASE_URL,
or deploy the repository to the existing Railway bot service.

Verification:

    node --check website/static/app.js
    node tests/test_website_frontend.cjs
    python -m unittest discover -s tests

### Decorative hero playback

The eight-second PCL crest loop in static/opening.mp4 shares its first frame and crop with static/pcl-hero.webp for reduced motion and playback errors.
The deployed homepage keeps the MP4 in an inert template until motion is allowed.
Most browsers use native playback. Opera draws the detached video's frames onto
a non-interactive canvas with the same crop so browser media overlays have no
on-page video to target. Both paths pause when the hero leaves view.

For optional local smoke coverage, make Playwright available via NODE_PATH
outside production dependencies. From the repository root run
`node tests/test_website_hero.cjs opera "path/to/opera.exe"` or substitute
`chrome`, `edge` or `firefox` and the matching executable (Playwright Firefox).
The test uses local assets. Also check the desktop Opera GX toolbar with both
Video Popout and Video Skip enabled, hovering and clicking Home and Leaderboard.

## Season dashboards (PCL-5a6e69aa)

The deployed static app uses league.js, season.js and league.css. No build, new
secrets, Discord commands, role changes or schema migrations are required.
Use the existing bot's PostgreSQL connection and completed Discord sign-in
configuration in ../DISCORD_SIGNIN.md. Keep WEBSITE_ENABLED=true. The configured
PCL_MEMBERSHIP_GUILD_ID (or NATIVE_TICKETS_GUILD_ID fallback) must identify the
PCL guild for Dev Hour. Set the Discord OAuth callback to the HTTPS public
origin followed by /auth/discord/callback.

- Public — Home, existing voice and signup panels, /#updates and GET /api/updates.
  Only settled automatic Season 2 panels from the public Dev Hour destination are
  eligible. No unpublished drafts, credits, private posts or development claims.
  Check once per minute while visible. Never derive a release from a merge.
- Verified Discord members — /standings and /#leaderboard read GET
  /api/member-standings?role=Overall every 30 seconds when visible. The default
  five-game minimum matches Discord. Role filters use assigned lanes and verified
  results, never signup preferences. Overall season change is not a lane delta.
  The existing public /api/standings endpoint and /#matches stay paused.
- Standings names open /#season/current/<key> or /#season/1/<key>.
  GET /api/player-season accepts only season and a viewer-specific member key.
  The server checks Verified membership for both people before returning data.
  Member analytics include pair records regardless of public profile sharing.
  Public profile links remain opt-in. Season 1 uses archived ratings, recorded
  preferences and verified archive games, with no Captain MMR.
- Personal — /#season uses GET /api/my-season with no query parameters. Only
  the session owner with an eligible active PCL record may read this view.
  Chart dates follow stored game dates. Rolling win rate uses the latest ten
  results within the selected sample and fewer at the start. Net wins is the
  cumulative difference between wins and losses, not a reconstructed rating.
  Role and matchup records use full-season history. A role selection restricts
  rivals to confirmed opponents in that lane. Peer names require active membership.
  The directory includes verified peers from your games and verified members
  with public profiles. /sharehistory controls only the public profile link.
  The comparison panel shows the selected player's full-season results with and
  against that peer. Open shared PCL profile uses the existing public route.
  The network displays up to six teammates. The sortable list includes all
  eligible teammates. The best win rate callout requires three games together.
  Ineligible peers are unnamed. The API never accepts a different player ID.
  League side benchmarks use completed eligible matches once per match.
- Discord handoff — Existing #queues and #leaderboard controls, voice movement,
  captain selection, ticket verification, voting and signed releases stay in Discord.
  Existing staff routes keep their guards. No private Wrapped data, inferred
  rating timeline, external champion statistics or new analytics write actions.

### Staging checks before release

Run node --check on app.js, league.js, season.js and profile.js in website/static,
node tests/test_website_frontend.cjs and python -m unittest discover -s tests
from the repository root. Build the reference project separately in frontend.

Check a signed-out viewer, an unverified member and a signed-in Verified player.
Compare each lane to Discord with the same minimum. Inspect empty boards, revoked
profile links, sign-out during loading and recovery after a failed request.
Check the season game sequence, last 10 and 30, teammate opt-out and same-lane
opponents. Compare notes with delivered Discord panels after both a new post and
an in-place edit. Check mobile navigation, profile saves and the existing lobby.
Revert the feature PR to roll back. No database rollback is needed.

## Leaderboard rows

Preferred roles appear in primary / secondary / third order when saved. Fill uses a die.
The PCL emblem reflects the PCL rating. Solo/Duo links open only approved
OP.GG profiles. A dash means there is no approved link. N/A means the
rank could not be loaded yet. Unranked is a confirmed result.
The website starts at 1+ game. Use Minimum games to narrow the standings to 5+, 10+, 20+ or 50+ games.

The existing draft lookup refreshes up to 12 profiles per request with
a three-second budget. Successful results are cached for five minutes
and failures for one minute in memory. Reload to pick up later batches.
No new variables or database migrations are required. After deployment,
compare a verified player's preferences with Discord and check that the
linked Solo/Duo rank opens the correct profile on desktop and mobile.

Riot image sources for the local PNG files
- https://static.developer.riotgames.com/docs/lol/ranked-emblems-latest.zip
- https://static.developer.riotgames.com/docs/lol/ranked-positions.zip

## Season selector

The leaderboard opens on Current season. Season 1 uses archived closing
ratings, preferences and overall counters. Lane records require recoverable
assignments in the same archive. Current membership, public profile consent
and approved OP.GG links still apply. Solo/Duo is always current. Captain
standings remain current only. My season stays on the current season.

The member endpoint accepts season=1 or season=current. Resolve Season 1
by guild rollover receipt or a unique legacy Season 1 label. A missing,
ambiguous or duplicate archive returns 404 without substituting live data.
No migration, import or new environment settings are required.

## Draft room (cxal-draft-room-01)

Use /draft or Open Draft Room in a three-role Captains Draft. Bidding, captain
selection and first pick versus side choice stay in Discord. Sign in with Discord
and return to the draft tab. Both Verified captains need access to the channel.
The link uses the existing HTTPS WEBSITE_PUBLIC_URL and Discord OAuth settings.
No extra service, migration or command is needed.

The active tab refreshes every three seconds. A shared per-draft history read
runs off the event loop. Picks use current legal moves and show forced picks.
Select a lane to compare lane ratings and results. Select it again or choose
All players to reset. A private role plan is local to one tab. Hide it before
screen sharing. Refreshing clears it. Use my private plan fills local fields.
Only Save roles to Discord publishes a lineup. Confirm team separately.

The server checks session, channel access, membership, captain, active draft,
origin and revision. Both interfaces use the draft mutex and rollback handler.
After a connection error, check Discord before retrying. Discord controls still
work independently. To roll back, revert the feature PR and redeploy.

Run python -m unittest discover -s tests and node tests/test_draft_room.cjs
with Playwright and an optional Chromium executable path. Validate a mixed
Discord/web game with two real captains, including roles and match handoff.

### Private tools (cxal-draft-tools-01)

Compare players covers any two participants. Lane history uses the existing
current-season read. Head-to-head counts team wins only for unique opposing
assignments in the same role. Missing history is separate from zero meetings.
Last five results run oldest to newest. Only room indices and aggregates are sent.
Plan picks lets a captain try one or two consecutive choices on their turn.
Pins and trial roles must leave a full assignment for both teams. The bot
authorizes each actual pick individually and can assign forced picks.
Preview swap checks both players and shows the sum of the five role ratings.
Apply swap only changes the local form. Save and confirm remain separate.

## PCL Live (70xrightt-pcl-live-01)

When enabled, /live lists public Twitch broadcasts from GET /api/live. The
browser requests this feed every 30 seconds while visible, without cookies.
No offline directory is retained. The homepage rotates up to three League of
Legends streams every five minutes. The navigation count covers all public
streams. A failed refresh removes cards and closes the current player.

Manage Twitch opens the existing Discord profile dialog. Match groups require
explicit confirmation for that match. A link to /live?match=<id> puts the
selected group first. Switching perspectives replaces the single player.
Twitch receives preview image requests. The video player loads only on a
viewer click, with autoplay off and the HTTPS parent hostname specified.
Viewers with less than 400 pixels of usable width or an HTTP preview open
Twitch directly. If adding a CSP, allow player.twitch.tv for frames and
static-cdn.jtvnw.net for preview images over HTTPS.

Run node tests/test_website_live.cjs and node tests/test_website_frontend.cjs.
On HTTPS staging, verify the disabled state, sign-in and opt-out flow,
two confirmed POVs, mobile fallback, player controls, and removal when
a broadcaster goes offline. Synthetic tests do not verify Twitch playback.
