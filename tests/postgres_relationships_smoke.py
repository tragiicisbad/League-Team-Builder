"""Run with PYTHONPATH=. against a disposable localhost PostgreSQL on port 55479."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from statistics import median
from threading import Event
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from discord.ext import commands
import psycopg

import database
import player_relationships as stats
import profile_accounts
import riot_integration
from pcl_ratings import ROLES

UID = 300000000000000001
TEAM = [dict(discord_id=UID + i, name=f"Test{i}", assigned_role=role) for i, role in enumerate(ROLES * 2)]
NAMES = [f"{p['assigned_role']}: {p['name']}" for p in TEAM]
LOCAL = "host=127.0.0.1 port=55479 dbname=postgres user=opgg"


def record(mode="open"):
    return database.save_match("blue", NAMES[:5], NAMES[5:], 800, 800, 30, assignments=TEAM, mode=mode)


def report():
    return stats.load_report(UID, other=UID + 1)


def verify():
    database.setup_database()
    riot_integration.setup()
    database.setup_database()
    for p in TEAM:
        database.save_player(p["discord_id"], p["name"], "Silver IV", 800, "Mid", "ADC", "Jungle")
    assert report().summary.games == 0
    first = record()
    record("mayram")
    assert report().pair.record.wins == 1
    assert database.get_match_history()[-1][0] == first
    assert json.loads(database.get_match_history()[-1][3]) == NAMES[:5]
    ids = [p["discord_id"] for p in TEAM]
    database.update_player_after_match(UID,"Top",won=True)
    from season_fixture import prepare
    database.full_season_rollover(gid=10, members=ids,
        token=prepare(10, ids, "Archive"), actor=UID)
    archive = report().archives[0]
    assert first == record("captains")
    assert report().summary.games == 2
    assert stats.load_report(UID, archive, "Top").summary.games == 1
    assert stats.load_report(UID, stats.CURRENT, "Mid").summary.games == 0
    with database.connect() as conn:
        # Exact duplicate, then conflicting copy with a different roster.
        conn.execute("""INSERT INTO season_match_history
            SELECT nextval('season_match_history_id_seq'), season_name, archived_at, original_match_id,
            date_played, winner, blue_team, red_team, blue_rating, red_rating, rating_change,
            relationship_ids, relationship_roles, relationship_mode
            FROM season_match_history WHERE original_match_id=%s""", (first,))
    assert report().summary.games == 2
    with database.connect() as conn:
        conn.execute("UPDATE season_match_history SET relationship_ids[1]=42 WHERE id=3")
    assert report().summary.games == 1
    with database.connect() as conn:
        conn.execute("DELETE FROM season_match_history WHERE id=3")
        conn.execute("DELETE FROM matches WHERE id=%s", (first,))
    assert report().summary.games == 1

    # A write committed mid-read must appear only in the next request.
    entered, proceed = Event(), Event()
    original = stats.tournament_evidence

    def pause(conn, uid):
        result = original(conn, uid)
        entered.set()
        assert proceed.wait(10)
        return result

    with ThreadPoolExecutor(1) as pool, patch.object(stats, "tournament_evidence", pause):
        pending = pool.submit(report)
        assert entered.wait(10)
        record()
        proceed.set()
        assert pending.result().summary.games == 1
    assert report().summary.games == 2

    legacy = database.save_match("red", NAMES[:5], NAMES[5:], 800, 800, 30)
    assert report().summary.games == 2
    with database.connect() as conn:
        conn.execute("UPDATE matches SET date_played='2026-05-01 15:00' WHERE id=%s", (legacy,))
        conn.execute("""INSERT INTO riot_games(code,token,snapshot,status,winner,local_match_id,created_at)
            VALUES ('fixture','fixture',%s::jsonb,'completed','red',%s,'2026-05-01 14:15+00')""",
                     (json.dumps({"blue": TEAM[:5], "red": TEAM[5:]}), legacy))
    assert report().summary.games == 3
    with database.connect() as conn:
        alternate = [dict(player, discord_id=player["discord_id"] + 20) for player in TEAM]
        conn.execute("""INSERT INTO riot_games(code,token,snapshot,status,winner,local_match_id,created_at)
            VALUES ('ambiguous','fixture',%s::jsonb,'completed','red',%s,'2026-05-01 14:15+00')""",
                     (json.dumps({"blue": alternate[:5], "red": alternate[5:]}), legacy))
    assert report().summary.games == 2
    with database.connect() as conn:
        conn.execute("UPDATE riot_games SET status='rolled_back'")
        conn.execute("DELETE FROM players WHERE discord_id=%s", (UID + 1,))
    assert UID + 1 not in report().registered and report().summary.games == 2
    database.save_player(UID + 1, "Renamed", "Silver IV", 800, "Support", "ADC", "Jungle")
    assert UID + 1 in report().registered and report().pair.record.games == 2
    with patch.object(stats, "membership_guild_id", return_value=42):
        with database.connect() as conn:
            conn.execute("""INSERT INTO pcl_membership(guild_id,discord_id,present) VALUES(42,%s,FALSE)""", (UID + 1,))
        assert UID + 1 not in report().registered
        with database.connect() as conn:
            conn.execute("UPDATE pcl_membership SET present=TRUE WHERE guild_id=42")
            conn.execute("""INSERT INTO pcl_return_reviews(cycle,guild_id,discord_id,status)
                VALUES('fixture',42,%s,'pending')""", (UID + 1,))
        assert UID + 1 not in report().registered
        with database.connect() as conn:
            conn.execute("UPDATE pcl_return_reviews SET status='approved' WHERE cycle='fixture'")
        assert UID + 1 in report().registered and report().pair.record.games == 2
    print("PostgreSQL storage, duplicates, rollback, rollover, concurrent insert, identity and recovery passed")


async def verify_result_writer():
    # Exercise the real command registry and result save path without logging in.
    with patch.object(commands.Bot, "run"), patch("dotenv.load_dotenv"):
        import bot
    assert all(bot.bot.get_command(name) for name in ("profile", "history", "duo", "versus", "synergy", "rivals"))
    removed = ("achievements ach achievementsprogress progress equiptitle unequiptitle achievementboard "
               "achboard rarest achievementsettings achievementaudit achievementbackfill achievementstatus "
               "achievementreconcile achievementlog achievementadmin")
    assert not set(removed.split()).intersection(bot.bot.all_commands)
    assert all(bot.bot.get_command(name) for name in ("title", "titles", "halloffame", "hof", "seasonalaudit"))
    assert all(bot.bot.get_command(name) for name in ("move","recall","vcsetup","vclobby","vcstatus","repairvc","resetvc"))
    before = report().summary.games
    roster = [dict(database.get_player(p["discord_id"]), assigned_role=p["assigned_role"]) for p in TEAM]
    from queue_history_fixture import Server
    server = Server()
    ctx = server.context(server.history)
    post = await bot.match_posts.render(server.history, 12345, None, bot.match_history_ui.build(
        12345, "Captains Draft", roster[:5], roster[5:], bot.role_emoji, bot.role_display_name),
        bot.MatchResultView())

    def counters():
        with database.connect() as conn:
            return conn.execute("""SELECT discord_id,wins,losses,season_rating_change,streak,
                 season_best_win_streak,season_best_loss_streak FROM players ORDER BY discord_id""").fetchall()
    prior=counters()
    with patch.multiple(bot, membership_guild_id=lambda:42, queue_locked=True,
                        last_match_history_message_id=post.id, last_match_history_channel_id=server.history.id,
                        ensure_queue_launcher=AsyncMock(), last_blue_team=roster[:5], last_red_team=roster[5:], last_teams_message_id=12345, active_queue_type="captains",
                        sync_member_rank_role=AsyncMock(),
                        delete_queue_message=AsyncMock(), create_queue_message=AsyncMock(),
                        update_winrate_channel=AsyncMock(), settle_active_betting=AsyncMock(return_value=None)):
        with patch.object(bot, "voice_game", {"id":12345}), patch.object(bot.bot.voice_service, "result", return_value=1999999999) as signal:
            await bot.record_result(ctx, "invalid")
            signal.assert_not_called()
            before_posts = set(server.history.posts)
            await bot.record_result(ctx, "red")
            signal.assert_called_once_with({"id":12345})
            assert "<t:1999999999:R>" in str(post.view.to_components())
            assert set(server.history.posts) == before_posts and len(post.components) == 1
            text = bot.pcl_ui.text(post)
            assert "Recorded by <@99>" in text and "Red Team · Victory" in text
            assert not any(c["type"] == 2 for c in bot.pcl_ui.walk(bot.pcl_ui.components(post)))
        mid = bot.last_result_rollback["match_id"]
        with database.connect() as conn:
            ids, roles, mode = conn.execute("""SELECT relationship_ids, relationship_roles, relationship_mode
                FROM matches WHERE id=%s""", (mid,)).fetchone()
        assert ids == [p["discord_id"] for p in TEAM] and roles == ROLES * 2 and mode == "captains"
        assert report().summary.games == before + 1
        after = counters()
        assert after != prior
        bot.last_blue_team, bot.last_red_team = roster[:5], roster[5:]
        bot.last_teams_message_id = 12345
        bot.queue_locked = True
        with patch.object(bot,"voice_game",{"id":12345}), patch.object(bot.bot.voice_service,"result") as signal:
            await bot.record_result(ctx, "red")
            signal.assert_not_called()
        assert counters() == after and bot.last_result_rollback["match_id"] == mid
        with patch.multiple(bot, require_admin=AsyncMock(return_value=True),
                            update_queue_message=AsyncMock(), create_queue_message_unlocked=AsyncMock(),
                            update_teams_message=AsyncMock(), build_teams_embed=lambda **kwargs: None,
                            send_embed=AsyncMock(), update_match_history_teams_message=AsyncMock(return_value=True)):
            await bot.rollback_latest(ctx)
        assert prior == counters()
        assert report().summary.games == before
    print("Offline bot registration, real result insert and rollback deletion passed")


class Counted(psycopg.Connection):
    statements = 0

    def execute(self, *args, **kwargs):
        type(self).statements += 1
        return super().execute(*args, **kwargs)


def benchmark(size):
    with database.connect() as conn:
        conn.execute("TRUNCATE history_links, matches, season_match_history, riot_games")
        conn.execute("""INSERT INTO matches
            (date_played, winner, blue_team, red_team, blue_rating, red_rating, rating_change,
             relationship_ids, relationship_roles, relationship_mode)
            SELECT '2026-09-01 12:00', CASE WHEN n %% 3=0 THEN 'blue' ELSE 'red' END,
                   %s, %s, 800, 800, 30, ARRAY(SELECT %s::bigint + i + (n %% 20)*10
                   FROM generate_series(0,9) AS i), %s, 'open'
            FROM generate_series(1,%s) AS n""",
                     (json.dumps(NAMES[:5]), json.dumps(NAMES[5:]), UID, ROLES * 2, size))
        conn.execute("ANALYZE matches")
    timings = []
    with patch.object(stats, "connect", lambda: Counted.connect(database.DATABASE_URL)), patch.object(
            profile_accounts, "connect", lambda: Counted.connect(database.DATABASE_URL)):
        for i in range(6):
            Counted.statements = 0
            start = perf_counter()
            result = report()
            assert result.pair.record.games == size // 20
            base_queries = Counted.statements
            profile_accounts.approved_profile_urls([UID, UID + 1])
            elapsed = 1000 * (perf_counter() - start)
            if i:
                timings.append(elapsed)
    print(f"{size} saved / {size // 20} selected: {median(timings):.1f} ms median, "
          f"{base_queries} report statements, {Counted.statements} including pair links")


if __name__ == "__main__":
    schema = "relationships_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            verify()
            asyncio.run(verify_result_writer())
            benchmark(200)
            benchmark(50000)
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
