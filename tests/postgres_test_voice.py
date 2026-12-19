"""Real test-fill, balancing, result and voice worker with disposable PostgreSQL."""

import asyncio
import time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import discord
from discord.ext import commands
import psycopg

import database as db
import pcl_ui
import riot_integration as riot
import voice_lobbies as voice
import voice_store
from postgres_relationships_smoke import LOCAL
from queue_history_fixture import Server
from test_voice_lobbies import Guild


def competitive():
    with db.connect() as conn:
        return [
            conn.execute(f"SELECT * FROM {table}").fetchall()
            for table in ("players", "matches", "riot_games")
        ]


async def exercise():
    with patch.object(commands.Bot, "run"), patch("dotenv.load_dotenv"):
        import bot as app
    db.setup_database()
    riot.setup()
    voice_store.setup()
    db.save_player(10, "Fixture", "Silver IV", 800, "Mid", "ADC", third_role="Jungle")
    before = competitive()
    server = Server()
    server.staff.id = 10
    f = Guild()
    g = f.guild
    assert g.get_member(10).guild_permissions.administrator
    async with voice_store.session(g.id) as session:
        await session.configure(f.cfg)
    clock = Mock(return_value=int(time.time()) + 100)
    original = discord.Guild.get_member
    looked_up = set()

    def checked(guild, uid):
        looked_up.add(uid)
        return original(guild, uid)

    with (
        patch.object(discord.Guild, "get_member", checked),
        patch.object(discord.TextChannel, "send", AsyncMock()),
        patch.object(voice, "time", NS(time=clock)),
        patch.object(riot, "enabled", return_value=False),
        patch.object(f.bot, "get_channel", side_effect=server.get_channel),
        patch.object(f.bot, "get_guild", return_value=server),
        patch.multiple(
            app,
            bot=f.bot,
            membership_guild_id=lambda: 42,
            restart_queue_expire_task=Mock(),
        ),
    ):
        await app.restore_queue_snapshot()
        app.queue_snapshot_task.cancel()
        for real in (1, 0):
            f.svc = f.bot.voice_service = voice.Service(f.bot, app)
            f.http.reset_mock()
            await app.create_queue_message(
                server.queues, replace_existing=False, queue_type="open"
            )
            if real:
                app.player_queue[10] = db.get_player(10)
            f.join(10, 50)
            assert app.fill_queue_with_test_players() == 10 - real
            synthetic = {
                uid for uid, p in app.player_queue.items() if p.get("test_player")
            }
            assert await app.generate_teams(server.context(server.queues)) is not False
            assert app.last_match_history_message_id is not None
            mid = app.last_teams_message_id
            post = server.history.posts[app.last_match_history_message_id]
            await f.svc.tick(g, True)
            game = f.svc.games[mid]
            assert game["phase"] == "pending" and game["deadline"] == clock() + 60, (
                game.get("error")
            )
            assert len(game["rooms"]) == 2 and f.http.create_channel.await_count == 2
            card = server.queues.posts[mid].embeds[0]
            assert all(f.inline for f in card.fields[:2])
            assert str(game["deadline"]) in card.fields[-1].value
            for cid in game["rooms"].values():
                assert not synthetic.intersection(
                    o.id for o in g.get_channel(cid).overwrites
                )
            clock.return_value += 59
            await f.svc.tick(g, True)
            f.http.edit_member.assert_not_called()
            clock.return_value += 1
            await f.svc.tick(g)
            assert f.http.edit_member.await_count == real
            if real:
                side = "blue" if 10 in game["blue"] else "red"
                assert g._voice_states[10].channel.id == game["rooms"][side]
            else:
                assert g._voice_states[10].channel.id == 50
            await app.result.callback(server.context(server.history), "blue")
            assert (
                not app.voice_game and not app.queue_test_mode and not app.queue_locked
            )
            assert "no ratings changed" in pcl_ui.text(post)
            assert str(clock() + 15) in pcl_ui.text(post)
            # Replace the worker before its first tick after the ignored result.
            f.svc = f.bot.voice_service = voice.Service(f.bot, app)
            await f.svc.tick(g, True)
            assert f.svc.games[mid]["phase"] == "recall"
            clock.return_value += 14
            await f.svc.tick(g, True)
            f.http.delete_channel.assert_not_called()
            assert f.http.edit_member.await_count == real
            clock.return_value += 1
            await f.svc.tick(g)
            assert g._voice_states[10].channel.id == 50
            assert not f.svc.games and f.http.delete_channel.await_count == 2
            assert f.http.edit_member.await_count == real * 2
            assert not synthetic.intersection(looked_up)
            for call in (
                f.http.edit_member.await_args_list
                + f.http.get_voice_state.await_args_list
            ):
                assert call.args[1] == 10
            f.http.get_member.assert_not_called()
            assert competitive() == before
            print(
                f"{real} real + {10 - real} synthetic passed with 60s movement, 15s recall and empty cleanup"
            )


if __name__ == "__main__":
    schema = "test_voice_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
