"""Administrator publication and restoration. This module never loads a personal recap."""
import asyncio
from contextlib import asynccontextmanager

import discord
from discord import ui

import database
import pcl_ui
from wrapped_store import Unavailable, seasons
from wrapped_story import clean

BUTTON = "pcl:wrapped:open:v1"


def marker(gid, season):
    return f"pcl-wrapped/{gid}/{season.sid}"


def announcement(gid, season, active=True):
    if not active:
        return pcl_ui.layout(content="PCL Wrapped • This season is unavailable.", marker=marker(gid, season))
    embed = discord.Embed(title=f"PCL | {clean(season.name, 64)} Wrapped", colour=pcl_ui.TEAL,
                          description=f"The season is over. Revisit your games, your teammates and your finish.\n"
                                      f"-# Season archived {clean(season.stamp, 16)}")
    controls = ui.View(timeout=None)
    controls.add_item(ui.Button(label="View My Wrapped", custom_id=BUTTON, style=discord.ButtonStyle.primary))
    return pcl_ui.layout(embed, controls, marker=marker(gid, season),
                         actions={BUTTON: "**Your season recap is private.**\nFive completed PCL games required."})


def owned(message, gid, season, bot_id):
    return (message.author.id == bot_id and not message.webhook_id and message.channel.id == season.channel
            and pcl_ui.marked(message, marker(gid, season)))


async def destination(guild, cid):
    if not cid:
        raise Unavailable()
    channel = await guild.fetch_channel(cid)
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        raise Unavailable()
    p = channel.permissions_for(guild.me)
    if not (p.view_channel and p.read_message_history and p.send_messages and p.embed_links):
        raise Unavailable()
    return channel


def configured(gid):
    with database.connect() as db:
        row = db.execute("SELECT channel FROM wrapped_destination WHERE guild=%s", (gid,)).fetchone()
        return row[0] if row else None


def select_destination(gid, cid):
    with database.connect() as db:
        db.execute("""INSERT INTO wrapped_destination VALUES (%s,%s)
            ON CONFLICT(guild) DO UPDATE SET channel=excluded.channel""", (gid, cid))


@asynccontextmanager
async def guard(gid):
    db = await asyncio.to_thread(database.connect)
    try:
        db.autocommit = True

        def enter():
            return db.execute("SELECT pg_try_advisory_lock(%s)", (gid ^ 0x57524150504544,)).fetchone()[0]

        if not await asyncio.to_thread(enter):
            raise Unavailable()
        yield db
    finally:
        await asyncio.to_thread(db.close)


def transition(db, gid, season, actor, message=None):
    """Only release metadata belongs in the administrative ledger."""
    import staff_audit
    active = message is not None
    with db.transaction():
        db.execute("""UPDATE wrapped_release SET active=%s,revision=revision+1,
            message=coalesce(%s,message),actor=%s,updated=now() WHERE guild=%s AND season=%s""",
            (active,message,actor,gid,season.sid))
        staff_audit.record(db,gid,actor,"Season","Wrapped publication" if active else "Wrapped withdrawal",
                           source="Wrapped", season=season.sid, key=f"wrapped:{season.sid}:{season.revision}")


def prepare(db, gid, selected, action, actor, cid):
    current = next((s for s in seasons(db, gid) if s.sid == selected.sid), None)
    if not current or current.revision != selected.revision:
        raise Unavailable()
    if action == "restore":
        if not current.active:
            raise Unavailable()
        return current
    if action == "withdraw":
        if not current.active:
            raise Unavailable()
        # Withdraw first. A failed Discord edit must never leave access enabled.
        transition(db,gid,current,actor)
        return current
    if action != "publish" or current.active or not cid:
        raise Unavailable()
    if not current.channel:
        if configured(gid) != cid:
            raise Unavailable()
        db.execute("""INSERT INTO wrapped_release(guild,season,channel,actor) VALUES (%s,%s,%s,%s)""",
                   (gid, current.sid, cid, actor))
        return next(s for s in seasons(db, gid) if s.sid == selected.sid)
    return current


async def find(channel, season):
    guild = channel.guild
    if season.message:
        try:
            message = await channel.fetch_message(season.message)
        except discord.NotFound as exc:
            if exc.code != 10008:
                raise
        else:
            if not owned(message, guild.id, season, guild.me.id):
                raise Unavailable()
            return message
    # A publish interrupted after sending may not have checkpointed its ID.
    async for message in channel.history(limit=None):
        if owned(message, guild.id, season, guild.me.id):
            return message


async def publish(guild, season, action, actor=None, cid=None):
    gid = guild.id
    async with guard(gid) as db:
        if action != "restore":
            await authorize(guild, actor)
        season = await asyncio.to_thread(prepare, db, gid, season, action, actor, cid)
        channel = await destination(guild, season.channel)
        message = await find(channel, season)
        if action != "restore":
            await authorize(guild, actor)
        view = announcement(gid, season, action != "withdraw")
        if not message:
            if action == "withdraw":
                return
            message = await channel.send(view=view, allowed_mentions=pcl_ui.NONE)
        elif not pcl_ui.current(message, view):
            message = await message.edit(view=view, allowed_mentions=pcl_ui.NONE)
        if not owned(message, gid, season, guild.me.id) or not pcl_ui.current(message, view):
            raise Unavailable()
        if action == "publish":
            await asyncio.to_thread(transition, db, gid, season, actor, message.id)
        elif action == "restore" and season.message != message.id:
            await asyncio.to_thread(db.execute, "UPDATE wrapped_release SET message=%s WHERE guild=%s AND season=%s",
                                    (message.id, gid, season.sid))


async def authorize(guild, actor):
    if not guild or guild.id != database.membership_guild_id():
        raise Unavailable()
    member = await guild.fetch_member(actor)
    if member.id != actor or member.bot or not member.guild_permissions.administrator:
        raise Unavailable()
