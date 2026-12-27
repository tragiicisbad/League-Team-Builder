"""Read-only Discord standings. Historical views are private to verified members."""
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
import season_one
import weekly_board
import weekly_standings
from seasonal_title_storage import Changed

ROLES = ("Overall", "Top", "Jungle", "Mid", "ADC", "Support")
SORTS = ("PCL rating", "Win rate", "Wins", "Games")
STREAK = "Win streak"
NET = "Net lane points"
SEASONS = ("Current", "1")
UNAVAILABLE = "Season 1 archive unavailable. Try again later or choose Current."
MINIMUMS = (1, 5, 10, 20, 50)
PAGE = 10
NO_PINGS = discord.AllowedMentions.none()


@dataclass(frozen=True)
class Filters:
    board: str = "Overall"
    sort: str = "PCL rating"
    minimum: int = 5
    page: int = 1
    season: str = "Current"

    @property
    def boards(self):
        return ROLES if self.season == "1" else ROLES + ("Captains",)

    @property
    def sorts(self):
        choices = SORTS
        if self.season == "Current" and self.board != "Captains":
            choices += (STREAK,)
        if self.board == "Overall":
            choices += (NET,)
        return choices

    def changed(self, **updates):
        updates["page"] = 1
        result = replace(self, **updates)
        if result.board not in result.boards:
            result = replace(result, board="Overall")
        if result.sort not in result.sorts:
            result = replace(result, sort="PCL rating")
        return result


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
    streak: int | None = None
    delta: int | None = None

    @property
    def games(self):
        return self.wins + self.losses

    @property
    def rate(self):
        return Fraction(self.wins, self.games or 1)

    def score(self, sort):
        return {"PCL rating": self.rating, "Win rate": self.rate,
                "Wins": self.wins, "Games": self.games,
                STREAK: self.streak, NET: self.delta}[sort]


def ranked(entries, filters):
    def key(row):
        return (-row.score(filters.sort), -row.games, -row.rating, row.uid)
    eligible = (row for row in entries if row.games >= filters.minimum)
    if filters.sort in (STREAK, NET):
        eligible = (row for row in eligible if (row.score(filters.sort) or 0) > 0)
    return sorted(eligible, key=key)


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
    if (filters.season not in SEASONS or filters.board not in filters.boards
            or filters.sort not in filters.sorts):
        raise ValueError("Unsupported leaderboard filters")
    if filters.season == "1":
        with connect() as conn:
            history = season_one.read(conn, scope, filters.board)
        if history is None:
            return None
        lane = None if filters.board == "Overall" else filters.board
        return ranked((Entry(r.uid, r.name, r.rating, r.wins, r.losses,
                             role=lane, delta=r.delta) for r in history), filters)

    import captain_auction
    if not captain_auction.enabled():
        return _read_rows(scope, filters)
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
    extra = ""
    if filters.sort == STREAK:
        extra = ", p." + column.replace("rating", "streak")
    elif filters.sort == NET:
        extra = ", p.season_rating_change"
    minimum = "AND p.wins + p.losses >= %s" if overall else ""
    with connect() as conn:
        if not overall and filters.sort == STREAK:
            # A result arriving between the counter and lane-history reads must not split them.
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        rows = conn.execute(f"""
            SELECT p.discord_id, p.name, p.{column}, p.wins, p.losses,
                   CASE WHEN p.public_history THEN p.pcl_profile_key END{extra}
            FROM players p WHERE {SEASONAL_PLAYER} AND p.{column} IS NOT NULL
              {minimum}
        """, (*scope, filters.minimum) if overall else scope).fetchall()
        records = None if overall else role_records(conn, filters.board)
    entries = []
    for uid, name, rating, wins, losses, token, *value in rows:
        if records is not None:
            rec = records.get(uid)
            if rec is None:
                continue
            wins, losses = rec.wins, rec.losses
        entries.append(Entry(uid, name, rating, wins, losses, token,
                             None if overall else filters.board,
                             streak=value[0] if filters.sort == STREAK else None,
                             delta=value[0] if filters.sort == NET else None))
    return ranked(entries, filters)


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
    if rows is None:
        return UNAVAILABLE
    prefix = "Season 1 · " if filters.season == "1" else ""
    for i, row in enumerate(rows):
        if row.uid != uid:
            continue
        info = f"{prefix}**#{i+1} of {len(rows)}** · {filters.board} · {metric(filters.board, filters.sort)} · {filters.minimum}+ games"
        if filters.sort in (STREAK, NET):
            info += " · " + highlight(row, filters.sort)
        if not i:
            return info + "\nYou’re first on this board."
        gap = rows[i-1].score(filters.sort) - row.score(filters.sort)
        if not gap:
            return info + "\nTied on this metric with the player above you."
        if filters.sort == "Win rate":
            distance = f"{float(gap)*100:.2f} percentage points"
        elif filters.sort in (STREAK, NET):
            unit = "win" if filters.sort == STREAK else "point"
            distance = f"{gap} {unit}{'' if gap == 1 else 's'}"
        else:
            distance = f"{gap} " + {"PCL rating": "rating points", "Wins": "wins", "Games": "games"}[filters.sort]
        return info + f"\n{distance} behind #{i}."
    if filters.sort in (STREAK, NET):
        needed = "an active win streak" if filters.sort == STREAK else "positive net lane points"
        return f"{prefix}Unranked here. You need {needed} and {filters.minimum}+ games on the {filters.board} board."
    if prefix:
        return f"{prefix}Unranked here. Check the {filters.minimum}-game minimum for {filters.board}."
    if filters.board != "Overall":
        return f"Unranked here. Check Verified membership and the minimum of {filters.minimum} {filters.board} games this season."
    return f"Unranked here. Check Verified membership and the {filters.minimum}-game season minimum."


