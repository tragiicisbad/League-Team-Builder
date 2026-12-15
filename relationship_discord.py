"""Discord views over the read-only relationship service."""

import asyncio
import seasonal_title_discord as titles
import logging
import re

import discord
from discord.ext import commands
import psycopg

from opgg_profiles import league_of_graphs_url
from pcl_ratings import ROLES
from player_analytics import ALL, CURRENT, AnalyticsView, NO_MENTIONS
from player_relationships import MIN_GAMES, highlights, load_report, provisional, ranking
from profile_accounts import approved_profile_urls


TAB = "Synergy & Rivals"
BOARDS = {
    "Best Teammates": (True, "high"),
    "Worst Synergy": (True, "low"),
    "Rivals": (False, "low"),
    "Dominated Opponents": (False, "high"),
    "Frequent Opponents": (False, "frequent"),
}
PAGE = 6
ARCHIVE_PAGE = 21
COVERAGE = "Completed PCL 5v5 · Only verified or staff-confirmed history."


def safe(text):
    text = " ".join(str(text).split()).replace("<", "‹").replace(">", "›")
    text = re.sub(r"(?i)(https?://|www[.]|discord[.]gg/)", lambda m: m[0].replace(":", "∶").replace(".", "․"), text)
    # A bracketed span can swallow later emphasis in discord.py's Markdown matcher.
    text = text.replace("[", "［").replace("]", "］")
    return discord.utils.escape_markdown(discord.utils.escape_mentions(text), ignore_links=False)[:64]


def percent(wins, games):
    # Round once, to the nearest tenth of a percent, after ranking.
    tenths = (wins * 2000 + games) // (2 * games)
    return f"{tenths // 10}.{tenths % 10}%"


def record_line(row):
    return f"{row.games} games · {row.wins}W / {row.losses}L · {percent(row.wins, row.games)} WR"


def progress(row):
    if row.games >= MIN_GAMES:
        return "🏆 Qualified"
    left = MIN_GAMES - row.games
    return f"📊 Provisional · {row.games}/{MIN_GAMES} · {left} more to qualify"


def empty(report, filtered):
    if filtered and report.has_games:
        return "No games match these filters. Try All Time and All Roles."
    if report.has_records:
        return "No eligible historical games yet. Staff verification may unlock older results."
    return "No recorded PCL games found. Complete a PCL 5v5 to start tracking relationships."


def season_name(season):
    if season == ALL:
        return "All Time"
    if season == CURRENT:
        return "Current Season"
    return f"{safe(season[0])} · {safe(season[1])}"[:100]


def overview(embed, friends, foes, names, role=None):
    partner, best, worst = highlights(friends)
    frequent, dominated, rival = highlights(foes)
    if role:
        # Mirror the Rivals list, including its provisional ordering.
        qualified = ranking(foes, "low")
        rival = next(iter(qualified or provisional(foes, "low")), None)
    even = next(iter(ranking(foes, "even")), None)
    for title, uid, board in (
        ("🤝 Partner in Crime", partner, friends),
        ("💎 Dream Duo", best, friends),
        ("🍀 Bad Luck Charm", worst, friends),
        (f"⚔️ Lane Rival · {role}" if role else "⚔️ Arch Nemesis", rival, foes),
        ("👑 Most Dominated Opponent", dominated, foes),
        ("⚖️ Evenly Matched · closest to 50%", even, foes),
        ("🔁 Most Frequent Lane Opponent" if role else "🔁 Most Frequent Opponent", frequent, foes),
    ):
        if uid is not None:
            side = "Together" if board is friends else "Against"
            embed.add_field(name=title, value=f"**{names[uid]}**\n{side} · {record_line(board[uid])}"
                            + ("\n" + progress(board[uid]) if board[uid].games < MIN_GAMES else ""), inline=False)
    if not embed.fields:
        embed.add_field(name="No visible relationships", value="Try All Time and All Roles or play a recorded game.")
    embed.set_footer(text=f"Rate distinctions need {MIN_GAMES}+ games per pair. Tied extremes may be omitted.\n{COVERAGE}")


