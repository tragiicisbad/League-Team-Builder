# Discord modernization checklist

Task 70xrightt-discord-ui-01. Work in an isolated checkout. The profile claim and staff dashboard are separate.

| Status | Interface inventory | Owner files |
|---|---|---|
| Implemented | Container composition, severity, progress, timestamp, nested discovery, ownership and session lifecycle | pcl_ui.py |
| Implemented | Launcher, signup, waitlist, expiry, ready check, priority recovery, penalty DMs and confirmations | bot.py, queue_recovery.py, queue_enforcement.py, queue_commands.py |
| Implemented | Team generation, captain role selectors and pick controls, confirmation, cancellation, results and history | bot.py |
| Implemented | Ratings, win rate, role and Mayrams standings, seasonal boards, titles, ceremony and Hall of Fame | bot.py, season_standings.py, seasonal_title_discord.py, seasonal_title_admin.py |
| Implemented | Account setup, submissions, review queue, public link cards, missing tracker and import previews | opgg_submissions.py, opgg_management.py |
| Implemented | Signup, checklist, staff management, evidence, peak preview, return, manual override, reminders, countdown and archival | ticketing.py, returning.py, ticket_completion.py, ticket_reminders.py, signup_sandbox.py, ticket_activity.py |
| Implemented | Registration, editing, role forms, command feedback, historical identity review and diagnostics | bot.py, history_recovery_discord.py |
| Preserved | Staff dashboard shared and ephemeral navigation, interaction health | staff_dashboard*.py |
| Integrated | Existing profile, role analytics and relationships from #80, compatible history edits | player_analytics.py, relationship_discord.py |

See the [design standard](discord-ui.md). The inventory groups audiences and related states together. Role and Mayrams information stays on existing surfaces. No new ranking, comparison or award was added.

## Layout preview

Illustrative data only. Brackets represent native controls within each card. Discord renders relative times in the viewer’s locale.

| Before | After |
|---|---|
| Queue embed, signup reaction and separate staff row | Custom Games · Registration open · closes in 28 minutes → [JOIN] [LEAVE] → 8/10 and ten numbered slots → Waitlist · 2 → staff actions |
| Ready post and reaction | Ready Check · 8/10 confirmed · closes in 2 minutes → Waiting · 2 → Confirmed · 8 → [READY] [DECLINE] |
| Draft fields above separate choices | Captain and current decision → blue and red rosters → available players and pick selector inside the card |
| Team embed with result buttons below | One native Match Ready embed with paired team columns, assigned ratings and linked Solo/Duo ranks in #queues → roster and confirmed victory controls in #match-history |
| Split match-history panels | One Match Result card with the match reference, mode, Discord-local time, both rosters and a single victory row. Confirmation replaces the controls with a winner, signed changes and recording credit. |
| Static standings pages | Ordered standings and eligibility → [Previous] [Next] with owner checks |
| OP.GG progress and detached row | Compact coverage → submission instructions beside submit action → personal status action |
| Registration embed with detached staff row | Verification Progress → Next step beside [Sign Up] when available → staff actions → verified ratings and relative countdown |
| Command lists and edit prompts | Paginated help and scoped controls alongside the data being edited |

Short responses, native modals, evidence files, transcript attachments and long private OP.GG setup or failure reports keep their existing formats. Noninteractive diagnostic embeds can exceed V2’s text budget. The shared dashboard and profiles retain their specialized renderers. Old history is never rewritten. Existing legacy result posts can finish with their original controls until the next full render.

## Deployment and recovery

Use the pinned discord.py 2.7.1. No schema, credentials or configuration change is required. Run one bot instance. Schedule the rollout between games and after temporary draft and editor sessions finish. A process restart cannot resume every transient view. Do not force a restart during a match to upgrade its cards.

