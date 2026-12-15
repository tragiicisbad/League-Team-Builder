"""PCL public title boards, profile integration and requester-bound controls."""

import pcl_ui
import asyncio
from collections import Counter
import logging

import discord
from discord.ext import commands
import psycopg
import database
from player_analytics import AnalyticsView, NO_MENTIONS, display
from seasonal_titles import TITLES
import seasonal_title_storage as store

TAB = "Seasonal Titles"
GOLD = 0xE9B949


def members(guild):
    if (
        not guild
        or guild.id != (database.membership_guild_id() or 1515283503657259108)
        or not getattr(guild, "chunked", False)
        or getattr(guild, "unavailable", False)
    ):
        raise store.Changed("PCL member list unavailable")
    if not any(r.name == "Verified" for r in guild.roles):
        raise store.Changed("Verified role unavailable")
    return [m.id for m in guild.members if not m.bot and any(r.name == "Verified" for r in m.roles)]


def scope(guild):
    try:
        return members(guild)
    except (store.Changed, AttributeError):
        return None


async def boards(guild, save=True, *, refresh=False):
    return await asyncio.to_thread(store.read, guild.id, members(guild), save, refresh=refresh)


def label(b):
    return display(b["name"], 55) + (f" · {display(b['archived'], 20)}" if b["archived"] else "")


def holder(a):
    return (f"<@{a['uid']}> — " if a["uid"] else "") + a["text"]


def board_embed(board, ceremony=False):
    final = bool(board["archived"])
    title = (
        "🏆 Prim Customs League | Final Results"
        if ceremony
        else "🏛️ PCL | Hall of Fame"
        if final
        else "🏆 PCL | Seasonal Titles"
    )
    unit = "player appearances" if board.get("version", 1) >= 2 else "eligible games"
    e = discord.Embed(
        title=title,
        color=GOLD,
        description=f"**{label(board)}**\n{board['games']} {unit} · {board['participants']} eligible players",
    )
    if not final and not ceremony:
        from season_management import countdown
        e.description += "\n" + countdown(board.get("schedule", {}))
    for k, (name, _, _) in TITLES.items():
        e.add_field(name=name, value=holder(board["awards"][k]), inline=False)
    e.set_footer(
        text="Congratulations to this season’s holders • Recorded in the PCL Hall of Fame"
        if ceremony
        else "Final standings • Win rates require 20 games"
        if final
        else "Provisional • Win rates require 20 games • Holders may change until rollover"
    )
    return e


def owned(b, uid):
    return [(k, b["awards"][k]["text"]) for k in TITLES if b["awards"][k]["uid"] == uid]


async def profile_text(uid, guild):
    try:
        live, *past = await boards(guild)
    except (AttributeError, store.Changed, psycopg.Error, RuntimeError) as exc:
        logging.getLogger(__name__).warning("Seasonal overview unavailable (%s)", type(exc).__name__)
        return ""
    # Compact header. The paginated record retains every result and archive timestamp.
    past_lines = [f"{display(b['name'], 36)} — {TITLES[k][0]} · {v}" for b in past for k, v in owned(b, uid)]
    current = [f"{TITLES[k][0]} · {v}" for k, v in owned(live, uid)]
    lines = past_lines[:1 if current else 2]
    if current:
        lines.append(f"Provisional · {display(live['name'], 36)} — {current[0]}")
    return "\n".join(lines)


