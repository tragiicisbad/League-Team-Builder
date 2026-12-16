"""Player status and staff review. Prefix commands send their results by DM only."""
import pcl_ui
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json

import discord
import psycopg

from database import connect, membership_guild_id
import queue_enforcement as penalties
from ticket_activity import record_event


ERRORS = (ValueError, discord.HTTPException, psycopg.Error, OSError)
ACTIONS = {"forgive": "Strike forgiven", "clear": "Cooldown removed", "resolve": "Queue review resolved"}
ACTIVE_GAME_NOTICE = "You're playing in another match. Wait for its result before joining this queue."


def in_game(game, uid):
    """A saved match reserves its roster, never the waitlist. JSON stringifies player keys."""
    if not game:
        return False
    players = game.get("players", {})
    return (uid in players or str(uid) in players
            or any(p["discord_id"] == uid for side in ("blue", "red") for p in game.get(side, ())))


def now():
    return datetime.now(timezone.utc)


def preview(current, action, generation, at):
    if action == "resolve" and current.review:
        return replace(current, review=False)
    if action == "clear" and current.until:
        return replace(current, until=None, cleared=at)
    if action == "forgive" and any(row[0] == generation for row in current.misses):
        remaining = tuple(row for row in current.misses if row[0] != generation)
        until = None
        if current.until and remaining:
            _, latest, raw = remaining[-1]
            minutes = json.loads(raw)["minutes"]
            if len(remaining) <= len(minutes) and (not current.cleared or latest > current.cleared):
                candidate = latest + timedelta(minutes=minutes[len(remaining) - 1])
                if candidate > at:
                    until = min(current.until, candidate)
        return replace(current, misses=remaining, until=until)
    raise ValueError("No eligible action. Refresh the player's queue status.")


def apply(db, guild, uid, actor, action, generation, expected, reason, at):
    if not reason.strip() or actor == uid:
        raise ValueError("A separate moderator and private reason are required.")
    current = penalties.status(db, guild, uid, at, lock=True)
    if current != expected:
        raise ValueError("The record changed. Open a fresh preview.")
    updated = preview(current, action, generation, at)
    if action == "forgive":
        db.execute("""UPDATE pcl_queue_misses SET forgiven_at=%s,forgiven_by=%s,reason=%s
            WHERE guild_id=%s AND player=%s AND generation=%s AND forgiven_at IS NULL""",
            (at, actor, reason, guild, uid, generation))
    db.execute("""UPDATE pcl_queue_limits SET until_at=%s,review=%s,cleared_at=%s,version=version+1
        WHERE guild_id=%s AND player=%s""", (updated.until, updated.review, updated.cleared, guild, uid))
    db.execute("""UPDATE pcl_queue_misses SET notice='private status'
        WHERE guild_id=%s AND player=%s AND notice='queued'""", (guild, uid))
    record_event(db, f"discipline:action:{guild}:{uid}:{current.version}", guild, ACTIONS[action],
                 {"Player": f"<@{uid}>", "Actor": f"<@{actor}>", "Reason": reason,
                  "Check": generation or "Queue restriction", "Outcome": summary(updated)})
    return updated


def summary(state):
    lines = [f"{len(state.misses)} active misses in 24h"]
    if state.until:
        lines.append(f"Cooldown ends <t:{int(state.until.timestamp())}:R>")
    if state.review:
        lines.append("Mandatory review required")
    if not state.restriction:
        lines.append("No queue penalty")
    return "\n".join(lines)


def describe(uid, state, eligibility):
    config = penalties.policy()
    embed = discord.Embed(title="PCL • Queue status", color=discord.Color.blue(),
                          description=f"<@{uid}>\n{summary(state)}")
    access = eligibility(uid)
    if config.enabled and state.restriction:
        access = state.restriction
    embed.add_field(name="Eligibility", value=access or "Eligible for queue admission", inline=False)
    if state.misses:
        embed.add_field(name="Recent checks • rolling expiry", inline=False, value="\n".join(
            f"Missed <t:{int(stamp.timestamp())}:f> • expires <t:{int(stamp.timestamp()) + 86400}:R>"
            for _, stamp, _ in reversed(state.misses[-10:])))
    label = "Enabled" if config.enabled else "Disabled"
    embed.add_field(name=f"Policy • {label}", inline=False,
                    value=f"1 warning • 2–4 cooldowns of {', '.join(map(str, config.minutes[1:]))} minutes"
                          " • 5+ staff review")
    return embed


