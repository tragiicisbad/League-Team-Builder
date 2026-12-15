"""Read-only Discord analytics over completed PCL match and season records."""

from collections import Counter
from dataclasses import dataclass
import asyncio
import json
import re

import discord
import pcl_ui

from database import connect
from pcl_ratings import ROLES, rank_for_rating


PAGE_SIZE = 5
NO_MENTIONS = discord.AllowedMentions.none()
CURRENT = ("Current season", "")
ALL = ("All seasons", "")
SAVED_MATCHES = """
    SELECT id AS match_id, date_played, winner, blue_team, red_team, blue_rating,
           red_rating, rating_change, 'Current season' AS season_name, '' AS archived_at
    FROM matches
    UNION ALL
    SELECT original_match_id, date_played, winner, blue_team, red_team, blue_rating,
           red_rating, rating_change, season_name, archived_at
    FROM season_match_history
"""


def display(text, limit=100):
    return discord.utils.escape_markdown(" ".join(str(text).split()))[:limit]


def lane_name(role):
    value = str(role or "").strip().casefold()
    if value == "bot":
        return "ADC"
    return next((lane for lane in ROLES if lane.casefold() == value), None)


@dataclass(frozen=True)
class Participant:
    name: str
    role: str | None = None
    discord_id: int | None = None


def roster(raw):
    try:
        values = json.loads(raw)
    except (ValueError, TypeError):
        values = raw
    if isinstance(values, dict):
        values = list(values.values())
    if isinstance(values, str):
        values = values.splitlines()
    if not isinstance(values, list):
        return ()
    players = []
    for item in values:
        if isinstance(item, dict):
            uid = str(item.get("discord_id", ""))
            players.append(Participant(str(item.get("name") or "Unknown player"),
                                       lane_name(item.get("assigned_role", item.get("role"))),
                                       int(uid) if uid.isascii() and uid.isdecimal() and len(uid) <= 20 else None))
        elif isinstance(item, str) and item.strip():
            raw_name = item.strip().replace("**", "")
            head, sep, name = raw_name.partition(": ")
            if not sep:
                parts = re.split(r" (—|-) ", raw_name, maxsplit=1)
                if len(parts) == 3:
                    head, sep, name = parts
            # Remove historical Discord role emojis before matching the role prefix.
            role = lane_name(re.sub(r"<a?:[^:]+:\d+>", "", head))
            if not role:
                role = lane_name(re.sub(r"^[^A-Za-z]+", "", head))
            players.append(Participant(name.strip(), role) if sep and role and name.strip() else Participant(raw_name))
    return tuple(players)


@dataclass(frozen=True)
class Match:
    match_id: int
    played: str
    winner: str
    blue: tuple[Participant, ...]
    red: tuple[Participant, ...]
    blue_rating: int
    red_rating: int
    base_change: int
    season: tuple[str, str]

    @classmethod
    def from_row(cls, row):
        mid, played, winner, blue, red, br, rr, change, season, archived = row
        return cls(mid, played, winner.lower(), roster(blue), roster(red), br, rr, change, (season, archived))


@dataclass(frozen=True)
class PlayerMatch:
    match: Match
    side: str
    participant: Participant

    @property
    def won(self):
        return self.match.winner == self.side


def player_match(match, uid, aliases):
    if match.winner not in ("red", "blue"):
        return None
    sides = [(side, player) for side, team in (("blue", match.blue), ("red", match.red)) for player in team]
    exact = [(side, player) for side, player in sides if player.discord_id == uid]
    candidates = exact or [(side, player) for side, player in sides
                           if player.name.casefold() in aliases]
    if len(candidates) != 1:
        return None
    side, player = candidates[0]
    if player.discord_id is not None and player.discord_id != uid:
        return None
    return PlayerMatch(match, side, player)


def load_player_matches(uid, *names):
    names = {name for name in names if name}
    with connect() as conn:
        clashes = conn.execute("SELECT name FROM players WHERE discord_id <> %s AND lower(name) = ANY(%s)",
                               (uid, [name.lower() for name in names])).fetchall()
        ambiguous = {row[0].casefold() for row in clashes}
        names = {name for name in names if name.casefold() not in ambiguous}
        # Coarse text predicates avoid returning every roster to the bot. Only
        # exact IDs or unambiguous parsed legacy names count in the projection.
        tokens = {str(uid)}
        for name in names:
            tokens.update((name.lower(), json.dumps(name)[1:-1].lower()))
        rows = conn.execute(f"""SELECT * FROM ({SAVED_MATCHES}) saved
            WHERE lower(winner) IN ('blue', 'red') AND EXISTS (
                SELECT 1 FROM unnest(%s::text[]) AS needle
                WHERE strpos(lower(blue_team), needle) > 0 OR strpos(lower(red_team), needle) > 0
            )
            ORDER BY (archived_at = '') DESC, date_played DESC, archived_at DESC, match_id DESC""",
            (sorted(tokens),)).fetchall()
    eligible = {name.casefold() for name in names}
    return [result for row in rows if (result := player_match(Match.from_row(row), uid, eligible))]


