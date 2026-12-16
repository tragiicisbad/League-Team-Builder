"""Match-history-only presentation. The queue snapshot stores serializable cards."""
import discord
from discord import ui

import pcl_ui


def roster(team, role_emoji, role_name, changes, *, mayram):
    lines = []
    for player in team:
        uid = int(player["discord_id"])
        name = " ".join((player.get("name") or "").split())
        name = discord.utils.escape_mentions(discord.utils.escape_markdown(name[:48])) or f"<@{uid}>"
        role = player.get("assigned_role")
        prefix = f"{role_emoji(role)} **{role_name(role)}** · " if role else ""
        line = prefix + name
        if uid in changes:
            rating, delta = changes[uid]
            line += f"  **{rating:,}**  `{delta:+,}`" if rating is not None else f"  `{delta:+,}`"
        elif mayram and player.get("rating") is not None:
            line += f"  **{player['rating']:,}**"
        lines.append(line)
    return "\n".join(lines)


def build(match, queue, blue, red, role_emoji, role_name, *, mayram=False, testing=False,
          winner=None, actor=None, changes=None):
    """Keep the generation ID and original time, including on retries and rollback."""
    timestamp = int(discord.utils.snowflake_time(int(match)).timestamp())
    mode = f"{queue} · Test" if testing else queue
    card = discord.Embed(title="🏆 PCL | Match Result", colour=pcl_ui.TEAL,
                         description=f"Match #{match} • {mode} • <t:{timestamp}:f>")
    if blue and blue[0].get("series_label") and not winner:
        card.description += "\n" + blue[0]["series_label"]
    for side, icon, team in (("blue", "🔵", blue), ("red", "🔴", red)):
        heading = f"{icon} {side.title()} Team"
        if winner == side:
            heading += " · Victory"
        card.add_field(name=heading, inline=False,
                       value=roster(team, role_emoji, role_name, {} if testing else changes or {}, mayram=mayram))
    if winner:
        credit = f"Recorded by <@{actor}>" if actor else "Recorded automatically"
        if not actor and (testing or mayram):
            credit = "Recorder unavailable"
        if testing:
            credit += " • Test match, no ratings changed"
        elif mayram:
            credit += " • Mayrams ratings only"
        card.set_footer(text=credit)
    return card


def completed(message, marker):
    """A nested, non-visible identifier protects finalized results against stale repairs."""
    credit, _ = pcl_ui.identity(marker + " completed")
    return any(c["type"] == 10 and c.get("id") == credit for c in pcl_ui.walk(pcl_ui.components(message)))


def payload(embed, controller, *, marker, edit, series=None):
    """One container with nested persistent controls. Also accepts legacy pending results."""
    root, header = pcl_ui.identity(marker)
    view = ui.LayoutView(timeout=None)
    box = ui.Container(accent_colour=pcl_ui.TEAL, id=root)
    view.add_item(box)
    box.add_item(ui.TextDisplay(f"## {embed.title}\n{embed.description or ''}".rstrip(), id=header))
    reserve = 0
    if series:
        import rematch_discord
        text = rematch_discord.summary(series)
        reserve = len(text)
    for index, field in enumerate(embed.fields):
        section = f"### {field.name}\n{field.value}"
        # Never let optional promotion or waitlist notes crowd out either team or credit.
        if index >= 2 and view.content_length() + len(section) + len(embed.footer.text or "") > 3950 - reserve:
            continue
        if index < 2:
            box.add_item(ui.Separator())
        box.add_item(ui.TextDisplay(section))
    if controller:
        box.add_item(ui.Separator())
        for row in pcl_ui.rows(controller):
            box.add_item(row)
    elif embed.footer.text and embed.footer.text != marker:
        box.add_item(ui.Separator())
        credit, _ = pcl_ui.identity(marker + " completed")
        box.add_item(ui.TextDisplay(f"-# {embed.footer.text}", id=credit))
    if series:
        box.add_item(ui.Separator())
        box.add_item(ui.TextDisplay(text))
        if series["state"] == "offer":
            box.add_item(ui.ActionRow(*(rematch_discord.Choice(series["token"], yes) for yes in (True,False))))
    view.stop()  # MatchResultView owns dispatch across edits and restarts.
    result = dict(view=view, allowed_mentions=pcl_ui.NONE)
    if edit:
        result.update(content=None, embed=None)
    return result
