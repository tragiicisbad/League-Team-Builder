"""Private staff workflow and public, recoverable Dev Hour announcements."""
import asyncio
from datetime import timedelta
import hashlib
from functools import partial
import logging

import discord

import dev_hour_store as db
from staff_dashboard_views import Denied, Page


async def destination(guild, cid, rid=None):
    channel = await guild.fetch_channel(cid)
    if channel.guild.id != guild.id or channel.type != discord.ChannelType.text or channel.name != "dev-hour":
        raise Denied("Choose the existing #dev-hour text channel in this server.")
    permissions = channel.permissions_for(guild.me)
    if not all((permissions.view_channel, permissions.read_message_history,
                permissions.send_messages, permissions.embed_links)):
        raise Denied("Check View Channel, Read Message History, Send Messages and Embed Links.")
    role = guild.get_role(rid) if rid else None
    if rid and (not role or role.is_default() or role.managed or role.permissions.value
                or not (role.mentionable or permissions.mention_everyone)):
        raise Denied("Use a mentionable, permissions-free opt-in role or leave the field blank.")
    return channel, role


class TryFeatures(discord.ui.View):
    """One persistent registry serves every published digest."""
    def __init__(self, actions, service=None):
        super().__init__(timeout=None)
        self.service = service
        for key in actions:
            button = discord.ui.Button(label=db.SHORTCUTS[key], custom_id=f"pcl:dev-hour:{key}:1",
                                       style=discord.ButtonStyle.primary)
            button.callback = partial(self.open, key)
            self.add_item(button)
        if service is None:
            self.stop()  # Outgoing components only. Dispatch through the startup registry.

    async def open(self, key, i):
        await i.response.defer(ephemeral=True, thinking=True)
        app = self.service.app
        try:
            if (not i.guild or i.guild_id != app.membership_guild_id() or i.user.bot
                    or not any(role.name == "Verified" for role in i.user.roles)):
                raise Denied("These shortcuts are for Verified PCL members.")
            if key == "leaderboard":
                import interactive_board as board
                channels = [ch for ch in i.guild.text_channels if ch.name == "leaderboard"]
                perms = channels[0].permissions_for(i.user) if len(channels) == 1 else None
                if not perms or not perms.view_channel or not perms.read_message_history:
                    raise Denied("The leaderboard channel is unavailable to you.")
                view = await board.Board(i.user.id, app.seasonal_scope, board.Filters()).render()
            else:
                player = await asyncio.to_thread(app.get_player, i.user.id)
                if not player:
                    raise Denied("Create your PCL profile with /signup first.")
                tab = "Synergy & Rivals" if key == "rivals" else "Overview"
                view = await app.build_player_analytics(i.user, player, i.user.id, initial=tab)
                if key == "rivals":
                    view.switch(tab)
                    await view.relationships()
                else:
                    view.render()
            view.message = await i.followup.send(view=view, ephemeral=True, wait=True,
                                                 allowed_mentions=discord.AllowedMentions.none())
        except Denied as exc:
            await i.followup.send(str(exc), ephemeral=True)
        except Exception as exc:
            logging.warning("Dev Hour shortcut unavailable (%s)", type(exc).__name__)
            await i.followup.send("This feature is unavailable. Try again shortly.", ephemeral=True)


async def combine_panels(guild, ch, row, target):
    """Verify the original trio, then confirm the combined copy before each deletion."""
    sources = row["merge_sources"]
    if ((guild.id, ch.id) != db.FIRST_RECAP[:2] or len(sources) != 2
            or len({target.id, *(src["message"] for src in sources)}) != 3):
        raise Denied("Unexpected panel consolidation scope.")
    expected = row["body"]
    for number, source in enumerate(sources, 3):
        prefix = db.season_heading(number) + "\n\n**✨ Features**\n"
        if not source["body"].startswith(prefix):
            raise Denied("Unexpected source version.")
        expected += "\n" + source["body"][len(prefix):]
    if (not row["body"].startswith(db.season_heading(2) + "\n")
            or expected != row["credit_body"]):
        raise Denied("Consolidated text does not preserve all changes.")

    def verify(msg, saved, body):
        allowed = {"", None}
        if saved.get("ping"):
            allowed.add(f"<@&{saved['ping']}>")
        if (msg.id != saved["message"] or msg.author.id != guild.me.id
                or msg.content not in allowed or msg.components or msg.attachments
                or len(msg.embeds) != 1 or msg.embeds[0].description != body):
            raise Denied("Patch changed. Consolidation stopped.")

    if target.embeds[0].description != expected:
        verify(target, row, row["body"])
        for source in sources:
            verify(await ch.fetch_message(source["message"]), source, source["body"])
        edited = target.embeds[0].copy()
        edited.description = expected
        await target.edit(embed=edited, allowed_mentions=discord.AllowedMentions.none())

    for source in sources:
        verify(await ch.fetch_message(target.id), row, expected)
        try:
            old = await ch.fetch_message(source["message"])
            verify(old, source, source["body"])
            await old.delete()
        except discord.NotFound as exc:
            if exc.code != 10008:
                raise
    return target.id


