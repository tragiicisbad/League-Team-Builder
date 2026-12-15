"""Private explicit administration. No interface accepts a winner or an arbitrary score."""

import asyncio
import logging
import time
from types import SimpleNamespace

import discord
from discord.ext import commands

import database
from history_recovery_discord import authorized
from player_analytics import AnalyticsView, NO_MENTIONS, display
from seasonal_title_discord import board_embed, boards, label, members
from seasonal_titles import TITLES, VERSION
import seasonal_title_storage as store


async def publish(ctx, board):
    channel = ctx.channel
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != ctx.guild.id:
        raise store.Changed()
    embed = board_embed(board, True)
    mid = await asyncio.to_thread(store.reserve, board, channel.id, ctx.author.id)
    if mid:
        post = await channel.fetch_message(mid)
        if post.author.id != ctx.bot.user.id:
            raise store.Changed()
        await post.edit(embed=embed, allowed_mentions=NO_MENTIONS)
    else:
        post = await channel.send(embed=embed, allowed_mentions=NO_MENTIONS)
        await asyncio.to_thread(store.delivered, board["id"], post.id)
    return "Ceremony published."


class Private(AnalyticsView):
    def __init__(self, ctx, pages):
        super().__init__(ctx.author.id, records=[])
        self.ctx = ctx
        self.pages = pages
        self.expires = time.monotonic() + 180
        self.timeout = 180

    def render(self):
        self.clear_items()
        embed, action, run = self.pages[self.page]
        if len(self.pages) > 1:
            self.button("Previous", lambda: setattr(self, "page", self.page - 1), disabled=not self.page)
            self.button(
                "Next",
                lambda: setattr(self, "page", self.page + 1),
                disabled=self.page == len(self.pages) - 1,
            )
        if run:
            button = discord.ui.Button(label=action, style=discord.ButtonStyle.danger)

            async def confirm(i):
                async with self.lock:
                    if self.is_finished() or button not in self.children or i.user.id != self.actor_id:
                        return await i.response.send_message("Unavailable", ephemeral=True)
                    await i.response.defer()
                    self.stop()
                    try:
                        if (
                            not await authorized(self.ctx.guild, i.user.id)
                            or time.monotonic() >= self.expires
                        ):
                            raise store.Changed()
                        text = await run()
                    except store.Changed:
                        text = "Access, destination or evidence changed. Request a fresh preview and check seasonal status."
                    except Exception as exc:
                        logging.error("Seasonal action failed (%s)", type(exc).__name__)
                        text = "Could not verify completion. Check seasonal status and the archive before retrying."
                    await i.edit_original_response(
                        content=text, embed=None, view=None, allowed_mentions=NO_MENTIONS
                    )

            button.callback = confirm
            self.add_item(button)
        self.button("Close", self.stop)
        return embed

    async def update(self, i):
        await i.response.defer()
        if (
            self.is_finished()
            or time.monotonic() >= self.expires
            or not await authorized(self.ctx.guild, i.user.id)
        ):
            self.stop()
            return await i.edit_original_response(content="Closed", embed=None, view=None)
        await i.edit_original_response(embed=self.render(), view=self, allowed_mentions=NO_MENTIONS)


async def private(ctx, pages):
    if not pages:
        pages = [(discord.Embed(title="No eligible seasons for this action."), None, None)]
    if not await authorized(ctx.guild, ctx.author.id):
        return
    view = Private(ctx, pages)
    try:
        view.message = await ctx.author.send(embed=view.render(), view=view, allowed_mentions=NO_MENTIONS)
    except discord.HTTPException:
        await ctx.send("Private delivery unavailable. Enable DMs and try again.")


def diagnostics(b):
    e = board_embed(b)
    issues = " · ".join(f"{name} ×{n}" for name, n in b["issues"].items())
    missing = ", ".join(TITLES[k][0] for k in b["unavailable"])
    count = sum(a["uid"] is not None for a in b["awards"].values())
    e.add_field(
        name=f"Evidence · {count}/10 held · v{b['version']}",
        value=f"{issues or 'No detected conflicts'}\nUnavailable · {missing or 'None'}",
        inline=False,
    )
    if "unstoppable" in b["unavailable"]:
        w, l = b["observed"]
        e.add_field(
            name="Partial streak evidence only",
            value=f"Observed segment · {w} straight wins / {l} straight losses. Season maximum unverified.",
            inline=False,
        )
    return e


