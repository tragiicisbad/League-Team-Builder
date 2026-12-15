"""Voice state has its own schema and a non-blocking per-guild session lock."""

import asyncio
from contextlib import asynccontextmanager
import json

from psycopg.types.json import Jsonb

from database import connect


def setup():
    with connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS voice_config (
            guild_id bigint PRIMARY KEY, data jsonb NOT NULL);
            CREATE TABLE IF NOT EXISTS voice_games (
            guild_id bigint NOT NULL, game_id bigint NOT NULL, data jsonb NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(guild_id,game_id));
            CREATE INDEX IF NOT EXISTS voice_open ON voice_games(guild_id)
                WHERE data->>'phase' <> 'completed';
            CREATE TABLE IF NOT EXISTS voice_actions (
            interaction_id bigint PRIMARY KEY, guild_id bigint NOT NULL, actor_id bigint NOT NULL,
            game_id bigint, action text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""")


class Busy(RuntimeError):
    pass


class Session:
    def __init__(self, conn, guild):
        self.conn, self.guild = conn, guild

    async def sql(self, sql, *params):
        def run():
            cur = self.conn.execute(sql, params)
            return cur.fetchall() if cur.description else []

        return await asyncio.to_thread(run)

    async def config(self):
        rows = await self.sql("SELECT data FROM voice_config WHERE guild_id=%s", self.guild)
        return rows[0][0] if rows else {}

    async def configure(self, data):
        await self.sql(
            """INSERT INTO voice_config VALUES(%s,%s)
            ON CONFLICT(guild_id) DO UPDATE SET data=excluded.data""",
            self.guild,
            Jsonb(data),
        )

    async def games(self):
        return [
            r[0]
            for r in await self.sql(
                """SELECT data FROM voice_games
            WHERE guild_id=%s AND data->>'phase'<>'completed' ORDER BY game_id DESC""",
                self.guild,
            )
        ]

    async def insert(self, game):
        return bool(
            await self.sql(
                """INSERT INTO voice_games(guild_id,game_id,data)
            VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING game_id""",
                self.guild,
                game["id"],
                Jsonb(game),
            )
        )

    async def save(self, game):
        game["revision"] += 1
        await self.sql(
            """UPDATE voice_games SET data=%s,updated_at=now()
            WHERE guild_id=%s AND game_id=%s""",
            Jsonb(game),
            self.guild,
            game["id"],
        )

    async def reserve(self, interaction, actor, game, action):
        if not await self.sql(
            """INSERT INTO voice_actions(interaction_id,guild_id,actor_id,game_id,action)
            VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING interaction_id""",
            interaction,
            self.guild,
            actor,
            game,
            action,
        ):
            raise Busy("This request was already received.")

    async def queue(self):
        rows = await self.sql("SELECT payload FROM bot_queue_state WHERE id=1")
        return json.loads(rows[0][0]) if rows else {}

    async def recorded(self, message):
        return bool(await self.sql("SELECT 1 FROM matches WHERE result_message_id=%s", message))


@asynccontextmanager
async def session(guild):
    conn = await asyncio.to_thread(connect)
    try:
        conn.autocommit = True
        db = Session(conn, guild)
        await db.sql("SET statement_timeout='5s'")
        if not (await db.sql("SELECT pg_try_advisory_lock(hashtextextended(%s,0))", f"pcl-voice:{guild}"))[0][
            0
        ]:
            raise Busy("Voice operation in progress. Refresh in a moment.")
        yield db
    finally:
        await asyncio.to_thread(conn.close)