def dashboard(db, guild, page, at):
    rows = db.execute("""SELECT detail,stamp FROM (
        SELECT 0 AS section, player AS seq, until_at AS stamp,
               '<@' || player || '> ' || CASE WHEN review THEN 'Review required' ELSE 'Cooldown ends' END AS detail
        FROM pcl_queue_limits WHERE guild_id=%s AND (review OR until_at>%s)
        UNION ALL
        SELECT 1, 0, created_at, title || ' • ' || (details::jsonb->>'Player')
        FROM ticket_activity WHERE guild_id=%s AND event_key LIKE 'discipline:%%' AND created_at>%s
    ) dashboard ORDER BY section,stamp DESC NULLS FIRST,seq,detail LIMIT 11 OFFSET %s""",
        (guild, at, guild, at - timedelta(hours=24), page * 10)).fetchall()
    lines = [detail + (f" <t:{int(stamp.timestamp())}:R>" if stamp else "") for detail, stamp in rows[:10]]
    embed = discord.Embed(title=f"PCL • Queue penalties • Page {page + 1}",
                          description="\n".join(lines) or "No active restrictions or recent events.",
                          color=discord.Color.blue())
    embed.set_footer(text="Active restrictions first • Activity from the past 24 hours")
    return embed, len(rows) > 10


async def authorize(guild, actor, uid, staff_check):
    if guild.id != membership_guild_id() or actor == uid:
        raise ValueError("Another authorized moderator must review this player.")
    member = await guild.fetch_member(actor)
    if member.id != actor or member.bot or not staff_check(member):
        raise ValueError("Staff access required.")


def error(exc):
    return str(exc) if isinstance(exc, ValueError) else "Unable to verify queue records. Please retry."


class StaffView(pcl_ui.View):
    def __init__(self, guild, actor, staff_check, uid=None):
        super().__init__(timeout=180)
        self.guild, self.actor, self.staff_check, self.uid = guild, actor, staff_check, uid

    async def check(self, interaction):
        if interaction.user.id != self.actor:
            raise ValueError("This action belongs to another moderator.")
        await authorize(self.guild, self.actor, self.uid, self.staff_check)


class Dashboard(StaffView):
    page = 0

    def render(self):
        with connect() as db:
            embed, more = dashboard(db, self.guild.id, self.page, now())
        self.previous.disabled = self.page == 0
        self.next_page.disabled = not more
        return embed

    async def move(self, interaction, direction):
        try:
            await self.check(interaction)
            self.page = max(0, self.page + direction)
            await interaction.response.edit_message(**pcl_ui.card(embed=self.render(),
                view=self,
                edit=True))
        except ERRORS as exc:
            await interaction.response.send_message(error(exc), ephemeral=True)

    @discord.ui.button(label="Previous")
    async def previous(self, interaction, button):
        await self.move(interaction, -1)

    @discord.ui.button(label="Next")
    async def next_page(self, interaction, button):
        await self.move(interaction, 1)


class Decision(StaffView):
    def __init__(self, guild, actor, staff_check, uid, action, current):
        super().__init__(guild, actor, staff_check, uid)
        self.action, self.expected = action, current
        self.generation = None
        if action == "forgive":
            if not current.misses:
                raise ValueError("No active strikes.")
            self.remove_item(self.reason)
            options = [discord.SelectOption(label=f"{stamp:%Y-%m-%d %H:%M UTC} • {key[:8]}", value=key)
                       for key, stamp, _ in reversed(current.misses[-25:])]
            select = discord.ui.Select(placeholder="Select a missed check to forgive", options=options)

            async def choose(interaction):
                await self.show(interaction, select.values[0])
            select.callback = choose
            self.add_item(select)
        else:
            preview(current, action, None, now())

    async def show(self, interaction, generation):
        try:
            await self.check(interaction)
            await interaction.response.send_modal(Reason(self, generation))
        except ERRORS as exc:
            await interaction.response.send_message(error(exc), ephemeral=True)

    @discord.ui.button(label="Enter private reason", style=discord.ButtonStyle.primary)
    async def reason(self, interaction, button):
        await self.show(interaction, None)


