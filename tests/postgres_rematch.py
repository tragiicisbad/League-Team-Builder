"""Exercise real queue, result and database code against an isolated local schema."""

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import psycopg
from discord.ext import commands
from postgres_match_lifecycle import captain_fixture, controls
from postgres_relationships_smoke import LOCAL, TEAM
from queue_history_fixture import Server

import captain_auction
import database as db
import draft_history
import draft_record
import match_snapshot
import mayram_ratings
import pcl_ui
import rematch_discord as ui
import rematch_store as store
import riot_integration as riot


def boundaries():
    uid = TEAM[0]["discord_id"]
    with db.connect() as c:

        def start(mid, mode="emerald"):
            store.record(c, 42, mid, mid, mode, TEAM[:5], TEAM[5:], "red", 10, 11, mid)
            return store.get(c, 42, mid)

        def state(mid):
            return store.get(c, 42, mid)["state"]

        assert store.settings(c, 42) == (True, 2)
        d = start(1)
        assert "cancelled" in store.click(c, 42, 1, uid, False, d["token"])
        assert "ended" in store.click(c, 42, 1, uid, True, d["token"])
        d = start(2, "diamond")
        with patch("rematch_store.time.time", return_value=d["deadline"]):
            assert "ended" in store.click(c, 42, 2, uid, True, d["token"])
        assert state(2) == "done"
        d = start(3)
        store.conflict(c, 42, {uid: d["created"]})
        assert state(3) == "done"
        for mid in (4, 5, 6):
            d = start(mid)
            d.update(ready_id=100 + mid, state="ready")
            store.save(c, d)
            if mid == 4:
                assert "cancelled" in store.click(c, 42, 104, uid, False)
            elif mid == 5:
                with patch("rematch_store.time.time", return_value=d["deadline"]):
                    assert store.expired(c, d)
            else:
                store.rollback(c, 42, 6)
                assert store.retired(c, 42)[0]["ready_id"] == 106
                store.cleaned(c, 42, 106)
                assert not store.retired(c, 42)
        assert state(4) == state(5) == "done"
        d = start(7)
        store.cancel(c, 42, 99, 40, 7, d["token"])
        assert state(7) == "done"
        store.configure(c, 42, 99, 41, True, 1, (True, 2))
        d = start(8)
        d.update(state="playing", ready_id=9)
        store.save(c, d)
        store.record(c, 42, 9, 9, "emerald", TEAM[5:], TEAM[:5], "red", 10, 11, 9)
        end = store.get(c, 42, 9)
        assert end["state"] == "done" and end["score"] == [1, 1]
        start(10)
        store.transition(c, 42)
        assert state(10) == "done" and not store.pending(c, 42)
        store.configure(c, 42, 99, 42, False, 2, (True, 1))
        assert start(11) is None
        assert c.execute(
            "SELECT count(*) FROM ticket_activity WHERE event_key LIKE 'rematch:%'"
        ).fetchone() == (3,)
        c.rollback()


