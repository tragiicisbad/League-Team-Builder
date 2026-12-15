# Discord player analytics

Open the [five-page preview](profile-preview.html) locally and use the menu inside the card. It uses fictional component snapshots and placeholder icons. Only the page menu works in the preview. Discord renders the live thumbnail, custom emoji and controls.

The profile uses one native Components V2 container. The selected destination appears in the header and the menu. Only the requester can change the page, filters or pagination. Navigation edits the same message and checks public account approval again. No external renderer, additional permissions or database migration is needed.

The **Seasonal Titles** menu option opens [Seasonal Titles](seasonal-titles.md). Overview shows permanent records and provisional leaders only when held. The [Hall of Fame](hall-of-fame.md) preserves full records across seasons. See the [rollover and deployment guide](seasonal-title-administration.md) for the evidence rules.

**Synergy & Rivals** opens [relationship statistics](player-relationships.md) in place. The same guide covers `!synergy`, `!rivals`, `!duo`, `!versus`, ID coverage and the desktop and mobile walkthrough. Relationship counts can be lower than Match History because a display name alone cannot identify a player.

Relationship pages display provisional records for one through nine shared games and official percentage rankings from ten games after filtering. Staff can use the private [historical identity audit](historical-identity-recovery.md) to review, activate and revoke scoped analytics links. Ordinary Match History retains its separate legacy name lookup.

## Desktop and mobile acceptance

Use an isolated guild and a disposable PostgreSQL database with a registered player, completed matches across both sides, at least one archived season and a player with no matches. No additional environment variables or Discord permissions are required for these commands.

1. Run `!profile`, then `!profile @Player`. Confirm the selected player's display name, avatar, overall rank, preferences, per-role ratings and Mayrams field. Check all five menu destinations, finalized titles and any provisional lead, then check the current season's games, record, win rate, rating change and streak against known results. Recent performance shows up to ten completed PCL matches, newest first, across the current and archived seasons.
2. Confirm OP.GG and League of Graphs appear as inline header links for a staff-approved, supported profile. For a player with a private ticket submission and no public approval, confirm the profile exposes neither link.
3. Open Role Statistics. Switch between All Time, Current season and an archived season. Check that wins and losses follow the saved match result and that a recorded Bot assignment appears under ADC. Check that the no-games profile shows a clear empty state without a misleading percentage.
4. Open Match History. Use Next and Previous, apply an archived season and an assigned role filter, then use Match details. Confirm the date, match ID, result, player side and role, team rosters, stored team ratings and labeled team base change. Use Back to matches and Overview to return.
5. Run `!history` for guild-wide history and `!history @Player` for a player's history. Confirm `!myhistory 2` and `!playerhistory @Player 2` still open the requested page. An empty page can navigate back.
6. From another account try the navigation controls on the original message. Discord should return an ephemeral denial. After five minutes, the navigation controls should become disabled. Run the command again to start a fresh session.
7. Open `!synergy @Player`, `!rivals @Player` and `!titles @Player`. Check that each opens on the requested selection, keeps the player when returning to Overview and offers the same five destinations for registered guild members. Check `!duo @Player` and `!versus @Player` keep both players and their filters. Verify no controls sit outside the card, including on a narrow screen.

## Data limits

- Analytics reads normal PCL match records and archived seasons. Unfinished or cancelled results are excluded. Mayrams continues to show its separate record in the overview.
- Player matches use a stored Discord ID when present. Older name-only matches require an unambiguous current display name or stored player name. Renamed players may have missing legacy matches. A recorded match with an unknown role remains in history and is omitted from per-role counts.
- Older history does not reliably identify queue type. New relationship metadata distinguishes regular queues. Individual rating deltas and highest season rating remain unavailable. Season Rating Change uses the existing persisted season total. Match details label the stored team base rating change separately. Role win rates use the displayed sample and carry no performance classification.
- Role Statistics, Match History and Synergy & Rivals page through available archives using Older and Newer. Older saved matches remain available in All Time. History navigation reuses the session's snapshot of player matches.
- Manual verification and ranked account review remain separate from these views. Analytics does not query external providers or change any records.