class Reason(discord.ui.Modal, title="Queue decision"):
    note = discord.ui.TextInput(label="Private reason", max_length=600, style=discord.TextStyle.paragraph)

    def __init__(self, view, generation):
        super().__init__(timeout=180)
        self.view, self.generation = view, generation

    async def on_submit(self, interaction):
        view = self.view
        try:
            await view.check(interaction)
            if not self.note.value.strip():
                raise ValueError("Enter a reason.")
            after = preview(view.expected, view.action, self.generation, now())
            text = (f"**{ACTIONS[view.action]} • <@{view.uid}>**\nBefore\n{summary(view.expected)}"
                    f"\n\nAfter confirmation\n{summary(after)}")
            await interaction.response.send_message(**pcl_ui.card(content=text,
                view=Confirm(view, self.generation, self.note.value),
                allowed_mentions=discord.AllowedMentions.none()))
        except ERRORS as exc:
            await interaction.response.send_message(error(exc), ephemeral=True)


class Confirm(StaffView):
    def __init__(self, view, generation, reason):
        super().__init__(view.guild, view.actor, view.staff_check, view.uid)
        self.action, self.expected = view.action, view.expected
        self.generation, self.reason = generation, reason

    @discord.ui.button(label="Confirm decision", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        await interaction.response.defer()
        try:
            await self.check(interaction)
            with connect() as db:
                updated = apply(db, self.guild.id, self.uid, self.actor, self.action, self.generation,
                                self.expected, self.reason, now())
            text = f"{ACTIONS[self.action]}.\n{summary(updated)}"
        except ERRORS as exc:
            text = error(exc)
        await interaction.edit_original_response(**pcl_ui.card(content=text,
            edit=True))
        self.stop()

    @discord.ui.button(label="Cancel")
    async def cancel(self, interaction, button):
        await interaction.response.edit_message(**pcl_ui.card(content='Decision cancelled.',
            edit=True))
        self.stop()


def register(bot, staff_check, eligibility):
    async def send(ctx, target=None, action=None):
        guild = bot.get_guild(membership_guild_id()) if membership_guild_id() else None
        uid = target.id if target else ctx.author.id
        try:
            if not guild or (ctx.guild and ctx.guild.id != guild.id):
                raise ValueError("Queue management is unavailable here.")
            if action or target:
                await authorize(guild, ctx.author.id, target.id if target else None, staff_check)
            if action == "dashboard":
                view = Dashboard(guild, ctx.author.id, staff_check)
                embed = view.render()
            else:
                with connect() as db:
                    current = penalties.status(db, guild.id, uid, now())
                embed = describe(uid, current, eligibility)
                view = Decision(guild, ctx.author.id, staff_check, uid, action, current) if action else None
            if ctx.interaction:
                await ctx.send(ephemeral=True, **pcl_ui.card(embed=embed))
            else:
                await ctx.author.send(**pcl_ui.card(embed=embed,
                    view=view,
                    allowed_mentions=discord.AllowedMentions.none()))
        except discord.Forbidden:
            if ctx.guild:
                await ctx.send("Enable direct messages for private command replies.", delete_after=10)
        except ERRORS as exc:
            try:
                if ctx.interaction:
                    await ctx.send(error(exc), ephemeral=True)
                else:
                    await ctx.author.send(error(exc))
            except discord.HTTPException:
                pass

    @bot.hybrid_command(name="cooldown", aliases=["strikes"], description="Check your queue eligibility privately")
    async def cooldown(ctx):
        await send(ctx)

    @bot.command(name="queuestatus")
    async def queue_status(ctx, player: discord.Member):
        await send(ctx, player)

    @bot.command(name="forgive")
    async def forgive(ctx, player: discord.Member):
        await send(ctx, player, "forgive")

    @bot.command(name="clearcooldown")
    async def clear_cooldown(ctx, player: discord.Member):
        await send(ctx, player, "clear")

    @bot.command(name="resolvequeuereview")
    async def resolve_review(ctx, player: discord.Member):
        await send(ctx, player, "resolve")

    @bot.command(name="queuepenalties")
    async def queue_penalties(ctx):
        await send(ctx, action="dashboard")
