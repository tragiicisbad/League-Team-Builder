import json
import os
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web
from discord import ui
from discord.ui.view import ViewStore

import interactive_board as lb
import riot_integration as riot


class Storage(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")

        # Model PostgreSQL arrays in SQLite without changing the production decoder.
        def decode_arrays(cursor, row):
            return tuple(json.loads(value) if value and col[0] in ("relationship_ids", "relationship_roles")
                         else value for col, value in zip(cursor.description, row))
        db.row_factory = decode_arrays
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE matches(id INTEGER PRIMARY KEY, date_played TEXT, winner TEXT,
                relationship_ids TEXT, relationship_roles TEXT, relationship_mode TEXT,
                blue_team TEXT, red_team TEXT);
            CREATE TABLE history_links(live_id INTEGER, fingerprint TEXT, identities TEXT, provenance TEXT);
            CREATE TABLE players(discord_id INTEGER, name TEXT, rating INTEGER, wins INTEGER,
                losses INTEGER, public_history BOOLEAN DEFAULT TRUE, pcl_profile_key TEXT,
                top_rating INTEGER, jungle_rating INTEGER, mid_rating INTEGER, adc_rating INTEGER,
                support_rating INTEGER);
            CREATE TABLE pcl_membership(guild_id INTEGER, discord_id INTEGER, present BOOLEAN);
            CREATE TABLE pcl_return_reviews(guild_id INTEGER, discord_id INTEGER, current_cycle BOOLEAN, status TEXT);
            INSERT INTO pcl_membership VALUES (1, 3, false);
            INSERT INTO pcl_return_reviews VALUES (1, 4, true, 'pending');
        """)
        for uid in (1, 2, 3, 4, 5, 900001):
            db.execute("""INSERT INTO players(discord_id,name,rating,wins,losses,mid_rating)
                          VALUES (?, 'Test', ?, 4, 2, ?)""", (uid, 1000 + uid, 2000 - uid))
        self.db = db
        self.scope = (1, 1, "1,2,3,4,900001")

        class Adapter:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return db.__exit__(*args)

            def execute(self, sql, args):
                sql = sql.replace('p.discord_id=ANY(%s::bigint[])',
                                  "instr(',' || %s || ',', ',' || p.discord_id || ',') > 0")
                return db.execute(sql.replace('%s', '?'), args)

        for mod in (lb, riot):
            self.enterContext(patch.object(mod, "connect", Adapter))

    def match(self, winner, role="Mid", opponent=2):
        def team(uid, start):
            return json.dumps([{"discord_id": uid, "assigned_role": role, "name": "Old name"}] +
                              [{"discord_id": i, "assigned_role": "Top"} for i in range(start, start+4)])
        self.db.execute("INSERT INTO matches(winner,blue_team,red_team,relationship_mode) VALUES (?,?,?,?)",
                        (winner, team(1, 11), team(opponent, 21), "open"))

    def test_role_record_sort_minimum_and_rollback(self):
        for winner in ("Blue", "Red", "Red", "pending"):
            self.match(winner)
        self.match("Blue", "Support")
        self.match("Blue", opponent=1)  # conflicting identity
        f = lb.Filters(board="Mid", minimum=1, sort="Win rate")
        rows = lb.read_rows(self.scope, f)
        self.assertEqual([(r.uid, r.wins, r.losses) for r in rows], [(2, 2, 1), (1, 1, 2)])
        self.assertIn("2W 1L · 67% · 3 games", lb.lines_for(rows, 0, {})[0])
        self.assertIn("33.33 percentage points", lb.lookup(rows, 1, f))
        self.assertEqual(lb.read_rows(self.scope, lb.replace(f, minimum=5)), [])
        self.db.execute("DELETE FROM matches WHERE id=1")
        self.assertEqual(lb.read_rows(self.scope, f)[0].games, 2)
        self.assertEqual(lb.read_rows(self.scope, lb.Filters())[0].games, 6)

    def test_native_assignments_and_bot_alias(self):
        self.db.execute("UPDATE players SET adc_rating=1234")
        team = json.dumps(["Player"] * 5)
        ids = [1, 11, 12, 13, 14, 2, 15, 16, 17, 18]
        roles = ["Bot", "Top", "Jungle", "Mid", "Support"] * 2
        self.db.execute("""INSERT INTO matches(winner,relationship_ids,relationship_roles,
            relationship_mode,blue_team,red_team) VALUES ('red',?,?,'open',?,?)""",
                        (json.dumps(ids), json.dumps(roles), team, team))
        rows = lb.read_rows(self.scope, lb.Filters(board="ADC", minimum=1, sort="Wins"))
        self.assertEqual([(r.uid, r.wins) for r in rows], [(2, 1), (1, 0)])

    def test_membership_roles_threshold_and_no_writes(self):
        for uid in (2, 3, 4, 5, 900001):
            for _ in range(5):
                self.match("blue", opponent=uid)
        before = self.db.total_changes
        for board, expected in (("Overall", [2, 1]), ("Mid", [1, 2])):
            rows = lb.read_rows(self.scope, lb.Filters(board=board))
            self.assertEqual([r.uid for r in rows], expected)
        self.assertEqual(lb.read_rows(self.scope, lb.Filters(minimum=10)), [])
        self.assertEqual(before, self.db.total_changes)

    def test_explicit_consent_revocation_and_membership(self):
        def key():
            return lb.read_rows(self.scope, lb.Filters())[0].token
        self.assertIsNone(key())
        self.assertFalse(riot.set_sharing(999, True))
        self.assertTrue(riot.set_sharing(2, True))
        old = key()
        self.assertEqual(riot.shared_player(old, self.scope)[:4], ("Test", 1002, 4, 2))
        self.assertIsNone(riot.shared_player(old, (1, 1, "1")))
        riot.set_sharing(2, True)
        self.assertEqual(key(), old)
        riot.set_sharing(2, False)
        self.assertIsNone(key())
        self.assertIsNone(riot.shared_player(old, self.scope))
        riot.set_sharing(2, True)
        self.assertNotEqual(key(), old)

    def test_metrics_and_tie_break(self):
        rows = [lb.Entry(1, "A", 2000, 8, 2), lb.Entry(2, "B", 1500, 12, 8),
                lb.Entry(3, "C", 1300, 10, 20), lb.Entry(4, "D", 2100, 1, 4)]
        for sort, first in zip(lb.SORTS, (4, 1, 2, 3)):
            self.assertEqual(lb.ranked(rows, lb.Filters(sort=sort))[0].uid, first)
        self.assertIn("20.00 percentage points", lb.lookup(rows, 2, lb.Filters(sort="Win rate")))
        self.assertIn("Unranked", lb.lookup(rows, 9, lb.Filters()))
        self.assertEqual(lb.ranked([lb.replace(rows[0], uid=7), rows[0]], lb.Filters())[0].uid, 1)


class Controls(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.rows = [lb.Entry(i, "[Bad](link) @everyone", 2000-i, 6, 4, "a"*32) for i in range(1, 13)]
        self.enterContext(patch.dict(os.environ, WEBSITE_ENABLED="true", WEBSITE_PUBLIC_URL="https://example.org"))
        self.enterContext(patch.object(lb, "read_rows", return_value=self.rows))
        self.labels = self.enterContext(patch.object(lb.queue_ranks, "labels", new_callable=AsyncMock))
        self.labels.return_value = {1: " — [Gold II](https://op.gg/lol/summoners/na/Test-NA)"}
        self.board = lb.Board(1, lambda: (), lb.Filters())
        self.event = SimpleNamespace(user=SimpleNamespace(id=2), response=AsyncMock(),
                                     followup=AsyncMock(), edit_original_response=AsyncMock())

    async def test_components_links_and_no_mentions(self):
        await self.board.render()
        items = list(self.board.walk_children())
        self.assertEqual(len([i for i in items if isinstance(i, ui.Select)]), 3)
        self.assertEqual(len([i for i in items if isinstance(i, ui.Button)]), 4)
        text = str(self.board.to_components())
        self.assertIn("https://example.org/players/", text)
        self.assertIn("[Gold II](https://op.gg/", text)
        self.assertNotIn("@everyone", text)
        self.assertNotIn("](link)", text)
        self.assertIn("N/A", text)
        self.assertEqual(self.labels.call_args.args[0], tuple(range(1, 11)))

    async def test_private_rank_and_requester_bound_edits(self):
        await self.board.render()
        store = ViewStore(None)
        store.add_view(self.board, message_id=42)
        await self.board.find(self.event)
        self.assertTrue(self.event.followup.send.call_args.kwargs["ephemeral"])
        self.assertIn("#2 of 12", self.event.followup.send.call_args.args[0])
        await self.board.change(self.event, step=1)
        self.event.edit_original_response.assert_not_called()
        self.event.user.id = 1
        await self.board.change(self.event, step=1)
        new = self.event.edit_original_response.call_args.kwargs["view"]
        self.assertEqual(new.filters.page, 2)
        self.assertEqual(self.labels.call_args.args[0], (11, 12))
        self.assertTrue(self.board.is_finished())
        new.stop()

    async def test_filter_resets_page_and_marks_role_totals(self):
        self.event.user.id = 1
        await self.board.change(self.event, board="Mid", page=1)
        new = self.event.edit_original_response.call_args.kwargs["view"]
        self.assertEqual(new.filters, lb.Filters(board="Mid"))
        self.assertIn("Only confirmed Mid games", str(new.to_components()))
        new.stop()

    async def test_empty_and_timeout(self):
        self.rows.clear()
        await self.board.render()
        self.assertIn("No eligible", str(self.board.to_components()))
        self.board.message = AsyncMock()
        await self.board.on_timeout()
        self.assertTrue(all(i.disabled for i in self.board.walk_children() if isinstance(i, (ui.Button, ui.Select))))

    async def test_private_unconfigured_and_oversize_links(self):
        with patch.dict(os.environ, WEBSITE_PUBLIC_URL="https://bad.example/path"):
            self.assertNotIn("/players/", lb.lines_for(self.rows[:1], 0, {})[0])
        private = lb.replace(self.rows[0], token=None)
        self.assertNotIn("/players/", lb.lines_for([private], 0, {})[0])
        self.labels.return_value = {i: " — [Gold II](https://op.gg/" + "a"*480 + ")" for i in range(1, 11)}
        await self.board.render()
        self.assertLess(self.board.content_length(), 4000)
        self.assertIn("Gold II", str(self.board.to_components()))

    async def test_safe_public_card(self):
        service = riot.TournamentService(None, profile_scope=lambda: ())
        req = SimpleNamespace(match_info={"key": "a"*32})
        with patch.object(riot, "shared_player", return_value=("<script>", 1400, 3, 2, 1, 2, 3, 4, 5)):
            result = await service.player_profile(req)
            self.assertIn("&lt;script&gt;", result.text)
            self.assertIn("60%", result.text)
            self.assertEqual(result.headers["Cache-Control"], "no-store")
        with patch.object(riot, "shared_player", return_value=None):
            with self.assertRaises(web.HTTPNotFound):
                await service.player_profile(req)
        service.profile_scope = lambda: (_ for _ in ()).throw(lb.Changed())
        with self.assertRaises(web.HTTPServiceUnavailable):
            await service.player_profile(req)
