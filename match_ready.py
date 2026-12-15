"""Queue-side team comparison. Match history has a separate renderer."""
import discord

import pcl_ui
from voice_lobbies import FIELD as VOICE_FIELD


def player_label(player):
    if not player.get("test_player"):
        return f"<@{player['discord_id']}>"
    name = " ".join(player["name"].split()) or "Test player"
    return discord.utils.escape_markdown(name if len(name) <= 32 else name[:31] + "…")


def columns(embed, totals, blue, red):
    """Break both columns at the same role if linked ranks exceed a field."""
    rows = list(zip(blue, red, strict=True))
    start = 0
    while start < len(rows):
        end = len(rows)
        while end > start:
            pair = ["\n\n".join(row[i] for row in rows[start:end]) for i in range(2)]
            if all(len(value.encode("utf-16-le")) <= 2048 for value in pair):
                break
            end -= 1
        if end == start:
            raise ValueError("A team entry exceeds Discord's field limit.")
        if start:
            # Discord packs three consecutive inline fields onto a row.
            embed.add_field(name="\u200b", value="\u200b", inline=False)
        for side, total, value in zip(("🔵 BLUE TEAM", "🔴 RED TEAM"), totals, pair):
            heading = side if start else f"{side}\n{total:,} Rating"
            embed.add_field(name=heading, value=value, inline=True)
        start = end


async def edit(post, embed):
    """Keep the live voice status when a swap replaces the comparison."""
    mentions = discord.AllowedMentions.none()
    if post.flags.components_v2:
        # Existing V2 messages cannot return to native embeds. Keep the match ID.
        view = pcl_ui.layout(embed=embed)
        for component in pcl_ui.walk(pcl_ui.components(post)):
            text = component.get("content", "")
            if text.startswith("### " + VOICE_FIELD + "\n"):
                view.children[0].add_item(discord.ui.TextDisplay(text))
                break
        await post.edit(view=view, allowed_mentions=mentions)
        return
    if post.embeds:
        for field in post.embeds[0].fields:
            if field.name == VOICE_FIELD:
                embed = embed.copy()
                embed.add_field(name=VOICE_FIELD, value=field.value, inline=False)
                break
    await post.edit(embed=embed, view=None, allowed_mentions=mentions)


async def restore(post):
    """Keep native embeds intact and consolidate old split cards in place."""
    old_buttons = any(item.get("custom_id", "").startswith("pcl_match_result_")
                      for item in pcl_ui.walk(pcl_ui.components(post)))
    if not post.flags.components_v2:
        if old_buttons:
            await post.edit(view=None)
        return
    if not old_buttons and len(post.components) <= 1:
        return
    view = pcl_ui.result_controls(post)
    # Preserve the original tournament code and voice countdown verbatim.
    root = view.children[0]
    for box in view.children[1:]:
        view.remove_item(box)
        for child in list(box.children):
            box.remove_item(child)
            root.add_item(child)
    view.stop()
    await post.edit(view=view, allowed_mentions=discord.AllowedMentions.none())
