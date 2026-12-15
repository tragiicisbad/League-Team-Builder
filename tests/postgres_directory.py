"""Disposable localhost PostgreSQL only. Uses real discord.py channels with mocked transport."""
import asyncio
from copy import deepcopy
from uuid import uuid4
import psycopg

import database
from command_directory import Directory
from command_directory_store import journal, Busy
from test_command_directory import Adoption, Fixture
from command_publication import Unsafe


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
        # Adopt independently selected existing channels with a lost HTTP receipt.
        prior_staff = (await restarted.read(f.guild))["staff"]
        adopted = Adoption()
        adopted.channels.extend(f.channels[1:])
        adopted.messages = f.messages
        adopted.seq = f.seq
        await adopted.preview()
        directory = Directory(adopted.bot, adopted.app)
        directory.inventory = lambda guild: adopted.inv
        def interrupted(cid, *args, **kw):
            adopted.change(cid, *args, **kw)
            if cid == 71:
                raise OSError("lost acknowledgement")

        adopted.http.edit_channel_permissions.side_effect = interrupted
        with adopted.transport():
            try:
                await directory.sync(adopted.guild, "publish", adopted.plan, 2, 10)
            except Unsafe:
                pass
            else:
                raise AssertionError("Expected a permission failure")
            restored = Directory(adopted.bot, adopted.app)
            restored.inventory = directory.inventory
            state = await restored.read(adopted.guild)
            assert state["permission_attempt"]["status"] == "rolled back"
            assert state["staff"] == prior_staff
            adopted.http.edit_channel_permissions.side_effect = adopted.change
            await restored.sync(adopted.guild, "publish", state["plan"], 2, 10)
            state = await restored.read(adopted.guild)
            assert state["player"] == 70 and state["staff"] == 71
            assert state["permission_attempt"]["status"] == "verified"
            adopted.http.create_channel.assert_not_awaited()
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
