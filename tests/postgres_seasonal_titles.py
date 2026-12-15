"""Disposable PostgreSQL only. Synthetic, fixed localhost, schema isolated."""

import asyncio
from types import SimpleNamespace as NS
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import patch
import psycopg
import database as db
from postgres_relationships_smoke import LOCAL, TEAM, UID, record
import seasonal_title_storage as store

IDS = [p["discord_id"] for p in TEAM]


def read(ids=IDS):
    return store.read(10, ids)


def refused(fn):
    try:
        fn()
    except store.Changed:
        return True
    return False


def run():
    db.setup_database()
    with db.connect() as c:
        c.execute("""CREATE TABLE ach_profiles(uid bigint,equipped text);
            CREATE TABLE ach_jobs(job int);
            CREATE FUNCTION enqueue_achievement() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN INSERT INTO ach_jobs VALUES(1); RETURN NULL; END $$;
            CREATE TRIGGER achievement_live AFTER INSERT ON matches FOR EACH ROW EXECUTE FUNCTION enqueue_achievement()""")
        c.execute("INSERT INTO ach_profiles VALUES(%s,'Obsolete')", (UID,))
    db.setup_database()
    db.setup_database()
    for p in TEAM:
        db.save_player(p["discord_id"], p["name"], "Silver IV", 800, "Mid", "ADC", "Jungle")
    assert not any(a["uid"] for a in read()[0]["awards"].values())
    for n in range(1, 4):
        name = f"Season {n}"
        for _ in range(20):
            record()
        with db.connect() as c:
            c.execute(
                """UPDATE players SET rating=1000, wins=20,season_rating_change=486, season_best_win_streak=12 WHERE discord_id<%s""",
                (UID + 5,),
            )
            c.execute(
                """UPDATE players SET rating=800, losses=20,season_rating_change=-392, season_best_loss_streak=11 WHERE discord_id>=%s""",
                (UID + 5,),
            )
        first = read()[0]
        assert first["awards"]["champion"]["uid"] == UID and first["awards"]["cursed"]["uid"] == UID + 5
        assert (
            first["games"] == 200
            and len(first["awards"]) == 10
            and all(a["uid"] for a in first["awards"].values())
        )
        assert read()[0] == first
        assert read(IDS[1:])[0]["awards"]["champion"]["uid"] == UID + 1
        assert read()[0]["awards"]["champion"]["uid"] == UID + 1
        with db.connect() as c:
            c.execute("UPDATE players SET rating=1200 WHERE discord_id=%s", (UID,))
        assert read()[0]["awards"]["champion"]["uid"] == UID
        with db.connect() as c:
            c.execute("INSERT INTO pcl_membership(guild_id,discord_id,present) VALUES (10,%s,FALSE)", (UID,))
        assert read()[0]["awards"]["champion"]["uid"] == UID + 1
        with db.connect() as c:
            c.execute("UPDATE pcl_membership SET present=TRUE")
            c.execute(
                "INSERT INTO pcl_return_reviews(cycle,guild_id,discord_id,status) VALUES ('pending',10,%s,'pending')",
                (UID,),
            )
        assert read()[0]["awards"]["champion"]["uid"] == UID + 1
        with db.connect() as c:
            c.execute("DELETE FROM pcl_return_reviews")
            c.execute("DELETE FROM pcl_membership")
        live = read()[0]
        assert live["awards"]["champion"]["uid"] == UID
        from season_fixture import prepare
        token = prepare(10, IDS, name)

        def roll():
            db.full_season_rollover(actor=UID, gid=10, members=IDS, token=token)

        with db.connect() as c:
            c.execute("UPDATE players SET wins=wins+1 WHERE discord_id=%s", (UID,))
        assert refused(roll)
        with db.connect() as c:
            c.execute("UPDATE players SET wins=wins-1 WHERE discord_id=%s", (UID,))
        with patch.object(db, "_archive_season", side_effect=RuntimeError("interruption")):
            try:
                roll()
            except RuntimeError:
                pass
            else:
                raise AssertionError()
        assert len(read()) == n and read()[0]["games"] == 200
        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(lambda _: refused(roll), range(2))) == 1
        db.setup_database()
        boards = read()
        assert boards[0]["games"] == 0 and len(boards) == n + 1
        assert all(b["awards"]["champion"]["uid"] == UID for b in read(IDS[1:])[1:])
        with db.connect() as conn:
            assert conn.execute(
                "SELECT max(season_best_win_streak),max(season_best_loss_streak) FROM players"
            ).fetchone() == (0, 0)
            assert conn.execute(
                "SELECT max(season_best_win_streak),max(season_best_loss_streak) FROM season_player_history WHERE season_name=%s",
                (name,),
            ).fetchone() == (12, 11)
        with db.connect() as c:
            assert c.execute("SELECT count(*) FROM seasonal_awards WHERE holder IS NOT NULL").fetchone() == (
                10 * n,
            )
            assert c.execute("SELECT count(*) FROM matches").fetchone() == (0,)
            assert c.execute("SELECT count(*) FROM ach_jobs").fetchone() == (0,)
            assert c.execute("SELECT equipped FROM ach_profiles").fetchone() == ("Obsolete",)
    b = boards[1]
    assert store.reserve(b, 12, UID) is None
    assert refused(lambda: store.reserve(b, 12, UID))
    store.delivered(b["id"], 98)
    assert store.reserve(b, 12, UID) == 98
    assert refused(lambda: store.reserve(b, 99, UID))
    print(
        "Three seasons, 30 exclusive holders, retired triggers, stale and concurrent rollover, transactional failure and ceremony reservation passed"
    )