async def deliver(guild, row):
    if row["guild"] != guild.id:
        raise Denied("Wrong server.")
    ch, role = await destination(guild, row["channel"], None if row["message"] else row["ping"])
    if row.get("credit_body"):
        if not row["message"] or row["status"] != "automatic" or not row["key"].startswith("digest-"):
            raise Denied("Expected a published automatic patch.")
        msg = await ch.fetch_message(row["message"])
        if msg.author.id != guild.me.id or len(msg.embeds) != 1:
            raise Denied("Unexpected patch owner or format.")
        if row.get("merge_sources"):
            return await combine_panels(guild, ch, row, msg)
        current = msg.embeds[0]
        if current.description == row["credit_body"]:
            return msg.id  # An earlier edit succeeded before acknowledgement.
        if current.description != row["body"]:
            raise Denied("Published patch differs from its saved copy.")
        edited = current.copy()
        edited.description = row["credit_body"]
        await msg.edit(embed=edited, allowed_mentions=discord.AllowedMentions.none())
        return msg.id
    marker = f"PCL · {guild.id} · {row['key']}"
    embed = discord.Embed(description=row["body"], colour=0x27B6A9)
    # The version or poll number in the heading is stable across retries and decisions.
    heading = row["body"].splitlines()[0]
    actions = row.get("shortcuts") or []

    def owned(msg):
        if msg.author.id != guild.me.id or not msg.embeds:
            return False
        old = msg.embeds[0]
        return old.footer.text == marker or (not old.footer.text and
                                             (old.description or "").partition("\n")[0] == heading)

    msg = None
    if row["message"]:
        msg = await ch.fetch_message(row["message"])
        if not owned(msg):
            raise Denied("Unexpected message owner or marker.")
    elif row["attempted"]:
        since = row["created"] - timedelta(minutes=2)
        async for candidate in ch.history(limit=None, after=since, oldest_first=False):
            if owned(candidate):
                msg = candidate
                break
    if msg:
        if msg.embeds[0].description != row["body"] or msg.embeds[0].footer.text:
            if row["key"].startswith("digest-"):
                raise Denied("Published patch notes cannot be changed.")
            await msg.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        return msg.id
    allowed = discord.AllowedMentions(everyone=False, roles=[role] if role else False,
                                      users=False, replied_user=False)
    nonce = hashlib.sha256(marker.encode()).hexdigest()[:24]
    sent = await ch.send(content=role.mention if role else None, embed=embed,
                         allowed_mentions=allowed, nonce=nonce,
                         view=TryFeatures(actions) if actions else None)
    return sent.id


async def retire_original(guild, row, replacement):
    gid, channel, message = db.FIRST_RECAP
    if (row["key"] != "digest-s2-1" or guild.id != gid or row["channel"] != channel
            or not replacement or replacement == message):
        return
    ch, _ = await destination(guild, channel)
    new = await ch.fetch_message(replacement)
    if (new.author.id != guild.me.id or not new.embeds
            or new.embeds[0].description not in (db.SEASON_START, db.credited_recap())):
        raise Denied("Season announcement could not be verified.")
    try:
        old = await ch.fetch_message(message)
        if (old.author.id != guild.me.id or not old.embeds or
                (old.embeds[0].description or "").partition("\n")[0] != "## PCL patch notes · v0.1.0"):
            raise Denied("Unexpected original announcement.")
        await old.delete()
    except discord.NotFound as exc:
        if exc.code != 10008:
            raise


async def process(guild):
    state, _ = await asyncio.to_thread(db.state, guild.id, "tick")
    if not state["active"]:
        return
    for _ in range(10):
        row = await asyncio.to_thread(db.claim, guild.id)
        if not row:
            break
        mid = None
        try:
            mid = await asyncio.wait_for(deliver(guild, row), 90)
            if not row.get("credit_body"):
                await asyncio.wait_for(retire_original(guild, row, mid), 45)
        except Exception as exc:
            await asyncio.to_thread(db.finish, row, message=mid, error=type(exc).__name__)
        else:
            await asyncio.to_thread(db.finish, row, message=mid)


def snowflake(value):
    if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**63:
        raise Denied("Enter a numeric Discord ID.")
    return int(value)


