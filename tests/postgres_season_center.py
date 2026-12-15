"""Run only against a disposable local PostgreSQL cluster. All records fictional."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import discord
import psycopg
from postgres_relationships_smoke import LOCAL, TEAM, record
from season_fixture import prepare

import database as db
import season_delivery as delivery
import season_management as store
import wrapped_store
from pcl_ratings import ROLES
from seasonal_title_storage import Changed

IDS = [p["discord_id"] for p in TEAM]


def commit(token):
    return db.full_season_rollover(gid=42, members=IDS, token=token, actor=IDS[0])


def refuse(token):
    try:
        commit(token)
    except Changed:
        return True
    return False


def snapshot():
    with db.connect() as c:
        return [
            c.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
            for t in (
                "season_player_history",
                "season_match_history",
                "season_receipts",
                "wrapped_places",
                "seasonal_awards",
            )
        ]


def exercise():
    db.setup_database()
    db.setup_database()
    for p in TEAM:
        db.save_player(p["discord_id"], p["name"], "Silver IV", 800, "Fill", "Mid")
    assert store.public() == ("Current season", {})
    with db.connect() as c:
        c.execute("""CREATE TABLE native_ticket_completion(ticket_id bigint,guild_id bigint,
                       owner_id bigint,verified_at float,summary text);
                     CREATE TABLE bot_queue_state(id int,payload text);
                     CREATE TABLE voice_games(guild_id bigint,data jsonb);
                     CREATE TABLE riot_games(status text);
                     INSERT INTO bot_queue_state VALUES (1,'{"queue_type":"mayram","locked":true,"players":[1]}');
                     INSERT INTO mayram_players(discord_id,rating,wins,losses) VALUES (7,2058,12,7);""")
        c.execute("UPDATE players SET wins=5")
    plan = store.preview(42, IDS, "soft")
    assert len(plan["blocks"]) >= 2 and all(r["missing"] for r in plan["rows"])
    assert refuse(plan["token"])
    try:
        prepare(42, IDS, "Winter", "baseline")
    except Changed:
        pass
    else:
        raise AssertionError("Missing baselines accepted")
    with db.connect() as c:
        c.cursor().executemany(
            "INSERT INTO native_ticket_completion VALUES (%s,42,%s,1,%s)",
            [(uid, uid, json.dumps(dict(role_ratings=dict.fromkeys(ROLES, 1600)))) for uid in IDS],
        )
        c.execute("""INSERT INTO native_ticket_completion SELECT ticket_id+1,guild_id,owner_id,2,
            '{"returning":true}' FROM native_ticket_completion""")
    old = snapshot()
    for n, policy in enumerate(store.POLICIES, 1):
        record()
        with db.connect() as c:
            c.execute("""UPDATE players SET rating=1901,top_rating=1870,jungle_rating=1645,
                mid_rating=2435,adc_rating=2175,support_rating=1995,wins=6,losses=1,season_best_win_streak=5""")
        token = prepare(42, IDS, "Winter", policy, {2: "off", 3: "auto"}.get(n, "manual"))
        plan = store.preview(42, IDS)
        assert not plan["blocks"] and plan["token"] == token and plan["matches"] == 1
        if n == 1:
            with db.connect() as c:
                c.execute("UPDATE players SET top_rating=1871")
            assert refuse(token)
            with db.connect() as c:
                c.execute("UPDATE players SET top_rating=1870")
                c.execute('INSERT INTO voice_games VALUES(42,\'{"phase":"active"}\')')
            assert refuse(token)
            with db.connect() as c:
                c.execute("DELETE FROM voice_games")
                c.execute("INSERT INTO riot_games VALUES ('processing')")
            assert refuse(token)
            with db.connect() as c:
                c.execute("DELETE FROM riot_games")
                c.execute("SELECT pg_advisory_xact_lock(737015204303)")
                assert refuse(token)
            with patch.object(wrapped_store, "begin", side_effect=RuntimeError):
                try:
                    commit(token)
                except RuntimeError:
                    pass
            assert store.preview(42, IDS)["token"] == token
        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(refuse, [token, token])) == 1
        assert refuse(token)
        with db.connect() as c:
            scores = c.execute(
                f"SELECT {wrapped_store.SCORES},wins,losses,season_best_win_streak FROM players"
            ).fetchall()
            assert scores == [(plan["rows"][0]["after"], 0, 0, 0)] * 10
            assert (
                c.execute("""SELECT scores FROM wrapped_observations o JOIN title_seasons t
                ON o.season=t.id WHERE t.finalized IS NULL AND kind='start'""").fetchall()
                == [(scores[0][0],)] * 10
            )
            assert c.execute(
                "SELECT rating,wins,losses FROM mayram_players WHERE discord_id=7"
            ).fetchone() == (2058, 12, 7)
            assert c.execute("SELECT payload::jsonb->>'queue_type' FROM bot_queue_state").fetchone() == (
                "mayram",
            )
            assert c.execute("SELECT count(*) FROM wrapped_release").fetchone() == (0,)
            assert c.execute("SELECT count(*) FROM season_receipts").fetchone() == (n,)
            assert c.execute("SELECT count(*) FROM title_seasons WHERE finalized IS NULL").fetchone() == (1,)
        new = snapshot()
        assert all(all(row in after for row in before) for before, after in zip(old, new))
        old = new
        season, count, board, receipt, steps, places, games, status = store.archive(42)
        assert games == 1 and len(places) == 10 and count == n and not season.active
        assert status[2]["policy"] == policy and receipt[2]["wrapped"] == 10
        if n == 2:
            try:
                store.titles.reserve(board, 12, IDS[0])
            except Changed:
                pass
            else:
                raise AssertionError("Ceremony disabled")
        print(n, policy, scores[0][0], "archive and tracking passed")


async def recovery():
    # A post accepted by Discord with the acknowledgement lost must be adopted on retry.
    posts = []
    guild = NS(id=42, me=NS(id=5), chunked=True, get_member=lambda uid: None)
    ch = Mock(spec=discord.TextChannel, guild=guild, id=12)
    guild.fetch_channel = AsyncMock(return_value=ch)

    async def send(**payload):
        view = payload["view"]
        post = NS(
            id=len(posts) + 1,
            author=guild.me,
            embeds=[],
            components=[discord.components._component_factory(c) for c in view.to_components()],
        )
        posts.append(post)
        if len(posts) == 1:
            raise TimeoutError()
        return post

    async def history(**kw):
        for post in posts:
            yield post

    ch.send, ch.history = send, history
    app = NS(
        season_standings_board=NS(update=AsyncMock(return_value=True)),
        update_winrate_channel=AsyncMock(return_value=True),
    )
    service = NS(app=app, wake=asyncio.Event(), publish=AsyncMock(), bot=NS(user=guild.me))
    await delivery.process(service, guild)
    assert len(posts) == 9
    with db.connect() as c:
        sid, step = c.execute("SELECT season,step FROM season_delivery WHERE status='failed'").fetchone()
        c.execute("UPDATE season_delivery SET status='running' WHERE step='start'")
    await delivery.process(service, guild)
    await delivery.process(service, guild, str(sid), step)
    assert len(posts) == 9
    with db.connect() as c:
        assert not c.execute("SELECT step,error FROM season_delivery WHERE status<>'done'").fetchall()
        assert c.execute("SELECT count(DISTINCT message) FROM season_delivery").fetchone() == (9,)
    print("Restart, post-commit failure, adoption and no duplicate delivery passed")


if __name__ == "__main__":
    schema = "center_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            exercise()
            asyncio.run(recovery())
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