async def discrepancy():
    from discord.ext import commands
    import seasonal_title_discord as ui

    with patch.object(commands.Bot, "run"), patch("dotenv.load_dotenv"):
        import bot
    assert not bot.bot.get_command("seasonalbackfill")
    other = UID + 42
    db.save_player(other, "Member A", "Silver IV", 900, "Top", "ADC", "Mid")
    with db.connect() as c:
        c.execute(
            "UPDATE players SET wins=25,losses=24,season_rating_change=17 WHERE discord_id=%s", (other,)
        )
        c.execute("UPDATE players SET wins=24,losses=24,season_rating_change=-51 WHERE discord_id=%s", (UID,))
        c.execute(
            "UPDATE title_seasons SET streaks_complete=false,summary=jsonb_build_object('version',1) WHERE finalized IS NULL"
        )
    record()  # Only the 48-game player has a recoverable match.
    db.save_match("red", ["A"] * 5, ["B"] * 5, 800, 800, 30)
    role = NS(name="Verified")
    guild = NS(
        id=10,
        roles=[role],
        chunked=True,
        unavailable=False,
        members=[NS(id=i, bot=False, roles=[role]) for i in IDS + [other]],
    )
    with (
        patch("database.membership_guild_id", return_value=10),
        patch.object(bot, "membership_guild_id", return_value=10),
        patch.object(bot.bot, "get_guild", return_value=guild),
    ):
        live = (await ui.boards(guild))[0]
        assert live["awards"]["grinder"]["uid"] == other
        assert live["awards"]["grinder"]["text"] == "49 games"
        assert live["awards"]["climber"]["delta"] == 17
        assert live["awards"]["freefall"]["delta"] == -51
        assert live["unavailable"] == ["unstoppable", "cursed"]
        bot.mayram_ratings.setup()
        member = NS(id=other, guild=guild, display_name="Member A")
        view = await bot.build_player_analytics(member, db.get_player(other), other)
        view.render()
        assert "49 games" in str(view.to_components())
        view.switch(ui.TAB)
        await view.refresh()
        assert "49 games" in str(view.to_components())
        assert [(r[-1], r[5] + r[6]) for r in bot.get_winrate_page()] == [(other, 49), (UID, 48)]
        with db.connect() as c:
            c.execute(
                """INSERT INTO pcl_return_reviews(cycle,guild_id,discord_id,status)
                         VALUES ('pending',10,%s,'pending')""",
                (other,),
            )
        assert all(r[-1] != other for r in bot.get_winrate_page())
        assert (await ui.boards(guild))[0]["awards"]["grinder"]["uid"] == UID
        with db.connect() as c:
            c.execute("DELETE FROM pcl_return_reviews WHERE discord_id=%s", (other,))
        assert (await ui.boards(guild))[0]["awards"]["grinder"]["uid"] == other
        guild.chunked = False
        assert refused(lambda: bot.get_winrate_page())
        with db.connect() as c:
            assert store.catalog(c)[-1]["awards"]["grinder"]["uid"] == other
    print(
        "Official 49 GP beats 48 with zero recovered games, V1 migration, winrates, profile and cache guard passed"
    )


def streaks():
    uid = IDS[-1]

    def state():
        with db.connect() as c:
            return c.execute(
                "SELECT streak,season_best_win_streak,season_best_loss_streak FROM players WHERE discord_id=%s",
                (uid,),
            ).fetchone()

    for won in [True] * 4 + [False] * 3 + [True]:
        db.update_player_after_match(uid, "Top", won=won)
    assert state() == (1, 4, 3)

    def submit(_):
        with db.connect() as c:
            mid = db.save_match("blue", [], [], 800, 800, 30, transaction=c, result_message_id=9182)
            if mid:
                db.update_player_after_match(uid, "Top", won=True, transaction=c)
            return bool(mid)

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(submit, range(2))) == 1
    assert state() == (2, 4, 3)
    print("Persistent maxima and concurrent result deduplication passed")


if __name__ == "__main__":
    schema = "seasonal_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            run()
            asyncio.run(discrepancy())
            streaks()
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
