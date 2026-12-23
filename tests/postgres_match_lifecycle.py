"""Exercise real queue, result and database code against an isolated local schema."""

import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from discord.ext import commands
import psycopg
import database as db
import mayram_ratings
import pcl_ui
import riot_integration as riot
from postgres_relationships_smoke import LOCAL, TEAM
from queue_history_fixture import Server


def controls(post):
    return {
        item["custom_id"]
        for item in pcl_ui.walk(pcl_ui.components(post))
        if "custom_id" in item
    }


def idle(server):
    launchers = [
        p for p in server.queues.posts.values() if "pcl_queue_open" in controls(p)
    ]
    assert len(launchers) == 1 and launchers[0].id == max(server.queues.posts)
    assert controls(launchers[0]) == {
        "pcl_queue_" + key
        for key in ("open", "emerald", "diamond", "captains", "mayram")
    }
    for post in server.queues.posts.values():
        assert not any(key.startswith("pcl_match_result_") for key in controls(post))
        assert not any(
            label in pcl_ui.text(post)
            for label in ("Team Wins", "Mayrams Finished", "Test Result Ignored")
        )


async def simulate():
    with patch.object(commands.Bot, "run"), patch("dotenv.load_dotenv"):
        import bot as app
    import rematch_discord
    import rematch_store

    # Exercise existing queue behaviour with rematches explicitly disabled.
    rematch_store.transaction(rematch_store.configure,42,99,98,False,2,(True,2))
    server = Server()
    queues, history = server.context(server.queues), server.context(server.history)
    client = NS(
        is_ready=lambda: True,
        get_guild=lambda _: server,
        get_channel=server.get_channel,
        user=server.me,
        staff_dashboard=NS(wake=asyncio.Event()),
        voice_service=Mock(result=Mock(return_value=None)),
        leaderboard_post=Mock(),
    )
    ids = [p["discord_id"] for p in TEAM]

    def balanced(players):
        roster = [
            dict(p, assigned_role=t["assigned_role"]) for p, t in zip(players, TEAM)
        ]
        return roster[:5], roster[5:], 0, 0, 0

    with (
        patch.multiple(
            app,
            bot=client,
            rematch_service=rematch_discord.Service(app),
            membership_guild_id=lambda: 42,
            sync_member_rank_role=AsyncMock(),
            update_winrate_channel=AsyncMock(),
            promotion_eligible=lambda *_: True,
            restart_queue_expire_task=Mock(),
            check_current=lambda c: True,
            find_balanced_teams=balanced,
            open_betting_for_current_match=AsyncMock(),
            settle_active_betting=AsyncMock(return_value=None),
        ),
        patch.object(riot, "enabled", return_value=False),
    ):
        await app.restore_queue_snapshot()
        app.queue_snapshot_task.cancel()
        await app.ensure_queue_launcher()
        idle(server)
        for index, mode in enumerate(
            ("open", "captains", "mayram", "test", "riot", "cancel", "waitlist"), 1
        ):
            old = max(server.queues.posts)
            queue = mode if mode in ("captains", "mayram") else "open"
            launch = NS(
                id=old,
                message=NS(id=old),
                user=server.staff,
                guild=server,
                channel=server.queues,
                response=AsyncMock(),
                followup=AsyncMock(),
            )
            await app.QueueLauncherView().start_selected(launch, queue)
            assert app.queue_message_id and app.active_queue_type == queue
            if mode == "test":
                rematch_store.transaction(rematch_store.configure,42,99,99,True,2,(False,2))
                assert app.fill_queue_with_test_players() == 10
            else:
                app.player_queue.update({uid: db.get_player(uid) for uid in ids})
            draft = None
            if mode == "captains":
                draft = NS(
                    confirmed=[True, True],
                    roster=ids,
                    teams=[ids[:5], ids[5:]],
                    captains=[ids[0], ids[5]],
                    assignments=[dict(zip(app.ROLES, ids[start:])) for start in (0, 5)],
                )
                app.captain_draft = draft
            app.ready_check = {"passed": True} if not draft else None
            with patch.object(app.recovery, "checkpoint", return_value=None):
                await app.generate_teams(queues, draft)
            app.captain_draft = app.ready_check = None
            match = app.last_teams_message_id
            panel = server.queues.posts[match]
            assert len(panel.embeds) == 1 and not panel.components
            card = panel.embeds[0]
            assert "#match-history" in card.footer.text
            assert all(f.inline for f in card.fields[:2])
            assert len(card.fields) == (2 if mode == "mayram" else 3)
            if mode != "mayram":
                for field in card.fields[:2]:
                    assert [row.split("**")[1] for row in field.value.splitlines()] == app.ROLES
            mid = app.last_match_history_message_id
            assert len(server.history.posts) == index
            post = server.history.posts[mid]
            expected_controls = {"pcl_match_result_blue", "pcl_match_result_red"}
            if mode != "test":
                expected_controls.add("pcl_lobby_host")
            assert controls(post) == expected_controls
            await app.result.callback(queues, "red")
            assert app.queue_locked and server.staff.send.await_count >= index
            if mode == "open":
                app.last_match_history_message_id = None
                await app.restore_match_result_buttons()
                assert app.last_match_history_message_id == mid
                server.history.access = False
                await app.result.callback(history, "blue")
                assert app.queue_locked
                server.history.access = True
                await app.restore_match_result_buttons()
                assert len(server.history.posts) == 1
                assert await app.swap_players(
                    queues, str(ids[0]), str(ids[5]), react=False
                )
                assert (
                    app.last_teams_message_id == match
                    and app.last_match_history_message_id == mid
                )
                assert app.last_blue_team[0]["discord_id"] == ids[5]
                assert f"<@{ids[5]}>" in panel.embeds[0].fields[0].value
                assert all(f.inline for f in panel.embeds[0].fields[:2]) and not panel.components
            if mode == "cancel":
                await app.run_clear_queue_from_button(
                    NS(
                        user=server.staff,
                        guild=server,
                        id=88,
                        message=NS(id=app.queue_message_id),
                        response=AsyncMock(),
                        followup=AsyncMock(),
                    ),
                    "open",
                )
            elif mode == "riot":
                state = dict(
                    channel_id=server.queues.id,
                    guild_id=server.id,
                    teams_message_id=match,
                    blue=app.last_blue_team,
                    red=app.last_red_team,
                )
                with db.connect() as conn:
                    conn.execute(
                        "INSERT INTO riot_games(code,token,snapshot) VALUES('fake','test',%s)",
                        (json.dumps(state),),
                    )
                game = riot.pending_game()
                server.history.access = False
                try:
                    await app.resolve_tournament_result(game, "blue", "fixture")
                except riot.RiotError:
                    assert (
                        riot.pending_game()["status"] == "pending" and app.queue_locked
                    )
                else:
                    raise AssertionError(
                        "Recorded a Riot result without history access"
                    )
                server.history.access = True
                await app.resolve_tournament_result(game, "blue", "fixture")
                await app.resolve_tournament_result(game, "blue", "fixture")
                assert not riot.pending_game()
            elif mode == "test":

                async def lose_access(reason):
                    server.history.access = False

                with patch.object(app, "refund_active_betting", lose_access):
                    await app.result.callback(history, "blue")
                assert app.pending_results and not app.queue_locked
                server.history.access = True
                await app.restore_match_result_buttons()
                assert not app.pending_results
            elif mode in ("mayram", "captains"):
                with patch.object(
                    app, "finish_match", AsyncMock(side_effect=InterruptedError)
                ):
                    try:
                        await app.result.callback(history, "blue")
                    except InterruptedError:
                        pass
                    else:
                        raise AssertionError(
                            "Did not interrupt after saving the result"
                        )
                app.queue_snapshot_restored = False
                app.last_queue_snapshot = None
                app.last_result_rollback = None
                await app.restore_queue_snapshot()
                app.queue_snapshot_task.cancel()
                await app.restore_match_result_buttons()
            elif mode == "waitlist":
                app.waitlist_queue.update(
                    {
                        uid: dict(db.get_player(ids[0]), discord_id=uid, name="Waiting")
                        for uid in (55, 66)
                    }
                )
                await app.result.callback(history, "blue")
                assert list(app.player_queue) == [55, 66] and app.queue_message_id
                assert len(server.history.posts) == index and not controls(post)
                print("waitlist passed")
                break
            else:
                await asyncio.gather(
                    app.result.callback(history, "blue"),
                    app.result.callback(history, "red"),
                )
            assert not app.queue_message_id and not app.queue_locked
            assert len(server.history.posts) == index and not controls(post)
            assert len(post.components) == 1
            result = pcl_ui.text(post)
            if mode == "cancel":
                assert f"Game #{app.game_number} cancelled" in result
            else:
                assert "Blue Team · Victory" in result and str(match) in result
                assert ("Recorded automatically" if mode == "riot" else "Recorded by <@99>") in result
                if mode == "test":
                    assert "no ratings changed" in result
                    assert not rematch_store.transaction(rematch_store.pending,42)
                    rematch_store.transaction(rematch_store.configure,42,99,100,False,2,(True,2))
                else:
                    assert result.count(chr(96) + "+") == result.count(chr(96) + "-") == 5
            assert old not in server.queues.posts
            await app.ensure_queue_launcher()
            idle(server)
            i = NS(
                message=NS(id=old),
                channel=server.queues,
                response=AsyncMock(),
                followup=AsyncMock(),
            )
            await app.QueueLauncherView().start_selected(i, "captains")
            assert (
                not app.queue_message_id
                and i.followup.send.await_args.kwargs["ephemeral"]
            )
            print(mode, "passed")
        with db.connect() as conn:
            assert conn.execute("SELECT count(*) FROM matches").fetchone() == (4,)
            assert conn.execute("SELECT count(*) FROM mayram_results").fetchone() == (
                1,
            )


if __name__ == "__main__":
    schema = "match_flow_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            db.setup_database()
            riot.setup()
            mayram_ratings.setup()
            for p in TEAM:
                db.save_player(
                    p["discord_id"], p["name"], "Silver IV", 800, "Mid", "ADC", third_role="Fill"
                )
            # Start at a genuine synthetic rollover and check the same result
            # paths used by manual, draft, automated, cancelled and test games.
            import community_store as community
            from season_fixture import prepare
            ids = [p["discord_id"] for p in TEAM]
            with db.connect() as conn:
                conn.execute("UPDATE players SET wins=1")
            community.save(42,0,dict(enabled=True,announce=False,verified=20,minimum=5,limits={}))
            db.full_season_rollover(gid=42,members=ids,token=prepare(42,ids,"Fixture"),actor=ids[0])
            asyncio.run(simulate())
            events=community.load(42,ids)["events"]
            assert sorted(e["mode"] for e in events)==["captains","mayram","open","open","open"]
            assert all(len(set(e["ids"]))==10 for e in events)
            assert all(len(e["lanes"])==10 for e in events if e["kind"]=="game")
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
