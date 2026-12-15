"""Private, scoped administrator controls. No grants and no result editing."""

import asyncio
from contextlib import suppress
import logging
import time

import discord
from discord.ext import commands

from achievement_catalog import CATALOG, DEFERRED, VERSION, titles, validate
import achievement_recovery as recovery
import achievement_storage as store
import database
from player_analytics import NO_MENTIONS


async def allowed(guild, uid):
    if not guild or guild.id != database.membership_guild_id():
        return False
    try:
        member = await guild.fetch_member(uid)
        return guild.owner_id == uid or member.guild_permissions.administrator
    except discord.HTTPException:
        return False


class Console(discord.ui.View):
    def __init__(self, ctx, message):
        super().__init__(timeout=300)
        self.ctx, self.message = ctx, message
        self.uid = ctx.author.id
        self.lock = asyncio.Lock()
        self.expires = time.monotonic() + 300

    async def on_timeout(self):
        async with self.lock:
            try:
                await self.message.edit(content="Review expired.", embed=None, view=None)
            except discord.HTTPException:
                pass

    async def access(self):
        return time.monotonic() < self.expires and await allowed(self.ctx.guild, self.uid)

    def button(self, label, action, danger=False):
        control = discord.ui.Button(
            label=label, style=discord.ButtonStyle.danger if danger else discord.ButtonStyle.secondary
        )

        async def click(interaction):
            if interaction.guild is not None or interaction.user.id != self.uid:
                return await interaction.response.send_message("Private review only.", ephemeral=True)
            await interaction.response.defer()
            async with self.lock:
                if self.is_finished() or control not in self.children or not await self.access():
                    return await interaction.followup.send("Unavailable or expired.", ephemeral=True)
                await self.run(action)

        control.callback = click
        self.add_item(control)

    async def run(self, action):
        try:
            await action()
        except Exception as exc:
            logging.warning("Achievement administration failed (%s)", type(exc).__name__)
            reason = str(exc) if isinstance(exc, store.Changed) else "Check achievement status and retry."
            await self.show("Review stopped", reason)

    async def show(self, title, description, actions=()):
        self.clear_items()
        for args in actions:
            self.button(*args)
        if title != "Achievement administration":
            self.button("Dashboard", self.status)
        await self.message.edit(
            content=None,
            embed=discord.Embed(title=title, description=description[:4000], color=discord.Color.teal()),
            view=self,
            allowed_mentions=NO_MENTIONS,
        )

    def authorize(self):
        loop = asyncio.get_running_loop()

        def check():
            return asyncio.run_coroutine_threadsafe(self.access(), loop).result(timeout=6)

        return check

    async def work(self, func, *args):
        self.clear_items()
        await self.message.edit(content="Reading achievement evidence…", embed=None, view=None)
        stages = []
        task = asyncio.create_task(asyncio.to_thread(func, *args, stages.append))
        start = time.monotonic()
        while not (await asyncio.wait([task], timeout=8))[0]:
            label = stages[-1] if stages else "Working…"
            with suppress(discord.HTTPException):
                await self.message.edit(content=f"{label} · {int(time.monotonic() - start)}s")
        return task.result()

    async def audit(self, writable=False, target=None):
        plan = await self.work(recovery.preview, self.uid, target)
        summary = (
            f"Server registrations · {plan.registered}\nServer games eligible · {plan.games} · Excluded keys · {plan.excluded}\n"
            f"Players with evidence · {plan.players}\nProjected unlocks · {plan.awards} · Titles · {plan.titles}\n"
            f"Added · {plan.added} · Removed · {plan.lost}\nDeferred goals · {len(DEFERRED)}\n"
            "No changes applied. Historical notifications and first announcements suppressed."
        )
        if target:
            summary += (
                f"\nPlayer and award totals cover only <@{target}> using previously processed evidence."
            )
        actions = []
        if writable:
            summary += f"\nBatch `{plan.batch}` · Expires with this session."

            async def confirm():
                changed = await self.work(recovery.confirm, plan, self.uid, self.authorize())
                await self.show(
                    "Projection updated", f"Batch `{plan.batch}` · {changed} changed collections."
                )

            actions = [
                ("Confirm repair" if target else "Confirm backfill", confirm, True),
                ("Cancel", self.status),
            ]
        await self.show(
            "Achievement preview" if writable else "Read-only achievement audit", summary, actions
        )

    async def log(self, target=None, page=0):
        rows = await asyncio.to_thread(recovery.history, target, page)
        lines = []
        for date, action, actor, batch, added, lost, version, removed, channel, changed in rows[:6]:

            def names(values):
                if isinstance(values, list):
                    return ", ".join(CATALOG[k].name if k in CATALOG else k for k in values[:8]) or "none"
                return str(values or 0)

            lines.append(
                f"**{date:%Y-%m-%d %H:%M} · {action}** v{version} · {actor or 'worker'}\n"
                f"{batch or ''} · Added {names(added)} · Removed {names(lost)}"
            )
            if removed:
                lines.append(
                    "Withdrawn evidence · "
                    + ", ".join(f"#{number} ({source})" for _, number, source in removed[:5])
                )
            if action == "announcements":
                lines.append(f"Announcement channel · {channel or 'disabled'}")
            if changed:
                lines.append(f"{changed} changed collections")
        actions = []
        if page:
            actions.append(("Previous", lambda: self.log(target, page - 1)))
        if len(rows) > 6:
            actions.append(("Next", lambda: self.log(target, page + 1)))
        if target:
            actions.append(("Preview repair", lambda: self.audit(True, target)))
        await self.show("Achievement history", "\n".join(lines) or "No activity.", actions)

    async def configure(self, channel):
        async def save():
            await asyncio.to_thread(recovery.configure, self.uid, channel, self.authorize())
            await self.status()

        if channel:
            dest = self.ctx.guild.get_channel(channel)
            if (
                not isinstance(dest, discord.TextChannel)
                or not dest.permissions_for(self.ctx.guild.me).send_messages
            ):
                raise store.Changed("Run the command in a writable server text channel.")
        await self.show(
            "Public announcements",
            f"Enable eligible firsts in <#{channel}>?" if channel else "Disable public firsts?",
            [("Confirm change", save, True), ("Cancel", self.status)],
        )

    async def retry(self):
        async def run():
            changed = await asyncio.to_thread(store.process, self.uid, self.authorize())
            await self.show("Retry completed", f"{changed} collections updated.")

        await self.show(
            "Retry queued events",
            "Process pending result changes now? Failed DMs will not be resent.",
            [("Confirm retry", run, True), ("Cancel", self.status)],
        )

    async def status(self):
        validate(list(CATALOG.values()), titles)
        baseline, version, healthy, error, channel, jobs, players, failed, pending = await asyncio.to_thread(
            recovery.status
        )
        worker = getattr(self.ctx.bot, "achievement_worker", None)
        state = "running" if worker and not worker.done() else "offline"
        await self.show(
            "Achievement administration",
            f"Catalog v{VERSION} validated · {len(CATALOG)} goals · {len(titles)} titles\n"
            f"Worker {state} · Stored v{version} · Historical baseline {baseline}\n"
            f"{players} profiles · {jobs} queued changes · Last projection {healthy or 'none'}\n"
            f"Last error · {error or 'none'} · {failed} failed or uncertain deliveries · {pending} pending\n"
            f"Announcements · {channel or 'off'}\nUse !achievementlog @player to inspect and repair one collection.",
            [
                ("Read-only audit", self.audit),
                ("Preview backfill", lambda: self.audit(True)),
                ("Batch log", self.log),
                ("Retry events", self.retry),
                ("Set this channel", lambda: self.configure(self.ctx.channel.id)),
                ("Disable announcements", lambda: self.configure(None)),
            ],
        )


def register(bot):
    from relationship_discord import resolve_member

    @bot.command(
        name="achievementadmin",
        aliases=[
            "achievementaudit",
            "achievementbackfill",
            "achievementstatus",
            "achievementreconcile",
            "achievementlog",
        ],
    )
    @commands.guild_only()
    async def administration(ctx, *args):
        if not await allowed(ctx.guild, ctx.author.id):
            return await ctx.send("PCL server Administrator access required.")
        try:
            message = await ctx.author.send("Starting private achievement review…")
        except discord.HTTPException:
            return await ctx.send("Enable direct messages and try again.")
        console = Console(ctx, message)
        command = ctx.invoked_with.lower()
        if command in ("achievementlog", "achievementreconcile"):
            member = await resolve_member(ctx, args[0]) if len(args) == 1 else None
            if not member:
                return await message.edit(content="Choose a registered server member by mention.")
            return await console.run(
                lambda: (
                    console.log(member.id) if command == "achievementlog" else console.audit(True, member.id)
                )
            )
        if command in ("achievementbackfill", "achievementaudit"):
            return await console.run(lambda: console.audit(command == "achievementbackfill"))
        await console.run(console.status)
