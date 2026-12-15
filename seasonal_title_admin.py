"""Private explicit administration. No interface accepts a winner or an arbitrary score."""

import pcl_ui
import asyncio
import logging
import time
from types import SimpleNamespace

import discord
from discord.ext import commands

import database
from history_recovery_discord import authorized
from player_analytics import AnalyticsView, NO_MENTIONS, display
from seasonal_title_discord import board_embed, boards, members
from seasonal_titles import TITLES, VERSION, Standing, qualification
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
        await post.edit(**pcl_ui.card(embed=embed,
            allowed_mentions=NO_MENTIONS,
            edit=True))
    else:
        post = await channel.send(**pcl_ui.card(embed=embed,
            allowed_mentions=NO_MENTIONS))
        await asyncio.to_thread(store.delivered, board["id"], post.id)
    return "Ceremony published."


class Private(pcl_ui.Integrated, AnalyticsView):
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
                    await i.edit_original_response(**pcl_ui.card(content=text,
                        allowed_mentions=NO_MENTIONS,
                        edit=True))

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
            return await i.edit_original_response(**pcl_ui.card(content='Closed',
                edit=True))
        await i.edit_original_response(**pcl_ui.card(embed=self.render(),
            view=self,
            allowed_mentions=NO_MENTIONS,
            edit=True))


async def private(ctx, pages):
    if not pages:
        pages = [(discord.Embed(title="No eligible seasons for this action."), None, None)]
    if not await authorized(ctx.guild, ctx.author.id):
        return
    view = Private(ctx, pages)
    try:
        view.message = await ctx.author.send(**pcl_ui.card(embed=view.render(),
            view=view,
            allowed_mentions=NO_MENTIONS))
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
    grinder = b["awards"]["grinder"]
    if grinder["uid"]:
        e.add_field(
            name="Grinder totals",
            value=f"{grinder['w']}W / {grinder['l']}L · {grinder['w'] + grinder['l']} GP",
        )
    e.add_field(
        name="Official seasonal player records",
        inline=False,
        value=f"{b.get('registered', '—')} registered · {b['participants']} eligible with games · 1 GP minimum, 20 for rate titles\n"
        + (
            "Full streak coverage"
            if b.get("complete")
            else "Partial streak tracking · titles vacant until next season"
        )
        + f"\nLast successful refresh · {b.get('refreshed') or 'Awaiting first refresh'}",
    )
    return e


def player_diagnostics(b, member, complete=True):
    row, players = b["audit"]
    uid = member.id
    verified = any(r.name == "Verified" for r in member.roles)
    e = discord.Embed(
        title="Seasonal Statistics · " + display(member.display_name, 60),
        color=0xE9B949,
        description=f"<@{uid}> · ID {uid} · Official player records · v{VERSION}",
    )
    if not row:
        e.description += "\nNot registered · ineligible for all titles."
        return e
    p = Standing(*row[:8])
    reasons = []
    if not complete:
        reasons.append("Member list unavailable · standings paused")
    if member.bot:
        reasons.append("Bot account")
    if 900001 <= uid <= 900010:
        reasons.append("Test registration")
    if not verified:
        reasons.append("Missing Verified role")
    if not row[9]:
        reasons.append("Marked departed")
    if row[10]:
        reasons.append("Return approval pending")
    if not reasons and p not in players:
        reasons.append("Missing or invalid seasonal records")
    e.add_field(
        name="Registered · membership",
        inline=False,
        value=f"Present in standings · {row[9]} · Verified · {verified} · Return blocked · {row[10]}\n"
        + (" · ".join(reasons) or "Eligible"),
    )
    if None in (p.w, p.l):
        return e
    rate = f"{p.w}/{p.games} ({float(p.rate) * 100:.2f}%)" if p.games else "—"
    e.add_field(
        name=f"{p.games} GP · {p.w}W / {p.l}L · {rate}",
        inline=False,
        value=f"Overall {p.rating} · Season change {p.delta} · Current streak {p.streak}\n"
        f"Best W {p.best} · Best L {p.worst} · " + ("Full season" if b["complete"] else "Partial tracking"),
    )
    for key, (name, _, _) in TITLES.items():
        owner = b["awards"][key]["uid"]
        status = (
            "Cannot verify"
            if not complete
            else "Ineligible"
            if reasons
            else qualification(key, p, players, b)
        )
        leader = (
            "Unavailable"
            if not complete
            else "Holding"
            if owner == uid
            else f"<@{owner}>"
            if owner
            else "Unclaimed"
        )
        e.add_field(name=name, value=f"{status} · {leader}", inline=False)
    return e


async def rollover_preview(ctx, name, lock, finish):
    if not await authorized(ctx.guild, ctx.author.id):
        return
    if not name.strip() or len(name) > 80 or "@" in name or "\n" in name:
        return await ctx.send("Choose a short season name without mentions.")
    try:
        b = (await boards(ctx.guild, False))[0]
    except store.Changed:
        return await private(
            ctx,
            [
                (
                    discord.Embed(
                        title="Rollover paused",
                        description="Wait for complete PCL membership and the Verified role.",
                    ),
                    None,
                    None,
                )
            ],
        )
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
    if action == "audit":
        e = diagnostics(live)
        e.title = "PCL | Seasonal Title Audit"
        pages.append((e, None, None))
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

    @bot.command(name="seasonalaudit")
    @commands.guild_only()
    async def audit(ctx, member: discord.Member = None):
        if not await authorized(ctx.guild, ctx.author.id):
            return
        try:
            if member is None:
                return await panel(ctx, "audit")
            from seasonal_title_discord import scope

            verified = scope(ctx.guild)
            board = (await asyncio.to_thread(store.read, ctx.guild.id, verified or [], False, member.id))[0]
            await private(ctx, [(player_diagnostics(board, member, verified is not None), None, None)])
        except (store.Changed, database.psycopg.Error):
            await private(
                ctx,
                [
                    (
                        discord.Embed(
                            title="Standings paused",
                            description="Check PCL membership, Verified role and database availability. Last reliable standings retained.",
                        ),
                        None,
                        None,
                    )
                ],
            )

    for action in ("preview", "status", "refresh", "announce"):
        install(action)
