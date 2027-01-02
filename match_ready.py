"""Queue-side team comparison. Match history has a separate renderer."""
from urllib.parse import quote_plus, urlencode

import discord

import pcl_ui
from opgg_profiles import parse_profile
from voice_lobbies import FIELD as VOICE_FIELD


def team_link(side, team, profiles):
    """Build one regional Multi-Search in the same order as the displayed lanes."""
    regions = {}
    for player in team:
        if player.get("test_player"):
            continue
        url = profiles.get(player["discord_id"])
        profile = parse_profile(url) if url else None
        if not profile or not profile.name or "," in profile.name:
            continue  # Commas separate accounts, even after query decoding.
        # Multi-Search lists one SEA server for older PH, SG and TH profile links.
        region = "sea" if profile.region in {"ph", "sg", "th"} else profile.region
        riot_id = f"{profile.name}#{profile.tag}"
        regions.setdefault(region, {})[riot_id.lower()] = riot_id
    if not regions:
        return ""

    # Multi-Search accepts one server. Prefer NA on a tie and label partial teams.
    region = max(regions, key=lambda r: (len(regions[r]), r == "na"))
    ids = list(regions[region].values())
    base = f"https://op.gg/lol/multisearch/{region}?"
    while ids:
        url = base + urlencode({"summoners": ",".join(ids)})
        # Leave room for the other side, lobby details and the voice countdown.
        if len(url) <= 1024:
            label = f"{side} Multi-OP.GG"
            if len(ids) < len(team):
                label += f" ({len(ids)}/{len(team)})"
            if len(regions) > 1:
                label += f" {region.upper()}"
            return f"**[{label}]({url})**"
        ids.remove(max(ids, key=lambda name: len(quote_plus(name))))
    return ""


def add_team_links(embed, teams, profiles):
    links = [team_link(side, team, profiles) for side, team in zip(("🔵 Blue", "🔴 Red"), teams)]
    row = "　".join(filter(None, links))
    if row:
        embed.description = "\n".join(filter(None, (embed.description, row)))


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
            pair = ["\n".join(row[i] for row in rows[start:end]) for i in range(2)]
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


def _lineups(embed):
    """Compare the assignments independently of optional rank links and column breaks."""
    sides = {"🔵 BLUE TEAM": [], "🔴 RED TEAM": []}
    for field in embed.fields:
        side, _, total = field.name.partition("\n")
        if side in sides:
            if total:
                sides[side].append(total)
            sides[side].extend(line.split(" — ", 1)[0].removesuffix(" · Emergency Fill +20")
                               for line in field.value.splitlines())
    return sides


async def find_teams(channel, panel, expected):
    """A send can succeed even if the worker never receives Discord's message ID."""
    member = channel.guild.me
    access = channel.permissions_for(member)
    if not access.view_channel or not access.read_message_history:
        raise ValueError("Cannot verify the teams post")
    found = None
    async for post in channel.history(limit=None, after=discord.Object(id=panel)):
        if (post.id <= panel or post.author.id != member.id or getattr(post, "webhook_id", None)
                or not post.embeds or post.embeds[0].title != expected.title):
            continue
        if found or _lineups(post.embeds[0]) != _lineups(expected):
            raise ValueError("Conflicting teams posts for the same game")
        found = post
    return found
