"""Current-season leaderboard. Filters never write to season or title storage."""
import asyncio
from collections import defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
import logging
import math
import os
import re
from urllib.parse import urlsplit

import discord
from discord import ui

from database import SEASONAL_PLAYER, connect
from historical_identity_recovery import resolve
from player_relationships import Record, tournament_evidence
from profile_accounts import approved_profile_urls
import queue_ranks
from seasonal_title_storage import Changed

ROLES = ("Overall", "Top", "Jungle", "Mid", "ADC", "Support")
SORTS = ("PCL rating", "Win rate", "Wins", "Games")
MINIMUMS = (1, 5, 10, 20, 50)
PAGE = 10
NO_PINGS = discord.AllowedMentions.none()


@dataclass(frozen=True)
class Filters:
    board: str = "Overall"
    sort: str = "PCL rating"
    minimum: int = 5
    page: int = 1


@dataclass(frozen=True)
class Entry:
    uid: int
    name: str
    rating: int
    wins: int
    losses: int
    token: str | None = None
    role: str | None = None
    coins: int | None = None

    @property
    def games(self):
        return self.wins + self.losses

    @property
    def rate(self):
        return Fraction(self.wins, self.games or 1)

    def score(self, sort):
        return {"PCL rating": self.rating, "Win rate": self.rate,
                "Wins": self.wins, "Games": self.games}[sort]


def ranked(entries, filters):
    def key(row):
        return (-row.score(filters.sort), -row.games, -row.rating, row.uid)
    return sorted((row for row in entries if row.games >= filters.minimum), key=key)


def role_records(conn, role):
    """Resolve current results once per board, using the same identities as pair stats."""
    matches = conn.execute("""
        SELECT m.id, m.date_played, lower(m.winner), 'Current season', '',
               m.relationship_ids, m.relationship_roles, m.relationship_mode,
               m.blue_team, m.red_team, m.id, l.fingerprint, l.identities, l.provenance
        FROM matches m LEFT JOIN history_links l ON m.id = l.live_id
    """, ()).fetchall()
    evidence = (tournament_evidence(conn, None, live_only=True)
                if any(row[5] is None and row[7] is None for row in matches) else {})
    records = defaultdict(Record)
    for _, _, game, _, _ in resolve(matches, evidence):
        if game is None:
            continue
        for index, (uid, assigned) in enumerate(zip(game.ids, game.roles)):
            if assigned == role:
                records[uid].add((index < 5) == (game.winner == "blue"))
    return records


def captain_rows(scope, filters):
    from captain_standings import current
    with connect() as conn:
        records = current(conn)
        players = conn.execute(f"""
            SELECT p.discord_id, p.name,
                   CASE WHEN p.public_history THEN p.pcl_profile_key END
            FROM players p WHERE {SEASONAL_PLAYER}
        """, scope).fetchall()
    return ranked((Entry(uid, name, rec.rating, rec.wins, rec.losses, token, "Captains")
                   for uid, name, token in players if (rec := records.get(uid))), filters)


def read_rows(scope, filters):
    import captain_auction
    if not captain_auction.enabled():
        return _read_rows(scope, filters)
    from dataclasses import replace
    from coin_pools import public
    rows = _read_rows(scope, filters)
    with connect() as conn:
        coins = public(conn, scope[0])
    return [replace(row, coins=coins.get(row.uid, 0)) for row in rows]


def _read_rows(scope, filters):
    if filters.board == "Captains":
        return captain_rows(scope, filters)
    # Only identifiers from this closed set enter SQL. The staff query is separate.
    column = ("rating", "top_rating", "jungle_rating", "mid_rating",
              "adc_rating", "support_rating")[ROLES.index(filters.board)]
    overall = filters.board == "Overall"
    minimum = "AND p.wins + p.losses >= %s" if overall else ""
    with connect() as conn:
        rows = conn.execute(f"""
            SELECT p.discord_id, p.name, p.{column}, p.wins, p.losses,
                   CASE WHEN p.public_history THEN p.pcl_profile_key END
            FROM players p WHERE {SEASONAL_PLAYER} AND p.{column} IS NOT NULL
              {minimum}
        """, (*scope, filters.minimum) if overall else scope).fetchall()
        if not overall:
            records = role_records(conn, filters.board)
            return ranked((Entry(uid, name, rating, rec.wins, rec.losses, token, filters.board)
                           for uid, name, rating, _, _, token in rows
                           if (rec := records.get(uid))), filters)
    return ranked((Entry(*row) for row in rows), filters)


