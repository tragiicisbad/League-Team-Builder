"""One durable poll for the gateway owner. Keep only successful events for statistics."""
import hashlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

import database

ET = ZoneInfo("America/New_York")
SCHEMA = """
CREATE TABLE IF NOT EXISTS travo_vote(guild bigint PRIMARY KEY, state jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS travo_success(
    post bigint PRIMARY KEY, guild bigint NOT NULL, season uuid, applied timestamptz NOT NULL);
CREATE INDEX IF NOT EXISTS travo_dates ON travo_success(guild, applied);
"""


def target(uid):
    # Bind the one consenting account without publishing its raw ID in this repository.
    return hashlib.sha256(f"pcl-vote:{uid}".encode()).hexdigest() == (
        "0472548a664aac7c943b5ad4f3ff13cb80f740f660a671000ff46057ea2af61e")


def load(guild):
    with database.connect() as db:
        row = db.execute("SELECT state FROM travo_vote WHERE guild=%s", (guild,)).fetchone()
        return row[0] if row else {}


def save(guild, state):
    with database.connect() as db:
        db.execute("""INSERT INTO travo_vote VALUES (%s,%s)
                   ON CONFLICT(guild) DO UPDATE SET state=excluded.state""", (guild, Jsonb(state)))
        if state.get("phase") == "muted":
            db.execute("""INSERT INTO travo_success(post,guild,season,applied)
                       VALUES (%s,%s,%s,to_timestamp(%s)) ON CONFLICT(post) DO NOTHING""",
                       (state["post"], guild, state["season"], state["started"]))


def current():
    with database.connect() as db:
        row = db.execute("SELECT id FROM title_seasons WHERE finalized IS NULL").fetchone()
        return str(row[0]) if row else None


def summary(guild, now=None):
    today = (now or datetime.now(ET)).astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0)
    monday = today - timedelta(days=today.weekday())
    with database.connect() as db:
        day, week, season, total = db.execute("""SELECT count(*) FILTER (WHERE applied >= %s),
            count(*) FILTER (WHERE applied >= %s),
            count(*) FILTER (WHERE season IN (SELECT id FROM title_seasons WHERE finalized IS NULL)),
            count(*) FROM travo_success WHERE guild=%s""", (today, monday, guild)).fetchone()
    return (f"🔇 **Travo vote mutes** · {day} today · {week} this week · "
            f"{season} this season · {total} all-time")


def personal(db, guild, season, uid):
    if not target(uid):
        return None
    return db.execute("SELECT count(*) FROM travo_success WHERE guild=%s AND season=%s",
                      (guild, season)).fetchone()[0]
