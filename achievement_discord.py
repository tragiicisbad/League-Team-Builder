"""Player-facing collections. Reuses AnalyticsView ownership, expiry and stale controls."""

import asyncio
from collections import Counter
import logging
import json

import discord
from discord.ext import commands

import achievement_storage as store
from achievement_catalog import CATALOG, ICONS, RARITIES, titles
import database
from player_analytics import NO_MENTIONS

TAB = "Achievements"
PAGE = 6
CATEGORIES = (
    "Collection",
    "All",
    "Closest",
    "Rarest",
    *dict.fromkeys(a.category for a in CATALOG.values()),
    "Competitive Progression",
    "Titles",
)
FILTERS = ("Any", "Unlocked", "Locked", "In progress", "Seasonal", "Permanent", *RARITIES)
COLORS = (0xBEC7D0, 0x39BE79, 0x379EE4, 0x9954D8, 0xF39132, 0xDC4343)
BOARD = ("Total", "Completion", "Legendary & Mythic", "Titles collected", "This season")
PREFERENCES = {"All": 0, "Rare+": 2, "Epic+": 3, "Legendary+": 4, "Disabled": 6}


def members(guild):
    if not guild or guild.id != database.membership_guild_id() or not getattr(guild, "chunked", True):
        return {}
    return {
        m.id: m
        for m in getattr(guild, "members", ())
        if not m.bot and any(r.name == "Verified" for r in m.roles)
    }


def completion(unlocks):
    earned = len(set(unlocks) & CATALOG.keys())
    total = sum(not a.secret or a.id in unlocks for a in CATALOG.values())
    return earned, total, 100 * earned / total


