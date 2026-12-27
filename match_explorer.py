"""Requester-controlled, read-only Discord history for completed PCL matches."""

import asyncio
import logging
import re
from dataclasses import dataclass, replace
from datetime import date, datetime

import discord
from discord import ui
import psycopg

import match_explorer_data as data
from player_analytics import ALL, CURRENT, NO_MENTIONS, PAGE_SIZE

TEAL = 0x27B6A9
SIDES = {"blue": ("🔵", "Blue", 0x579AFF), "red": ("🔴", "Red", 0xF56678)}
ARCHIVE_PAGE = 21  # Current, All, and up to two archive paging controls.
UNAVAILABLE = "Match history is temporarily unavailable. Try again in a moment."


def plain(text, length=48):
    text = " ".join(str(text).split()).translate(str.maketrans("@<>", "＠‹›"))
    return text if len(text) <= length else text[:length - 1] + "…"


def safe(text, length=48):
    return discord.utils.escape_markdown(plain(text, length), ignore_links=False)


def season_label(season):
    name, stamp = season
    # Reserve room for a complete archive timestamp, even with a long season name.
    return plain(name, 32) + (f" · {plain(stamp, 26)}" if stamp else "")


def played(match):
    if not match.played:
        return "Date unavailable"
    stamp = datetime.fromisoformat(match.played)
    return stamp.strftime("%d %b %Y" + (" · %H:%M" if len(match.played) > 10 else ""))


def detail_key(match):
    # Even the current-season key can be reused if the season rolls over mid-click.
    return match.key, match.played, match.winner


def participant(match, uid):
    if uid is not None:
        for side, team in (("blue", match.blue), ("red", match.red)):
            for player in team:
                if player.discord_id == uid:
                    return side, player
    return None, None


@dataclass(frozen=True)
class Search:
    season: data.Season = CURRENT
    player_id: int | None = None
    start: date | None = None
    end: date | None = None
    page: int = 0
    detail: tuple | None = None
    offset: int = 0

    def filter(self, **changes):
        return replace(self, page=0, detail=None, **changes)

    def date_label(self):
        if not self.start:
            return "All dates"
        first = self.start.strftime("%d %b %Y")
        return first if self.start == self.end else first + " – " + self.end.strftime("%d %b %Y")


class Dates(ui.Modal):
    def __init__(self, card, current):
        super().__init__(title="Filter by match date", timeout=180)
        self.card, self.current = card, current
        state = card.state
        for text, help_text, value in (
            ("Match date or first day", "Use the saved match date. Leave both fields blank to clear.", state.start),
            ("Last day", "Optional. Leave blank for one day. A range includes both dates.",
             state.end if state.end != state.start else None),
        ):
            field = ui.TextInput(required=False, max_length=10, default=str(value) if value else None,
                                 placeholder="YYYY-MM-DD")
            self.add_item(ui.Label(text=text, component=field, description=help_text))

    async def on_submit(self, interaction):
        first, last = (item.component.value.strip() for item in self.children)
        try:
            if any(s and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s) for s in (first, last)):
                raise ValueError
            start = date.fromisoformat(first) if first else None
            end = date.fromisoformat(last) if last else start
            if end and (not start or end < start):
                raise ValueError
        except ValueError:
            return await interaction.response.send_message(
                "Use YYYY-MM-DD. Enter the first date before an optional, equal or later end date.",
                ephemeral=True)
        await self.card.navigate(interaction, self.current, lambda: self.card.state.filter(start=start, end=end))