def profile_origin():
    if not any(os.getenv(k, "").lower() == "true" for k in ("WEBSITE_ENABLED", "RIOT_AUTO_RESULTS")):
        return ""
    origin = os.getenv("WEBSITE_PUBLIC_URL", "").rstrip("/")
    if len(origin) > 160 or not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", origin):
        return ""
    try:
        if urlsplit(origin).port == 0:
            return ""
    except ValueError:
        return ""
    return origin


def metric(board, value):
    return "Captain MMR" if board == "Captains" and value == "PCL rating" else value


def lookup(rows, uid, filters):
    for i, row in enumerate(rows):
        if row.uid != uid:
            continue
        info = f"**#{i+1} of {len(rows)}** · {filters.board} · {metric(filters.board, filters.sort)} · {filters.minimum}+ games"
        if not i:
            return info + "\nYou’re first on this board."
        gap = rows[i-1].score(filters.sort) - row.score(filters.sort)
        if not gap:
            return info + "\nTied on this metric with the player above you."
        if filters.sort == "Win rate":
            distance = f"{float(gap)*100:.2f} percentage points"
        else:
            distance = f"{gap} " + {"PCL rating": "rating points", "Wins": "wins", "Games": "games"}[filters.sort]
        return info + f"\n{distance} behind #{i}."
    if filters.board != "Overall":
        return f"Unranked here. Check Verified membership and the minimum of {filters.minimum} {filters.board} games this season."
    return f"Unranked here. Check Verified membership and the {filters.minimum}-game season minimum."


def lines_for(page, offset, labels):
    origin = profile_origin()
    lines = []
    for position, row in enumerate(page, offset+1):
        medal = ("🥇", "🥈", "🥉")[position-1] if position <= 3 else f"**{position}.**"
        name = re.sub(r"[\[\]<>@\\\r\n]", " ", row.name or "").strip()[:32] or "Player"
        name = discord.utils.escape_markdown(name)
        if origin and row.token and re.fullmatch(r"[0-9a-f]{32}", row.token):
            name = f"[{name}]({origin}/players/{row.token})"
        record = f"{row.wins}W {row.losses}L · {float(row.rate):.0%}"
        if row.role:
            record += f" · {row.games} {'game' if row.games == 1 else 'games'}"
        if row.coins is not None:
            record += f" · 🪙 {row.coins:,}"
        lines.append(f"{medal} **{name}** · **{row.rating}**{labels.get(row.uid, ' — N/A')} · {record}")
    return lines


