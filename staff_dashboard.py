"""PCL staff dashboard. A single managed guild, with no default publication."""
import asyncio
import seasonal_title_discord as seasonal
import datetime as dt
import hashlib
import json
import time
from uuid import uuid4

import discord
import opgg_submissions
from ticket_activity import restrict_staff_channel
import staff_dashboard_storage as store
from staff_dashboard_health import InteractionHealth
from staff_dashboard_views import Denied, Page, Panel, card, private

MARK = "PCL staff dashboard · "


def roles(app, guild):
    return [role for role in guild.roles if role.name in app.STAFF_ROLE_NAMES and role != guild.default_role]


def validate(app, guild, channel):
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        raise Denied("Select a private text channel in the configured server.")
    staff = roles(app, guild)
    try:
        restrict_staff_channel(channel, guild, {role.id for role in staff})
    except ValueError:
        raise Denied("Check private role overrides and bot View, History, Send and Embed permissions.") from None
    if (channel.permissions_for(guild.default_role).view_channel or
            not channel.permissions_for(guild.me).manage_messages or
            any(target.id != guild.me.id and not isinstance(target, discord.Role) and overwrite.view_channel
                for target, overwrite in channel.overwrites.items())):
        raise Denied("Deny everyone, remove member grants and enable Manage Messages for the bot.")
    if not staff or not all(channel.permissions_for(role).view_channel and
                            channel.permissions_for(role).read_message_history for role in staff):
        raise Denied("Grant staff roles View Channel and Read Message History.")
    return channel


def fields(data, *keys):
    return "\n".join(name + " · " + ("⚪ unavailable" if data.get(name) is None else
        " · ".join(f"{k.title()} **{v}**" for k, v in data[name].items())) for name in keys)


async def accounts(app, guild):
    role = discord.utils.get(guild.roles, name=app.VERIFIED_ROLE_NAME)
    if not role or not guild.chunked:
        raise Denied("Verified role or complete member list unavailable.")
    return await asyncio.to_thread(opgg_submissions.player_state, guild.id, [m.id for m in role.members if not m.bot])


async def overview(service, guild, prefs):
    app = service.app
    data = await asyncio.to_thread(store.summary, guild.id, prefs.get("offset", 0), seasonal.scope(guild))
    try:
        if service.progress_cache is None or time.monotonic() >= service.progress_cache[0]:
            progress = opgg_submissions.progress(await accounts(app, guild))
            service.progress_cache = (time.monotonic()+30, progress)
        else:
            progress = service.progress_cache[1]
    except Exception:
        progress = "⚪ Verified membership unavailable"
    attention = []
    for area, key in (("Tickets", "staff"), ("Tickets", "exceptions"), ("Returns", "rank"),
                      ("Accounts", "pending"), ("Moderation", "reviews"),
                      ("Recovery", "archival"), ("Recovery", "cleanup")):
        value = (data.get(area) or {}).get(key)
        if value:
            attention.append(f"{area} · {key} **{value}**")
    check = app.ready_check
    ready = f"{len(check['confirmed'])}/10" if check else "Inactive"
    active = bool(app.last_blue_team and app.last_red_team and app.queue_locked)
    partial = any(v is None for v in data.values()) or progress.startswith("⚪")
    status = "🟡 Partial data" if partial else "🟢 Gateway ready" if service.bot.is_ready() else "🔴 Reconnecting"
    embed = card("PCL | STAFF DASHBOARD", f"Prim Customs League  •  {status}")
    queue_ready = getattr(app, "queue_snapshot_restored", False)
    embed.add_field(name="🎮 Queue & matches", inline=False, value="⚪ Snapshot unavailable" if not queue_ready else (
        f"{app.QUEUE_TYPES[app.active_queue_type] if app.queue_message_id else 'No signup'} · "
        f"**{len(app.player_queue)}/10** · Waiting **{len(app.waitlist_queue)}**\n"
        f"Ready check · {ready}   |   Active match · {int(active)}"))
    embed.add_field(name="🎫 Tickets & verification", value=fields(data, "Tickets", "Returns"), inline=False)
    embed.add_field(name="🔗 OP.GG registration", value=progress + "\n" + fields(data, "Accounts"))
    embed.add_field(name="🛡️ Operations", value=fields(data, "Moderation", "Season", "Games"))
    if attention and prefs.get("notifications", True):
        level = "🔴" if len(attention) >= prefs.get("threshold", 4) else "🟡"
        embed.add_field(name=level + " Attention required", value="\n".join(attention), inline=False)
    from staff_dashboard_diagnostics import workers
    running = list(workers(service).values())
    embed.add_field(name="⚙️ System", inline=False, value=f"Database responded · Workers {running.count(True)} running "
                    f"· {running.count(False)} stopped · {running.count(None)} unavailable")
    return embed


