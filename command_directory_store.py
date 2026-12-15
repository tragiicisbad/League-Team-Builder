"""One durable journal per guild. Each Discord operation checkpoints separately."""
import asyncio
from contextlib import asynccontextmanager

import psycopg
from psycopg.types.json import Jsonb

import database


class Busy(Exception):
    pass


def load(db, gid):
    db.execute("SET statement_timeout=5000")
    if not db.execute("SELECT pg_try_advisory_lock(%s)", (gid ^ 0x50434C444952,)).fetchone()[0]:
        raise Busy()
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_command_directory(
        guild BIGINT PRIMARY KEY, state JSONB NOT NULL, updated TIMESTAMPTZ DEFAULT now())""")
    row = db.execute("SELECT state FROM pcl_command_directory WHERE guild=%s", (gid,)).fetchone()
    return row[0] if row else {}


@asynccontextmanager
async def journal(gid):
    # Use worker threads like the dashboard so Windows Proactor and Linux
    # share the same code path. A dedicated session owns the advisory lock.
    db = await asyncio.to_thread(psycopg.connect, database.DATABASE_URL, autocommit=True,
                                 connect_timeout=5)
    try:
        state = await asyncio.to_thread(load, db, gid)

        async def save():
            await asyncio.to_thread(db.execute, """INSERT INTO pcl_command_directory(guild,state) VALUES (%s,%s)
                ON CONFLICT(guild) DO UPDATE SET state=excluded.state, updated=now()""", (gid, Jsonb(state)))

        yield state, save
    finally:
        await asyncio.to_thread(db.close)