def highlight(row, sort):
    if sort == STREAK:
        return "1 win" if row.streak == 1 else f"{row.streak} straight"
    return f"{row.delta:+,} pts"


def lines_for(page, offset, labels, filters=Filters(), *, compact=False):
    archived = filters.season == "1"
    origin = "" if archived or compact else profile_origin()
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
        if row.coins is not None and not archived:
            record += f" · 🪙 {row.coins:,}"
        if filters.sort in (STREAK, NET):
            record += f" · **{highlight(row, filters.sort)}**"
        solo = "" if archived else labels.get(row.uid, " — N/A")
        lines.append(f"{medal} **{name}** · **{row.rating}**{solo} · {record}")
    return lines


async def page_content(visible, offset=0, filters=Filters()):
    """Use identical consent checks, rank sources and size limits on both boards."""
    if filters.season == "1":
        return "\n".join(lines_for(visible, offset, {}, filters)) or "No eligible Season 1 records for these filters."
    ids = tuple(row.uid for row in visible)
    plain = lines_for(visible, offset, {}, filters)
    # Reserve space for profile links, headings, and UTF-16 emoji pairs.
    budget = max(0, 3500 - sum(len(line.encode("utf-16-le")) // 2 for line in plain))
    labels = await queue_ranks.labels(ids, approved_profile_urls, budget=budget)
    lines = lines_for(visible, offset, labels, filters)
    # Keep Discord text below 4000 characters even with long encoded URLs.
    if sum(len(line.encode("utf-16-le")) // 2 for line in lines) > 3600:
        short = {uid: re.sub(r'\[([^]]+)\]\(.+\)', r'\1', s) for uid, s in labels.items()}
        lines = lines_for(visible, offset, short, filters)
        if sum(len(line.encode("utf-16-le")) // 2 for line in lines) > 3600:
            lines = lines_for(visible, offset, short, filters, compact=True)
    content = "\n".join(lines) or "No eligible players. Try a lower minimum."
    return content


class Board(ui.LayoutView):
    def __init__(self, owner, scope, filters, *, private=False, weekly=None):
        super().__init__(timeout=300)
        if not private and (filters.season != "Current" or filters.sort not in SORTS):
            raise ValueError("Private leaderboard filters require Browse Leaderboard")
        self.owner, self.scope, self.filters = owner, scope, filters
        self.private = private
        if weekly is not None and not self.can_compare():
            raise ValueError("Weekly movement requires the private current Overall board")
        self.weekly = weekly
        self.message = None
        self.lock = asyncio.Lock()

    def can_compare(self):
        return self.private and self.filters.season == "Current" and self.filters.board == "Overall"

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
                    await self.change(interaction, board=value, minimum=1, sort="PCL rating")
                else:
                    await self.change(interaction, **{field: value})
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

    def checked_scope(self, interaction=None):
        scope = self.scope()
        if not self.private:
            return scope
        if self.owner not in scope[2]:
            raise Changed("Verified PCL membership required")
        if interaction is not None and (interaction.user.id != self.owner or interaction.guild_id != scope[0]):
            raise Changed("Open your own leaderboard in the PCL server")
        return scope

    def recheck(self, scope, interaction):
        if self.private and scope != self.checked_scope(interaction):
            raise Changed("Membership changed while loading standings")

    async def render(self, interaction=None):
        scope = self.checked_scope(interaction)
        if self.weekly is not None:
            report = await asyncio.to_thread(weekly_standings.read, scope, self.filters.minimum)
            self.recheck(scope, interaction)
            for card in weekly_board.cards(report, self.owner, self.filters.minimum, self.weekly, self.navigate):
                self.add_item(card)
            return self
        rows = await asyncio.to_thread(read_rows, scope, self.filters)
        count = len(rows) if rows is not None else 0
        pages = max(1, math.ceil(count / PAGE))
        f = self.filters = replace(self.filters, page=min(pages, max(1, self.filters.page)))
        offset = (f.page - 1) * PAGE
        content = (UNAVAILABLE if rows is None else
                   await page_content(rows[offset:offset+PAGE], offset, f))
        self.recheck(scope, interaction)
        season = "Season 1" if f.season == "1" else "Current season"
        status = "Archive unavailable" if rows is None else f"{count} eligible players · Page {f.page} of {pages}"
        title = f"## PCL Leaderboard\n{season} · {status}"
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
        if f.season == "1":
            caption = caption.replace(" · Solo/Duo (OP.GG)", "")
        if f.sort == STREAK:
            caption += ("\n-# Active win streaks across all roles." if f.board == "Overall" else
                        f"\n-# Consecutive {f.board} wins only. Other lanes leave this streak intact.")
        elif f.sort == NET:
            caption += "\n-# Points won minus points lost across all roles. Only positive totals appear."
        footer = ui.TextDisplay("-# Only you can see your rank lookup.")
        if self.can_compare():
            footer = ui.ActionRow(weekly_board.link("Weekly movement", self.navigate, weekly_board.Page(),
                                                    emoji="📈"))
        controls = [self.select("season", "Season", SEASONS)] if self.private else []
        container = ui.Container(
            ui.TextDisplay(title),
            *controls,
            self.select("board", "Board", f.boards),
            self.select("sort", "Sort by", f.sorts if self.private else SORTS),
            self.select("minimum", "Minimum games", MINIMUMS),
            ui.Separator(), ui.TextDisplay(caption + "\n" + content), ui.Separator(),
            ui.ActionRow(self.button("Previous", disabled=f.page == 1),
                         self.button("Next", disabled=f.page == pages),
                         self.button("Find My Rank", style=discord.ButtonStyle.primary),
                         self.button("Refresh")),
            footer, accent_colour=0x19C6B2)
        self.add_item(container)
        return self

    async def find(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            scope = self.checked_scope(interaction)
            rows = await asyncio.to_thread(read_rows, scope, self.filters)
            self.recheck(scope, interaction)
            result = lookup(rows, interaction.user.id, self.filters)
        except Changed:
            result = "Check your Verified membership and reopen the leaderboard."
        except Exception as exc:
            logging.warning("Leaderboard lookup unavailable (%s)", type(exc).__name__)
            result = "Standings unavailable. Check membership and try again."
        await interaction.followup.send(result, ephemeral=True, allowed_mentions=NO_PINGS)

    async def change(self, interaction, step=0, **updates):
        filters = self.filters.changed(**updates) if updates else replace(
            self.filters, page=self.filters.page + step)
        await self.navigate(interaction, None, filters=filters)

    async def navigate(self, interaction, weekly, *, filters=None):
        if interaction.user.id != self.owner:
            return await interaction.response.send_message(
                "Open Browse Leaderboard for your own controls." if self.private else
                "Use !leaderboard for your own controls.", ephemeral=True)
        await interaction.response.defer()
        async with self.lock:
            if self.is_finished():
                return await interaction.followup.send("Board changed. Use the latest controls.", ephemeral=True)
            try:
                new = await Board(self.owner, self.scope, filters or self.filters,
                                  private=self.private, weekly=weekly).render(interaction)
                if self.is_finished():
                    return
                new.message = await interaction.edit_original_response(view=new, allowed_mentions=NO_PINGS)
                self.stop()
            except Changed:
                await interaction.followup.send("Membership changed. Reopen Browse Leaderboard.", ephemeral=True)
            except Exception as exc:
                logging.warning("Leaderboard refresh unavailable (%s)", type(exc).__name__)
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