def pair_embed(pair, first, second, together, links, scope):
    symbol = "🤝" if together else "⚔️"
    join = " & " if together else " vs "
    embed = discord.Embed(title=f"{symbol} {first}{join}{second}", description=scope, color=discord.Color.teal())
    if links:
        embed.description += "\n" + " · ".join(links)
    record = pair.record
    embed.set_footer(text=COVERAGE)
    if not record.games:
        label = "on the same team" if together else "on opposing teams"
        embed.add_field(name="No eligible games", value=f"No verified records {label} for these filters.")
        return embed
    if together:
        embed.add_field(name="Games Together", value=record_line(record), inline=False)
    else:
        embed.description += f"\n**{record.games} opposing-team meetings**"
        for letter, name, wins in (("A", first, record.wins), ("B", second, record.losses)):
            embed.add_field(name=f"{letter} · {name}", value=f"{wins} wins · {percent(wins, record.games)}")
    embed.add_field(name="Qualification", value=progress(record), inline=False)
    if pair.recent:
        if together:
            streak = f"Current **{abs(pair.current)}{'W' if pair.current > 0 else 'L'}**"
            longest = f"Longest · {pair.longest_wins}W / {pair.longest_losses}L"
            recent = ["W" if won else "L" for won in pair.recent]
        else:
            streak = f"Current · **{first if pair.current > 0 else second}** · {abs(pair.current)} wins"
            longest = f"Longest wins · A {pair.longest_wins} / B {pair.longest_losses}"
            recent = ["A" if won else "B" for won in pair.recent]
        embed.add_field(name="Shared Streaks" if together else "Head-to-Head Streaks",
                        value=f"{streak}\n{longest}", inline=False)
        embed.add_field(name="Recent games · newest first" if together else "Recent winners · newest first",
                        value=f"`{' '.join(recent)}`", inline=False)
        if together:
            embed.add_field(name="First / most recent game", value=f"{pair.first} / {pair.last}", inline=False)
        else:
            embed.add_field(name="Last Encounter", value=f"{pair.last} · {first if pair.recent[0] else second} won",
                            inline=False)
    else:
        embed.description += "\nDates and streaks unavailable for this history."
    if pair.combinations:
        combo = ranking(pair.combinations, "frequent")[0]
        separator = " + " if together else " vs "
        line = f"{separator.join(combo)} · {record_line(pair.combinations[combo])}"
        embed.add_field(name="Most frequent roles" if together else "Most frequent opposing roles · A's record",
                        value=line, inline=False)
        if together:
            best = ranking(pair.combinations, "high")
            value = (f"{separator.join(best[0])} · {record_line(pair.combinations[best[0]])}"
                     if best else f"Requires {MIN_GAMES} games in one role combination.")
            embed.add_field(name="Best qualifying role combination", value=value, inline=False)
    else:
        embed.add_field(name="Role combinations", value="No games with both assignments recorded.", inline=False)
    return embed


