"""Isolated staff panel storage. No player data is copied into the panel settings."""
import asyncio
import datetime as dt
from contextlib import asynccontextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import database
import staff_audit


def connection():
    db = psycopg.connect(database.DATABASE_URL, row_factory=dict_row, autocommit=True,
                           connect_timeout=4)
    db.execute("SET statement_timeout=3000; SET lock_timeout=1500")
    return db


def setup():
    with connection() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(775406)")
        staff_audit.setup(db)
        db.execute("""CREATE TABLE IF NOT EXISTS pcl_staff_panel(
            guild bigint PRIMARY KEY, channel bigint, message bigint, enabled boolean DEFAULT false,
            revision bigint DEFAULT 0, preferences jsonb DEFAULT '{}', digest text,
            refreshed timestamptz, failure text, candidate bigint, placeholder bigint)""")
        db.execute("ALTER TABLE pcl_staff_panel ADD COLUMN IF NOT EXISTS attempted timestamptz")
        db.execute("""CREATE TABLE IF NOT EXISTS pcl_staff_actions(
            ref bigint PRIMARY KEY, guild bigint NOT NULL, actor bigint NOT NULL, module text NOT NULL,
            action text NOT NULL, target text, previous text, resulting text, reason text,
            outcome text DEFAULT 'pending', created timestamptz DEFAULT now())""")
        db.execute("CREATE INDEX IF NOT EXISTS pcl_staff_recent ON pcl_staff_actions(guild,created DESC)")


def rows(sql, *params):
    with connection() as db:
        return db.execute(sql, params).fetchall()


def config(guild):
    return next(iter(rows("SELECT * FROM pcl_staff_panel WHERE guild=%s", guild)), None)


@asynccontextmanager
async def exclusive(guild):
    db = await asyncio.to_thread(connection)
    try:
        def acquire():
            if not db.execute("SELECT pg_try_advisory_lock(775407,%s) ok", (guild % 2147483647,)).fetchone()["ok"]:
                raise RuntimeError("busy")
            db.execute("INSERT INTO pcl_staff_panel(guild) VALUES (%s) ON CONFLICT DO NOTHING", (guild,))
            return db.execute("SELECT * FROM pcl_staff_panel WHERE guild=%s", (guild,)).fetchone()

        state = await asyncio.to_thread(acquire)

        async def save(**changes):
            # Only called with literal keyword names from the publication service.
            sql = ",".join(f"{key}=%s" for key in changes)
            values = [Jsonb(v) if isinstance(v, dict) else v for v in changes.values()]
            await asyncio.to_thread(db.execute, f"UPDATE pcl_staff_panel SET {sql} WHERE guild=%s", (*values, guild))
            state.update(changes)

        yield state, save
    finally:
        await asyncio.to_thread(db.close)


def reserve(ref, guild, actor, module, action, target, previous, reason):
    if not rows("""INSERT INTO pcl_staff_actions(ref,guild,actor,module,action,target,previous,reason)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING ref""",
                ref, guild, actor, module, action, str(target)[:160], str(previous)[:300], reason):
        raise RuntimeError("duplicate request")


def finish(ref, outcome, result):
    rows("""UPDATE pcl_staff_actions SET outcome=%s,resulting=%s WHERE ref=%s AND outcome='pending'
            RETURNING ref""", outcome, str(result)[:300], ref)


def bounds(offset=0):
    local = dt.datetime.now(dt.timezone(dt.timedelta(hours=offset)))
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight, midnight - dt.timedelta(days=local.weekday())


def match_date(value):
    # Legacy match dates are process-local, minute-resolution strings.
    return value.astimezone().strftime("%Y-%m-%d %H:%M")


TICKET_JOINS = """FROM native_tickets t LEFT JOIN ticket_intake i ON i.ticket_id=t.id
 LEFT JOIN native_ticket_waits w ON w.ticket_id=t.id
 LEFT JOIN native_ticket_completion c ON c.ticket_id=t.id
 LEFT JOIN pcl_return_reviews r ON r.ticket_id=t.id AND r.current_cycle """
TICKETS = TICKET_JOINS + " WHERE t.guild_id=%s AND t.status IN ('open','closing','creating')"