async def simulate():
    with patch.object(commands.Bot, "run"), patch("dotenv.load_dotenv"):
        import bot as app
    server = Server()
    queues, history = server.context(server.queues), server.context(server.history)
    history.send = AsyncMock()  # Plain-text rollback acknowledgement
    client = NS(
        is_ready=lambda: True,
        get_guild=lambda _: server,
        get_channel=server.get_channel,
        user=server.me,
        staff_dashboard=NS(wake=asyncio.Event()),
        voice_service=Mock(result=Mock(return_value=None)),
        leaderboard_post=Mock(),
    )
    server.fetch_member = AsyncMock(
        side_effect=lambda uid: NS(id=uid, bot=False, is_timed_out=lambda: False)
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
            rematch_service=ui.Service(app),
            awaiting_return=lambda *_: False,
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
        patch.object(captain_auction, "enabled", return_value=True),
    ):
        await app.restore_queue_snapshot()
        app.queue_snapshot_task.cancel()
        await app.ensure_queue_launcher()

        def load(mid):
            return store.transaction(store.get, 42, mid)

        async def advance(mid):
            for _ in range(4):
                d = load(mid)
                await app.rematch_service.reconcile(server, d)

        posted = {}

        def remember(mode, blue, red, post, previous=None):
            players = blue+red
            lock = match_snapshot.one(players)
            if mode == "mayram":
                assert lock is None
                return
            assert lock["kind"] == ("rematch" if previous else "original")
            assert lock["mode"] == mode and lock["previous_post"] == previous
            assert not lock["swaps"]
            if previous:
                assert all(draft_record.KEY not in p for p in players)
            posted[post] = (mode, lock, [p["discord_id"] for p in players])

        for mode in ("open", "captains", "mayram", "parallel"):
            parallel = mode == "parallel"
            mode = "captains" if parallel else mode
            await app.QueueLauncherView().start_selected(
                NS(
                    id=server.sequence,
                    message=NS(id=max(server.queues.posts)),
                    user=server.staff,
                    guild=server,
                    channel=server.queues,
                    response=AsyncMock(),
                    followup=AsyncMock(),
                ),
                mode,
            )
            app.player_queue.update({uid: db.get_player(uid) for uid in ids})
            draft = None
            if mode == "captains":
                draft = captain_fixture(app, ids)
                app.captain_draft = draft
            app.ready_check = {"passed": True} if not draft else None
            with patch.object(app.recovery, "checkpoint", return_value=None):
                await app.generate_teams(queues, draft)
            app.captain_draft = app.ready_check = None
            numbers = []
            previous = None
            for index, winner in enumerate(("blue", "red", "red")):
                mid = app.last_teams_message_id
                history_id = app.last_match_history_message_id
                numbers.append(app.game_number)
                assert mid and history_id and len(set(numbers)) == index + 1
                remember(mode, app.last_blue_team, app.last_red_team, mid, previous)
                previous = mid
                await app.result.callback(history, winner)
                if mode == "open" and index == 1:
                    old = load(mid)
                    await app.rollback_latest(history)
                    with db.connect() as conn:
                        assert not conn.execute("SELECT id FROM matches WHERE result_message_id=%s", (mid,)).fetchone()
                    assert match_snapshot.one(app.last_blue_team + app.last_red_team) == posted[mid][1]
                    assert not load(mid) and load(old["parent"])["state"] == "playing"
                    await app.result.callback(history, "blue")
                    assert load(mid)["score"] == [1, 1]
                    await app.rollback_latest(history)
                    await app.result.callback(history, winner)
                    assert "ended" in store.transaction(
                        store.click, 42, history_id, ids[0], False, old["token"]
                    )
                d = load(mid)
                assert (
                    d
                    and d["games"] == numbers
                    and d["score"] == [[1, 0], [2, 0], [2, 1]][index]
                ), d
                post = server.history.posts[history_id]
                if index == 2:
                    assert (
                        d["state"] == "done"
                        and not controls(post)
                        and "Team A wins" in pcl_ui.text(post)
                    )
                    break
                if mode == "open" and index == 0:
                    await post.delete()
                    await app.rematch_service.reconcile(server, d)
                    history_id = load(mid)["mid"]
                    assert history_id != post.id
                    post = server.history.posts[history_id]
                assert len(controls(post)) == 2 and all(
                    k.startswith("pcl:series") for k in controls(post)
                )

                def accept(uid, history_id=history_id, d=d):
                    return store.transaction(
                        store.click, 42, history_id, uid, True, d["token"]
                    )

                assert "original" in accept(88)
                assert "confirmed" in accept(ids[0])
                assert "Already" in accept(ids[0])
                await asyncio.gather(
                    *(asyncio.to_thread(accept, uid) for uid in ids[1:] + [ids[-1]])
                )
                app.rematch_service = ui.Service(app)
                await advance(mid)
                ready = load(mid)
                assert ready["state"] == "ready" and not controls(post)
                # Drive a restored persistent ready callback alongside the normal queue.
                i = NS(
                    user=NS(id=ids[0], bot=False),
                    guild_id=42,
                    channel_id=server.queues.id,
                    message=server.queues.posts[ready["ready_id"]],
                    response=AsyncMock(),
                    followup=AsyncMock(),
                )
                await app.ReadyControls().respond(i, True)
                i.response.defer.assert_awaited_once()
                assert load(mid)["ready"] == ids[:1]
                for uid in ids[1:]:
                    assert "confirmed" in store.transaction(
                        store.click, 42, ready["ready_id"], uid, True
                    )
                if parallel:
                    # A separate signup occupies the primary slot. It must survive unchanged.
                    await app.QueueLauncherView().start_selected(
                        NS(
                            id=server.sequence,
                            message=NS(
                                id=max(server.queues.posts.keys() - {ready["ready_id"]})
                            ),
                            user=server.staff,
                            guild=server,
                            channel=server.queues,
                            response=AsyncMock(),
                            followup=AsyncMock(),
                        ),
                        "open",
                    )
                    assert app.queue_message_id
                    signup = app.queue_message_id
                    await advance(mid)
                    assert (
                        app.other_game["teams_message"] == ready["ready_id"]
                        and app.queue_message_id == signup
                    )
                    assert app.other_game["voice"]["id"] == ready["ready_id"]
                    game = app.other_game
                    remember(mode, game["blue"], game["red"], ready["ready_id"], mid)
                    assert not any(match_snapshot.KEY in p for p in game["players"].values())
                    assert await app.record_other_result(history, "red", game)
                    assert not app.other_game and app.queue_message_id == signup
                    assert load(ready["ready_id"])["score"] == [2, 0]
                    await app.delete_queue_message()
                    await app.ensure_queue_launcher(repost=True)
                    break
                await advance(mid)
                assert load(mid)["published"]
                if mode == "open" and index == 0:
                    app.queue_snapshot_restored = False
                    app.last_queue_snapshot = None
                    await app.restore_queue_snapshot()
                    app.queue_snapshot_task.cancel()
                    await app.restore_match_result_buttons()
                    assert len(server.history.posts) == 2
                assert app.last_teams_message_id == ready["ready_id"]
                assert (
                    store.roster(app.last_blue_team, app.last_red_team, mode)
                    == d["teams"][5:] + d["teams"][:5]
                )
                assert bool(app.voice_game) == (mode != "mayram")
                assert "Series game" in pcl_ui.text(
                    server.queues.posts[ready["ready_id"]]
                )
            print(mode, "parallel signup passed" if parallel else "three games passed")
        with db.connect() as c:
            assert c.execute(
                "SELECT earned,count(*),sum(spent) FROM pcl_captain_coins GROUP BY earned ORDER BY earned"
            ).fetchall() == [(2, 25, 0), (4, 25, 0), (5, 15, 0), (8, 15, 0)]
            assert c.execute("SELECT count(*) FROM matches").fetchone() == (8,)
            assert c.execute("SELECT count(*) FROM mayram_results").fetchone() == (3,)
            rows = c.execute("""SELECT result_message_id, relationship_ids, relationship_roles, relationship_mode,
                            captain_ids, draft_record, match_snapshot FROM matches ORDER BY id""").fetchall()
            assert {row[0] for row in rows} == posted.keys()
            assert sum(r[-1]["kind"] == "rematch" for r in rows) == 5
            assert sum(draft_record.valid_picks(r[-2]) for r in rows if r[-2]) == 2
            for post, lineup, roles, mode, pair, record, doc in rows:
                queue, prior, ordered = posted[post]
                assert queue == mode and lineup == ordered
                assert doc["teams_message_id"] == post and doc["source"] == "staff"
                assert all(doc[k] == prior[k] for k in ("locked_at", "roster", "kind", "previous_post"))
                assert doc["lineup_changed"] is False and doc["locked_gaps"] == doc["final_gaps"]
                if mode == "open":
                    assert pair is None and record is None
                    continue
                result = draft_history.project(dict(relationship_mode=mode, relationship_ids=lineup,
                    relationship_roles=roles, captain_ids=pair, draft_record=record, match_snapshot=doc))
                if doc["kind"] == "rematch":
                    assert record["kind"] == "rematch" and "picks" not in record
                    assert result["status"] == "rematch" and result["choices"] is None
                    assert result["first_pick"] is None and result["final_captains"]
                else:
                    assert result["status"] == "recorded" and len(result["choices"]) == 8
            print("Eight independent role locks, five rematches and two fresh draft orders passed")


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
            captain_auction.setup(db.connect)
            captain_auction.setup(db.connect)
            boundaries()
            asyncio.run(simulate())
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
