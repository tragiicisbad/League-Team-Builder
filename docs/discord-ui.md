# PCL interactive Discord design standard

Use this pattern for new management surfaces. The [staff dashboard](staff-dashboard.md) is the first implementation. Existing game, ticket, account and player features keep their own interfaces.

## One purpose per surface

- Start with a native Components V2 LayoutView and a single teal Container (PCL #27B6A9). Use one short heading and one status line. Make status legible without relying on color.
- Put actionable exceptions first. Hide empty alerts. Count cases once and explain the scope privately. Reserve red for confirmed failures or the configured threshold.
- Pair a short TextDisplay with a Section accessory for the next action. Use one line of primary counts and at most one supporting line. Put secondary operations in a named select inside the container. Separate groups with whitespace or a Separator.
- Keep rows inside the container. Group related actions, keep labels short and test at phone width. Use native member pickers, bounded lists and progressive disclosure. Put long reports and technical identifiers behind private navigation.
- Use relative Discord timestamps once. Distinguish unavailable data from measured zero. Suppress mentions and do not include private evidence in shared summaries.

## Interaction contract

Acknowledge before network or database work. A modal is itself an initial response. Give each staff member an independent private session with Back, Home and Close. Recheck live membership, feature permissions, destination and target identity before committing a change. Preserve existing confirmations, claimant restrictions and authoritative services.

Keep stable public control IDs separate from session-specific IDs. Register on the running event loop. Validate real nested dispatch after message edits and reconnects. Compare semantic content, ignoring clock-only changes and automatically assigned component IDs. Verify bot ownership before editing. Use inert V2 content for redaction.

Check the [Discord component reference](https://docs.discord.com/developers/components/reference) and exercise the pinned library's wire format. Budget for every nested element, including accessories. Keep each message within 40 components and 4,000 display characters. Test both empty and maximum states, long names, stale sessions and the upgrade path. Never assume a V2 message can be changed back to a legacy embed.
