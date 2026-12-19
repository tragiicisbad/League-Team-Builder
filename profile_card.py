"""Single-container player cards. The analytics state owns data and filters, never Discord dispatch."""

import asyncio
import logging

import discord
from discord import ui
import psycopg

from opgg_profiles import league_of_graphs_url
from pcl_ratings import ROLES, rank_for_rating
from player_analytics import ALL, CURRENT, NO_MENTIONS, PAGE_SIZE, role_counts, win_rate
import relationship_discord as relationships
import seasonal_title_discord as titles

TEAL = 0x27B6A9
ACCENTS = {
    "Iron": 0x92827B,
    "Bronze": 0xC48A54,
    "Silver": 0xA8BED1,
    "Gold": 0xE9B949,
    "Platinum": 0x4CB7C6,
    "Emerald": 0x21BD8A,
    "Diamond": 0x739BFF,
    "Master": 0xBA83EA,
    "Grandmaster": 0xDF5763,
    "Challenger": 0xEBC675,
}
ICONS = ("👤", "📊", "📜", "⚔️", "🏆")
safe = relationships.safe


def recent(records):
    rows = records[:10]
    if not rows:
        return "No completed games recorded."
    w = sum(r.won for r in rows)
    dots = " ".join("🟢" if r.won else "🔴" for r in rows)
    note = " · Includes legacy names" if any(r.participant.discord_id is None for r in rows) else ""
    return f"{dots}\n**{w}W / {len(rows) - w}L** · {win_rate(w, len(rows))} WR\n-# Last {len(rows)} · Newest first{note}"


def streak(n):
    return f"🔥 {n}W" if n > 0 else f"❄️ {-n}L" if n < 0 else "No streak"


def links(url):
    if not url:
        return ""
    graphs = league_of_graphs_url(url)
    return f"[OP.GG]({url})" + (f"  •  [League of Graphs]({graphs})" if graphs else "")


