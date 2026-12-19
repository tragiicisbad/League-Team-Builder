"""Private queue discipline. No historical inference or writes to player records."""
import pcl_ui
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import logging
import os

import discord

from database import connect, membership_guild_id
from ticket_activity import record_event


@dataclass(frozen=True)
class Policy:
    enabled: bool = False
    minutes: tuple = (0, 10, 30, 60)
    hours: int = 24

    def serialize(self):
        return json.dumps(vars(self))


# Public deployment identifiers from the PCL bot's GitHub deployment status.
# Match both so forks, preview environments and sibling services stay opt-in.
PCL_SERVICE = "5efa954f-8741-41f3-8c42-713dd90f8c16"
PCL_ENVIRONMENT = "38e525fd-1664-4fab-9c23-845ce92e9633"


def policy():
    enabled = os.getenv("PCL_QUEUE_ENFORCEMENT")
    if enabled is None:
        enabled = ("true" if os.getenv("RAILWAY_SERVICE_ID") == PCL_SERVICE
                   and os.getenv("RAILWAY_ENVIRONMENT_ID") == PCL_ENVIRONMENT else "false")
    if enabled.strip().lower() != "true":
        return Policy()
    try:
        minutes = tuple(int(m) for m in os.getenv("PCL_QUEUE_COOLDOWNS", "10,30,60").split(","))
        if (not membership_guild_id() or len(minutes) != 3 or sorted(minutes) != list(minutes)
                or min(minutes) < 1 or max(minutes) > 1440):
            raise ValueError
    except ValueError:
        logging.error("Invalid queue penalty settings or missing membership guild. Penalties disabled.")
        return Policy()
    return Policy(True, (0, *minutes))


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_queue_limits (
        guild_id BIGINT, player BIGINT, until_at TIMESTAMPTZ, review BOOLEAN NOT NULL DEFAULT FALSE,
        cleared_at TIMESTAMPTZ, version INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(guild_id,player))""")
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_queue_misses (
        guild_id BIGINT, player BIGINT, generation TEXT, mode TEXT NOT NULL, missed_at TIMESTAMPTZ NOT NULL,
        policy TEXT NOT NULL, strikes INTEGER NOT NULL, minutes INTEGER NOT NULL, until_at TIMESTAMPTZ,
        review BOOLEAN NOT NULL, forgiven_by BIGINT, forgiven_at TIMESTAMPTZ, reason TEXT,
        notice TEXT NOT NULL DEFAULT 'queued', PRIMARY KEY(guild_id,player,generation))""")
    db.execute("""CREATE INDEX IF NOT EXISTS pcl_queue_recent ON pcl_queue_misses(guild_id,missed_at)""")


@dataclass(frozen=True)
class Status:
    misses: tuple
    until: datetime | None
    review: bool
    version: int
    cleared: datetime | None

    @property
    def restriction(self):
        if self.review:
            return "Staff review is required. Please contact PCL staff."
        if self.until:
            return f"You can join again <t:{int(self.until.timestamp())}:R>."
        return None


