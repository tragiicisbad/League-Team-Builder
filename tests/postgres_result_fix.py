"""Disposable loopback only. Run from repo root like postgres_match_lifecycle.py."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import Mock, AsyncMock, patch
from uuid import uuid4

import discord
import psycopg
import captain_auction
import community_store
import database
import match_history_ui
import match_snapshot
import pcl_ui
import rematch_store
import result_fix as fix
import result_fix_discord as ui
import staff_audit
import wrapped_store
from postgres_relationships_smoke import LOCAL, TEAM, NAMES
from queue_history_fixture import Server
from test_two_game_lifecycle import offline_bot


async def test(receipt):
    app, guild = offline_bot(), Server()
    app.membership_guild_id = lambda: guild.id
    guild.fetch_member = AsyncMock(return_value=guild.staff)
    guild.get_member = lambda uid: NS(id=uid)
    app.bot = NS(leaderboard_post=Mock())
    app.sync_member_rank_role = app.update_winrate_channel = app.update_queue_message = AsyncMock()
    app.season_standings_board = None
    app.rematch_service = NS(wake=asyncio.Event())
    app.queue_snapshot_restored = True
    app.save_queue_snapshot = Mock()
    app.queue_message_id = 2001
    app.active_queue_type = "open"
    post = guild.sequence - 100
    history = guild.sequence + 1
    ids = [p["discord_id"] for p in TEAM]
    for p in TEAM:
        database.save_player(p["discord_id"], p["name"], "Gold IV", 1200, "Mid", "ADC", third_role="Top")
    roster = [dict(database.get_player(p["discord_id"]), assigned_role=p["assigned_role"]) for p in TEAM]
    match_snapshot.lock(roster[:5], roster[5:], "open")
    totals = [sum(p["role_ratings"][p["assigned_role"]] for p in team) for team in (roster[:5],roster[5:])]
    embed = match_history_ui.build(post,"Game #152 • Open - All Ranks",roster[:5],roster[5:],
        app.role_emoji,app.role_display_name,winner="red",actor=99)
    message = await guild.history.send(**match_history_ui.payload(embed,None,marker=f"PCL result {post}",edit=False))
    assert message.id == history
    with database.connect() as c:
        staff_audit.setup(c)
        wrapped_store.begin(c)
        c.execute("""INSERT INTO community_config(guild,config,active)
            SELECT 42,'{"announce":false}'::jsonb,id FROM title_seasons WHERE finalized IS NULL""")
        c.execute("INSERT INTO community_cycles(guild,season,started) SELECT 42,active,now() FROM community_config")
        game = database.save_match("red",NAMES[:5],NAMES[5:],*totals,30,assignments=roster,mode="open",
            transaction=c,result_message_id=post,teams_message_id=post,history_message_id=history,
            game_number=152,result_source="staff")
        rematch_store.record(c,42,post,152,"open",roster[:5],roster[5:],"red",10,11,history)
        d = rematch_store.get(c,42,post)
        d.update(embed=embed.to_dict(),state="done",reason="Expired")
        rematch_store.save(c,d,False)
        captain_auction.settle(c,42,game,roster,set(ids[5:]))
        community_store.game(c,42,game,"open","red",roster,*totals,400)
        old = wrapped_store.before_result(c,roster)
        changes = []
        for i,p in enumerate(roster):
            uid, role = ids[i], p["assigned_role"]
            change = dict(discord_id=uid,assigned_role=role,wins_delta=-int(i>=5),losses_delta=-int(i<5))
            delta,_ = database.update_player_after_match(uid,role,won=i>=5,transaction=c,previous=change)
            app.update_overall_rating_from_selected_roles(uid,transaction=c)
            changes.append(dict(change,role_rating_delta=-delta))
        wrapped_store.after_result(c,old,game)
        if receipt:
            fix.remember(c,42,game,dict(last_teams_message_id=post,last_match_history_message_id=history,
                         game_number=152,winner="red",player_changes=changes))
            assert "_after" not in changes[0]
            assert c.execute("SELECT result_review IS NOT NULL FROM matches").fetchone()[0]

    ctx = guild.context(guild.history)
    ctx.message = NS(reference=NS(channel_id=11,message_id=history))
    app.player_queue = {k:database.get_player(k) for k in ids[:6]}
    app.waitlist_queue = {ids[8]:database.get_player(ids[8])}
    app.player_queue[ids[0]]["emergency_fill"] = True
    app.last_result_rollback = None
    order = tuple(app.player_queue), tuple(app.waitlist_queue)
    req = fix.Request(42,99,11,history,152,"blue")
    review = fix.run(req)
    assert review.score == [1,0] and review.ratings[0]["delta"] == 30
    assert review.ratings[0]["evidence"] == ("receipt" if receipt else "reconciled_history")
    def state():
        with database.connect() as c:
            return [c.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall() for table in
                ("matches","players","pcl_captain_coins","wrapped_observations","pcl_series_games",
                 "community_events","pcl_audit_events")]
    original = state()
    try:
        with patch.object(staff_audit,"record",side_effect=RuntimeError("abort")):
            fix.run(req,expected=review,render=lambda r:ui.card(app,r))
    except RuntimeError as exc:
        assert str(exc) == "abort"
    else:
        raise AssertionError("Should roll back")
    assert state() == original
    await ui.request(app,ctx,"152","blue","")
    sent = guild.staff.send.await_args
    assert sent and "view" in sent.kwargs, str(sent)
    view = sent.kwargs["view"]
    assert state() == original and "Red → Blue" in sent.args[0]
    i = NS(user=guild.staff,response=AsyncMock(),edit_original_response=AsyncMock())
    await view.confirm.callback(i)
    msg = i.edit_original_response.await_args.kwargs["content"]
    assert "saved as a Blue win" in msg, msg
    assert app.rematch_service.wake.is_set()
    assert order == (tuple(app.player_queue),tuple(app.waitlist_queue))
    assert app.player_queue[ids[0]]["emergency_fill"] and app.queue_message_id==2001
    for uid in [*app.player_queue,*app.waitlist_queue]:
        assert (app.player_queue|app.waitlist_queue)[uid]["role_ratings"] == database.get_player(uid)["role_ratings"]
    with database.connect() as c:
        assert c.execute("SELECT id,winner FROM matches").fetchall() == [(game,"blue")]
        assert c.execute("SELECT count(*) FROM pcl_audit_events WHERE action='Winner corrected'").fetchone()==(1,)
        d=rematch_store.get(c,42,post)
        assert d["score"]==[1,0] and d["state"]=="done" and "Blue Team · Victory" in d["embed"]["fields"][0]["name"]
        assert c.execute("SELECT player,earned FROM pcl_captain_coins ORDER BY player").fetchall()==[
            (uid,8 if i<5 else 5) for i,uid in enumerate(ids)]
        assert c.execute("SELECT fact->>'winner' FROM community_events WHERE kind='game'").fetchone()==("blue",)
        assert c.execute("SELECT count(*) FROM wrapped_observations WHERE match_id=%s AND won",(game,)).fetchone()==(5,)
    saved=state()
    for side in ("blue","red"):
        try:
            fix.run(fix.Request(42,99,11,history,152,side))
        except ValueError:
            pass
        else:
            raise AssertionError("Duplicate correction")
    assert state()==saved
    print("PASS closed series, queue, ratings, coins, rollback, duplicate, preview + confirm",receipt)


if __name__=="__main__":
    with psycopg.connect(LOCAL,autocommit=True) as control:
        for capture in [False,True]:
            name="fix_"+uuid4().hex
            control.execute("CREATE SCHEMA "+name)
            try:
                database.DATABASE_URL=LOCAL+" options=-csearch_path="+name
                database.setup_database()
                captain_auction.setup(database.connect)
                asyncio.run(test(capture))
            finally:
                control.execute("DROP SCHEMA "+name+" CASCADE")