class Service:
    def __init__(self, bot, app):
        self.bot, self.app = bot, app
        self.task = None
        self.progress_cache = None
        self.wake = asyncio.Event()
        self.sync = asyncio.Lock()
        self.routes = {}
        self.health = InteractionHealth()
        self._view = None

    @property
    def view(self):
        # discord.py 2.7.1 accepts a View constructed before bot.run but
        # silently skips its callbacks because it has no completion future.
        asyncio.get_running_loop()
        if self._view is None or self._view.is_finished():
            self._view = Panel(self)
        return self._view

    def register_view(self):
        try:
            if self.view not in self.bot.persistent_views:
                self.bot.add_view(self.view)
                self.health.event("registered")
        except Exception as exc:
            self.health.event("registration_failed", error=exc, failure=True)
            return False
        return True

    def controls_current(self, message):
        actual = [(item.type, item.custom_id) for row in message.components
                  for item in row.children if not getattr(item, "disabled", False)]
        return actual == [(item.type, item.custom_id) for item in self.view.children]

    async def authorize(self, guild, uid, admin=False, interaction=None, shared=False):
        if not guild or guild.id != self.app.membership_guild_id():
            raise Denied("Use the configured PCL server.")
        member = await guild.fetch_member(uid)
        if (member.id != uid or getattr(member, "bot", False) or not self.app.is_admin_member(member)
                or (admin and not member.guild_permissions.administrator)):
            raise Denied("Your current role cannot use this control.")
        if interaction is not None:
            cfg = await asyncio.to_thread(store.config, guild.id)
            if (interaction.guild_id != guild.id or not cfg or not cfg["enabled"] or
                    interaction.channel_id != cfg["channel"] or
                    (shared and interaction.message.id != cfg["message"])):
                raise Denied("Open the current dashboard.")
            channel = validate(self.app, guild, await guild.fetch_channel(cfg["channel"]))
            if not channel.permissions_for(member).read_message_history:
                raise Denied("Dashboard access required.")
        return member

    async def mutate(self, i, page, action, execute, target, previous, reason):
        await asyncio.to_thread(store.reserve, i.id, page.guild.id, page.actor, page.module,
                                action, target, previous, reason)
        try:
            await page.guard(i)
            result = await execute(i)
        except Exception:
            await asyncio.to_thread(store.finish, i.id, "failed", "Inspect current state")
            raise
        await asyncio.to_thread(store.finish, i.id, "success", result)
        self.progress_cache = None
        self.wake.set()
        await i.edit_original_response(content=f"{result} · Ref {i.id}", embed=None, view=None)

    async def open(self, i, guild, name):
        if name in ("Queue", "Matches", "Open queue") and not self.app.queue_snapshot_restored:
            raise Denied("Queue recovery has not completed.")
        if name == "Refresh":
            self.progress_cache = None
            self.wake.set()
            name = "Home"
        if name == "Home":
            cfg = await asyncio.to_thread(store.config, guild.id)
            await i.edit_original_response(embed=await overview(self, guild, cfg["preferences"]),
                                           view=Panel(self, actor=i.user.id))
        elif name in self.routes:
            await self.routes[name](Page(self, guild, i.user.id, name), i)
        else:
            raise Denied("Module unavailable in this release.")

    async def owned(self, channel, mid):
        if mid:
            try:
                msg = await channel.fetch_message(mid)
            except discord.NotFound:
                return None
            if msg.author.id != self.bot.user.id or msg.content != MARK + str(channel.guild.id):
                raise Denied("Message ownership mismatch. Inspect the channel.")
            return msg

    async def redact(self, guild, cfg):
        if not cfg["message"]:
            return
        try:
            channel = await guild.fetch_channel(cfg["channel"])
            old = await self.owned(channel, cfg["message"])
            if old and (old.embeds or old.components):
                await old.edit(embed=None, view=None)
        except discord.NotFound:
            pass

    async def publish(self, guild, destination=None, *, disable=False, preferences=None,
                      expected=None, actor=None):
        async with self.sync, store.exclusive(guild.id) as (cfg, save):
            if expected is not None and cfg["revision"] != expected:
                raise Denied("Configuration changed. Reopen setup.")
            if actor:
                await self.authorize(guild, actor, True)
            if disable:
                await save(enabled=False, revision=cfg["revision"] + 1)
                await self.redact(guild, cfg)
                await save(candidate=cfg["channel"], placeholder=cfg["message"] or cfg["placeholder"],
                           attempted=discord.utils.utcnow(), message=None, digest=None)
                return "Dashboard disabled"
            if not destination and not cfg["enabled"]:
                return "Dashboard disabled"
            cid = destination or cfg["channel"]
            prefs = preferences if preferences is not None else cfg["preferences"]
            async def checked():
                try:
                    return validate(self.app, guild, await guild.fetch_channel(cid))
                except Denied:
                    if cid == cfg["channel"]:
                        await self.redact(guild, cfg)
                        await save(candidate=cid, placeholder=cfg["message"] or cfg["placeholder"],
                                   attempted=discord.utils.utcnow(), message=None, digest=None, failure="unsafe destination")
                    raise
            channel = await checked()
            if actor:
                self.progress_cache = None
            embed = await overview(self, guild, prefs)
            digest = hashlib.sha256(json.dumps(embed.to_dict(), sort_keys=True).encode()).hexdigest()
            replacing = cfg["channel"] != cid
            msg = None if replacing else await self.owned(channel, cfg["message"])
            if not msg:
                if cfg["candidate"] == cid:
                    msg = await self.owned(channel, cfg["placeholder"])
                    if not msg and not cfg["placeholder"]:
                        async for prior in channel.history(limit=None, after=cfg["attempted"]):
                            if prior.author.id == self.bot.user.id and prior.content == MARK + str(guild.id):
                                msg = prior
                                break
                if not msg:
                    await save(candidate=cid, placeholder=None, attempted=discord.utils.utcnow()-dt.timedelta(minutes=1))
                    msg = await channel.send(MARK + str(guild.id))
                    await save(placeholder=msg.id)
            if actor:
                await self.authorize(guild, actor, True)
            await checked()
            revision = cfg["revision"] + int(bool(destination or preferences is not None))
            if replacing:
                await self.redact(guild, cfg)
            if cfg["message"] != msg.id:
                # Commit the validated new identity before any sensitive edit.
                await save(channel=cid, message=msg.id, enabled=True, digest=None, candidate=None, placeholder=None,
                           revision=revision)
            if digest != cfg["digest"] or not msg.embeds or not self.controls_current(msg):
                embed.set_footer(text="Last change • PCL operations")
                embed.description += f"\nLast change <t:{int(discord.utils.utcnow().timestamp())}:R>"
                # Only the process-wide persistent handler owns these IDs.
                # A stopped render copy serializes normally without adding a
                # message-specific listener that could shadow it on refresh.
                layout = Panel(self)
                layout.stop()
                await msg.edit(embed=embed, view=layout)
            await save(channel=cid, message=msg.id, enabled=True, preferences=prefs,
                       revision=revision,
                       refreshed=discord.utils.utcnow(), digest=digest, failure=None,
                       candidate=None, placeholder=None)
            return f"Dashboard ready in <#{cid}>"

    async def worker(self):
        initialized = False
        while not self.bot.is_closed():
            delay = 60
            try:
                await self.bot.wait_until_ready()
                if not self.register_view():
                    raise RuntimeError("Panel registration unavailable")
                if not initialized:
                    await asyncio.to_thread(store.setup)
                    initialized = True
                gid = self.app.membership_guild_id()
                guild = self.bot.get_guild(gid) if gid else None
                cfg = await asyncio.to_thread(store.config, gid) if guild else None
                if cfg and cfg["enabled"]:
                    delay = cfg["preferences"].get("interval", 60)
                    await self.publish(guild)
                elif cfg and cfg["message"]:
                    await self.publish(guild, disable=True, expected=cfg["revision"])
            except Exception as exc:
                ref = uuid4().hex[:10]
                self.health.event("restoration_failed", ref=ref, failure=True, error=exc)
                try:
                    await asyncio.to_thread(store.rows, """UPDATE pcl_staff_panel SET failure=%s
                        WHERE guild=%s RETURNING guild""", f"{type(exc).__name__} · {ref}", self.app.membership_guild_id())
                except Exception:
                    pass
            try:
                await asyncio.wait_for(self.wake.wait(), delay)
                await asyncio.sleep(5)
                self.wake.clear()
            except TimeoutError:
                pass

    async def ready(self):
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self.worker(), name="PCL staff dashboard")

    async def wizard(self, guild, actor, cfg, i=None, start=0):
        page = Page(self, guild, actor.id, "Setup", admin=True, setup=True)
        revision = (cfg or {}).get("revision", 0)
        page.refresh = lambda j: self.wizard(guild, actor, cfg, j)
        page.embed = card("PCL · Private dashboard setup",
            "Select an existing text channel. Staff visibility and bot permissions are checked again before publication.")
        channels = guild.text_channels
        page.select("Dashboard destination", {c.id: f"#{c.name}" for c in channels[start:start+25]},
                    lambda j, cid: preview(j, int(cid)), 0)

        async def preview(j, cid):
            dest = validate(self.app, guild, await guild.fetch_channel(cid))
            confirm = Page(self, guild, actor.id, "Setup", admin=True, setup=True)
            confirm.embed = await overview(self, guild, (cfg or {}).get("preferences", {}))
            confirm.embed.set_footer(text=f"Publish in #{dest.name} · {cid} · Category synced {dest.permissions_synced}")

            async def apply(k):
                await self.mutate(k, confirm, "Publish", lambda _: self.publish(
                    guild, cid, expected=revision, actor=actor.id), cid, (cfg or {}).get("channel"), None)
            confirm.button("Confirm publication", apply, 0)
            confirm.button("Cancel", page.refresh, 0)
            await confirm.show(j)

        if start:
            page.button("Previous", lambda j: self.wizard(guild, actor, cfg, j, start-25), 1)
        if start + 25 < len(channels):
            page.button("Next", lambda j: self.wizard(guild, actor, cfg, j, start+25), 1)

        async def create(j):
            staff = roles(self.app, guild)
            if not staff or not guild.me.guild_permissions.manage_channels:
                raise Denied("Check staff roles and Manage Channels.")
            overwrites = {role: discord.PermissionOverwrite(view_channel=True, read_message_history=True)
                          for role in staff}
            overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
            overwrites[guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                embed_links=True, read_message_history=True, manage_messages=True)
            dest = await guild.create_text_channel("staff-dashboard", overwrites=overwrites,
                                                   reason=f"PCL dashboard by {actor.id}")
            return f"Created <#{dest.id}>. Reopen !staffpanel setup and select it to preview."

        page.button("Create private channel", lambda j: page.confirm(j, "create", "Create #staff-dashboard?",
                    create, guild.id), 1)
        if i:
            await page.show(i)
        else:
            page.button("Cancel", lambda j: j.edit_original_response(content="Cancelled", embed=None, view=None), 4)
            await actor.send(embed=page.embed, view=page)

    async def command(self, ctx, action=""):
        guild = ctx.guild
        actor = ctx.author
        try:
            actor = await self.authorize(guild, actor.id, bool(action))
            if action == "diagnose" and "Health" in self.routes:
                return await actor.send(embed=await self.diagnose(guild))
            await asyncio.to_thread(store.setup)
            cfg = await asyncio.to_thread(store.config, guild.id)
            if action == "setup":
                return await self.wizard(guild, actor, cfg)
            if not cfg or not cfg["channel"]:
                raise Denied("Dashboard not configured. An administrator can run !staffpanel setup.")
            if action in ("publish", "refresh", "disable"):
                await asyncio.to_thread(store.reserve, ctx.message.id, guild.id, actor.id, "Panel",
                                        action, cfg["channel"], cfg["enabled"], None)
                try:
                    result = await self.publish(guild, cfg["channel"] if action == "publish" else None,
                        disable=action == "disable", expected=cfg["revision"], actor=actor.id)
                except Exception:
                    await asyncio.to_thread(store.finish, ctx.message.id, "failed", "Check status")
                    raise
                await asyncio.to_thread(store.finish, ctx.message.id, "success", result)
                await actor.send(result)
            elif action in ("status", "diagnose"):
                await actor.send(f"Enabled {cfg['enabled']} · Channel {cfg['channel']} · Revision {cfg['revision']}\n"
                                 f"Checked {cfg['refreshed']} · Failure {cfg['failure'] or '—'}")
            elif not action and cfg["enabled"] and cfg["message"]:
                dest = validate(self.app, guild, await guild.fetch_channel(cfg["channel"]))
                if dest.permissions_for(actor).read_message_history:
                    await actor.send(f"https://discord.com/channels/{guild.id}/{dest.id}/{cfg['message']}")
            else:
                raise Denied("Dashboard disabled or unknown action.")
        except discord.Forbidden:
            await ctx.send("Check DM and channel permissions.")
        except Exception as exc:
            try:
                await actor.send(str(exc) if isinstance(exc, Denied) else f"Check dashboard configuration · Ref {ctx.message.id}")
            except discord.HTTPException:
                pass


