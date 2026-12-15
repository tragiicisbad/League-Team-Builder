"""Durable processing and at-most-once cosmetic delivery. Never part of result commands."""

import asyncio
import logging

import discord

from achievement_catalog import CATALOG, ICONS
from achievement_discord import TAB, badge, collection, members
import achievement_storage as store
import database
from player_analytics import NO_MENTIONS


def claim(guild_id, active, limit=40):
    with database.connect() as db:
        rows = db.execute(
            """WITH todo AS (SELECT seq FROM ach_outbox WHERE state='pending'
                ORDER BY seq LIMIT %s FOR UPDATE SKIP LOCKED)
            UPDATE ach_outbox SET state='claimed',attempted=now() WHERE seq IN (SELECT seq FROM todo)
            RETURNING seq,uid,awards,channel,batch""",
            (limit,),
        ).fetchall()
        if not rows:
            return []
        allowed = store.eligible(db, guild_id, active)
        configured = db.execute("SELECT channel FROM ach_config").fetchone()[0]
        messages = []
        for seq, uid, keys, channel, batch in rows:
            if channel:
                owners = db.execute(
                    """SELECT owners FROM ach_firsts
                    WHERE award=%s AND batch=%s AND NOT historical""",
                    (keys[0], batch),
                ).fetchone()
                owners = owners[0] if owners and configured == channel else []
            else:
                owners = [uid]
            profiles = store.profiles(db, owners)
            recipients = {}
            for player in owners:
                if player not in allowed or player not in profiles:
                    continue
                data, _, threshold, public = profiles[player]
                valid = [
                    key
                    for key in keys
                    if key in data.get("unlocked", {}) and key in CATALOG and CATALOG[key].rarity >= threshold
                ]
                if valid and (not channel or public):
                    recipients[player] = valid
            # Do not imply a sole first if a tied player is private.
            if recipients and len(recipients) == len(owners):
                messages.append((seq, channel, recipients))
            else:
                db.execute("UPDATE ach_outbox SET state='suppressed' WHERE seq=%s", (seq,))
                if limit == 1:
                    messages.append((seq, None, {}))
        return messages


def finish(seq, state):
    with database.connect() as db:
        db.execute("UPDATE ach_outbox SET state=%s WHERE seq=%s", (state, seq))


def private_message(member, keys):
    from relationship_discord import PlayerView

    items = sorted((CATALOG[k] for k in keys), key=lambda a: -a.rarity)
    embed = discord.Embed(
        title="🏆 Achievement Unlocked!" if len(items) == 1 else f"🏆 {len(items)} achievements unlocked!",
        color=discord.Color.gold(),
    )
    embed.description = "\n".join(f"{ICONS[a.rarity]} **{a.name}** · {a.description}" for a in items[:10])
    rewards = list(dict.fromkeys(a.title for a in items if a.title))
    if rewards:
        embed.add_field(name="Title rewards", value=" · ".join(map(badge, rewards[:8])), inline=False)

    class Notification(PlayerView):
        async def update(self, interaction):
            await interaction.response.defer()
            result = await collection(self)
            await interaction.edit_original_response(embed=result, view=self, allowed_mentions=NO_MENTIONS)

    view = Notification(member.id, member)
    view.tab = TAB
    if rewards:
        view.button("Equip Title", lambda: setattr(view, "pending", ("equip", rewards[0])))
        embed.set_footer(text=f"Equip Title selects {rewards[0]}.")
    view.button("View Achievements", lambda: setattr(view, "category", "Collection"))
    return embed, view


async def deliver(guild):
    for _ in range(40):
        active = members(guild)
        messages = await asyncio.to_thread(claim, guild.id, list(active), 1)
        if not messages:
            break
        seq, channel, recipients = messages[0]
        if not recipients:
            continue
        try:
            uid = next(iter(recipients))
            if channel:
                destination = guild.get_channel(channel)
                if not destination:
                    raise LookupError()
                award = CATALOG[recipients[uid][0]]
                names = " · ".join(f"<@{i}>" for i in recipients)
                embed = discord.Embed(
                    title="🌟 PCL SERVER FIRST",
                    color=discord.Color.gold(),
                    description=f"{names}\n{ICONS[award.rarity]} **{award.name}**\n{award.description}\n{badge(award.title)}",
                )
                await destination.send(embed=embed, allowed_mentions=NO_MENTIONS)
            else:
                embed, view = private_message(active[uid], recipients[uid])
                view.message = await active[uid].send(embed=embed, view=view, allowed_mentions=NO_MENTIONS)
        except Exception as exc:
            logging.warning("Achievement delivery failed (%s)", type(exc).__name__)
            await asyncio.to_thread(finish, seq, "failed")
        else:
            await asyncio.to_thread(finish, seq, "sent")


def failed(kind):
    with database.connect() as db:
        db.execute("UPDATE ach_config SET error=%s", (kind,))


async def worker(bot):
    installed = False
    while not bot.is_closed():
        try:
            if not installed:
                await asyncio.to_thread(store.setup)
                installed = True
            await asyncio.to_thread(store.process)
            guild = bot.get_guild(database.membership_guild_id())
            if guild and bot.is_ready() and guild.chunked:
                await deliver(guild)
        except store.Changed as exc:
            logging.warning("Achievement worker deferred (%s)", str(exc))
        except Exception as exc:
            logging.warning("Achievement processing failed (%s)", type(exc).__name__)
            try:
                await asyncio.to_thread(failed, type(exc).__name__)
            except Exception:
                logging.warning("Achievement status unavailable")
        await asyncio.sleep(15)


def start(bot):
    task = getattr(bot, "achievement_worker", None)
    if task is None or task.done():
        bot.achievement_worker = asyncio.create_task(worker(bot))
