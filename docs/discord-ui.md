# PCL interactive Discord design standard

Use this pattern for new management surfaces. The [staff dashboard](staff-dashboard.md) is the first implementation. See the [bot-wide inventory, migration and acceptance checklist](ui-modernization.md).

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

## Shared composition

Use pcl_ui.card for sends and pass edit=True on full replacements. Domain builders may still produce Embed objects internally. Only the rendered LayoutView goes on the wire. Use teal for general panels, blue and red for teams, green for success and amber for waiting. Preserve rank colors, lane emojis and textual labels. Use progress and relative for capacity and deadlines. Put the primary row near the header or map a field to a contextual accessory with field_actions. Page long lists at the source with Pager rather than cutting evidence or confirmation text.

Temporary controllers inherit pcl_ui.View. They serialize the layout while retaining the original authorization, selection state, expiry and callbacks. Persistent controllers must be registered once on the running loop. Stopped presentation trees prevent duplicate per-message listeners. Test the registered handler with the serialized nested ID, including after edits.

Use marked with author and channel checks for managed messages. It accepts legacy footer markers and deterministic container/header IDs. These IDs identify the post format, never authorize a user. Use current to ignore Discord-generated IDs in content comparisons. Use text for nested transcript capture. Never replace a converted message with content or an embed alone.