def register(bot, app):
    service = Service(bot, app)
    import staff_dashboard_diagnostics
    staff_dashboard_diagnostics.install(service)
    import staff_dashboard_analytics
    staff_dashboard_analytics.install(service)
    import staff_dashboard_queue
    import staff_dashboard_players
    import staff_dashboard_tickets
    staff_dashboard_queue.install(service)
    staff_dashboard_players.install(service)
    staff_dashboard_tickets.install(service)
    bot.staff_dashboard = service

    @bot.command(name="staffpanel")
    async def panel(ctx, action=""):
        await service.command(ctx, action.lower())

    async def connect():
        service.register_view()

    async def startup():
        service.register_view()
        running = service.task is not None and not service.task.done()
        await service.ready()
        if running:
            service.wake.set()

    async def changed(*args):
        service.wake.set()

    bot.add_listener(connect, "on_connect")
    bot.add_listener(startup, "on_ready")
    bot.add_listener(startup, "on_resumed")
    bot.add_listener(service.health.observe, "on_interaction")

    async def reaction(payload):
        if payload.message_id in (app.queue_message_id, getattr((app.ready_check or {}).get("message"), "id", None)):
            service.wake.set()

    bot.add_listener(reaction, "on_raw_reaction_add")
    for event in ("on_guild_channel_update", "on_guild_role_update", "on_member_remove", "on_signup_saved"):
        bot.add_listener(changed, event)