def bar(done, total):
    fill = min(10, done * 10 // total)
    return "█" * fill + "░" * (10 - fill)


def badge(title):
    return f"{ICONS[titles[title]]} {title}" if title in titles else ""


def profile_text(uid, guild):
    if uid not in members(guild):
        return None
    try:
        with database.connect() as db:
            if not store.eligible(db, guild.id, [uid]):
                return None
            row = db.execute(
                "SELECT collection->'unlocked',equipped FROM ach_profiles WHERE uid=%s", (uid,)
            ).fetchone()
        unlocked, title = row or ({}, None)
        done, total, pct = completion(unlocked or {})
        return f"{done}/{total} · {pct:.1f}%" + (f"\n{badge(title)}" if title else "")
    except Exception as exc:
        logging.warning("Cosmetic profile unavailable (%s)", type(exc).__name__)


def read(guild_id, ids, uid, change=None, actor=None):
    with database.connect() as db:
        allowed = store.eligible(db, guild_id, ids)
        if uid not in allowed:
            raise store.Changed("A registered, active Verified player is required.")
        if change:
            if actor != uid:
                raise store.Changed("Only the owner can change their collection.")
            db.execute("INSERT INTO ach_profiles(uid) VALUES(%s) ON CONFLICT DO NOTHING", (uid,))
            data = db.execute(
                "SELECT collection FROM ach_profiles WHERE uid=%s FOR UPDATE", (uid,)
            ).fetchone()[0]
            action, value = change
            if action == "equip" and (value is None or value in store.ownership(data)):
                db.execute("UPDATE ach_profiles SET equipped=%s WHERE uid=%s", (value, uid))
            elif action == "notice" and value in PREFERENCES.values():
                db.execute("UPDATE ach_profiles SET threshold=%s WHERE uid=%s", (value, uid))
            elif action == "public" and isinstance(value, bool):
                db.execute("UPDATE ach_profiles SET announce=%s WHERE uid=%s", (value, uid))
            else:
                raise store.Changed("That reward is unavailable.")
        data, title, threshold, public = store.profiles(db, [uid]).get(uid, ({}, None, 0, False))
        roster = {i: {} for i in allowed}
        roster.update(
            (i, awards or {})
            for i, awards in db.execute(
                "SELECT uid,collection->'unlocked' FROM ach_profiles WHERE uid=ANY(%s::bigint[])",
                (list(allowed),),
            )
        )
    return data, title, threshold, public, roster


def options(view, label, entries, selected, callback):
    menu = discord.ui.Select(
        placeholder=label,
        options=[
            discord.SelectOption(label=text[:100], value=str(i), default=value == selected)
            for i, (text, value) in enumerate(entries)
        ],
    )
    view.bind(menu, lambda: callback(entries[int(menu.values[0])][1]))


def rows_for(data, category, mode, rates):
    earned, progress = data.get("unlocked", {}), data.get("progress", {})
    items, seen = [], set()
    for a in CATALOG.values():
        owned = a.id in earned
        if a.secret and not owned:
            continue
        if category == "Titles":
            if not owned or not a.title or a.title in seen:
                continue
        elif category == "Closest":
            if owned:
                continue
        elif category == "Rarest":
            if not owned:
                continue
        elif category not in ("All", a.category):
            continue
        rarity = titles[a.title] if category == "Titles" else a.rarity
        if mode in RARITIES and mode != RARITIES[rarity]:
            continue
        if mode == "Unlocked" and not owned or mode == "Locked" and owned:
            continue
        if mode == "Seasonal" and not a.seasonal or mode == "Permanent" and a.seasonal:
            continue
        if mode == "In progress" and (owned or not progress.get(a.id)):
            continue
        seen.add(a.title)
        items.append(a)
    if category == "Closest":
        items.sort(key=lambda a: (-progress.get(a.id, 0) / a.goal, a.goal, a.id))
    if category == "Rarest":
        items.sort(key=lambda a: (rates[a.id], -a.rarity, a.id))
    return items


def rank_board(roster, mode):
    def metric(earned):
        if mode == "Completion":
            return completion(earned)[2]
        if mode == "Legendary & Mythic":
            return sum(CATALOG[k].rarity >= 4 for k in earned if k in CATALOG)
        if mode == "Titles collected":
            return len(store.ownership({"unlocked": earned}))
        if mode == "This season":
            return sum("current" in v for v in earned.values())
        return completion(earned)[0]

    return sorted(((uid, metric(awards)) for uid, awards in roster.items()), key=lambda r: (-r[1], r[0]))


def render(view, name, result, active):
    from relationship_discord import safe

    data, title, threshold, public, roster = result
    earned, progress = data.get("unlocked", {}), data.get("progress", {})
    owner = view.actor_id == view.member.id
    category = getattr(view, "category", "Collection")
    mode = getattr(view, "sample", "Any")
    rates = Counter(k for records in roster.values() for k in records)
    embed = discord.Embed(title=f"🏆 {name} · {category}", color=0x20B7AC)

    def move(category, sample="Any", detail=None):
        view.category, view.sample, view.detail, view.page = category, sample, detail, 0

    def change(action, value):
        view.pending = (action, value)

    def paginate(items):
        pages = max(1, (len(items) + PAGE - 1) // PAGE)
        view.page = min(view.page, pages - 1)
        start = view.page * PAGE
        embed.set_footer(text=f"{len(items)} entries · Page {view.page + 1}/{pages}")
        if pages > 1:
            view.button("Previous", lambda: setattr(view, "page", view.page - 1), disabled=not view.page)
            view.button("Next", lambda: setattr(view, "page", view.page + 1), disabled=view.page + 1 == pages)
        return items[start : start + PAGE]

    if category == "Board":
        embed.title = "🏆 PCL Achievement Leaderboard"
        metric = mode if mode in BOARD else BOARD[0]
        options(view, "Sort by", [(x, x) for x in BOARD], metric, lambda x: move(category, x))
        players = paginate(rank_board(roster, metric))
        embed.description = "\n".join(
            f"**#{i}** {safe(active[uid].display_name)} · "
            + (f"{value:.1f}%" if metric == "Completion" else str(value))
            for i, (uid, value) in enumerate(players, view.page * PAGE + 1)
        )
        return embed

    if category == "Settings":
        label = next(k for k, v in PREFERENCES.items() if v == threshold)
        embed.description = f"Direct messages · {label}\nPublic firsts · {'Allowed' if public else 'Off'}"
        options(
            view,
            "Notification threshold",
            list(PREFERENCES.items()),
            threshold,
            lambda x: change("notice", x),
        )
        view.button(
            "Disable public firsts" if public else "Allow public firsts", lambda: change("public", not public)
        )
        return embed

    options(view, "Collection section", [(x, x) for x in CATEGORIES], category, move)
    if category == "Collection":
        done, total, pct = completion(earned)
        embed.description = f"**{done}/{total} unlocked · {pct:.1f}%**\n{bar(done, total)}"
        for i, rarity in enumerate(RARITIES):
            group = [a for a in CATALOG.values() if a.rarity == i and (not a.secret or a.id in earned)]
            embed.add_field(
                name=f"{ICONS[i]} {rarity}", value=f"{sum(a.id in earned for a in group)}/{len(group)}"
            )
        embed.add_field(
            name="❓ Discoveries", value=str(sum(a.secret and a.id in earned for a in CATALOG.values()))
        )
        embed.add_field(name=f"🏷️ {len(store.ownership(data))} titles", value=badge(title) or "None equipped")
        recent = sorted(
            (k for k in earned if k in CATALOG), key=lambda k: data["awarded"][k][0], reverse=True
        )
        embed.add_field(
            name="Recent additions",
            value=" · ".join(CATALOG[k].name for k in recent[:3]) or "Play a PCL 5v5.",
            inline=False,
        )
        close = rows_for(data, "Closest", "Any", rates)
        embed.add_field(
            name="Within reach",
            value="\n".join(f"{a.name} · {progress.get(a.id, 0)}/{a.goal}" for a in close[:3])
            or "All visible goals complete.",
            inline=False,
        )
        embed.set_footer(text="Undiscovered secrets are outside the total. Seasonal repeats count once.")
        return embed
    if category == "Competitive Progression":
        embed.description = (
            "Rating awards await a reliable history of earned changes. Placement edits grant no credit."
        )
        return embed
    if view.detail:
        a = CATALOG[view.detail]
        owned = a.id in earned
        if a.secret and not owned:
            view.detail = None
            return embed
        embed.title, embed.color = f"{ICONS[a.rarity]} {a.name}", COLORS[a.rarity]
        value = a.goal if owned else progress.get(a.id, 0)
        requirement = (
            a.description
            if not a.secret
            else "Secret discovered · Requirements available privately to the owner."
        )
        embed.description = (
            f"{RARITIES[a.rarity]} · {'Seasonal' if a.seasonal else 'Permanent'}\n"
            f"{requirement}\n{bar(value, a.goal)} {value}/{a.goal}"
        )
        if owner and owned and a.secret:
            reveal = discord.ui.Button(label="Private details")

            async def show_secret(interaction):
                async with view.lock:
                    if (
                        interaction.user.id != view.actor_id
                        or view.is_finished()
                        or reveal not in view.children
                    ):
                        return await interaction.response.send_message("Unavailable.", ephemeral=True)
                    await interaction.response.defer(ephemeral=True)
                    live = members(view.member.guild)
                    try:
                        fresh = await asyncio.to_thread(read, view.member.guild.id, list(live), view.actor_id)
                        visible = a.id in fresh[0].get("unlocked", {})
                    except Exception:
                        visible = False
                    await interaction.followup.send(
                        a.description if visible else "Unavailable.", ephemeral=True
                    )

            reveal.callback = show_secret
            view.add_item(reveal)
        embed.add_field(name="Server unlock rate", value=f"{100 * rates[a.id] / len(roster):.1f}%")
        if owned:
            date, retro = data["awarded"][a.id]
            status = "Earned from verified historical records." if retro else f"Awarded {date[:10]} UTC"
            if a.seasonal:
                labels = list(earned[a.id])
                status += "\n" + ", ".join(
                    "Current" if x == "current" else safe(json.loads(x)[0]) for x in labels[:8]
                )
                status += f" · {len(labels)} seasons · Current {progress.get(a.id, 0)}/{a.goal}"
            embed.add_field(name="Unlocked", value=status)
        else:
            embed.add_field(name="Locked", value=f"{a.goal - value} remaining")
        if a.title:
            embed.add_field(
                name="Title reward",
                value=badge(a.title) + (" · Owned" if a.title in store.ownership(data) else ""),
            )
            if owner and owned:
                view.button("Equip Title", lambda: change("equip", a.title), disabled=title == a.title)
        view.button("Back", lambda: setattr(view, "detail", None))
        return embed

    options(view, "Filter", [(x, x) for x in FILTERS], mode, lambda x: move(category, x))
    if category == "Titles":
        embed.description = "Equipped · " + (badge(title) or "None")
        if owner and title:
            view.button("Unequip", lambda: change("equip", None))
    items = paginate(rows_for(data, category, mode, rates))
    if not items:
        embed.description = (
            "❓ No discoveries yet." if category == "Secrets" else "No entries here. Try another filter."
        )
        return embed
    for a in items:
        if category == "Titles":
            embed.add_field(
                name=badge(a.title),
                value=f"From {a.name}" + (" · Equipped" if a.title == title else ""),
                inline=False,
            )
        else:
            label = "✓ Unlocked" if a.id in earned else f"{progress.get(a.id, 0)}/{a.goal}"
            embed.add_field(
                name=f"{ICONS[a.rarity]} {a.name} · {label}",
                value="Secret discovered" if a.secret else a.description,
                inline=False,
            )
    options(
        view,
        "View requirements & rewards",
        [(a.title if category == "Titles" else a.name, a.id) for a in items],
        None,
        lambda x: setattr(view, "detail", x),
    )
    return embed


async def collection(view):
    from relationship_discord import safe

    view.navigation()
    guild = view.member.guild
    if not getattr(guild, "chunked", True):
        return discord.Embed(
            title="Member list incomplete", description="Retry when the PCL member list is ready."
        )
    active = members(guild)
    uid = view.member.id
    change, view.pending = getattr(view, "pending", None), None
    if uid not in active:
        return discord.Embed(
            title="Player unavailable", description="Verified server membership is required."
        )
    try:
        result = await asyncio.to_thread(read, guild.id, list(active), uid, change, view.actor_id)
        if change and change[0] == "equip":
            view.category, view.detail, view.sample = "Titles", None, "Any"
        return render(view, safe(active[uid].display_name), result, active)
    except store.Changed as exc:
        return discord.Embed(title="Collection unavailable", description=str(exc))
    except Exception as exc:
        logging.warning("Achievement lookup failed (%s)", type(exc).__name__)
        return discord.Embed(title="Collection unavailable", description="Try again shortly.")


def register(bot):
    from relationship_discord import PlayerView, resolve_member

    def command(name, category, aliases=(), target=False):
        @bot.command(name=name, aliases=list(aliases))
        @commands.guild_only()
        async def show(ctx, *args):
            if len(args) > int(target):
                return await ctx.send(f"Use !{name}" + (" [@player]" if target else ""))
            member = await resolve_member(ctx, args[0]) if args else ctx.author
            if not member:
                return await ctx.send("Choose a current server member.")
            view = PlayerView(ctx.author.id, member)
            view.tab, view.category = TAB, category
            if name == "unequiptitle":
                view.pending = ("equip", None)
            embed = await collection(view)
            destination = ctx.author if category == "Settings" else ctx
            try:
                view.message = await destination.send(
                    embed=embed, view=view if view.children else None, allowed_mentions=NO_MENTIONS
                )
            except discord.Forbidden:
                await ctx.send("Enable direct messages and try again.")

    command("achievements", "Collection", ("ach",), True)
    command("achievementsprogress", "Closest", ("progress",))
    command("titles", "Titles", ("title",), True)
    command("equiptitle", "Titles")
    command("unequiptitle", "Titles")
    command("achievementboard", "Board", ("achboard",))
    command("rarest", "Rarest")
    command("achievementsettings", "Settings")
