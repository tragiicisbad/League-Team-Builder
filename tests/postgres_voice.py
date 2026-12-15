"""Run only against a disposable local PostgreSQL instance. All Discord traffic is fake."""

import asyncio
import json
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import discord
import psycopg
import database
import voice_lobbies as voice
import voice_store as store
from test_voice_lobbies import Guild
from test_staff_dashboard_lifecycle import interaction
from staff_dashboard_views import Page
from test_opgg_setup import Server
import voice_controls


async def exercise():
    store.setup()
    store.setup()
    f = Guild()
    g = f.guild
    with database.connect() as c:
        c.execute("CREATE TABLE matches(result_message_id bigint UNIQUE)")
        c.execute("CREATE TABLE bot_queue_state(id int PRIMARY KEY,payload text)")
        c.execute("INSERT INTO bot_queue_state VALUES (1,%s)", (json.dumps(f.q),))
    async with store.session(g.id) as db:
        assert not await db.games()
        try:
            async with store.session(g.id):
                raise AssertionError("second worker took the same lock")
        except store.Busy:
            pass
        assert db.conn.info.transaction_status.name == "IDLE"
    await f.svc.tick(g, True)
    f.http.create_channel.assert_not_called()
    f.svc.ready = True
    f.http.get_member = AsyncMock(return_value=Server.member(10, []))
    parent = Page(f.bot.staff_dashboard, g, 10, voice_controls.MODULE, setup=True, admin=True)
    i = interaction(10)
    i.id = 5
    await voice_controls.setup(parent, i, f.cfg, 2)
    confirm = i.edit_original_response.await_args.kwargs["view"]
    async with store.session(g.id) as db:
        assert not await db.config()
    await next(
        item for item in confirm.walk_children() if getattr(item, "label", None) == "Confirm enable"
    ).callback(i)
    async with store.session(g.id) as db:
        assert (await db.config())["enabled"]
        try:
            await db.reserve(5, 10, None, "enable")
            raise AssertionError("duplicate")
        except store.Busy:
            pass
    await f.svc.tick(g, True)
    game = f.svc.games[888]
    deadline = game["deadline"]
    svc = voice.Service(f.bot, f.app)
    await svc.tick(g, True)
    assert svc.games[888]["deadline"] == deadline and f.http.create_channel.await_count == 2
    auth = AsyncMock()
    args = (g, 10, 6, "cancel", 888, svc.games[888]["revision"], auth)
    results = await asyncio.gather(svc.act(*args), svc.act(*args), return_exceptions=True)
    assert sum(isinstance(r, (store.Busy, voice.Issue)) for r in results) == 1, results
    assert svc.games[888]["phase"] == "cancelled"
    f.join(101, 50)
    f.join(106, 50)
    await svc.act(g, 10, 7, "move", 888, svc.games[888]["revision"], auth)
    assert f.http.edit_member.await_count == 2
    f.join(101, 50)
    await svc.tick(g, True)
    assert f.http.edit_member.await_count == 2
    # Official result committed before the bot could post a receipt or clear its queue.
    with database.connect() as c:
        c.execute("INSERT INTO matches VALUES(888)")
    other = voice.Service(f.bot, f.app)
    await other.tick(g, True)
    assert other.games[888]["phase"] == "recall"
    async with store.session(g.id) as db:
        (game,) = await db.games()
        game["deadline"] = 1
        await db.save(game)
    await other.tick(g, True)
    assert not other.games and f.http.delete_channel.await_count == 2
    with database.connect() as c:
        c.execute("DELETE FROM matches")
    await other.tick(g, True)
    assert not other.games and f.http.create_channel.await_count == 2
    async with store.session(g.id) as db:
        assert not await db.games()
        assert not await db.insert(voice.initial(f.q, f.cfg))
    print(
        "PostgreSQL voice schema, lock contention, disabled startup, restart, duplicate actions, result recovery, cleanup and rollback passed"
    )


if __name__ == "__main__":
    schema = "voice_" + uuid4().hex
    local = "host=127.0.0.1 port=55479 dbname=postgres user=opgg"
    with psycopg.connect(local, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            with (
                patch("voice_lobbies.publish", AsyncMock()),
                patch.object(discord.TextChannel, "send", AsyncMock()),
            ):
                asyncio.run(exercise())
        finally:
            c.execute(f"DROP SCHEMA {schema} CASCADE")
