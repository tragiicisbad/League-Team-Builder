# Manage public OP.GG accounts

After Captains Draft or Open Queue forms teams, the Match Ready card links each side to OP.GG Multi-Search. The link uses approved public Riot IDs in lane order. Staff swaps rebuild both links for that game. Existing messages are snapshots, so changing an approval takes effect the next time the card is rebuilt.

If a link covers fewer than five players, its label shows the count. Multi-Search takes one server per link. For mixed servers the card labels the largest group, preferring NA on ties. Individual rank links remain available where space permits. A side with no valid public IDs has no search link.

Use a private staff channel for commands that contain profile URLs. Staff approvals make the selected link public through `!profile`, `!opgg`, and the clickable rank in Captains Draft. Check the Riot ID and region before saving. For manual assignments and imports, confirm the player has approved public linking. The saved-link action uses the staff review rules below.

| Command | Result |
| --- | --- |
| `!setopgg @Player https://op.gg/lol/summoners/na/Example-NA1` | Link a registered server member. A different saved account requires private confirmation. The same link produces an already-linked response. |
| `!bulkopgg` | Receive a staff DM with a **Paste account list** button. In that DM, send `!bulkopgg` with a CSV attachment to import a file. |
| `!missingopgg` | Receive a private progress tracker. Select a player and click **Add OP.GG**. Or review **Publish Saved OP.GG Links (X)**. Successful assignments refresh the tracker. |
| `!removeopgg @Player` | Review the current link in a private confirmation before clearing the public association. |
| `!opgg @Player` or `!opgg` | View a player's approved account or your own. The result includes League of Graphs where supported. |

Management commands use the existing Discord Administrator permission or the **Admin** or **Moderator** roles. The bot rechecks authority before saving. Only [self-managing administrators](admin-self-management.md) may manage their own profile, including in bulk reviews. Enable DMs from the server to receive management interfaces. CSV import in DMs uses the configured PCL guild or a single unambiguous staff guild when no guild is configured. The tracker checks the **Verified** role, current Discord membership, departure records, and registration. The bot already uses the Server Members intent.

## Import workflow

1. Run `!bulkopgg` in the PCL server, open the bot DM, and click **Paste account list**. Enter one Discord ID or mention and one OP.GG URL per line. For example, enter `<@!123456789012345678> https://op.gg/lol/summoners/na/Example-NA1`.
2. For a file, download the [CSV template](opgg-import-template.csv). Keep the `discord_id` column as text in spreadsheet apps so long IDs retain every digit. Save as UTF-8 and attach the file to `!bulkopgg` in the bot DM. Files can have at most 100 rows and 64 KiB. Pasted input can have up to 4,000 characters.
3. Page through the private preview. **Ready** entries can be approved together. **Review Conflicts** explains skipped and rejected entries and opens a separate confirmation for each replacement. Verify consent before clicking **Apply Valid Entries**.
4. Read the applied, skipped, and rejected totals. Ownership and membership are rechecked at confirmation. Previews expire after five minutes of inactivity.

The missing-account tracker shows verified registered players, linked accounts, missing accounts, and completion percentage. **Private evidence on file** indicates guild-scoped onboarding evidence. Its contents remain private.

The staff activity feed receives individual approval, replacement, and removal events plus one summary per bulk apply. The existing audit records each changed association. An empty new URL in the audit represents a removal. This workflow uses the existing database and deployment configuration.

## Publish saved links

In the tracker DM, the green **Publish Saved OP.GG Links (X)** counts eligible players across all pages. It is disabled at zero. Review the private list, including skip reasons, then choose **Cancel** or **Confirm Publication**. Confirmation covers all preview pages. It rechecks staff access, Verified membership, registration, account ownership and the exact saved approval. Review the outcome by player. Refresh and open a new preview to retry failures.

The saved-link action requires no separate public consent record. A single valid profile from a staff-verified ticket qualifies when its saved rating review matches the current ticket revision and did not use a manual override. A Verified role alone or an unreviewed URL does not qualify. **No matching staff review** means the tracker could not establish that staff reviewed the current evidence.

If a self-service submission exists, the latest must be approved with a reviewer and review time. Pending or rejected submissions block publication even when a verified ticket exists. The player submission form is unchanged. Removed links, ownership conflicts and ambiguous accounts still require separate review. Confirmation publishes a clickable account link associated with the player. Ticket messages stay private.

### Isolated saved-link acceptance

1. Use a disposable guild and database. Register two test players through separate signup tickets. Submit one valid OP.GG account per ticket and complete the staff rating review and verification without using **Approve Public OP.GG** or the self-service panel. Include a role-only member with unreviewed evidence, pending and rejected submissions, a conflict and an already linked member.
2. Run `!missingopgg` as staff. Check the count and skip reasons in the DM. Open the green button and check only the two eligible URLs appear. Cancel and verify no changes.
3. Reopen and revoke the operator’s staff access before confirming. Expect denial. Restore access and open a fresh review. Have another staff member link one candidate with `!setopgg` before confirmation. Confirm twice. Expect one new publication and a skipped existing link, no duplicate approval and a refreshed tracker with the button disabled.
4. Check `!profile @Player`, `!opgg @Player` and an existing supported standings link after its normal refresh. Verify the activity summary, unchanged ratings, verification and history, and no private evidence in public output.

## Isolated Discord walkthrough

1. Prepare an isolated guild and disposable database with verified registered members, an unverified member, a departed test member, and a verified player with only private OP.GG evidence. Run `!missingopgg` and check the badge, counts, and pagination. The unverified and departed test members should be absent.
2. Select a missing player and click **Add OP.GG**. Submit a consented test profile and confirm the player disappears from the list. Check `!opgg @Player` and `!profile @Player`.
3. Run `!setopgg @Player <different-approved-profile-URL>`. Cancel the DM confirmation and check that the original persists. Repeat and confirm. Try the same account for a different player and verify rejection. Remove staff permissions before confirming a test replacement and verify rejection.
4. Run `!bulkopgg` with pasted rows, then attach the CSV to `!bulkopgg` in the bot DM. Mix ready entries, duplicate rows, invalid URLs, and replacement conflicts. Confirm no changes before applying, one summary after applying, and separate confirmation for replacements.
5. Start Captains Draft. Click an approved player's rank on desktop and mobile. Confirm an unlinked player's rank is plain text and a drafted player's link follows them to their team. Run `!removeopgg @Player`, confirm in DM, and refresh the draft to verify the rank becomes plain text. Compare ratings and verification roles before and after.