async def dashboard(p, i):
    g, service = p.guild.id, p.service
    member = await p.guard(i)
    s, problem = await asyncio.to_thread(db.state, g)
    active = s["active"]
    status = f"<#{s['channel']}> · next draft <t:{int(s['due'])}:F>" if active else "Disabled"
    if active and s["draft"] and s["due"] <= discord.utils.utcnow().timestamp():
        status = f"<#{s['channel']}> · next draft held until review"
    notify = f"<@&{s['role']}>" if s["role"] else "off"
    text = (f"{status}\n{s['day']} {s['clock']} · {s['zone']} · Notifications {notify}\n"
            "Live releases and community vote outcomes post automatically. Extra weekly notes require approval.")
    if problem:
        text += f"\nRetrying {problem['key']} ({problem['error']}). Check channel and role access."
    if s["draft"]:
        text += "\n\n**Private preview**\n" + db.digest(s)
        credits = dict.fromkeys(db.clean(item[2]) for item in s["draft"])
        text += "\n\n**Staff only · credits** " + ", ".join(credits)
        if actions := db.shortcuts(s):
            text += "\n**Buttons** · " + " · ".join(db.SHORTCUTS[key] for key in actions)
    else:
        text += "\n\nNo weekly draft awaiting approval."
    text += f"\n\nQueued changes · {len(s['queue'])}"
    p.embed.description = text

    async def save(j, action, *args):
        await p.guard(j)
        if action == "approve":
            await destination(p.guild, s["channel"], s["role"])
        await asyncio.to_thread(db.state, g, action, s["revision"], p.actor, args)
        service.dev_hour_wake.set()
        await p.refresh(j)

    async def configure(j, cid, day, clock, zone, rid):
        await service.authorize(p.guild, p.actor, True, j)
        channel, role = snowflake(cid), snowflake(rid) if rid else None
        await destination(p.guild, channel, role)
        await save(j, "configure", channel, day.title(), clock, zone, role)

    async def disable(j):
        await service.authorize(p.guild, p.actor, True, j)
        await save(j, "disable")

    if member.guild_permissions.administrator:
        p.form("Configure and enable", [("Existing dev-hour channel ID", str(s["channel"] or "")),
                  ("Weekday", s["day"]), ("Local time (HH:MM)", s["clock"]),
                  ("IANA time zone", s["zone"]), ("Opt-in notification role ID?", str(s["role"] or ""))],
               configure, 0)
        if active:
            p.button("Disable", disable, 0, danger=True)

    def fields(item):
        return [("Overhaul, Feature, Balance or Fix", item[0]), ("Player-facing change", item[1]),
                ("Private developer credits (max 40)", item[2]),
                ("Try buttons: leaderboard, profile, rivals?", ", ".join(item[4]) if len(item) > 4 else "")]

    async def add(j, *values):
        await save(j, "add", "queue", None, *values)

    async def edit(j, choice):
        group, index = choice.split("-")
        index = int(index)
        item = s[group][index]
        detail = Page(service, p.guild, p.actor, p.module, parent=p.refresh)
        detail.embed.description = f"**{item[0]}** · {db.clean(item[1])} — {db.clean(item[2])}"
        detail.form("Save verified edit", fields(item),
                    lambda k, *vals: save(k, "edit", group, index, *vals), 0)
        detail.button("Exclude change", lambda k: save(k, "remove", group, index), 0, danger=True)
        await detail.show(j)

    if active:
        p.embed.description += "\nAdd only verified live, enabled changes. Exclude private data and raw commits."
        p.form("Add verified live change", fields(("Feature", "", "")), add, 1)
        options = {f"{group}-{idx}": f"{group.title()} · {item[1][:75]}"
                   for group in ("draft", "queue") for idx, item in enumerate(s[group])}
        if options:
            p.select("Preview, edit or exclude a change", options, edit, 2)
        if s["draft"]:
            p.button("Approve and publish", lambda j: save(j, "approve"), 1, danger=True)
    await p.show(i)


def install(service):
    service.routes["Dev Hour"] = dashboard
    service.dev_hour_wake = asyncio.Event()
    service.dev_hour_task = None

    async def worker():
        initialized = False
        while not service.bot.is_closed():
            await service.bot.wait_until_ready()
            service.dev_hour_wake.clear()
            try:
                if not initialized:
                    await asyncio.to_thread(db.init)
                    initialized = True
                guild = service.bot.get_guild(service.app.membership_guild_id())
                if guild:
                    await process(guild)
            except Exception as exc:
                logging.warning("Dev Hour retrying after %s", type(exc).__name__)
            try:
                await asyncio.wait_for(service.dev_hour_wake.wait(), 10)
            except asyncio.TimeoutError:
                pass

    registry = None

    async def ready():
        nonlocal registry
        if registry is None:
            registry = TryFeatures(db.SHORTCUTS, service)
            service.bot.add_view(registry)
        if not service.dev_hour_task or service.dev_hour_task.done():
            service.dev_hour_task = asyncio.create_task(worker(), name="dev-hour")
        service.dev_hour_wake.set()

    service.bot.add_listener(ready, "on_ready")
    service.bot.add_listener(ready, "on_resumed")