1. Record the private test guild’s channel and managed message links. Deploy the reviewed build there first. Verify the launcher and enabled signup and account panels on startup or their normal refresh. Existing controls keep their IDs. Stored message identity and bot ownership remain authoritative. Normal edits clear legacy content and embeds in the same request.
2. Check unchanged message IDs and a second refresh. Existing tickets, review cards, countdowns and standings convert on their next supported render. Normal interrupted queue recovery still requires a new check. No ticket or queue needs to be closed for conversion.
3. If a post cannot be fetched or edited, verify bot ownership, saved destination, View Channel, Read Message History, Send Messages and feature permissions. Check private diagnostics. Restore access and retry refresh. Use !opggpanel diagnose for account setup. Use !ticketpanel publish only for an intended enabled intake after confirming the managed message. Never delete a working post or publish over an ambiguous match.
4. Discord cannot revert V2 to embeds on that message. Prefer rolling forward with a corrected renderer or retain the V2 reader, edit and transcript adapters in a rollback. If a legacy replacement is unavoidable, pause the affected publisher, validate a private replacement and its permissions first, deliberately switch the managed reference and retire only the verified old controls. Never reset player, queue, ticket or archive records.

## Isolated Discord acceptance

Use a disposable database, fictional registrations and a private test guild with equivalent channel routing. Never run destructive acceptance against live data. Repeat on desktop and mobile.

- [ ] Start with legacy managed posts. Restart twice and reconnect. Check links, count one post per destination, test every launcher choice and verify disabled intake stays inert.
- [ ] Open an Open queue. Use JOIN, verify emoji changes do nothing, then LEAVE, lock and unlock. Fill ten and add two waiting. Compare !queue, !waitlist and website state. Have nine confirm, let one time out, verify FIFO promotion and zero confirmations on the replacement check. Try the expired controls, then Decline on the new check. Verify no private history appears.
- [ ] Complete a fresh check. Compare team assignments and totals, swap, cancel a result and then confirm once. Check history and restored controls. Repeat with Captains, checking priority choice, side, snake picks, role selection, confirmation and cancellation.
- [ ] Page !leaderboard, !winrate, !history and !help. Try a second user, long Unicode names, an empty page, a timed-out session and the season board. Open profile tabs and verify approved links.
- [ ] Submit a fictional account, check private status, reject and resubmit, then approve. Check missing-account counts. Confirm a player cannot operate the review card.
- [ ] Use Sign Up twice. Verify one private channel. Claim, review evidence, preview ratings, approve and check the pinned next step. Cancel and resume the countdown. Restart while pending. Simulate archive denial, confirm the channel survives, restore access and verify one private transcript with card text before cleanup. Repeat with a returning player requiring reassessment.
- [ ] Open staff editing, queue review and historical preview. Cancel without changes. Verify a second moderator has an independent session and removed staff lose access. Check !staffpanel diagnose and the dashboard after automatic refresh. Record visual clipping, failed acknowledgements or duplicate posts before rollout.

## Match Ready in #queues

New games use a native embed because the V2 text renderer discards inline columns. Read Blue on the left and Red on the right in Top, Jungle, Mid, ADC, Support order. On narrow clients Discord may stack the fields. Long approved links can split both columns at the same lane within the same embed. Mayrams uses its separate ratings without lanes.

In an isolated guild, check an Open and a rank-restricted match, a completed draft, test fill and Mayrams on desktop and mobile. Check member mentions, approved links, missing ranks and the balance summary. Swap two players in a standard match and let a voice countdown refresh. Confirm one post with the same ID and no victory buttons. Restart with a match open and check the roster and tournament code where applicable. Old V2 messages keep their IDs and consolidate into one stacked container because Discord cannot convert them back to native embeds.

## Match history acceptance

The match reference and timestamp come from the original teams post. They stay the same after roster edits and restart recovery. The history message has its own managed Discord ID. The result view uses the existing private staff confirmation. Completed records stay in place. No historical posts need to be migrated.

1. In an isolated guild, start Open, Emerald, Diamond, Captains Draft and Mayrams matches. Repeat with test fill. Check one teal container in #match-history with ten players and exactly two victory buttons. Mayrams has no assigned lanes.
2. Note the message link. Swap players or refresh the roster, then restart with the same database. Verify that the rosters update at that link. Inspect mobile and desktop layouts.
3. Check access as a player. Open competing winner confirmations as staff. Confirm once and replay the other confirmation. Expect one recorded result and no remaining buttons.
4. Verify the winning side, recording staff member and signed changes against the test records. Automated results have system credit. Test matches show no rating changes. Mayrams displays only its own rating changes.
5. Retry delivery and create another match. The previous result must remain unchanged. If publication fails, restore channel permissions and use the existing repair workflow before submitting a result again.