def status(db, guild, uid, now, *, lock=False):
    if lock:
        db.execute("INSERT INTO pcl_queue_limits (guild_id,player) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                   (guild, uid))
    row = db.execute("""SELECT until_at,review,version,cleared_at FROM pcl_queue_limits
        WHERE guild_id=%s AND player=%s""" + (" FOR UPDATE" if lock else ""), (guild, uid)).fetchone()
    until, review, version, cleared = row or (None, False, 0, None)
    misses = db.execute("""SELECT generation,missed_at,policy FROM pcl_queue_misses
        WHERE guild_id=%s AND player=%s AND missed_at>%s AND forgiven_by IS NULL
        ORDER BY missed_at,generation""", (guild, uid, now - timedelta(hours=24))).fetchall()
    return Status(tuple(misses), until if until and until > now else None, review, version, cleared)


def restriction(uid):
    if policy().enabled:
        with connect() as db:
            return status(db, membership_guild_id(), uid, datetime.now(timezone.utc)).restriction


def audit(db, guild, uid, generation, title, **details):
    record_event(db, f"discipline:{generation}:{uid}:{title}", guild, title,
                 {"Player": f"<@{uid}>", "Actor": "System", **details})


def opportunity(channel, roster):
    """Only sanction a member with a verifiable Discord opportunity at both ends."""
    result = set()
    for uid in roster:
        member = channel.guild.get_member(uid)
        if not member or member.bot or member.is_timed_out():
            continue
        p = channel.permissions_for(member)
        if p.view_channel and p.read_message_history:
            result.add(uid)
    return result


def begin(channel, check):
    config = policy()
    if config.enabled and check["guild"] == membership_guild_id() and check["mode"] in (
            "open", "diamond", "emerald", "captains", "mayram"):
        check["policy"] = config
        check["eligible"] = opportunity(channel, check["roster"])


def escalate(count, config, now):
    review = count > len(config.minutes)
    minutes = 0 if review or not count else config.minutes[count - 1]
    return review, minutes, now + timedelta(minutes=minutes) if minutes else None


def record(db, guild, uid, generation, mode, config, now):
    if not config.enabled:
        return
    prior = status(db, guild, uid, now, lock=True)
    count = len(prior.misses) + 1
    review, minutes, until = escalate(count, config, now)
    review = review or prior.review
    if not db.execute("""INSERT INTO pcl_queue_misses
        (guild_id,player,generation,mode,missed_at,policy,strikes,minutes,until_at,review)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (guild, uid, generation, mode, now, config.serialize(), count, minutes, until, review)).rowcount:
        return
    db.execute("""UPDATE pcl_queue_limits SET review=%s,until_at=%s,version=version+1
        WHERE guild_id=%s AND player=%s""", (review, until, guild, uid))
    audit(db, guild, uid, generation, "Missed confirmation recorded", Queue=mode, Strikes=str(count))
    if review or minutes:
        audit(db, guild, uid, generation, "Mandatory staff review triggered" if review else "Queue cooldown applied",
              Queue=mode, Minutes=str(minutes), Until=f"<t:{int(until.timestamp())}:R>" if until else "Staff review")


def enforce(db, channel, check, removed, now):
    config = check.get("policy")
    if not config:
        return
    eligible = set()
    if (config == policy() and not check["uncertain"] and not channel.guild.unavailable
            and 0 <= now.timestamp() - check["deadline"] <= 15):
        eligible = check["eligible"] & opportunity(channel, removed)
    for uid in removed:
        if uid in eligible:
            record(db, check["guild"], uid, check["id"], check["mode"], config, now)
        else:
            audit(db, check["guild"], uid, check["id"], "Interrupted check exempted",
                  Queue=check["mode"], Reason="Opportunity could not be established")


def notification(count, minutes, until, review):
    title = "⚠️ Missed Ready Check"
    action = "No cooldown has been applied."
    if review:
        title, action = "Queue Review Required", "Please contact staff before rejoining."
    elif until:
        title = "⏳ Queue Cooldown"
        action = f"{minutes}-minute cooldown. You may join again <t:{int(until.timestamp())}:R>."
    return discord.Embed(title=title, color=discord.Color.orange(),
        description="You missed a PCL ready check and were removed from the queue.\n"
                    f"Missed checks within 24 hours: **{count}**\n{action}\n"
                    "Please join only when you are ready to play.")


async def deliver(guild):
    # Reserve delivery before Discord I/O. A lost acknowledgement falls back to
    # private status rather than sending another disciplinary message.
    with connect() as db:
        row = db.execute("""SELECT player,generation,mode,strikes,minutes,until_at,review
            FROM pcl_queue_misses WHERE guild_id=%s AND notice='queued' AND forgiven_by IS NULL
            AND missed_at > CURRENT_TIMESTAMP - INTERVAL '5 minutes'
            ORDER BY missed_at LIMIT 1 FOR UPDATE SKIP LOCKED""", (guild.id,)).fetchone()
        if not row:
            return False
        uid, key, mode, count, minutes, until, review = row
        db.execute("""UPDATE pcl_queue_misses SET notice='private status'
            WHERE guild_id=%s AND player=%s AND generation=%s""", (guild.id, uid, key))
    try:
        member = await guild.fetch_member(uid)
        await member.send(**pcl_ui.card(embed=notification(count, minutes, until, review)))
    except (discord.HTTPException, OSError):
        title = "Queue notification delivery failed"
    else:
        title = "Queue warning issued" if count == 1 else "Queue notification delivered"
    with connect() as db:
        if title != "Queue notification delivery failed":
            db.execute("""UPDATE pcl_queue_misses SET notice='sent'
                WHERE guild_id=%s AND player=%s AND generation=%s""", (guild.id, uid, key))
        audit(db, guild.id, uid, key, title, Queue=mode)
    return True

def private_status(uid):
    """Only the session owner's authenticated queue response calls this."""
    if not policy().enabled:
        return None
    with connect() as db:
        current = status(db, membership_guild_id(), uid, datetime.now(timezone.utc))
    if not current.misses and not current.restriction:
        return None
    note = f"Missed checks in 24h: {len(current.misses)}."
    if current.review:
        return note + " Please contact staff for review."
    if current.until:
        return note + f" Queue cooldown until {current.until.astimezone(timezone.utc):%H:%M UTC}."
    return note + " No active cooldown."