class Explorer(ui.LayoutView):
    def __init__(self, guild, owner, player_id=None):
        super().__init__(timeout=300)
        self.guild = guild
        self.owner = owner
        self.state = Search(player_id=player_id)
        self.message = None
        self.lock = asyncio.Lock()

    async def read(self, state):
        # Capture membership on the Discord loop, run PostgreSQL reads in a worker.
        members = frozenset(m.id for m in self.guild.members if not m.bot)
        return await asyncio.to_thread(data.load, self.guild.id, season=state.season,
                                       player_id=state.player_id, start=state.start,
                                       end=state.end, member_ids=members)

    async def interaction_check(self, interaction):
        # Reject other users before discord.py refreshes this card's idle timer.
        if (interaction.user.id == self.owner and interaction.guild_id == self.guild.id
                and self.message and interaction.message and self.message.id == interaction.message.id):
            return True
        await interaction.response.send_message("Open your own card with `!matches`.", ephemeral=True)
        return False

    async def allowed(self, interaction, control):
        # Modal submissions and pending edits can arrive outside the normal view dispatch.
        if not await self.interaction_check(interaction):
            return False
        if self.is_finished() or self.lock.locked() or control.disabled or control not in self.walk_children():
            await interaction.response.send_message("Use the latest controls or reopen `!matches`.", ephemeral=True)
            return False
        return True

    async def navigate(self, interaction, control, target):
        if not await self.allowed(interaction, control):
            return
        try:
            state = target()
        except (ValueError, IndexError):
            return await interaction.response.send_message("Choose an available option on this card.", ephemeral=True)
        async with self.lock:
            await interaction.response.defer()
            try:
                report = await self.read(state)
                await self.refresh(interaction, state, report)
            except (psycopg.Error, discord.HTTPException, OSError, ValueError, RuntimeError) as exc:
                logging.warning("Match browser refresh failed (%s)", type(exc).__name__)
                await interaction.followup.send(UNAVAILABLE, ephemeral=True)

    async def refresh(self, interaction, state, report):
        # Keep rapid clicks on the visible controls dispatchable until Discord accepts
        # the edit. Same strategy as pcl_ui.View.replacing_controls for a LayoutView.
        old_state, old_box = self.state, self.children[0]
        pending = ui.LayoutView(timeout=None)
        try:
            self.render(state, report)
            pending.add_item(old_box)
            await interaction.edit_original_response(view=self, allowed_mentions=NO_MENTIONS)
        except BaseException:
            pending.clear_items()
            self.state = old_state
            self.clear_items()
            self.add_item(old_box)
            raise
        finally:
            pending.stop()

    def bind(self, control, target):
        async def change(interaction):
            await self.navigate(interaction, control, target)
        control.callback = change
        return control

    def button(self, label, target, *, primary=False, disabled=False):
        style = discord.ButtonStyle.primary if primary else discord.ButtonStyle.secondary
        return self.bind(ui.Button(label=label, style=style, disabled=disabled), lambda: target)

    def filters(self, box, archives):
        s = self.state
        offset = min(s.offset, max(0, (len(archives) - 1) // ARCHIVE_PAGE * ARCHIVE_PAGE))
        seasons = (CURRENT, ALL, *archives[offset:offset + ARCHIVE_PAGE])
        choices = [discord.SelectOption(label=season_label(k), value=str(i), default=k == s.season)
                   for i, k in enumerate(seasons)]
        if offset:
            choices.append(discord.SelectOption(label="‹ Newer seasons", value="newer"))
        if offset + ARCHIVE_PAGE < len(archives):
            choices.append(discord.SelectOption(label="Older seasons ›", value="older"))
        menu = ui.Select(placeholder="Choose a season", options=choices)

        def selected():
            key = menu.values[0]
            if not any(key == option.value for option in choices):
                raise ValueError
            if key in ("older", "newer"):
                return replace(s, offset=offset + (ARCHIVE_PAGE if key == "older" else -ARCHIVE_PAGE))
            return s.filter(season=seasons[int(key)])

        box.add_item(ui.ActionRow(self.bind(menu, selected)))
        picker = ui.UserSelect(placeholder="Choose another player" if s.player_id else "Filter by player")

        def selected_player():
            user = picker.values[0]
            uid = int(str(getattr(user, "id", user)))
            if not 0 < uid < 2**63:
                raise ValueError
            return s.filter(player_id=uid)

        box.add_item(ui.ActionRow(self.bind(picker, selected_player)))
        dates = ui.Button(label="Dates" if not s.start else "Edit dates", emoji="📅")

        async def open_dates(i):
            if await self.allowed(i, dates):
                await i.response.send_modal(Dates(self, dates))

        dates.callback = open_dates
        actions = [dates]
        if s.player_id:
            actions.append(self.button("All players", s.filter(player_id=None)))
        if s.start:
            actions.append(self.button("All dates", s.filter(start=None, end=None)))
        if s.season != CURRENT or s.player_id or s.start or offset:
            actions.append(self.button("Reset", Search()))
        box.add_item(ui.ActionRow(*actions))

    def browse(self, report, notice):
        s, games = self.state, report.matches
        count = len(games)
        title = "Match history"
        summary = f"{count:,} completed {'match' if count == 1 else 'matches'}"
        if s.player_id and games:
            _, player = participant(games[0], s.player_id)
            title = safe(player.name, 32)
            wins = sum(participant(m, s.player_id)[0] == m.winner for m in games)
            summary += f"   ·   **{wins}W / {count - wins}L**"
        elif s.player_id:
            title = "Player history"
        box = ui.Container(accent_color=TEAL)
        heading = f"-# PCL   /   MATCH EXPLORER\n## {title}\n**{safe(season_label(s.season), 68)}**   ·   {s.date_label()}"
        box.add_item(ui.TextDisplay(heading + ("\n" + summary if report.player_available else "")))
        box.add_item(ui.Separator())
        if notice:
            box.add_item(ui.TextDisplay(notice))
        if not games:
            if not report.player_available:
                hint = "That player is unavailable. Choose a current PCL player or clear the player filter."
            elif s.start:
                hint = "No matches on these dates. Try a wider range or select **All dates**."
            else:
                hint = "No matching games in this selection. Try another season or player."
            box.add_item(ui.TextDisplay(hint))
        start = s.page * PAGE_SIZE
        for game in games[start:start + PAGE_SIZE]:
            dot, winner, _ = SIDES[game.winner]
            result = f"{winner} win"
            side, player = participant(game, s.player_id)
            if player:
                dot = SIDES[side][0]
                result = f"{'Win' if side == game.winner else 'Loss'} · {side.title()}"
                if player.role:
                    result += f" · {player.role}"
            info = played(game)
            if s.season == ALL:
                info += "   ·   " + safe(season_label(game.season), 60)
            elif game.blue_rating is not None and game.red_rating is not None:
                info += f"   ·   {abs(game.blue_rating - game.red_rating):,} rating gap"
            box.add_item(ui.Section(
                ui.TextDisplay(f"{dot}   **#{game.match_id}   ·   {result}**\n-# {info}"),
                accessory=self.button("View", replace(s, detail=detail_key(game)))))
        if games:
            pages = (count + PAGE_SIZE - 1) // PAGE_SIZE
            box.add_item(ui.Separator())
            box.add_item(ui.TextDisplay(f"-# Page {s.page + 1} of {pages}   ·   Newest first   ·   Match IDs by season"))
            if pages > 1:
                box.add_item(ui.ActionRow(
                    self.button("Previous", replace(s, page=s.page - 1), disabled=s.page == 0),
                    self.button("Next", replace(s, page=s.page + 1), disabled=s.page + 1 == pages)))
        self.filters(box, report.archives)
        return box

    def details(self, games, index):
        s, game = self.state, games[index]
        dot, winner, color = SIDES[game.winner]
        box = ui.Container(accent_color=color)
        box.add_item(ui.TextDisplay(f"-# PCL   /   {safe(season_label(game.season), 68)}   /   MATCH #{game.match_id}"
                                    f"\n## {dot} {winner} victory\n{played(game)}"))
        for team, players, rating in (("blue", game.blue, game.blue_rating), ("red", game.red, game.red_rating)):
            icon, name, _ = SIDES[team]
            total = f"   ·   {rating:,} rating" if rating is not None else ""
            lines = [f"### {icon} {name} team{total}"]
            for p in players:
                label = safe(p.name, 36)
                if s.player_id and p.discord_id == s.player_id:
                    label = f"**{label}**   ◀"
                lines.append(f"`{(p.role or '—'):<7}`   {label}")
            box.add_item(ui.Separator())
            box.add_item(ui.TextDisplay("\n".join(lines)))
        if game.base_change is not None:
            box.add_item(ui.Separator())
            box.add_item(ui.TextDisplay(f"Team base change   **±{abs(game.base_change):,}**\n"
                                        "-# Personal rating changes can differ with streaks."))
        box.add_item(ui.TextDisplay(f"-# Match {index + 1} of {len(games)} in this selection"))
        box.add_item(ui.ActionRow(
            self.button("Newer", replace(s, detail=detail_key(games[max(index - 1, 0)])), disabled=index == 0),
            self.button("Back to list", replace(s, detail=None), primary=True),
            self.button("Older", replace(s, detail=detail_key(games[min(index + 1, len(games) - 1)])),
                        disabled=index == len(games) - 1)))
        return box

    def render(self, state, report):
        games = report.matches
        notice = ""
        index = None
        if state.detail:
            index = next((i for i, game in enumerate(games) if detail_key(game) == state.detail), None)
            if index is None:
                # Never substitute a new result at the previous row's index.
                state = replace(state, detail=None)
                notice = "This result is no longer available. The list has been refreshed."
        page = (index // PAGE_SIZE if index is not None else
                min(max(state.page, 0), max(0, (len(games) - 1) // PAGE_SIZE)))
        self.state = replace(state, page=page)
        box = self.details(games, index) if index is not None else self.browse(report, notice)
        self.clear_items()
        self.add_item(box)

    async def on_timeout(self):
        async with self.lock:
            self.stop()
            for control in self.walk_children():
                if isinstance(control, (ui.Button, ui.Select, ui.UserSelect)):
                    control.disabled = True
            if self.message:
                try:
                    await self.message.edit(view=self, allowed_mentions=NO_MENTIONS)
                except discord.HTTPException:
                    pass


async def open_matches(ctx, target, guild_id):
    if not ctx.guild or ctx.guild.id != guild_id:
        return await ctx.send("Open `!matches` in the PCL server.", allowed_mentions=NO_MENTIONS)
    uid = None
    if target:
        token = re.fullmatch(r"<@!?(\d{1,19})>|(\d{1,19})", target.strip(), flags=re.ASCII)
        if not token or not 0 < (uid := int(token[1] or token[2])) < 2**63:
            return await ctx.send("Use `!matches` or `!matches @player`.", allowed_mentions=NO_MENTIONS)
    view = Explorer(ctx.guild, ctx.author.id, uid)
    try:
        view.render(view.state, await view.read(view.state))
    except (psycopg.Error, OSError, ValueError, RuntimeError) as exc:
        logging.warning("Match browser unavailable (%s)", type(exc).__name__)
        return await ctx.send(UNAVAILABLE, allowed_mentions=NO_MENTIONS)
    view.message = await ctx.send(view=view, allowed_mentions=NO_MENTIONS)