class PlayerView(AnalyticsView):
    tabs = (*AnalyticsView.tabs, TAB, titles.TAB)

    def __init__(self, actor_id, member, *, board="Overview", other=None, together=True, **kwargs):
        kwargs.setdefault("records", [])
        super().__init__(actor_id, **kwargs)
        self.member, self.other, self.together = member, other, together
        if not getattr(member, "guild", None):
            self.tabs = AnalyticsView.tabs
        self.samples = "All"
        self.board = board
        self.archive_page = 0
        self.relationship_archives = []
        if self.overview is None:
            self.tab = TAB

    def switch(self, tab):
        if tab == titles.TAB:
            self.title_scope, self.titles_offset = None, 0
        if TAB in (tab, self.tab):
            self.season, self.archive_page = ALL, 0
            self.board = "Overview"
        super().switch(tab)

    def menu(self, label, entries, selected, change):
        control = discord.ui.Select(placeholder=label, options=[
            discord.SelectOption(label=text, value=str(i), default=value == selected)
            for i, (text, value) in enumerate(entries)
        ])
        self.bind(control, lambda: change(entries[int(control.values[0])][1]))

    def choose_season(self, value):
        if isinstance(value, int):
            self.archive_page += value
        else:
            self.filter_by(season=value)

    def choose_board(self, value):
        self.board, self.page = value, 0

    def cycle_samples(self):
        self.samples = {"All": "Qualified", "Qualified": "Provisional", "Provisional": "All"}[self.samples]
        self.page = 0

    def filters(self):
        if not self.other:
            self.menu("Relationship statistics", [(k, k) for k in ("Overview", *BOARDS)], self.board, self.choose_board)
        archives = self.relationship_archives
        self.archive_page = min(self.archive_page, max(0, (len(archives) - 1) // ARCHIVE_PAGE))
        start = self.archive_page * ARCHIVE_PAGE
        options = [(season_name(s), s) for s in (ALL, CURRENT, *archives[start:start + ARCHIVE_PAGE])]
        if start:
            options.append(("‹ Newer seasons", -1))
        if start + ARCHIVE_PAGE < len(archives):
            options.append(("Older seasons ›", 1))
        self.menu("Season", options, self.season, self.choose_season)
        self.menu("Selected player's assigned role", [(role or "All Roles", role) for role in (None, *ROLES)],
                  self.role, lambda role: self.filter_by(role=role))

    async def update(self, interaction):
        if self.tab == titles.TAB:
            await interaction.response.defer()
            embed = await titles.collection(self)
            return await interaction.edit_original_response(**self.page_payload(embed))
        if self.tab not in (TAB, "Overview"):
            return await super().update(interaction)
        await interaction.response.defer()
        if self.tab == "Overview":
            # Returning from a different tab must not republish a revoked link.
            try:
                links = await asyncio.to_thread(approved_profile_urls, [self.member.id])
            except (psycopg.Error, RuntimeError):
                links = {}
            embed = self.render().copy()
            embed.description = None
            for index, field in enumerate(embed.fields):
                if field.name == titles.TAB:
                    embed.remove_field(index)
                    break
            if value := await titles.profile_text(self.member.id, self.member.guild):
                embed.insert_field_at(0, name=titles.TAB, value=value, inline=False)
            if url := links.get(self.member.id):
                embed.description = f"[OP.GG]({url})"
                if graphs := league_of_graphs_url(url):
                    embed.description += f" • [League of Graphs]({graphs})"
                if embed.fields and embed.fields[-1].name == "OP.GG":
                    embed.remove_field(-1)
            elif not embed.fields or embed.fields[-1].name != "OP.GG":
                embed.add_field(name="OP.GG", value="Not linked", inline=True)
        else:
            embed = await self.relationships()
        await interaction.edit_original_response(**self.page_payload(embed))

    async def relationships(self):
        uid, other = self.member.id, self.other.id if self.other else None
        self.navigation()
        # Don't republish a selected member's details after a guild departure.
        guild = self.member.guild
        for key in (uid, other):
            if key and not guild.get_member(key):
                try:
                    await guild.fetch_member(key)
                except discord.HTTPException:
                    return discord.Embed(title="Player unavailable", description="Select a current server member.")
        try:
            report = await asyncio.to_thread(load_report, uid, self.season, self.role, other, self.together,
                                             guild_id=guild.id)
            if uid not in report.registered or (other and other not in report.registered):
                return discord.Embed(title="Player unavailable", description="Both registration and Discord standings eligibility are required.")
            urls = await asyncio.to_thread(approved_profile_urls, [uid, other]) if other else {}
        except (psycopg.Error, RuntimeError) as exc:
            logging.warning("Relationship lookup failed (%s)", type(exc).__name__)
            return discord.Embed(title="Relationship history unavailable", description="Please retry the command shortly.")
        self.relationship_archives = report.archives
        self.filters()
        first = safe((guild.get_member(uid) or self.member).display_name)
        scope = f"{season_name(self.season)} · {self.role or 'All Roles'}"
        filtered = self.role or self.season != ALL
        if other:
            second = safe((guild.get_member(other) or self.other).display_name)
            links = [f"[{label} · OP.GG]({urls[key]})" for key, label in ((uid, "A"), (other, "B")) if key in urls]
            if self.role:
                scope += f" ({first})"
            embed = pair_embed(report.pair, first, second, self.together, links, scope)
            if not report.pair.record.games and not report.summary.games:
                embed.set_field_at(0, name="No shared games", value=empty(report, filtered))
            if avatar := getattr(self.member, "display_avatar", None):
                embed.set_thumbnail(url=avatar.url)
            return embed
        summary = report.summary
        names = {key: safe(member.display_name) for key in report.registered if key != uid
                 and (member := self.member.guild.get_member(key)) is not None}
        friends = {key: row for key, row in summary.teammates.items() if key in names}
        foes = {key: row for key, row in summary.opponents.items() if key in names}
        title = TAB if self.board == "Overview" else self.board
        embed = discord.Embed(title=f"⚔️ {first}'s {title}", color=discord.Color.teal(),
                              description=f"{scope}\n**{summary.games} eligible matches** · {first}'s record")
        if avatar := getattr(self.member, "display_avatar", None):
            embed.set_thumbnail(url=avatar.url)
        if len(friends) + len(foes) < len(summary.teammates) + len(summary.opponents):
            embed.description += "\nUnavailable players hidden."
        if not summary.games:
            embed.description = f"{scope}\n{empty(report, filtered)}"
            embed.set_footer(text=f"Rate rankings unlock after {MIN_GAMES} games with the same player.")
            return embed
        if self.role and (self.board == "Overview" or not BOARDS[self.board][0]):
            embed.description += (f"\nOpponents count only in {self.role} vs {self.role} games."
                                  if foes else f"\nNo visible {self.role} vs {self.role} matchups.")
        if self.board == "Overview":
            overview(embed, friends, foes, names, self.role)
            return embed
        same_side, order = BOARDS[self.board]
        board = friends if same_side else foes
        self.button(f"Show · {self.samples}", self.cycle_samples)
        official = [k for k in ranking(board, order) if board[k].games >= MIN_GAMES]
        developing = provisional(board, order)
        ranked = ([] if self.samples == "Provisional" else official) + (
            [] if self.samples == "Qualified" else developing)
        pages = max(1, (len(ranked) + PAGE - 1) // PAGE)
        self.page = min(self.page, pages - 1)
        start = self.page * PAGE
        for i, key in enumerate(ranked[start:start + PAGE], start + 1):
            row = board[key]
            if row.games >= MIN_GAMES:
                title = f"🏆 #{i}  {names[key]}"
                value = record_line(row)
            else:
                title = f"📊 {names[key]}"
                value = f"{record_line(row)}\n{progress(row)[2:]}"
            embed.add_field(name=title, value=value, inline=False)
        if not ranked:
            embed.description += ("\nNo visible players for this list." if not board else
                                  "\nNo qualified pairs yet. Switch to All for provisional records."
                                  if developing else "\nNo provisional pairs. Switch to All.")
        embed.set_footer(text=f"{len(official)} qualifying · {len(developing)} provisional · Page {self.page + 1}/{pages}\n{COVERAGE}")
        self.button("Previous", lambda: setattr(self, "page", self.page - 1), disabled=self.page == 0)
        self.button("Next", lambda: setattr(self, "page", self.page + 1), disabled=self.page + 1 >= pages)
        return embed

async def resolve_member(ctx, value):
    # Resolve only explicit mentions or immutable IDs. Names can be ambiguous.
    match = re.fullmatch(r"<@!?(\d{1,19})>|(\d{1,19})", value, flags=re.ASCII)
    if not match:
        return None
    uid = int(match[1] or match[2])
    if not 0 < uid < 2**63:
        return None
    member = ctx.guild.get_member(uid)
    if not member:
        try:
            member = await ctx.guild.fetch_member(uid)
        except discord.HTTPException:
            return None
    return member


def register_relationships(bot, open_card=None):
    async def open_view(ctx, action, targets):
        pair = action in ("duo", "versus")
        if len(targets) not in ((1, 2) if pair else (0, 1)):
            usage = f"!{action} @player or !{action} @player1 @player2" if pair else f"!{action} [@player]"
            await ctx.send(f"Use `{usage}`.", allowed_mentions=NO_MENTIONS)
            return
        members = []
        for target in targets:
            member = await resolve_member(ctx, target)
            if member is None:
                await ctx.send("I couldn't find that server member. Use a player mention or Discord ID.",
                               allowed_mentions=NO_MENTIONS)
                return
            members.append(member)
        if len(members) < (2 if pair else 1):
            members.insert(0, ctx.author)
        if pair and members[0].id == members[1].id:
            await ctx.send("Choose two different players.", allowed_mentions=NO_MENTIONS)
            return
        from profile_card import ProfileCard
        board = "Best Teammates" if action == "synergy" else "Rivals"
        if not pair and open_card and await open_card(ctx, members[0], TAB, board):
            return
        view = ProfileCard(ctx.author.id, members[0], other=members[1] if pair else None,
                           together=action == "duo", board=board)
        await view.relationships()
        view.message = await ctx.send(view=view, allowed_mentions=NO_MENTIONS)

    @bot.command()
    @commands.guild_only()
    async def synergy(ctx, *targets):
        """Show best teammates for yourself or a mentioned player."""
        await open_view(ctx, "synergy", targets)

    @bot.command()
    @commands.guild_only()
    async def rivals(ctx, *targets):
        """Show rivals for yourself or a mentioned player."""
        await open_view(ctx, "rivals", targets)

    @bot.command()
    @commands.guild_only()
    async def duo(ctx, *targets):
        """Show games together for one mention and yourself or two mentions."""
        await open_view(ctx, "duo", targets)

    @bot.command()
    @commands.guild_only()
    async def versus(ctx, *targets):
        """Show opposing-team meetings for one mention and yourself or two mentions."""
        await open_view(ctx, "versus", targets)