async def rollover_preview(ctx, name, lock, finish):
    if not await authorized(ctx.guild, ctx.author.id):
        return
    if not name.strip() or len(name) > 80 or "@" in name or "\n" in name:
        return await ctx.send("Choose a short season name without mentions.")
    b = (await boards(ctx.guild, False))[0]
    token = store.rollover_token(name, b)
    e = diagnostics(b)
    e.title = "Finalize " + display(name) + " and reset this season?"
    e.set_footer(
        text="Archives standings and titles, resets results and rounds role ratings down • No ceremony sent"
    )

    async def commit():
        async with lock:
            if not await authorized(ctx.guild, ctx.author.id):
                raise store.Changed()
            result = await asyncio.to_thread(
                database.full_season_rollover,
                name,
                gid=ctx.guild.id,
                members=members(ctx.guild),
                token=token,
                actor=ctx.author.id,
            )
            await finish(ctx, result)
        return "Season finalized."

    await private(ctx, [(e, "Confirm rollover", commit if b["games"] else None)])


async def panel(ctx, action):
    if not await authorized(ctx.guild, ctx.author.id):
        return
    live, *past = await boards(ctx.guild, False)
    pages = []
    if action in ("audit", "backfill"):
        if action == "audit":
            e = diagnostics(live)
            e.title = "PCL | Read-only title audit"
            e.description += (
                f"\n{len(past)} finalized seasons • Browse archived results and projections below."
            )
            pages.append((e, None, None))
            for b in past:
                e = diagnostics(b)
                e.title = "Finalized · " + label(b)
                pages.append((e, None, None))
        for pair in await asyncio.to_thread(store.preview, action == "audit"):
            b, old = pair
            e = diagnostics(b)
            e.title = "Correction preview" if old else "Archive preview"
            e.set_footer(
                text="Legacy archives use registered standings. Final Discord membership was not recorded."
            )
            if old and b["unavailable"]:
                e.title = "Changed archive · insufficient evidence to correct"
            if old:
                changed = [k for k in TITLES if b["awards"][k] != old["awards"][k]]
                e.add_field(
                    name="Prior results affected",
                    value="\n".join(f"{k} · {old['awards'][k]['uid'] or 'vacant'}" for k in changed)
                    or "Evidence only",
                )

            async def commit(token=store.digest([pair]), key=(b["name"], b["archived"])):
                await asyncio.to_thread(store.apply, token, ctx.author.id, key)
                return "Archive saved. Use seasonalannounce to refresh a published ceremony."

            pages.append(
                (
                    e,
                    "Confirm correction" if old else "Confirm backfill",
                    commit if action == "backfill" else None,
                )
            )
    elif action == "announce":
        for b in past:
            e = board_embed(b, True)
            e.add_field(name="Publish or edit in", value=ctx.channel.mention)
            pages.append((e, "Publish / refresh", lambda b=b: publish(ctx, b)))
    elif action == "refresh":

        async def refresh():
            await boards(ctx.guild)
            if not await ctx.bot.seasonal_standings_service().update():
                return "Standings message unavailable. Check guild access."
            return "Provisional standings refreshed."

        pages.append((diagnostics(live), "Refresh standings", refresh))
    else:
        e = diagnostics(live)
        e.title = "Season end preview • No changes"
        if action == "status":
            total, pending, events = await asyncio.to_thread(store.health)
            e.title = f"Seasonal status · v{VERSION}"
            e.add_field(
                name="Archive",
                value=f"{total} finalized · {events} audit events · {pending} uncertain deliveries",
            )
        pages.append((e, None, None))
    await private(ctx, pages)


def register(bot):
    async def read(guild, save=False):
        return await boards(guild, save)

    bot.staff_dashboard_seasonal_titles = SimpleNamespace(
        read=read, render=board_embed, diagnostics=diagnostics, panel=panel
    )

    def install(action):
        @bot.command(name="seasonal" + action)
        @commands.guild_only()
        async def command(ctx):
            try:
                await panel(ctx, action)
            except (store.Changed, database.psycopg.Error) as exc:
                logging.warning("Seasonal %s failed (%s)", action, type(exc).__name__)
                await ctx.send("Seasonal data unavailable. Check guild member access and database readiness.")

    for action in ("audit", "backfill", "preview", "status", "refresh", "announce"):
        install(action)
