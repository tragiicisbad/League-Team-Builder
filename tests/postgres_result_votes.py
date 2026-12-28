"""Isolated PostgreSQL: participant quorum uses the official result/coin transaction."""
import asyncio
import json
import time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from discord.ext import commands
import psycopg

import captain_auction
import coin_pools
import database as db
import mayram_ratings
import pcl_ui
import rematch_discord
import rematch_store
import riot_integration as riot
from postgres_relationships_smoke import LOCAL, TEAM
from queue_history_fixture import Server


async def simulate():
    with patch.object(commands.Bot, "run"), patch("dotenv.load_dotenv"):
        import bot as app
    server = Server()
    predictions = NS(scope_id=42, open=AsyncMock(), refresh=AsyncMock(), cancel=Mock())
    client = NS(is_ready=lambda: True, get_guild=lambda _: server,
                get_channel=server.get_channel, user=server.me,
                voice_service=Mock(result=Mock(return_value=None)),
                staff_dashboard=NS(wake=asyncio.Event()), leaderboard_post=Mock())
    ids = [p["discord_id"] for p in TEAM]

    def balanced(players):
        rows = [dict(p, assigned_role=t["assigned_role"]) for p, t in zip(players, TEAM)]
        return rows[:5], rows[5:], 0, 0, 0

    with (patch.multiple(app, bot=client, membership_guild_id=lambda: 42,
                        prediction_service=predictions, rematch_service=rematch_discord.Service(app),
                        sync_member_rank_role=AsyncMock(), update_winrate_channel=AsyncMock(),
                        promotion_eligible=lambda *_: True, restart_queue_expire_task=Mock(),
                        check_current=lambda _: True, find_balanced_teams=balanced,
                        open_betting_for_current_match=AsyncMock(),
                        settle_active_betting=AsyncMock(return_value=None)),
          patch.object(riot, "enabled", return_value=False),
          patch.object(captain_auction, "enabled", return_value=True)):
        await app.restore_queue_snapshot()
        app.queue_snapshot_task.cancel()
        await app.ensure_queue_launcher()
        launcher = max(server.queues.posts)
        launch = NS(id=launcher, message=NS(id=launcher), user=server.staff, guild=server,
                    channel=server.queues, response=AsyncMock(), followup=AsyncMock())
        await app.QueueLauncherView().start_selected(launch, "open")
        app.player_queue.update({uid: db.get_player(uid) for uid in ids})
        app.ready_check = {"passed": True}
        with patch.object(app.recovery, "checkpoint", return_value=None):
            await app.generate_teams(server.context(server.queues))
        app.ready_check = None
        app.save_queue_snapshot()
        match, mid = app.last_teams_message_id, app.last_match_history_message_id
        blue, red = app.last_blue_team[0]["discord_id"], app.last_red_team[0]["discord_id"]
        with db.connect() as conn:
            # Seed fictional, settled earnings; use the actual prediction placement code.
            for uid in (blue, red):
                conn.execute("INSERT INTO pcl_captain_coins VALUES(42,100,%s,8,0)", (uid,))
            conn.execute("INSERT INTO pcl_pools(guild,post,channel,panel,deadline,number) VALUES(42,%s,10,999,%s,1)",
                         (match, time.time() + 180))
            coin_pools.place(conn,42,match,blue,"blue",6,"blue")
            coin_pools.place(conn,42,match,red,"red",4,"red")
            # A concurrent pool has a separate participant hold. Scoring this game
            # must neither settle nor void that pool, nor release its stake.
            conn.execute("INSERT INTO pcl_captain_coins VALUES(42,100,9001,8,0)")
            conn.execute("INSERT INTO pcl_pools(guild,post,channel,panel,deadline,number) VALUES(42,%s,10,998,%s,2)",
                         (match + 1000, time.time() + 180))
            coin_pools.place(conn,42,match + 1000,9001,"blue",3,None)

        async def vote(uid, side):
            interaction = NS(user=NS(id=uid, guild_permissions=NS(administrator=False), roles=[], bot=False),
                             guild=server, channel=server.history, message=server.history.posts[mid],
                             response=AsyncMock(), followup=AsyncMock())
            view = app.MatchResultView()
            try:
                await view.choose(interaction, side)
            finally:
                view.stop()
            return interaction

        blocked = await vote(ids[0], "blue")
        assert "predictions close" in blocked.followup.send.await_args.args[0]
        with db.connect() as conn:
            assert conn.execute("SELECT state FROM pcl_pools WHERE post=%s", (match,)).fetchone() == ("open",)
            conn.execute("UPDATE pcl_pools SET deadline=%s WHERE post=%s", (time.time()-1, match))
        for uid in ids[:6]:
            await vote(uid, "blue")
        await vote(ids[0], "blue")
        with db.connect() as conn:
            state = json.loads(conn.execute("SELECT payload FROM bot_queue_state WHERE id=1").fetchone()[0])
            assert len(next(iter(state["result_votes"].values()))["votes"]) == 6
            assert conn.execute("SELECT count(*) FROM matches").fetchone() == (0,)
            assert conn.execute("SELECT delta FROM pcl_picks WHERE post=%s ORDER BY player", (match,)).fetchall() == [(None,), (None,)]
        await asyncio.gather(vote(ids[6], "blue"), vote(ids[7], "blue"))
        assert not app.queue_locked and not app.queue_snapshot()["result_votes"]
        assert "Confirmed by 7 match participants" in pcl_ui.text(server.history.posts[mid])
        assert "Blue Team · Victory" in pcl_ui.text(server.history.posts[mid])
        await vote(ids[8], "red")  # old card cannot score twice
        with db.connect() as conn:
            game, winner = conn.execute("SELECT id,winner FROM matches WHERE result_message_id=%s", (match,)).fetchone()
            assert winner == "blue"
            evidence = conn.execute("SELECT match_snapshot FROM matches WHERE id=%s", (game,)).fetchone()[0]
            assert evidence["source"] == "participant_vote" and evidence["performance"] is None
            assert conn.execute("SELECT count(*) FROM matches").fetchone() == (1,)
            assert conn.execute("SELECT state,game FROM pcl_pools WHERE post=%s", (match,)).fetchone() == ("blue", game)
            deltas = dict(conn.execute("SELECT player,delta FROM pcl_picks WHERE post=%s", (match,)).fetchall())
            assert deltas == {blue: 4, red: -4}, deltas
            assert conn.execute("SELECT state,game FROM pcl_pools WHERE post=%s", (match+1000,)).fetchone() == ("open", None)
            assert conn.execute("SELECT matched,delta FROM pcl_picks WHERE post=%s", (match+1000,)).fetchone() == (None, None)
            assert coin_pools.balances(conn,42,9001) == {9001: (8, 3)}
            assert conn.execute("SELECT count(*) FROM pcl_captain_coins WHERE game=%s AND guild=42", (game,)).fetchone() == (10,)
            assert conn.execute("SELECT sum(wins),sum(losses) FROM players").fetchone() == (5,5)
        await asyncio.sleep(0)
        predictions.refresh.assert_awaited_once_with(match)
        client.voice_service.result.assert_called_once()
        print("PostgreSQL vote quorum, prediction lock, matched payout, duplicate prevention, rating and voice passed")


if __name__ == "__main__":
    schema = "player_votes_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            db.setup_database()
            riot.setup()
            mayram_ratings.setup()
            captain_auction.setup(db.connect)
            for p in TEAM:
                db.save_player(p["discord_id"],p["name"],"Silver IV",800,"Mid","ADC",third_role="Fill")
            rematch_store.transaction(rematch_store.configure,42,99,98,False,2,(True,2))
            asyncio.run(simulate())
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
