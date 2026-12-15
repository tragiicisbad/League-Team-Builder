"""Durable post-commit work. Never invokes rollover or releases Wrapped."""

import asyncio
import logging
from datetime import timedelta
from types import SimpleNamespace

import discord

import database
import pcl_ui
import seasonal_title_storage as titles


def announcement(detail, step):
    if step == "end":
        title = f"{detail['ending']['name']} complete"
        text = (
            f"{detail['participants']} competitors • {detail['matches']} games\n"
            f"{detail['titles']} titles • {detail['holders']} distinct holders\n"
            "Thank you to everyone who participated."
        )
    else:
        cfg = detail["beginning"]
        title = f"{cfg['name']} begins"
        text = (
            f"Competitive records have reset. Season ends <t:{cfg['end']}:D>.\n"
            "Check standings for current leaders. Good luck and have fun!"
        )
    return discord.Embed(title="PCL | " + title, description=text, colour=pcl_ui.TEAL)


def jobs(gid, sid=None, step=None):
    with database.connect() as db:
        return db.execute(
            """SELECT r.season::text,d.step,r.actor,r.detail,r.completed,d.attempts
            FROM season_receipts r JOIN season_delivery d ON d.season=r.season
            WHERE r.guild=%s AND d.status<>'done' AND
            ((%s::text IS NULL AND d.status IN ('pending','running')) OR
             (r.season=%s AND d.step=%s))
            ORDER BY r.completed,CASE d.step WHEN 'end' THEN 0 WHEN 'start' THEN 1
            WHEN 'ranks' THEN 3 ELSE 2 END""",
            (gid, sid, sid, step),
        ).fetchall()


def inspect_archive(db, sid, detail):
    row = db.execute(
        """SELECT (SELECT count(*) FROM season_player_history
        WHERE (season_name,archived_at)=(t.name,t.archived)),
        (SELECT count(*) FROM season_match_history WHERE (season_name,archived_at)=(t.name,t.archived)),
        (SELECT count(*) FROM seasonal_awards WHERE season=t.id AND holder IS NOT NULL),
        EXISTS(SELECT FROM wrapped_cycles WHERE season=r.successor),
        (SELECT count(*) FROM title_seasons WHERE finalized IS NULL)
        FROM title_seasons t JOIN season_receipts r ON r.season=t.id
        WHERE t.id=%s AND t.finalized IS NOT NULL""",
        (sid,),
    ).fetchone()
    if row != (detail["players"], detail["matches"], detail["titles"], True, 1):
        raise titles.Changed("Archive verification failed")


async def previous(channel, marker, since):
    async for post in channel.history(limit=None, after=since - timedelta(minutes=1)):
        if post.author.id == channel.guild.me.id and pcl_ui.marked(post, marker):
            return post


async def perform(db, service, guild, job):
    sid, step, actor, detail, completed, attempts = job
    app = service.app
    if step == "verify":
        await asyncio.to_thread(inspect_archive, db, sid, detail)
    elif step == "dashboard":
        await service.publish(guild)
    elif step == "standings":
        if not await app.season_standings_board.update():
            raise RuntimeError("Standings unavailable")
    elif step == "winrates":
        if not await app.update_winrate_channel(guild):
            raise RuntimeError("Leaderboard unavailable")
    elif step == "ranks":
        if not guild.chunked:
            raise RuntimeError("Members unavailable")
        rows = await asyncio.to_thread(lambda: db.execute("SELECT discord_id,rating FROM players").fetchall())
        failures = 0
        for uid, rating in rows:
            member = guild.get_member(uid)
            if member and not await app.sync_member_rank_role(member, rating):
                failures += 1
        if failures:
            raise RuntimeError("Check rank hierarchy")
    else:
        channel = await guild.fetch_channel(detail["ending"]["channel"])
        if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
            raise ValueError("Check destination")
        marker = f"PCL season {sid} {step}"
        if attempts and step != "ceremony":
            post = await previous(channel, marker, completed)
            if post:
                return post.id
        if step == "ceremony":
            from seasonal_title_admin import publish

            board = await asyncio.to_thread(lambda: next(b for b in titles.catalog(db) if b["id"] == sid))
            ctx = SimpleNamespace(
                bot=service.bot, guild=guild, channel=channel, author=SimpleNamespace(id=actor)
            )
            await publish(ctx, board)
            return await asyncio.to_thread(
                lambda: db.execute("SELECT message FROM title_seasons WHERE id=%s", (sid,)).fetchone()[0]
            )
        post = await channel.send(
            **pcl_ui.card(announcement(detail, step), marker=marker, allowed_mentions=pcl_ui.NONE)
        )
        return post.id


async def process(service, guild, sid=None, step=None):
    # Session advisory lock, autocommit. No transaction spans an HTTP call.
    pending = await asyncio.to_thread(jobs, guild.id, sid, step)
    if not pending:
        return
    db = await asyncio.to_thread(database.connect)
    try:
        db.autocommit = True

        async def sql(query, params=()):
            return await asyncio.to_thread(lambda: db.execute(query, params).fetchone())

        if not (await sql("SELECT pg_try_advisory_lock(737015204311)"))[0]:
            return
        for job in await asyncio.to_thread(jobs, guild.id, sid, step):
            key = job[:2]
            await sql(
                """UPDATE season_delivery SET attempts=attempts+1,status='running',updated=now()
                       WHERE season=%s AND step=%s RETURNING attempts""",
                key,
            )
            try:
                mid = await perform(db, service, guild, job)
            except Exception as exc:
                logging.warning("Season receipt %s step %s failed (%s)", *key, type(exc).__name__)
                await sql(
                    """UPDATE season_delivery SET status='failed',error=%s,updated=now()
                    WHERE season=%s AND step=%s RETURNING step""",
                    (type(exc).__name__, *key),
                )
            else:
                await sql(
                    """UPDATE season_delivery SET status='done',message=%s,error=NULL,updated=now()
                    WHERE season=%s AND step=%s RETURNING step""",
                    (mid, *key),
                )
        service.wake.set()
    finally:
        await asyncio.to_thread(db.close)


async def worker(service):
    while not service.bot.is_closed():
        await service.bot.wait_until_ready()
        try:
            guild = service.bot.get_guild(database.membership_guild_id())
            if guild and service.app.queue_snapshot_restored:
                await process(service, guild)
        except Exception as exc:
            logging.warning("Season delivery deferred (%s)", type(exc).__name__)
        try:
            await asyncio.wait_for(service.season_wake.wait(), 60)
            service.season_wake.clear()
        except TimeoutError:
            pass
