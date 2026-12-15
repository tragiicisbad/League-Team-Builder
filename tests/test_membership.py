import ast
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord

import database
import membership
import riot_integration
import season_standings
import ticket_activity
from test_ticketing import Channel, Guild, SQLiteConnection, missing


class MembershipTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "membership.db"
        self.connect = lambda: sqlite3.connect(path, factory=SQLiteConnection)
        for target in ('membership.connect', 'database.connect', 'riot_integration.connect', 'season_standings.connect'):
            patcher = patch(target, self.connect)
            patcher.start()
            self.addCleanup(patcher.stop)
        config = patch.dict(os.environ, {"PCL_MEMBERSHIP_GUILD_ID": "10"})
        config.start()
        self.addCleanup(config.stop)
        with self.connect() as conn:
            conn.executescript('''CREATE TABLE players (
                discord_id BIGINT PRIMARY KEY, name TEXT, rank TEXT, rating INTEGER,
                primary_role TEXT, secondary_role TEXT, wins INTEGER, losses INTEGER,
                season_rating_change INTEGER, public_history BOOLEAN
            ); CREATE TABLE pcl_membership (
                guild_id BIGINT, discord_id BIGINT, present BOOLEAN,
                checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, generation INTEGER DEFAULT 1,
                PRIMARY KEY (guild_id, discord_id)
            ); CREATE TABLE matches (
                id INTEGER PRIMARY KEY, blue_team TEXT, red_team TEXT, winner TEXT, date_played TEXT
            );''')
            players = [(30 + i, f"Player {i}", "Gold", 2100 - i * 100, "Top", "Bot", 10 - i // 2, 4, 23, True)
                       for i in range(10)]
            conn.executemany("INSERT INTO players VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", players)
            teams = [json.dumps([f"Top: Player {i}" for i in range(start, start + 5)]) for start in (0, 5)]
            conn.execute("INSERT INTO matches VALUES (1, ?, ?, 'blue', '2026-01-01')", teams)
            ticket_activity.setup_activity(conn)
            membership.return_state.setup(conn)

    async def test_authoritative_departure_with_no_tickets_and_rejoin(self):
        guild = Guild()
        monitor = membership.MembershipMonitor(Mock(), 10, lambda: None, AsyncMock())
        del guild.members[30]
        await monitor.check(guild, 30)
        await monitor.check(guild, 30)
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT present FROM pcl_membership WHERE discord_id=30").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT count(*) FROM ticket_activity").fetchone(), (1,))
        await monitor.check(guild, 1000)  # no relevant records
        guild.members[30] = guild.owner
        await monitor.check(guild, 30)
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT present FROM pcl_membership WHERE discord_id=30").fetchone(), (1,))
            self.assertEqual(conn.execute("SELECT rating, season_rating_change FROM players WHERE discord_id=30").fetchone(), (2100, 23))
            self.assertTrue(membership.return_state.blocked(conn, 10, 30))
        self.assertEqual(database.get_leaderboard(1)[0][0], "Player 1")

    async def test_missing_cache_guild_or_api_error_is_not_departure(self):
        guild = Guild()
        monitor = membership.MembershipMonitor(Mock(), 10, lambda: None, AsyncMock())
        cached_owner = guild.members.pop(30)
        guild.fetch_member = AsyncMock(return_value=cached_owner)
        await monitor.check(guild, 30)
        guild.fetch_member.side_effect = missing(10004)  # Unknown Guild
        await monitor.check(guild, 30)
        guild.unavailable = True
        guild.fetch_member.side_effect = missing(10007)
        await monitor.check(guild, 30)
        await monitor.check(None, 30)
        self.assertEqual(guild.fetch_member.await_count, 2)
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT present FROM pcl_membership").fetchone(), (1,))
            self.assertEqual(conn.execute("SELECT count(*) FROM ticket_activity").fetchone(), (0,))

    async def test_membership_changes_active_boards_and_preserves_history(self):
        membership.observe(99, 30, False, True, False)
        self.assertEqual(database.get_leaderboard(1)[0][0], "Player 0")
        membership.observe(10, 30, False, True, False)
        membership.observe(10, 31, False, True, False)
        self.assertEqual(database.get_leaderboard(1)[0][0], "Player 2")
        public = riot_integration.public_data()
        self.assertEqual(public["leaderboard"][0]["name"], "Player 2")
        self.assertEqual(public["matches"][0]["blue"][0]["name"], "Player 0")

        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        functions = [n for n in tree.body if getattr(n, 'name', None) in ('get_winrate_page', 'get_leaderboard_page')]

        class RankConnection:
            def __init__(self, connection):
                self.connection = connection
                self.rows = []

            def execute(self, sql, args):
                self.rows = self.connection.execute(sql.replace('wins::float', '(wins * 1.0)'), args).fetchall()

            def fetchall(self):
                return self.rows

            def cursor(self):
                return self

            def close(self):
                self.connection.close()

        namespace = {"connect": lambda: RankConnection(self.connect()), "MIN_WINRATE_GAMES": 5, "MIN_LEADERBOARD_GAMES": 5,
                     "SEASONAL_PLAYER": database.SEASONAL_PLAYER.replace("=ANY(%s::bigint[])", " IN (30,31,32,33,34,35,36,37,38,39)"), "seasonal_scope": lambda: (10,10)}
        exec(compile(ast.Module(body=functions, type_ignores=[]), 'bot.py', 'exec'), namespace)
        for function in functions:
            self.assertEqual(namespace[function.name](1)[0][0], "Player 2")
            self.assertEqual(namespace[function.name](1, 1)[0][0], "Player 3")

        guild = Guild()
        channel = Channel(82, guild.me)
        channel.name = "standings"
        guild.text_channels = [channel]
        board = season_standings.SeasonStandings(SimpleNamespace(get_guild=lambda uid: guild))
        # This SQLite fixture has no recovered roster. Supply the eligible SQL rows to the engine.
        from seasonal_titles import winners, Standing
        with self.connect() as db:
            stats = [Standing(*r) for r in db.execute(f"""SELECT discord_id,rating,wins,losses,
                     season_rating_change FROM players p WHERE {database.DISCORD_LEADERBOARD_PLAYER}""", (10,))]
        current = dict(name="Current season", archived="", awards=winners(stats), games=10, participants=len(stats))
        with patch("season_standings.boards", AsyncMock(return_value=[current])):
            await board.update()
        embed = next(iter(channel.messages.values())).embeds[0]
        self.assertNotIn("<@30>", str(embed.to_dict()))
        self.assertIn("<@32>", str(embed.to_dict()))

    async def test_membership_filter_and_cleanup_both_run_when_both_apply(self):
        guild = Guild()
        ticket_service = SimpleNamespace(departure_tickets=Mock(return_value=[object()]), handle_membership=AsyncMock())
        monitor = membership.MembershipMonitor(Mock(), 10, lambda: ticket_service, AsyncMock())
        del guild.members[30]
        await monitor.check(guild, 30)
        self.assertEqual(ticket_service.handle_membership.await_args.args[2], False)
        self.assertEqual(database.get_leaderboard(1)[0][0], "Player 1")


class ActivityDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_log_retry_recovers_existing_message(self):
        guild = Guild()
        log_channel = guild.channels[13]
        with patch.dict(os.environ, {"TICKET_ACTIVITY_CHANNEL_ID": "13", "NATIVE_TICKETS_SUPPORT_ROLE_IDS": "20"}), \
                patch("ticket_activity.discord.TextChannel", Channel), patch("ticket_activity.connect") as connect:
            conn = connect.return_value.__enter__.return_value
            moment = datetime.now(timezone.utc)

            def execute(sql, args):
                result = Mock()
                result.fetchone.return_value = (True,)
                result.fetchall.return_value = [("ticket:1:created", "Ticket created", '{"Creator":"<@30>"}', False, moment)]
                return result

            conn.execute.side_effect = execute
            log_channel.exposed = True
            await ticket_activity.deliver_activity(guild)
            self.assertFalse(log_channel.messages)
            log_channel.exposed = False
            await ticket_activity.deliver_activity(guild)
            await ticket_activity.deliver_activity(guild)  # simulate checkpoint not visible after successful send
            self.assertEqual(len(log_channel.messages), 1)
            embed = next(iter(log_channel.messages.values())).embeds[0]
            self.assertEqual(embed.title, "Ticket created")
            self.assertEqual(embed.fields[0].value, "<@30>")