def global_seasons():
    with connect() as conn:
        return list(conn.execute("""SELECT DISTINCT season_name, archived_at FROM season_match_history
            WHERE lower(winner) IN ('blue', 'red') ORDER BY archived_at DESC, season_name""").fetchall())


def global_matches(season, page):
    clause = "" if season == ALL else "AND season_name=%s AND archived_at=%s"
    params = () if season == ALL else season
    with connect() as conn:
        rows = conn.execute(f"""SELECT * FROM ({SAVED_MATCHES}) saved
            WHERE lower(winner) IN ('blue', 'red') {clause}
            ORDER BY (archived_at = '') DESC, date_played DESC, archived_at DESC, match_id DESC
            LIMIT %s OFFSET %s""", (*params, PAGE_SIZE + 1, page * PAGE_SIZE)).fetchall()
    return [Match.from_row(row) for row in rows]


def win_rate(wins, games):
    return f"{wins / games:.0%}" if games else "—"


def recent_form(records):
    recent = records[:10]
    if not recent:
        return "No completed matches recorded."
    wins = sum(row.won for row in recent)
    form = " ".join("W" if row.won else "L" for row in recent)
    legacy = "\nIncludes legacy name matches." if any(row.participant.discord_id is None for row in recent) else ""
    return f"`{form}` · {wins}/{len(recent)} won ({win_rate(wins, len(recent))})\nNewest first.{legacy}"


def role_counts(records):
    return Counter((row.participant.role, row.won) for row in records if row.participant.role)


