"""Run only against a disposable local schema with fictional members."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS
from unittest.mock import patch
from uuid import uuid4

import psycopg
from postgres_relationships_smoke import LOCAL, TEAM
from postgres_season_center import IDS, commit, refuse
from season_fixture import prepare
from test_community import Guild

import community_store as s
import database
from community_reports import DEFAULTS, build
from community_service import Service

G = 42
CFG = {
    "channel": 10,
    "news": 12,
    "enabled": True,
    "announce": True,
    "verified": 20,
    "minimum": 5,
    "limits": {
        **DEFAULTS,
        "Games": [1, 2],
        "Participants": [10],
        "Verified": [9, 10, 11],
        "Mayrams": [1],
    },
}
ROSTER = [
    dict(p, role_ratings={p["assigned_role"]: 1400}, primary_role=p["assigned_role"])
    for p in TEAM
]


def game(n, mode="open", roster=None):
    with database.connect() as c:
        s.game(c, G, n, mode, "blue", roster or ROSTER, 7000, 7100, 400)


async def exercise():
    database.setup_database()
    database.setup_database()
    for uid in IDS:
        database.save_player(uid, "Fictional", "Gold IV", 1200, "Top", "Mid")
    guild = Guild()
    guild.id = 42
    guild.get_role(20).members = [
        NS(id=uid, display_name="Example", bot=False) for uid in IDS
    ]
    svc = Service(NS(bot=None, app=None))
    assert s.config(G)["state"] == "Unconfigured"
    s.save(G, 0, CFG)
    game(100)
    assert s.load(G, IDS) is None and not s.deliveries(G)
    panel = guild.channels[10]
    panel.lost = True
    try:
        await svc.tick(guild)
    except TimeoutError:
        pass
    assert len(panel.messages) == 1 and s.config(G)["error"]
    await svc.tick(guild, True)
    assert len(panel.messages) == 1 and not s.config(G)["due"]
    with database.connect() as c:
        c.execute("UPDATE players SET wins=1")
    token = prepare(G, IDS, "S1")
    with patch.object(s, "activate", side_effect=RuntimeError):
        try:
            commit(token)
        except RuntimeError:
            pass
    assert s.load(G, IDS) is None
    commit(token)
    assert refuse(token)
    assert len(s.load(G, IDS)["cycles"]) == 1 and not s.deliveries(G)
    s.verified(G, 10)
    assert not s.deliveries(G)
    s.verified(G, 11)
    s.verified(G, 9)
    s.verified(G, 11)
    game(5, "test")
    game(6, roster=[dict(p, test_player=True) for p in ROSTER])
    assert not s.load(G, IDS)["events"]
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(game, [1, 1, 1]))
    assert len(s.load(G, IDS)["events"]) == 1
    game(2)
    with database.connect() as c:
        s.rollback(c, G, 2)
    assert len(s.load(G, IDS)["events"]) == 1
    assert len(s.deliveries(G)) == 3
    news = guild.channels[12]
    news.lost = True
    await svc.tick(guild, True)
    assert s.config(G)["failures"] == 1 and len(news.messages) == 3
    s.retry(G)
    svc = Service(NS(bot=None, app=None))
    await svc.tick(guild, True)
    assert (
        len(news.messages) == 3 and not s.deliveries(G) and not s.config(G)["failures"]
    )
    with database.connect() as c:
        s.rollback(c, G, 1)
    game(3)
    assert not s.deliveries(G)
    game(4, "mayram")
    await svc.tick(guild, True)
    assert len(news.messages) == 4
    panel.messages.clear()
    await svc.tick(guild, True)
    assert len(panel.messages) == 1
    with database.connect() as c:
        c.execute("UPDATE players SET wins=2")
    commit(prepare(G, IDS, "S2"))
    game(5, "captains")
    data = s.load(G, IDS)
    assert (
        len(data["cycles"]) == 2
        and len(data["events"]) == 3
        and data["cycles"][1]["sample"] == 10
    )
    assert len(s.deliveries(G)) == 2
    for page in range(10):
        assert build(data, CFG, page, sid="*")["title"]
    print(
        "PASS: preseason, failed and repeated transitions, two seasons, duplicate results, rollback, Mayrams, delivery recovery and membership baseline"
    )


if __name__ == "__main__":
    schema = "community_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