async def page_content(visible, offset=0):
    """Use identical consent checks, rank sources and size limits on both boards."""
    ids = tuple(row.uid for row in visible)
    plain = lines_for(visible, offset, {})
    # Reserve space for profile links, headings, and UTF-16 emoji pairs.
    budget = max(0, 3500 - sum(len(line.encode("utf-16-le")) // 2 for line in plain))
    labels = await queue_ranks.labels(ids, approved_profile_urls, budget=budget)
    lines = lines_for(visible, offset, labels)
    # Keep Discord text below 4000 characters even with long encoded URLs.
    if sum(len(line.encode("utf-16-le")) // 2 for line in lines) > 3600:
        lines = lines_for(visible, offset, {uid: re.sub(r'\[([^]]+)\]\(.+\)', r'\1', s)
                                             for uid, s in labels.items()})
    content = "\n".join(lines) or "No eligible players. Try a lower minimum."
    return content


class Board(ui.LayoutView):
    def __init__(self, owner, scope, filters):
        super().__init__(timeout=300)
        self.owner, self.scope, self.filters = owner, scope, filters
        self.message = None
        self.lock = asyncio.Lock()

    def select(self, field, title, choices):
        current = getattr(self.filters, field)
        menu = ui.Select(options=[
            discord.SelectOption(label=f"{title} · {metric(self.filters.board, value)}", value=str(value), default=value == current)
            for value in choices
        ])

        async def select_value(interaction):
            value = menu.values[0]
            if field == "minimum":
                value = int(value)
            if value in choices:
                if field == "board" and value == "Captains":
                    await self.change(interaction, board=value, minimum=1, sort="PCL rating", page=1)
                else:
                    await self.change(interaction, **{field: value, "page": 1})
        menu.callback = select_value
        return ui.ActionRow(menu)

    def button(self, label, **kwargs):
        button = ui.Button(label=label, **kwargs)

        async def click(interaction):
            if label == "Find My Rank":
                return await self.find(interaction)
            await self.change(interaction, step={"Previous": -1, "Next": 1}.get(label, 0))
        button.callback = click
        return button

    async def render(self):
        rows = await asyncio.to_thread(read_rows, self.scope(), self.filters)
        pages = max(1, math.ceil(len(rows) / PAGE))
        f = self.filters = replace(self.filters, page=min(pages, max(1, self.filters.page)))
        offset = (f.page - 1) * PAGE
        visible = rows[offset:offset+PAGE]
        content = await page_content(visible, offset)
        title = f"## PCL Leaderboard\nCurrent season · {len(rows)} eligible players · Page {f.page} of {pages}"
        caption = "**Player · PCL rating · Solo/Duo (OP.GG) · Record · Win rate**"
        if f.board != "Overall":
            caption = (f"**Player · {f.board} rating · Solo/Duo (OP.GG) · Record · Win rate · Games**"
                       f"\n-# Only confirmed {f.board} games count toward the record and minimum.")
        if f.board == "Captains":
            caption = ("**Captain · Captain MMR · Solo/Duo (OP.GG) · Record · Win rate · Games**"
                       "\n-# Starts at 1,000 each season. Captain streaks only · ±30 to ±50. "
                       "Never used for matchmaking.")
            if not rows:
                content = "No qualifying captain results yet. Try a lower minimum."
        footer = "-# Only you can see your rank lookup."
        container = ui.Container(
            ui.TextDisplay(title),
            self.select("board", "Board", ROLES + ("Captains",)),
            self.select("sort", "Sort by", SORTS),
            self.select("minimum", "Minimum games", MINIMUMS),
            ui.Separator(), ui.TextDisplay(caption + "\n" + content), ui.Separator(),
            ui.ActionRow(self.button("Previous", disabled=f.page == 1),
                         self.button("Next", disabled=f.page == pages),
                         self.button("Find My Rank", style=discord.ButtonStyle.primary),
                         self.button("Refresh")),
            ui.TextDisplay(footer), accent_colour=0x19C6B2)
        self.add_item(container)
        return self

    async def find(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            rows = await asyncio.to_thread(read_rows, self.scope(), self.filters)
            result = lookup(rows, interaction.user.id, self.filters)
        except Exception:
            logging.exception("Leaderboard lookup unavailable")
            result = "Standings unavailable. Check membership and try again."
        await interaction.followup.send(result, ephemeral=True, allowed_mentions=NO_PINGS)

    async def change(self, interaction, step=0, **updates):
        if interaction.user.id != self.owner:
            return await interaction.response.send_message(
                "Use !leaderboard for your own controls.", ephemeral=True)
        await interaction.response.defer()
        async with self.lock:
            if self.is_finished():
                return await interaction.followup.send("Board changed. Use the latest controls.", ephemeral=True)
            filters = replace(self.filters, **updates) if updates else replace(
                self.filters, page=self.filters.page + step)
            try:
                new = await Board(self.owner, self.scope, filters).render()
                if self.is_finished():
                    return
                new.message = await interaction.edit_original_response(view=new, allowed_mentions=NO_PINGS)
                self.stop()
            except Exception:
                logging.exception("Leaderboard refresh unavailable")
                await interaction.followup.send("Standings unavailable. Try again shortly.", ephemeral=True)

    async def on_timeout(self):
        async with self.lock:
            if self.message:
                for item in self.walk_children():
                    if isinstance(item, (ui.Select, ui.Button)):
                        item.disabled = True
                try:
                    await self.message.edit(view=self, allowed_mentions=NO_PINGS)
                except discord.HTTPException:
                    pass


async def send(ctx, page, scope):
    try:
        board = await Board(ctx.author.id, scope, Filters(page=page)).render()
    except Changed:
        return await ctx.send("Standings paused until the PCL member list and Verified role are available.")
    except Exception:
        logging.exception("Leaderboard unavailable")
        return await ctx.send("Standings unavailable. Try again shortly.")
    board.message = await ctx.send(view=board, allowed_mentions=NO_PINGS)