class AnalyticsView(pcl_ui.View):
    tabs = ("Overview", "Role Statistics", "Match History")

    def __init__(self, actor_id, *, overview=None, member_name=None, player=None, records=None, page=0):
        super().__init__(timeout=300)
        self.actor_id = actor_id
        self.overview = overview
        self.member_name = member_name
        self.player = player or {}
        self.message = None
        self.records = records
        self.archives = (list(dict.fromkeys(row.match.season for row in records if row.match.season != CURRENT))
                         if records is not None else global_seasons())
        self.tab = "Overview" if overview is not None else "Match History"
        self.season = ALL
        self.role = None
        self.page = page
        self.detail = None
        self.lock = asyncio.Lock()
        self.page_cache = {}

    def filtered(self):
        return [row for row in self.records if (self.season == ALL or row.match.season == self.season)
                and (self.role is None or row.participant.role == self.role)]

    def history_rows(self):
        if self.records is not None:
            offset = self.page * PAGE_SIZE
            return self.filtered()[offset:offset + PAGE_SIZE + 1]
        key = (self.season, self.page)
        if key not in self.page_cache:
            page = global_matches(*key)
            if len(self.page_cache) >= 8:
                self.page_cache.pop(next(iter(self.page_cache)))
            self.page_cache[key] = page
        return self.page_cache[key]

    def button(self, label, action, *, disabled=False):
        button = discord.ui.Button(label=label, disabled=disabled)
        self.bind(button, action)

    def bind(self, component, change):
        async def callback(interaction):
            async with self.lock:
                if (interaction.user.id != self.actor_id or self.is_finished() or component.disabled
                        or component not in self.children):
                    await interaction.response.send_message("This analytics session is unavailable. Run the command again.",
                                                            ephemeral=True)
                    return
                change()
                await self.update(interaction)

        component.callback = callback
        self.add_item(component)

    def page_payload(self, embed):
        # Retain compatibility with legacy callers until their session ends.
        if self.has_components_v2():
            return pcl_ui.card(embed, self, edit=True)
        return dict(embed=embed, view=self, allowed_mentions=NO_MENTIONS)

    async def update(self, interaction):
        await interaction.response.edit_message(**self.page_payload(self.render()))

    async def on_timeout(self):
        async with self.lock:
            for item in self.children:
                item.disabled = True
            if self.message is not None:
                try:
                    await self.message.edit(view=self)
                except discord.HTTPException:
                    pass

    def switch(self, tab):
        self.tab, self.page, self.detail, self.role = tab, 0, None, None

    def filter_by(self, *, season=None, role=None):
        if season is not None:
            self.season = season
        else:
            self.role = role
        self.page = 0
        self.detail = None

    def season_filter(self):
        seasons = [ALL, CURRENT, *self.archives[:23]]
        select = discord.ui.Select(placeholder="Filter by season", options=[
            discord.SelectOption(label=(" · ".join(filter(None, (season[0], season[1][:10]))))[:100],
                                 value=str(index), default=season == self.season)
            for index, season in enumerate(seasons)
        ])
        self.bind(select, lambda: self.filter_by(season=seasons[int(select.values[0])]))

    def role_embed(self):
        records = [row for row in self.records if self.season == ALL or row.match.season == self.season]
        counts = role_counts(records)
        embed = discord.Embed(title=f"{self.member_name}'s Role Statistics", description=self.season[0],
                              color=discord.Color.teal())
        for role in ROLES:
            wins, losses = counts[role, True], counts[role, False]
            games = wins + losses
            rating = self.player.get("role_ratings", {}).get(role)
            rank = f"Current: {rating} ({rank_for_rating(rating)})\n" if rating is not None else ""
            embed.add_field(name=role, value=f"{rank}{games} games · {wins}W / {losses}L · {win_rate(wins, games)} WR"
                            f"\n{win_rate(games, len(records))} of recorded games", inline=False)
        notes = ["Role uses the stored assignment. Unknown roles are omitted from the role counts."]
        if any(row.participant.discord_id is None for row in records):
            notes.append("Includes legacy name matches.")
        embed.set_footer(text=" ".join(notes))
        return embed

    def history_embed(self):
        name = f"{self.member_name}'s Match History" if self.member_name else "Match History"
        if self.detail:
            self.button("Back to matches", lambda: setattr(self, "detail", None))
            return match_details(self.detail, name)
        rows = self.history_rows()
        self.button("Previous", lambda: setattr(self, "page", self.page - 1), disabled=self.page == 0)
        self.button("Next", lambda: setattr(self, "page", self.page + 1), disabled=len(rows) <= PAGE_SIZE)
        self.season_filter()
        if self.records is not None:
            roles = [None, *ROLES]
            select = discord.ui.Select(placeholder="Filter by assigned role", options=[
                discord.SelectOption(label=role or "All roles", value=str(index), default=self.role == role)
                for index, role in enumerate(roles)
            ])
            self.bind(select, lambda: self.filter_by(role=roles[int(select.values[0])]))
        entries = rows[:PAGE_SIZE]
        if entries:
            select = discord.ui.Select(placeholder="Match details", options=[
                discord.SelectOption(label=match_label(entry)[:100], value=str(index))
                for index, entry in enumerate(entries)
            ])
            self.bind(select, lambda: setattr(self, "detail", entries[int(select.values[0])]))
        scope = f"{self.season[0]} · Page {self.page + 1}" + (f" · {self.role}" if self.role else "")
        summary = "\n".join(match_summary(entry) for entry in entries) or "No completed matches on this page."
        return discord.Embed(title=name, description=f"{scope}\n\n{summary}", color=discord.Color.teal())

    def navigation(self):
        self.clear_items()
        if self.overview is not None:
            for tab in self.tabs:
                self.button(tab, lambda tab=tab: self.switch(tab), disabled=self.tab == tab)

    def render(self):
        self.navigation()
        if self.tab == "Overview":
            return self.overview
        if self.tab == "Role Statistics":
            self.season_filter()
            return self.role_embed()
        return self.history_embed()


def match_label(entry):
    match = entry.match if isinstance(entry, PlayerMatch) else entry
    result = ("Win" if entry.won else "Loss") if isinstance(entry, PlayerMatch) else f"{match.winner.capitalize()} win"
    return f"#{match.match_id} · {result}"


def match_summary(entry):
    match = entry.match if isinstance(entry, PlayerMatch) else entry
    role = f" · {entry.participant.role or 'Role unavailable'}" if isinstance(entry, PlayerMatch) else ""
    return f"**{match_label(entry)}** · {display(match.played, 34)} · {display(match.season[0], 48)}{role}"


def match_details(entry, title):
    match = entry.match if isinstance(entry, PlayerMatch) else entry
    embed = discord.Embed(title=f"{title} · #{match.match_id}", description=match_summary(entry),
                          color=discord.Color.teal())
    if isinstance(entry, PlayerMatch):
        embed.add_field(name="Player Team", value=entry.side.capitalize(), inline=True)
    for side, team, rating in (("Blue", match.blue, match.blue_rating), ("Red", match.red, match.red_rating)):
        lines = [f"{player.role or 'Role unavailable'} · {display(player.name)}" for player in team[:8]]
        embed.add_field(name=f"{side} Team · {rating}", value="\n".join(lines) or "Roster unavailable.", inline=False)
    embed.add_field(name="Team base rating change", value=f"±{match.base_change}", inline=False)
    note = "Individual rating change and queue type were not recorded."
    if isinstance(entry, PlayerMatch) and entry.participant.discord_id is None:
        note += " Player matched by legacy name."
    embed.set_footer(text=note)
    return embed