def pagination(view, rows, e):
    pages = max(1, (len(rows) + 7) // 8)
    view.page = min(max(0, view.page), pages - 1)
    if pages > 1:
        view.button("Previous", lambda: setattr(view, "page", view.page - 1), disabled=not view.page)
        view.button("Next", lambda: setattr(view, "page", view.page + 1), disabled=view.page == pages - 1)
    e.set_footer(text=f"Page {view.page + 1} / {pages}")
    return rows[view.page * 8 : view.page * 8 + 8]


def menu(view, text, options, callback):
    control = discord.ui.Select(
        placeholder=text,
        options=[discord.SelectOption(label=name[:100], value=str(i)) for i, (name, _) in enumerate(options)],
    )
    view.bind(control, lambda: callback(options[int(control.values[0])][1]))


def seasons(view, data, change, all_option=False):
    start = min(getattr(view, "titles_offset", 0), max(0, (len(data) - 1) // 22 * 22))
    options = [("Every season", None)] if all_option else []
    if start:
        options.append(("‹ Newer", start - 22))
    options.extend((label(b), b["id"]) for b in data[start : start + 22])
    if start + 22 < len(data):
        options.append(("Older ›", start + 22))

    def select(value):
        if isinstance(value, int):
            view.titles_offset = value
        else:
            change(value)

    if options:
        menu(view, "Select season", options, select)


def record(view, data, uid, name):
    view.navigation()

    def select(sid):
        view.title_scope = sid
        view.page = 0

    seasons(view, data, select, True)
    history = [(b, k, v) for b in data[1:] for k, v in owned(b, uid)]
    counts = Counter(k for _, k, _ in history)
    repeats = " · ".join(f"{TITLES[k][0]} ×{n}" for k, n in counts.items() if n > 1)
    description = f"{len(history)} finalized titles · {len(set(b['id'] for b, _, _ in history))} seasons"
    if repeats:
        description += "\nRepeat wins · " + repeats
    e = discord.Embed(title=f"🏅 {display(name, 70)} | Seasonal Titles", description=description, color=GOLD)
    scope = getattr(view, "title_scope", None)
    rows = [(data[0], k, v) for k, v in owned(data[0], uid)] + history
    rows = [row for row in rows if not scope or row[0]["id"] == scope]
    if not rows:
        e.description += "\nNo titles in this selection."
    for b, k, v in pagination(view, rows, e):
        e.add_field(
            name=label(b) if b["archived"] else "Current season · Provisional",
            value=f"{TITLES[k][0]} — {v}",
            inline=False,
        )
    return e


async def collection(view):
    try:
        return record(view, await boards(view.member.guild), view.member.id, view.member.display_name)
    except (store.Changed, psycopg.Error):
        view.navigation()
        return discord.Embed(
            title="Seasonal records temporarily unavailable",
            description="Try again after the member list and standings are ready.",
        )


class BoardView(AnalyticsView):
    def __init__(self, ctx, mode, target=None):
        super().__init__(ctx.author.id, records=[])
        self.guild = ctx.guild
        self.mode = mode
        self.target = target

    def move(self, mode):
        self.mode, self.page = mode, 0
        self.title_scope = None

    async def update(self, i):
        await i.response.defer()
        await i.edit_original_response(**pcl_ui.card(embed=await self.show(),
            view=self,
            allowed_mentions=NO_MENTIONS,
            edit=True))

    async def show(self):
        try:
            data = await boards(self.guild)
        except (psycopg.Error, store.Changed):
            return discord.Embed(
                title="Seasonal records temporarily unavailable",
                description="Try again after the PCL member list and database are ready.",
            )
        return self.draw(data)

    def draw(self, data):
        self.navigation()
        if self.target:
            return record(self, data, self.target.id, self.target.display_name)
        live, *past = data
        for name, key in (
            ("Current Season", "live"),
            ("Previous Seasons", "past"),
            ("Hall of Fame", "hall"),
            ("Title Requirements", "rules"),
        ):
            self.button(name, lambda key=key: self.move(key))
        self.button("Refresh", lambda: None)
        seasons(self, past, self.move)
        menu(self, "Select title", [(v[0], k) for k, v in TITLES.items()], self.move)
        self.button("All-Time Winners", lambda: self.move("all"))
        if self.mode == "live":
            return board_embed(live)
        if self.mode == "rules":
            e = discord.Embed(
                title="🏆 Title Requirements",
                color=GOLD,
                description="Eligible PCL games only • One holder per title",
            )
            for name, rule, _ in TITLES.values():
                e.add_field(name=name, value=rule, inline=False)
            return e
        if not past:
            return discord.Embed(
                title="🏛️ PCL | Hall of Fame", description="No finalized seasons yet.", color=GOLD
            )
        if self.mode == "all" or self.mode in TITLES:
            k = self.mode
            title = "All-Time Winners" if k == "all" else TITLES[k][0]
            e = discord.Embed(title="🏛️ " + title, color=GOLD)
            counts = Counter(
                a["uid"] for b in past for cat, a in b["awards"].items() if a["uid"] and k in ("all", cat)
            )
            ranked = sorted(counts, key=lambda uid: (-counts[uid], uid))
            if k == "all":
                rows = [f"{i}. <@{uid}> · {counts[uid]} finalized" for i, uid in enumerate(ranked, 1)]
            else:
                rows = [f"{label(b)} — {holder(b['awards'][k])}" for b in past]
                if ranked:
                    best = counts[ranked[0]]
                    leaders = [u for u in ranked if counts[u] == best]
                    e.add_field(
                        name=f"Most victories · {best}",
                        value=" ".join(f"<@{u}>" for u in leaders[:20]) + (" …" if len(leaders) > 20 else ""),
                    )
            e.description = "\n".join(pagination(self, rows, e)) or "No recorded winners."
            if ranked[self.page * 8 : self.page * 8 + 8]:
                menu(
                    self,
                    "Player record",
                    [
                        (str(u) if not (m := self.guild.get_member(u)) else display(m.display_name, 60), u)
                        for u in ranked[self.page * 8 : self.page * 8 + 8]
                    ],
                    lambda uid: self.move(("record", uid)),
                )
            return e
        if isinstance(self.mode, tuple):
            uid = self.mode[1]
            m = self.guild.get_member(uid)
            e = record(self, data, uid, m.display_name if m else str(uid))
            self.button("All-Time Winners", lambda: self.move("all"))
            return e
        idx = next((j for j, b in enumerate(past) if b["id"] == self.mode), 0)
        self.button("Previous Season", lambda: self.move(past[idx + 1]["id"]), disabled=idx + 1 >= len(past))
        self.button("Next Season", lambda: self.move(past[idx - 1]["id"]), disabled=idx == 0)
        return board_embed(past[idx])


def register(bot, open_card=None):
    @bot.command(name="titles", aliases=["title"])
    @commands.guild_only()
    async def titles(ctx, member: discord.Member = None):
        if member:
            if open_card and await open_card(ctx, member, TAB):
                return
            # Historical title holders without a current profile still get an integrated record.
            from profile_card import ProfileCard
            view = ProfileCard(ctx.author.id, member)
            view.switch(TAB)
            await view.refresh()
            view.message = await ctx.send(view=view, allowed_mentions=NO_MENTIONS)
            return
        view = BoardView(ctx, "live")
        view.message = await ctx.send(**pcl_ui.card(embed=await view.show(),
            view=view,
            allowed_mentions=NO_MENTIONS))

    @bot.command(name="halloffame", aliases=["hof"])
    @commands.guild_only()
    async def halloffame(ctx):
        view = BoardView(ctx, "hall")
        view.message = await ctx.send(**pcl_ui.card(embed=await view.show(),
            view=view,
            allowed_mentions=NO_MENTIONS))

    import seasonal_title_admin

    seasonal_title_admin.register(bot)
