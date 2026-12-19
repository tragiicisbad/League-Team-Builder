"""Guild membership cycles. No copies of player ratings or account records."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from ticket_activity import record_event
import self_management as self_mgmt


def setup(db):
    import opgg_migration
    opgg_migration.setup(db)
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_moderation_signals (
        guild_id BIGINT NOT NULL, discord_id BIGINT NOT NULL, kind TEXT NOT NULL,
        observed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (guild_id,discord_id,kind)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_return_reviews (
        cycle TEXT PRIMARY KEY, guild_id BIGINT NOT NULL, discord_id BIGINT NOT NULL,
        current_cycle BOOLEAN NOT NULL DEFAULT TRUE, departed TIMESTAMPTZ, joined TIMESTAMPTZ,
        previous_verified BOOLEAN, status TEXT NOT NULL, reassess BOOLEAN NOT NULL DEFAULT FALSE,
        moderation TEXT NOT NULL DEFAULT 'unchecked', reviewed_key TEXT, rank_key TEXT,
        undo_verified BOOLEAN NOT NULL DEFAULT FALSE, ticket_id BIGINT, version INTEGER NOT NULL DEFAULT 0, reviewer BIGINT,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, sync_attempts INTEGER NOT NULL DEFAULT 0
    )""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS pcl_return_current
        ON pcl_return_reviews(guild_id,discord_id) WHERE current_cycle""")


def utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.astimezone(timezone.utc) if isinstance(value, datetime) and value.tzinfo else None


def absence(left, joined):
    left, joined = utc(left), utc(joined)
    if left and joined and joined >= left:
        return joined - left


@dataclass(frozen=True)
class Review:
    cycle: str
    guild_id: int
    discord_id: int
    departed: datetime | None
    joined: datetime | None
    previous_verified: bool | None
    status: str
    reassess: bool
    moderation: str
    reviewed_key: str | None
    rank_key: str | None
    ticket_id: int | None
    version: int
    sync_attempts: int
    undo_verified: bool

    @property
    def away(self):
        return absence(self.departed, self.joined)


def current(db, guild, uid, *, lock=False):
    row = db.execute("""SELECT cycle,guild_id,discord_id,departed,joined,previous_verified,
        status,reassess,moderation,reviewed_key,rank_key,ticket_id,version,sync_attempts,undo_verified
        FROM pcl_return_reviews WHERE guild_id=%s AND discord_id=%s AND current_cycle"""
        + (" FOR UPDATE" if lock else ""), (guild, uid)).fetchone()
    return Review(*row) if row else None


def blocked(db, guild, uid):
    review = current(db, guild, uid)
    return bool(review and review.status != "approved")


def log(db, review, title, actor=None, reason=None, *, changes=None):
    details = {"Player": f"<@{review.discord_id}>", "Actor": f"<@{actor}>" if actor else "System",
               "Ticket": str(review.ticket_id or "Not opened"), "Outcome": review.status}
    details.update(self_mgmt.audit(actor, review.discord_id))
    if changes:
        details.update(changes)
    if reason:
        details["Staff review"] = reason
    record_event(db, f"return:{review.cycle}:{review.version}:{title}", review.guild_id, title, details)


def signal(db, guild, uid, kind):
    # A partial history is evidence for review only, never proof of clearance.
    db.execute("""INSERT INTO pcl_moderation_signals(guild_id,discord_id,kind)
        SELECT %s,%s,%s WHERE EXISTS (SELECT 1 FROM players WHERE discord_id=%s)
        ON CONFLICT(guild_id,discord_id,kind) DO UPDATE SET observed_at=CURRENT_TIMESTAMP""",
        (guild, uid, kind, uid))
    db.execute("""UPDATE pcl_return_reviews SET reviewed_key=NULL,version=version+1
        WHERE guild_id=%s AND discord_id=%s AND current_cycle AND status IN ('pending','hold','syncing')""",
        (guild, uid))


def transition(db, guild, uid, previous, present, joined, departed, verified, live_join):
    review = current(db, guild, uid, lock=True)
    joined, departed = utc(joined), utc(departed)
    last_seen = previous and utc(previous[1])
    missed = joined and last_seen and joined > last_seen
    if present:
        if review and review.status != "away" and utc(review.joined) == joined:
            return False
        if not (live_join or missed or (previous and not previous[0])):
            return False
    elif review and review.status == "away":
        return False

    if not review or review.status != "away":
        if review:
            db.execute("UPDATE pcl_return_reviews SET current_cycle=FALSE WHERE cycle=%s", (review.cycle,))
            if review.status not in ("approved", "declined"):
                log(db, review, "Returning player departed during review")
        moderation = "restricted" if review and review.moderation == "restricted" else "unchecked"
        db.execute("""INSERT INTO pcl_return_reviews
            (cycle,guild_id,discord_id,departed,previous_verified,status,moderation)
            VALUES (%s,%s,%s,%s,%s,'away',%s)""",
            (uuid4().hex, guild, uid, departed, verified, moderation))
        review = current(db, guild, uid)
    if present:
        duration = absence(review.departed, joined)
        db.execute("""UPDATE pcl_return_reviews SET status='pending',joined=%s,reassess=%s,
            updated_at=CURRENT_TIMESTAMP WHERE cycle=%s""",
            (joined, duration is not None and duration >= timedelta(days=90), review.cycle))
        review = current(db, guild, uid)
        log(db, review, "Returning player detected")
        log(db, review, "Moderation review required")
        if review.reassess:
            log(db, review, "Rank reassessment required")
    return True


async def recover_role(guild, uid):
    """Under the ticket guard, compensate an interrupted grant before any new decision."""
    from database import connect
    import discord

    with connect() as db:
        review = current(db, guild.id, uid)
        if not review or not review.undo_verified or review.status == "approved":
            return
        log(db, review, "Verification synchronization failed", reason="Staff retry required")
    member = await guild.fetch_member(uid)
    if utc(member.joined_at) != utc(review.joined):
        return
    role = discord.utils.get(member.roles, name="Verified")
    if role:
        await member.remove_roles(role, reason="Interrupted PCL return verification")
        member = await guild.fetch_member(uid)
        if role in member.roles:
            return
    with connect() as db:
        db.execute("""UPDATE pcl_return_reviews SET undo_verified=FALSE
            WHERE cycle=%s AND current_cycle AND version=%s AND status<>'approved'""",
            (review.cycle, review.version))


def bind(db, ticket):
    review = current(db, ticket.guild_id, ticket.owner_id, lock=True)
    if not review or review.status in ("away", "approved"):
        return
    if review.ticket_id != ticket.id:
        db.execute("""UPDATE pcl_return_reviews SET ticket_id=%s,version=version+1,
            reviewed_key=NULL,rank_key=NULL,updated_at=CURRENT_TIMESTAMP WHERE cycle=%s""",
            (ticket.id, review.cycle))
        review = current(db, ticket.guild_id, ticket.owner_id)
        log(db, review, "Returning-player ticket opened")
    return review