# Count a ticket once, at its most actionable stage. Include cleanup jobs
# for closed tickets, but never count a resolved failure from event history.
ATTENTION = """WITH cases AS (
 SELECT CASE
    WHEN j.ticket_id IS NOT NULL AND EXISTS(
        SELECT FROM ticket_activity e WHERE e.guild_id=t.guild_id AND
        ((t.archive_message_id IS NULL AND e.event_key='ticket:'||t.id||':archive-failure')
        OR (t.archive_message_id IS NOT NULL AND
            e.event_key LIKE 'ticket:'||t.id||':close-cleanup-failure:%%'))) THEN 'cleanup'
    WHEN t.status<>'open' THEN NULL
    WHEN EXISTS(SELECT FROM ticket_review_reasons WHERE ticket_id=t.id) THEN 'exceptions'
    WHEN r.status IN ('pending','hold','syncing') THEN 'returns'
    WHEN w.state IN ('player','hold') OR i.verified_by IS NOT NULL THEN NULL
    WHEN t.claimed_by IS NULL THEN 'unclaimed'
    WHEN w.state='staff' THEN 'staff'
    ELSE 'verification' END bucket
 """ + TICKET_JOINS + """
 LEFT JOIN native_ticket_close_cleanup j ON j.ticket_id=t.id AND j.status IN ('pending','deleting')
 WHERE t.guild_id=%s AND t.kind='signup' AND (t.status='open' OR j.ticket_id IS NOT NULL)
) SELECT """ + ", ".join(
    f"count(*) FILTER(WHERE bucket='{key}') AS {key}"
    for key in ("cleanup", "exceptions", "returns", "unclaimed", "staff", "verification")
) + " FROM cases"


def summary(guild, offset=0, verified=None):
    today, week = bounds(offset)
    queries = {
        "Attention": (ATTENTION, guild),
        "Season": (f"""SELECT count(*) registered, count(*) FILTER (WHERE
            {database.SEASONAL_PLAYER} AND wins+losses>0) eligible FROM players p""", guild, guild, verified),
        "Games": ("""SELECT count(*) completed,count(*) FILTER(WHERE date_played >= %s) today,
            count(*) FILTER(WHERE date_played >= %s) week FROM matches""", match_date(today), match_date(week)),
        "Tickets": ("""SELECT count(*) FILTER(WHERE t.status='open') open,
            count(*) FILTER(WHERE t.claimed_by IS NULL AND t.status='open') unclaimed,
            count(*) FILTER(WHERE w.state='staff') staff,count(*) FILTER(WHERE w.state='player') player,
            count(*) FILTER(WHERE w.state='hold') held,
            count(*) FILTER(WHERE i.verified_by IS NULL AND t.status='open') verification,
            count(*) FILTER(WHERE c.state='scheduled') countdown,
            count(*) FILTER(WHERE EXISTS(SELECT FROM ticket_review_reasons WHERE ticket_id=t.id)) exceptions
            """ + TICKETS, guild),
        "Recovery": ("""SELECT count(*) FILTER(WHERE t.archive_message_id IS NULL AND
            EXISTS(SELECT FROM ticket_activity e WHERE e.event_key='ticket:'||t.id||':archive-failure')) archival,
            count(*) FILTER(WHERE t.archive_message_id IS NOT NULL AND
            EXISTS(SELECT FROM ticket_activity e WHERE e.guild_id=t.guild_id AND
            e.event_key LIKE 'ticket:'||t.id||':close-cleanup-failure:%%')) cleanup
            FROM native_ticket_close_cleanup j JOIN native_tickets t ON t.id=j.ticket_id
            WHERE t.guild_id=%s AND j.status IN ('pending','deleting')""", guild),
        "Returns": ("""SELECT count(*) pending,count(*) FILTER(WHERE reassess AND rank_key IS NULL) rank,
            count(*) FILTER(WHERE moderation='unchecked') moderation FROM pcl_return_reviews
            WHERE current_cycle AND status IN ('pending','hold','syncing') AND guild_id=%s""", guild),
        "Moderation": ("""SELECT count(*) FILTER(WHERE until_at>now()) cooldowns,
            count(*) FILTER(WHERE review) reviews FROM pcl_queue_limits WHERE guild_id=%s""", guild),
        "Accounts": ("""SELECT count(*) FILTER(WHERE status='pending') pending,
            count(*) FILTER(WHERE status='rejected') rejected FROM opgg_player_submissions WHERE guild_id=%s""", guild),
    }
    data = {}
    with connection() as db:
        for name, (sql, *params) in queries.items():
            if name == "Season" and verified is None:
                data[name] = None
                continue
            try:
                data[name] = db.execute(sql, params).fetchone()
            except psycopg.Error:
                data[name] = None
    return data