class CardState(relationships.PlayerView):
    """Reuse the existing filter, pagination and relationship builders without legacy action rows."""

    def navigation(self):
        self.controls = []

    def bind(self, item, change):
        self.controls.append((item, change))

    def season_filter(self):
        offset = min(getattr(self, "season_offset", 0), max(0, (len(self.archives) - 1) // 21 * 21))
        options = [
            (relationships.season_name(k), k) for k in (ALL, CURRENT, *self.archives[offset : offset + 21])
        ]
        if offset:
            options.append(("‹ Newer seasons", offset - 21))
        if offset + 21 < len(self.archives):
            options.append(("Older seasons ›", offset + 21))

        def choose(value):
            if isinstance(value, int):
                self.season_offset = value
            else:
                self.filter_by(season=value)

        self.menu("Filter by season", options, self.season, choose)


def twitch_buttons(origin):
    """Fresh link buttons for each card render or private slash response."""
    return (
        ui.Button(label="Link or manage Twitch", url=origin + "/#profile"),
        ui.Button(label="Watch PCL Live", url=origin + "/live"),
    )


class ProfileCard(ui.LayoutView):
    def __init__(
        self,
        actor,
        member,
        *,
        player=None,
        records=(),
        mayram=None,
        honours="",
        url=None,
        live_origin=None,
        rank_icon=lambda _: "",
        role_icon=lambda _: "",
        role_label=str,
        lookup=None,
        load_records=None,
        load_mayram=None,
        other=None,
        together=True,
        board="Overview",
    ):
        super().__init__(timeout=300)
        self.state = CardState(
            actor,
            member,
            player=player,
            records=records,
            overview=True if player else None,
            member_name=safe(member.display_name),
            other=other,
            together=together,
            board=board,
        )
        self.rank_icon, self.role_icon, self.role_label = rank_icon, role_icon, role_label
        self.live_origin = live_origin if actor == member.id else None
        self.mayram, self.honours, self.url, self.lookup = mayram, honours, url, lookup
        self.load_records, self.load_mayram = load_records, load_mayram
        self.message = None
        self.lock = asyncio.Lock()
        self.expired = False

    def switch(self, tab):
        self.state.switch(tab)

    def role(self, key):
        if key in (None, "None"):
            return "None"
        if key in ("Bot", "ADC"):
            return f"{self.role_icon('ADC')} ADC".strip()
        return f"{self.role_icon(key)} {self.role_label(key)}".strip()

    def header(self, title=None, *, minimal=False):
        s = self.state
        name = safe(s.member.display_name)
        lines = [f"-# PCL   /   {s.tab.upper()}", f"## {title or name}"]
        color = TEAL
        if s.player and not minimal:
            rating = s.player["rating"]
            rank = rank_for_rating(rating)
            color = ACCENTS.get(rank.split()[0], TEAL)
            lines.append(f"{self.rank_icon(rank)} **{rank}**   •   {rating:,} Rating")
            if self.honours and s.tab != titles.TAB:
                lines.append(self.honours)
            if self.url:
                lines.append(links(self.url))
        text = ui.TextDisplay("\n".join(lines))
        avatar = getattr(getattr(s.member, "display_avatar", None), "url", None)
        identity = (
            ui.Section(text, accessory=ui.Thumbnail(avatar, description="Player avatar"))
            if avatar and not minimal
            else text
        )
        return ui.Container(identity, accent_color=0xE9B949 if s.tab == titles.TAB else color)

    def overview(self):
        s = self.state
        p = s.player
        wins, losses = p["wins"], p["losses"]
        gp = wins + losses
        delta = p.get("season_rating_change") or 0
        change = f"{delta:+,}".replace("-", "−") if delta else "0"
        summary = (
            f"**{gp:,} games**  ·  {wins}W / {losses}L  ·  {win_rate(wins, gp)} WR"
            if gp
            else "No games played this season."
        )
        season = f"### Current season\n{summary}\nChange **{change}**   •   Streak · {streak(p.get('streak') or 0)}"
        captain = p.get("captain")
        captain_section = "### Captain Stats\n"
        if captain:
            if "coins" in captain:
                captain_section += f"🪙 **{captain['coins']:,} PCL Coins**\n"
            captain_section += f"Captain MMR **{captain['rating']:,}**"
            if captain["games"]:
                captain_section += (
                    f" · Change **{captain['rating'] - 1000:+,}**\n"
                    f"{captain['games']} GP · {captain['wins']}W / {captain['losses']}L"
                    f" · {captain['rate']}% WR · Streak {streak(captain['streak'])}"
                )
            else:
                captain_section += " · No drafts yet"
        else:
            captain_section += "Captain stats temporarily unavailable."
        roles = ["### Role ratings"]
        prefs = [
            ("Primary", p["primary_role"]),
            ("Secondary", p["secondary_role"]),
            ("Third", p.get("third_role")),
        ]
        prefs = [(label, "ADC" if key == "Bot" else key) for label, key in prefs]
        for role in ROLES:
            tag = " / ".join(label for label, key in prefs if key == role)
            roles.append(
                f"{self.role(role)}   **{p['role_ratings'][role]:,}**" + (f"   ·   {tag}" if tag else "")
            )
        for label, key in prefs:
            if key not in ROLES:
                roles.append(f"{label} · {self.role(key)}")
        m = self.mayram
        may = "Mayrams temporarily unavailable."
        if m:
            rank = rank_for_rating(m["rating"])
            may = f"{self.rank_icon(rank)} **{rank}** · {m['rating']:,} MMR"
            may += (
                f"\n{m['wins']}W / {m['losses']}L · {streak(m['streak'])}"
                if m["wins"] + m["losses"]
                else " · 0 GP"
            )
        return [
            season,
            captain_section,
            "\n".join(roles),
            "### Recent performance\n" + recent(s.records),
            "### Mayrams\n" + may,
        ]

    def roles(self):
        s = self.state
        s.season_filter()
        records = s.filtered()
        counts = role_counts(records)
        lines = [
            f"### Role statistics · {relationships.season_name(s.season)}\n-# Current ratings · Share of {len(records)} recorded games"
        ]
        for role in ROLES:
            w, l = counts[role, True], counts[role, False]
            n = w + l
            rating = s.player["role_ratings"][role]
            stat = (
                f"{n} GP · {w}W / {l}L · {win_rate(w, n)} WR · {win_rate(n, len(records))} played"
                if n
                else "No games in this selection"
            )
            lines.append(
                f"{self.role(role)}   **{rating:,}** · {self.rank_icon(rank_for_rating(rating))} {rank_for_rating(rating)}\n{stat}"
            )
        note = "Recorded assignments only. Unknown roles omitted."
        if any(r.participant.discord_id is None for r in records):
            note += " Includes legacy names."
        return ["\n\n".join(lines) + "\n-# " + note]

    def history(self):
        s = self.state
        if s.detail:
            s.button("Back to matches", lambda: setattr(s, "detail", None))
            r = s.detail
            m = r.match
            rows = [
                self.match_line(r),
                f"Team base change **±{m.base_change}** · Individual change unavailable",
            ]
            for side, team, rating in (("Blue", m.blue, m.blue_rating), ("Red", m.red, m.red_rating)):
                roster = [
                    f"{self.role(p.role) if p.role else 'Unknown role'} · {safe(p.name)}" for p in team[:8]
                ]
                rows.append(f"**{side} team · {rating:,}**\n" + ("\n".join(roster) or "Roster unavailable"))
            rows.append(
                "-# Queue type unavailable."
                + (" Legacy name match." if r.participant.discord_id is None else "")
            )
            return ["\n\n".join(rows)]
        entries = s.filtered()
        start = s.page * PAGE_SIZE
        rows = entries[start : start + PAGE_SIZE]
        s.season_filter()
        s.menu(
            "Filter by assigned role",
            [(r or "All roles", r) for r in (None, *ROLES)],
            s.role,
            lambda role: s.filter_by(role=role),
        )
        if rows:
            s.menu(
                "Match details",
                [
                    (f"#{r.match.match_id} · {'Victory' if r.won else 'Defeat'} · {r.match.played}"[:100], r)
                    for r in rows
                ],
                None,
                lambda r: setattr(s, "detail", r),
            )
        s.button("Previous", lambda: setattr(s, "page", s.page - 1), disabled=s.page == 0)
        s.button("Next", lambda: setattr(s, "page", s.page + 1), disabled=start + PAGE_SIZE >= len(entries))
        scope = f"**{relationships.season_name(s.season)} · {s.role or 'All roles'}**"
        body = "\n\n".join(self.match_line(r) for r in rows) or "No completed matches on this page."
        return [f"{scope}\n\n{body}\n-# Page {s.page + 1} · {len(entries)} records · Newest first"]

    def match_line(self, r):
        m = r.match
        role = self.role(r.participant.role) if r.participant.role else "Unknown role"
        outcome = "🟢 Victory" if r.won else "🔴 Defeat"
        return f"**{outcome}** · {role} · {r.side.title()}\n-# #{m.match_id}  •  {safe(m.played)}  •  {safe(m.season[0])}"

    def render(self):
        """Sync entry for overview, role and history routes, including the staff profile handoff."""
        s = self.state
        s.navigation()
        body = {"Overview": self.overview, "Role Statistics": self.roles, "Match History": self.history}[
            s.tab
        ]()
        self.compose(self.header(), body)

    async def relationships(self):
        s = self.state
        report = await s.relationships()
        unavailable = not s.controls
        heading = report.title if s.other or unavailable else None
        box = self.header(heading, minimal=unavailable)
        self.report(box, report, None if s.other or unavailable else s.board)

    def report(self, box, report, heading=None):
        blocks = [f"### {heading}" if heading and heading != "Overview" else "", report.description or ""]
        for f in report.fields:
            blocks.append(f"**{f.name}**\n{f.value}")
        if report.footer.text:
            blocks.append("-# " + report.footer.text.replace("\n", "\n-# "))
        self.compose(box, ["\n\n".join(filter(None, blocks))])

    async def refresh(self):
        s = self.state
        if self.load_records and s.tab in ("Overview", "Role Statistics", "Match History"):
            s.records = await asyncio.to_thread(
                self.load_records, s.member.id, s.member.display_name, s.player.get("name")
            )
            s.archives = list(dict.fromkeys(r.match.season for r in s.records if r.match.season != CURRENT))
            self.load_records = None
        if self.load_mayram and s.tab == "Overview":
            try:
                self.mayram = await asyncio.to_thread(self.load_mayram, s.member.id)
            except (psycopg.Error, RuntimeError):
                self.mayram = None
            self.load_mayram = None
        if self.lookup:
            try:
                self.url = await asyncio.to_thread(self.lookup, s.member.id)
            except (psycopg.Error, RuntimeError):
                self.url = None
        if s.player and (s.tab == "Overview" or (self.honours is None and s.tab != titles.TAB)):
            self.honours = await titles.profile_text(s.member.id, getattr(s.member, "guild", None))
        if s.tab == relationships.TAB:
            await self.relationships()
        elif s.tab == titles.TAB:
            self.report(self.header(), await titles.collection(s))
        else:
            self.render()

    def compose(self, box, sections):
        s = self.state
        for section in sections:
            box.add_item(ui.Separator())
            box.add_item(ui.TextDisplay(section))
        controls = list(s.controls)
        if s.player:
            nav = ui.Select(
                placeholder="Explore player statistics",
                options=[
                    discord.SelectOption(label=name, value=name, emoji=icon, default=s.tab == name)
                    for name, icon in zip(s.tabs, ICONS)
                ],
            )
            controls.append((nav, lambda: self.switch(nav.values[0])))
        if controls:
            box.add_item(ui.Separator())
        buttons = []
        for item, change in controls:
            item.callback = self.callback(item, change)
            if isinstance(item, ui.Button):
                buttons.append(item)
            else:
                if buttons:
                    box.add_item(ui.ActionRow(*buttons))
                    buttons = []
                box.add_item(ui.ActionRow(item))
        if buttons:
            box.add_item(ui.ActionRow(*buttons))
        self.clear_items()
        self.add_item(box)
        if self.live_origin:
            self.add_item(ui.ActionRow(*twitch_buttons(self.live_origin)))

    def callback(self, item, change):
        async def handle(i):
            if (
                i.user.id != self.state.actor_id
                or self.expired
                or self.is_finished()
                or item.view is not self
                or item.disabled
                or self.lock.locked()
            ):
                await i.response.send_message(
                    "This control is unavailable. Use your own current player card.", ephemeral=True
                )
                return
            async with self.lock:
                await i.response.defer()
                try:
                    change()
                    await self.refresh()
                except (psycopg.Error, RuntimeError, ValueError, IndexError, KeyError) as exc:
                    logging.warning("Profile refresh failed (%s)", type(exc).__name__)
                    self.state.navigation()
                    self.compose(
                        self.header(minimal=True),
                        ["Player statistics are temporarily unavailable. Choose another page or try again."],
                    )
                await i.edit_original_response(view=self, allowed_mentions=NO_MENTIONS)

        return handle

    async def interaction_check(self, i):
        if i.user.id == self.state.actor_id:
            return True
        await i.response.send_message(
            "Only the requester can navigate this card. Run !profile to open yours.", ephemeral=True
        )
        return False

    async def on_timeout(self):
        async with self.lock:
            self.expired = True
            for item in self.walk_children():
                if isinstance(item, (ui.Button, ui.Select)):
                    item.disabled = True
            if self.message:
                try:
                    await self.message.edit(view=self, allowed_mentions=NO_MENTIONS)
                except discord.HTTPException:
                    pass
