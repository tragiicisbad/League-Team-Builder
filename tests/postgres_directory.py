"""Disposable localhost PostgreSQL only. Uses real discord.py channels with mocked transport."""
import asyncio
from copy import deepcopy
from uuid import uuid4
import psycopg

import database
from command_directory import Directory
from command_directory_store import journal, Busy
from test_command_directory import Fixture


async def exercise():
    f = Fixture()
    gid = f.guild.id
    with f.transport():
        service = Directory(f.bot, f.app)
        service.inventory = lambda guild: f.inv
        async with journal(gid) as (state, _):
            assert state == {}
            try:
                await service.read(f.guild)
            except Busy:
                pass
            else:
                raise AssertionError("Concurrent worker entered")
        f.fail = True
        try:
            await service.sync(f.guild, "publish", deepcopy(f.plan), 0, 10)
        except OSError:
            pass
        else:
            raise AssertionError("Expected transport interruption")
        state = await service.read(f.guild)
        assert state["error"] and len(f.messages) == 1
        restarted = Directory(f.bot, f.app)
        restarted.inventory = service.inventory
        await restarted.sync(f.guild)
        assert len(f.messages) == 3 and not (await restarted.read(f.guild))["error"]
        await asyncio.gather(*(restarted.sync(f.guild, "refresh", actor=10) for _ in range(3)))
        assert f.edits == 0 and len(f.messages) == 3
        state = await restarted.sync(f.guild, "toggle", revision=1, actor=10)
        assert not state["enabled"]
        f.messages.pop()
        await restarted.sync(f.guild)
        assert len(f.messages) == 2
        await restarted.sync(f.guild, "repair", actor=10)
        assert len(f.messages) == 3
        print("Directory journal, lock contention, restart after lost send, pause and repair passed")


if __name__ == "__main__":
    schema = "directory_" + uuid4().hex
    local = "host=127.0.0.1 port=55479 dbname=postgres user=opgg"
    with psycopg.connect(local, autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            db.execute(f"DROP SCHEMA {schema} CASCADE")
