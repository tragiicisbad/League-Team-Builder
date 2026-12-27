"""Independent durable polls for two fixed participants. Keep only successful events for statistics."""
import hashlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

import database

ET = ZoneInfo("America/New_York")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS travo_vote(guild bigint PRIMARY KEY, state jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS travo_success(
    post bigint PRIMARY KEY, guild bigint NOT NULL, season uuid, applied timestamptz NOT NULL);
CREATE INDEX IF NOT EXISTS travo_dates ON travo_success(guild, applied);
"""
SCHEMA = _SCHEMA + _SCHEMA.replace("travo_", "nato_")


def query(statement, name):
    # Only constant table names are used. Keep legacy tables intact for recovery.
    if name == "Travo":
        return statement
    if name == "Nato":
        return statement.replace("travo_", "nato_")
    raise ValueError("Unknown voice vote")


def nato_target(uid):
    return hashlib.sha256(f"pcl-vote:{uid}".encode()).hexdigest() == (
        "f9d7b53be22c3926384b211c2f63a20e7bf7613c976a3685951e59fc3dc2f7b5")


def target(uid):
    # Bind the original account without publishing its raw ID in this repository.
    return hashlib.sha256(f"pcl-vote:{uid}".encode()).hexdigest() == (
        "0472548a664aac7c943b5ad4f3ff13cb80f740f660a671000ff46057ea2af61e")


def load(guild, name="Travo"):
    with database.connect() as db:
        row = db.execute(query("SELECT state FROM travo_vote WHERE guild=%s", name), (guild,)).fetchone()
        return row[0] if row else {}


def save(guild, state, name="Travo"):
    with database.connect() as db:
        db.execute(query("""INSERT INTO travo_vote VALUES (%s,%s)
                   ON CONFLICT(guild) DO UPDATE SET state=excluded.state""", name), (guild, Jsonb(state)))
        if state.get("phase") == "muted":
            db.execute(query("""INSERT INTO travo_success(post,guild,season,applied)
                       VALUES (%s,%s,%s,to_timestamp(%s)) ON CONFLICT(post) DO NOTHING""", name),
                       (state["post"], guild, state["season"], state["started"]))


def current():
    with database.connect() as db:
        row = db.execute("SELECT id FROM title_seasons WHERE finalized IS NULL").fetchone()
        return str(row[0]) if row else None


def summary(guild, now=None):
    return "\n".join(_summary(guild, now, name) for name in ("Travo", "Nato"))


def _summary(guild, now, name):
    today = (now or datetime.now(ET)).astimezone(ET).replace(hour=0, minute=0, second=0, microsecond=0)
    monday = today - timedelta(days=today.weekday())
    with database.connect() as db:
        day, week, season, total = db.execute(query("""SELECT count(*) FILTER (WHERE applied >= %s),
            count(*) FILTER (WHERE applied >= %s),
            count(*) FILTER (WHERE season IN (SELECT id FROM title_seasons WHERE finalized IS NULL)),
            count(*) FROM travo_success WHERE guild=%s""", name), (today, monday, guild)).fetchone()
    return (f"🔇 **{name} vote mutes** · {day} today · {week} this week · "
            f"{season} this season · {total} all-time")


def personal(db, guild, season, uid):
    if target(uid):
        name = "Travo"
    elif nato_target(uid):
        name = "Nato"
    else:
        return None
    return db.execute(query("SELECT count(*) FROM travo_success WHERE guild=%s AND season=%s", name),
                      (guild, season)).fetchone()[0]
