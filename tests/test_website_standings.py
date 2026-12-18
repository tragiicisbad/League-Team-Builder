import json
import re
import sqlite3
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import riot_integration as riot
import website_standings as standings
from interactive_board import Entry, Filters
from seasonal_title_storage import Changed


class MemberStandingsTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.auth = Mock(configured=True, secret="fixture")
        self.auth.current.return_value = ("12", "private identity", "private preferences")
        self.scope = Mock(return_value=(1, 1, [12, 13]))
        self.handler = standings.member_standings(self.auth, self.scope)
        self.read = self.enterContext(patch.object(standings.board, "read_rows", return_value=[]))
        self.profiles = self.enterContext(patch.object(standings, "approved_profile_urls", return_value={}))
        self.snapshot = self.enterContext(patch.object(standings, "draft_snapshot", return_value={}))
        self.db = self.enterContext(patch.object(standings, "connect"))
        self.execute = self.db.return_value.__enter__.return_value.execute

    async def request(self, status=200, **query):
        response = await self.handler(SimpleNamespace(query=query))
        self.assertEqual(response.status, status)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["Vary"], "Cookie")
        data = json.loads(response.text)
        if status != 200:
            self.assertEqual(data, {"stats_hidden": True, "leaderboard": []})
        return data

    async def test_archive_filters_and_authentication(self):
        with patch.object(standings, "_archived_rows", return_value=None) as archive:
            await self.request(400, season="2")
            await self.request(400, season="1", role="Captains")
            self.auth.current.return_value = None
            await self.request(401, season="1")
            archive.assert_not_called()
            self.auth.current.return_value = ("12", "", "")
            await self.request(404, season="1")
            self.scope.side_effect = [(1, 1, [12]), (1, 1, [])]
            archive.return_value = ([], {}, {}, {})
            await self.request(403, season="1")
        self.read.assert_not_called()

    async def test_captain_board_uses_only_verified_records_and_separate_metric(self):
        self.read.return_value = [Entry(12, "A", 1030, 1, 0), Entry(99, "B", 970, 0, 1)]
        data = await self.request(role="Captains")
        self.assertEqual(self.read.call_args.args[1], Filters(board="Captains", minimum=1))
        self.assertEqual(len(data["leaderboard"]), 1)
        row = data["leaderboard"][0]
        self.assertEqual((row["rating"], row["rank"], row["season_change"]), (1030, "Captain", None))
        self.assertNotIn("uid", row)
        self.auth.current.return_value = None
        await self.request(401, role="Captains")

    async def test_routes_and_public_endpoint_remain_separate(self):
        service = riot.TournamentService(None)
        with (patch.object(riot, "WebsiteAuth") as auth, patch.object(riot.web, "AppRunner") as runner,
              patch.object(riot.web.UrlDispatcher, "add_static"), patch.object(riot.web, "TCPSite") as site,
              patch.object(riot, "enabled", return_value=False)):
            auth.return_value.configured = False
            runner.return_value.setup = AsyncMock()
            site.return_value.start = AsyncMock()
            await service.start()
            app = runner.call_args.args[0]
        routes = {route.resource.canonical: route.handler for route in app.router.routes()
                  if route.method == "GET"}
        self.assertIn("/api/player-season", routes)
        self.assertIs(routes["/api/updates"], riot.public_updates)
        public = await routes["/api/standings"](None)
        self.assertEqual(json.loads(public.text), {"stats_hidden": True, "leaderboard": [], "matches": []})
        member = await routes["/api/member-standings"](SimpleNamespace(query={}))
        self.assertEqual(member.status, 503)
        personal = await routes["/api/my-season"](SimpleNamespace(query={}))
        self.assertEqual(personal.status, 503)
        self.read.assert_not_called()

    async def test_session_and_verified_role_are_required_before_any_standings_read(self):
        self.auth.configured = False
        await self.request(503)
        self.auth.current.assert_not_called()
        self.auth.configured = True
        self.auth.current.return_value = None
        await self.request(401, discord_id="12")
        self.scope.assert_not_called()
        self.auth.current.return_value = ("14", "", "")
        await self.request(403, discord_id="12")
        self.scope.side_effect = Changed("incomplete guild snapshot")
        await self.request(503)
        self.read.assert_not_called()
        self.profiles.assert_not_called()
        self.db.assert_not_called()

    async def test_overall_and_links_are_an_explicit_projection(self):
        token = "a" * 32
        url = "https://op.gg/lol/summoners/na/Example-NA1"
        self.read.return_value = [Entry(12, "Example", 2300, 3, 1, token),
                                  Entry(13, "Private", 1200, 1, 0)]
        self.execute.return_value.fetchall.return_value = [(12, -25, "Top", "Mid", "Jungle")]
        self.profiles.return_value = {12: url}
        self.snapshot.return_value = {url: "Diamond III"}
        data = await self.request()
        self.assertFalse(data["stats_hidden"])
        self.assertEqual(data["role"], "Overall")
        self.read.assert_called_once_with(self.scope.return_value, Filters(minimum=1))
        self.assertEqual([c.args[0] for c in self.profiles.call_args_list], [[12, 13], [12]])
        self.assertEqual(self.execute.call_args.args[1], ([12, 13],))
        shared, private = data["leaderboard"]
        self.assertEqual(shared, {
            "name": "Example", "rank": "Emerald I", "rating": 2300, "role": "Overall",
            "wins": 3, "losses": 1, "games": 4, "rate": 75, "is_me": True,
            "profile_url": "/players/" + token, "opgg_url": url, "season_change": -25,
            "solo_rank": "Diamond III", "preferred_roles": ["Top", "Mid", "Jungle"],
            "season_key": standings._season_key("fixture", 1, 12, "current", 12),
        })
        self.assertFalse(private["is_me"])
        self.assertIsNone(private["profile_url"])
        self.assertIsNone(private["opgg_url"])
        self.assertIsNone(private["solo_rank"])
        self.assertIsNone(private["season_change"])

    async def test_lane_record_uses_the_discord_board_and_omits_overall_delta(self):
        for role in ("Top", "Jungle", "Mid", "ADC", "Support"):
            with self.subTest(role=role):
                self.read.return_value = [Entry(13, "Other", 1820, 0, 1, "../invalid", role)]
                data = await self.request(role=role)
                self.read.assert_called_with(self.scope.return_value, Filters(board=role, minimum=1))
                row, = data["leaderboard"]
                self.assertEqual((data["role"], row["role"], row["games"], row["rate"]), (role, role, 1, 0))
                self.assertIsNone(row["season_change"])
                self.assertIsNone(row["profile_url"])
        self.snapshot.assert_not_awaited()

    async def test_rank_cache_never_keeps_link_approval_or_changes_pcl_rating(self):
        url = "https://op.gg/lol/summoners/na/Example-NA1"
        self.read.return_value = [Entry(12, "Example", 1500, 2, 0)]
        self.profiles.return_value = {12: url}
        self.snapshot.return_value = {url: "Master 429 LP"}
        self.execute.return_value.fetchall.return_value = [(12, 125, "ADC", "Fill", None)]
        for lane in ("Top", "Mid"):
            row, = (await self.request(role=lane))["leaderboard"]
            self.assertEqual((row["rank"], row["solo_rank"]), ("Gold I", "Master 429 LP"))
            self.assertEqual(row["preferred_roles"], ["ADC", "Fill"])
            self.assertIsNone(row["season_change"])
        self.snapshot.assert_awaited_once()
        self.profiles.side_effect = [{12: url}, {}]
        row, = (await self.request())["leaderboard"]
        self.assertIsNone(row["opgg_url"])
        self.assertIsNone(row["solo_rank"])

    async def test_optional_lookup_failure_preserves_approved_link_and_standings(self):
        url = "https://op.gg/lol/summoners/na/Example-NA1"
        self.read.return_value = [Entry(12, "Example", 1500, 2, 0)]
        self.profiles.return_value = {12: url}
        self.snapshot.side_effect = TimeoutError
        with self.assertLogs(level="WARNING"):
            row, = (await self.request())["leaderboard"]
        self.assertEqual((row["opgg_url"], row["solo_rank"], row["rating"]), (url, None, 1500))

    async def test_unranked_is_distinct_from_unavailable_and_batches_advance(self):
        profiles = {i: f"https://op.gg/lol/summoners/na/Example{i}-NA1" for i in range(15)}
        self.profiles.return_value = profiles
        self.snapshot.side_effect = [{}, {profiles[14]: "Unranked"}]
        reader = standings._SoloRanks()
        await reader.read(profiles)
        _, ranks = await reader.read(profiles)
        self.assertEqual([len(call.args[0]) for call in self.snapshot.await_args_list], [12, 3])
        self.assertIsNone(ranks[profiles[0]])
        self.assertEqual(ranks[profiles[14]], "Unranked")

    async def test_bad_role_and_failed_reads_hide_all_data(self):
        await self.request(400, role="Any")
        self.read.assert_not_called()
        self.read.side_effect = RuntimeError("private database details")
        with self.assertLogs(level="WARNING"):
            await self.request(503)

    async def test_membership_rechecked_even_when_a_lane_query_is_in_flight(self):
        self.read.return_value = [Entry(13, "Former member", 1400, 1, 2)]
        self.scope.side_effect = [(1, 1, [12, 13]), (1, 1, [12])]
        self.assertEqual((await self.request(role="Top"))["leaderboard"], [])
        self.scope.side_effect = [(1, 1, [12, 13]), (1, 1, [13])]
        await self.request(403, role="Top")


class MySeasonTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.auth = Mock(configured=True, secret="fixture")
        self.auth.current.return_value = ("11", "private identity", "private preferences")
        self.scope = Mock(return_value=(1, 1, list(range(11, 21))))
        self.handler = standings.member_standings(self.auth, self.scope, personal=True)
        db = self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(db.close)
        db.create_function("regexp", 2, lambda regex, text: bool(text and re.fullmatch(regex, text)))
        db.row_factory = lambda cur, row: tuple(
            json.loads(v) if v and col[0] in ("relationship_ids", "relationship_roles") else v
            for col, v in zip(cur.description, row))
        db.executescript("""
            CREATE TABLE players(discord_id INTEGER, name TEXT, public_history BOOLEAN,
                pcl_profile_key TEXT, rating INTEGER DEFAULT 2000, wins INTEGER DEFAULT 4,
                losses INTEGER DEFAULT 2, season_rating_change INTEGER DEFAULT 75, streak INTEGER DEFAULT -1,
                top_rating INTEGER DEFAULT 1999, jungle_rating INTEGER, mid_rating INTEGER,
                adc_rating INTEGER DEFAULT 1875, support_rating INTEGER);
            CREATE TABLE pcl_membership(guild_id INTEGER, discord_id INTEGER, present BOOLEAN);
            CREATE TABLE pcl_return_reviews(guild_id INTEGER, discord_id INTEGER, current_cycle BOOLEAN, status TEXT);
            CREATE TABLE matches(id INTEGER, date_played TEXT, winner TEXT, relationship_ids TEXT,
                relationship_roles TEXT, relationship_mode TEXT, blue_team TEXT, red_team TEXT, captain_ids TEXT, result_message_id INTEGER);
            CREATE TABLE history_links(live_id INTEGER, fingerprint TEXT, identities TEXT, provenance TEXT);
            INSERT INTO pcl_membership VALUES (1, 15, false);
            INSERT INTO pcl_return_reviews VALUES (1, 14, true, 'pending');
        """)
        db.executemany("INSERT INTO players(discord_id,name,public_history,pcl_profile_key) VALUES (?,?,?,?)",
                       [(uid, f"P{uid}", uid != 13, f"{uid:032x}" if uid <= 17 else None)
                        for uid in range(11, 21)])

        class Adapter:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return db.__exit__(*args)

            def execute(self, sql, params=()):
                if sql.startswith("SET TRANSACTION"):
                    return
                sql = re.sub(r"=\s*ANY\(%s::bigint\[\]\)", " IN (SELECT value FROM json_each(?))", sql)
                sql = sql.replace("%s", "?").replace(" ~ ", " REGEXP ")
                return db.execute(sql, [json.dumps(p) if isinstance(p, list) else p for p in params])

        self.enterContext(patch.object(standings, "connect", Adapter))

    def game(self, number, date, winner, *, ids=range(11, 21), mode="open", roles=True):
        team = json.dumps(["Anonymous"] * 5)
        lanes = ["Bot", "Jungle", "Mid", "Support", "Top"] * 2
        self.db.execute("INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,NULL,NULL)",
                        (number, date, winner, json.dumps(list(ids)), json.dumps(lanes) if roles else None,
                         mode, team, team))

    async def request(self, status=200, **query):
        response = await self.handler(SimpleNamespace(query=query))
        self.assertEqual(response.status, status)
        self.assertIn("no-store", response.headers["Cache-Control"])
        data = json.loads(response.text)
        if status != 200:
            self.assertEqual(data, {"stats_hidden": True, "matches": [], "roles": []})
        return data

    def archive(self):
        self.db.executescript("""
            CREATE TABLE title_seasons(id TEXT, name TEXT, archived TEXT, finalized TEXT);
            CREATE TABLE season_receipts(season TEXT, guild INTEGER, detail TEXT);
            CREATE TABLE season_player_history AS SELECT discord_id, rating, top_rating,
                jungle_rating, mid_rating, adc_rating, support_rating, streak,
                wins, losses, season_rating_change, 'Top' AS primary_role, 'Mid' AS secondary_role,
                'Season 1' AS season_name, 'stamp' AS archived_at FROM players;
            UPDATE season_player_history SET wins=1, losses=0, rating=1500, top_rating=1375;
            ALTER TABLE history_links ADD COLUMN archive_id INTEGER;
            CREATE TABLE season_match_history AS SELECT *, id AS original_match_id,
                'Season 1' AS season_name, 'stamp' AS archived_at FROM matches;
        """)
        self.enterContext(patch.object(standings, "approved_profile_urls", return_value={}))
        self.handler = standings.member_standings(self.auth, self.scope)

    async def test_archive_uses_frozen_values_and_live_visibility(self):
        self.archive()
        data = await self.request(season="1")
        self.assertEqual(data["season"], "1")
        by_name = {p["name"]: p for p in data["leaderboard"]}
        self.assertEqual(set(by_name), {f"P{i}" for i in range(11,21)} - {"P14", "P15"})
        self.assertIsNone(by_name["P13"]["profile_url"])
        me = by_name["P11"]
        self.assertEqual((me["rating"], me["games"], me["preferred_roles"]), (1500, 1, ["Top", "Mid"]))
        self.db.execute("INSERT INTO season_player_history SELECT * FROM season_player_history LIMIT 1")
        response = await self.handler(SimpleNamespace(query={"season":"1"}))
        self.assertEqual(response.status, 404)

    async def test_archived_lane_never_counts_a_reused_live_match_id(self):
        self.game(1, "2026-01-09 08:04", "red")
        self.archive()
        self.db.execute("UPDATE matches SET winner='blue'")
        data = await self.request(season="1", role="Top")
        self.assertEqual([(p["name"], p["rating"], p["wins"], p["losses"]) for p in data["leaderboard"]],
                         [("P20", 1375, 1, 0)])

    async def test_private_player_season_is_member_only_and_bound_to_viewer(self):
        self.game(1, "2026-01-09 08:04", "blue")
        key = standings._season_key("fixture", 1, 11, "current", 13)
        query = dict(member=key, season="current")
        await self.request(400, **query)
        self.handler = standings.member_standings(self.auth, self.scope, player=True)
        data = await self.request(**query)
        self.assertEqual(data["player_name"], "P13")
        self.assertIsNone(data["profile_url"])
        self.assertNotIn(f"{13:032x}", json.dumps(data))
        self.assertEqual(data["pairs"]["Overall"]["games"], 1)
        await self.request(400, member="13", season="current")
        await self.request(400, role="Mid", **query)
        await self.request(404, member=key, season="1")
        await self.request(404, member="f"*32, season="current")
        self.auth.current.return_value = ("12", "", "")
        await self.request(404, **query)
        self.auth.current.return_value = None
        await self.request(401, **query)

    async def test_revoked_and_ineligible_subjects_hidden(self):
        self.handler = standings.member_standings(self.auth, self.scope, player=True)
        for uid in (14, 15, 13):
            if uid == 13:
                self.scope.side_effect = [self.scope.return_value, (1, 1, [11, 12])]
            await self.request(404, season="current",
                               member=standings._season_key("fixture", 1, 11, "current", uid))

    async def test_archived_row_opens_frozen_player_season(self):
        self.game(1, "2026-01-09 08:04", "red")
        self.archive()
        self.db.execute("UPDATE matches SET winner='blue'")
        rows = (await self.request(season="1"))["leaderboard"]
        key = next(row["season_key"] for row in rows if row["name"] == "P20")
        self.handler = standings.member_standings(self.auth, self.scope, player=True)
        data = await self.request(season="1", member=key)
        self.assertEqual(data["overall"]["rating"], 1500)
        self.assertEqual(data["roles"][0]["rating"], 1375)
        self.assertEqual(data["season"], "1")
        self.assertTrue(data["matches"][0]["won"])
        self.assertIsNone(data["captain"])

    async def test_self_only_timeline_role_records_and_anonymous_side_totals(self):
        self.game(2, "2026-01-09 08:04", "red")
        self.game(1, "2026-01-08 14:02", "red", ids=[*range(16, 21), *range(11, 16)])
        self.game(3, "2026-01-10 12:15", "blue", ids=range(31, 41))
        self.game(4, "2026-01-10 12:18", "blue", ids=[11] * 10)
        self.game(5, "2026-01-10 12:19", "blue", mode="mayram")
        self.game(6, "2026-01-10 12:20", "red", ids=range(900001, 900011))
        before = self.db.total_changes
        data = await self.request()
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(data["overall"], dict(rating=2000, wins=4, losses=2, games=6,
                                               season_change=75, streak=-1))
        self.assertEqual(data["sides"], {"blue": 1, "red": 2})
        self.assertEqual(data["matches"], [
            dict(day="2026-01-08", side="red", role="ADC", won=True),
            dict(day="2026-01-09", side="blue", role="ADC", won=False)])
        self.assertEqual(len(data["roles"]), 5)
        self.assertEqual(data["roles"][3], dict(role="ADC", wins=1, losses=1, rating=1875, games=2))
        self.assertIsNone(data["roles"][1]["rating"])
        self.assertEqual(data["pairs"]["ADC"]["teammates"], [dict(name="P12", profile=0, wins=1, games=2),
                                                           dict(name="P13", profile=1, wins=1, games=2)])
        self.assertEqual(data["pairs"]["ADC"]["opponents"], [dict(name="P16", profile=2, wins=1, games=2)])
        self.assertEqual([r["name"] for r in data["pairs"]["Overall"]["opponents"]], ["P16", "P17", "P18", "P19", "P20"])
        self.assertNotIn("a" * 32, json.dumps(data))

    async def test_more_than_five_teammates_and_duplicate_names(self):
        self.db.execute("DELETE FROM pcl_membership")
        self.db.execute("DELETE FROM pcl_return_reviews")
        for uid in range(12,21):
            self.db.execute("UPDATE players SET name='Twin', public_history=true, pcl_profile_key=? WHERE discord_id=?",
                            (f"{uid:032x}", uid))
        self.game(1, "2026-01-09 08:04", "red")
        self.game(2, "2026-01-10 08:04", "blue", ids=[11,16,17,18,19,12,13,14,15,20])
        data = await self.request()
        friends = data["pairs"]["Overall"]["teammates"]
        self.assertEqual(len(friends), 8)
        self.assertEqual(len({data["profiles"][r["profile"]]["url"] for r in friends}), 8)
        self.assertEqual(sum(r["wins"] for r in friends), 4)
        self.assertEqual(len(data["pairs"]["ADC"]["opponents"]), 2)

    async def test_three_results_without_public_sharing_still_show_member_records(self):
        self.db.execute("UPDATE players SET public_history=false")
        for n in range(1, 4):
            self.game(n, "2026-01-09 08:04", "red" if n == 1 else "blue")
        data = await self.request()
        self.assertEqual(len(data["matches"]), 3)
        self.assertTrue(all(p["url"] is None for p in data["profiles"]))
        self.assertNotIn("/players/", json.dumps(data))
        self.assertNotIn(f"{12:032x}", json.dumps(data))
        lane = data["pairs"]["ADC"]
        self.assertEqual((lane["games"], lane["wins"], lane["lane_games"]), (3, 2, 3))
        self.assertEqual([r["name"] for r in lane["teammates"]], ["P12", "P13"])
        self.assertEqual(lane["opponents"], [dict(name="P16", profile=2, wins=2, games=3)])

    async def test_unrelated_private_members_and_unverified_peers_are_hidden(self):
        self.db.execute("UPDATE players SET public_history=false")
        self.assertEqual((await self.request())["profiles"], [])
        self.game(1, "2026-01-09 08:04", "blue")
        self.scope.side_effect = [(1, 1, list(range(11, 21))), (1, 1, [11, 13, 14, 15])]
        data = await self.request()
        self.assertEqual(data["profiles"], [{"name": "P13", "url": None}])
        self.assertEqual(data["pairs"]["Overall"]["opponents"], [])
        self.assertNotIn("P12", json.dumps(data))

    async def test_shared_directory_and_verified_lane_matchups(self):
        self.game(1, "2026-01-09 08:04", "blue")
        self.game(2, "2026-01-10 08:04", "red", roles=False)
        data = await self.request()
        self.assertEqual([p["name"] for p in data["profiles"]], ["P12", "P13", "P16", "P17", "P18", "P19", "P20"])
        lane = data["pairs"]["ADC"]
        self.assertEqual(lane["lane_games"], 1)
        self.assertEqual(lane["opponents"][0]["wins"], 1)
        self.assertEqual(data["profiles"][lane["opponents"][0]["profile"]]["url"], f"/players/{16:032x}")
        self.assertEqual(data["pairs"]["Overall"]["games"], 2)
        self.db.execute("UPDATE players SET public_history=false WHERE discord_id=16")
        updated = await self.request()
        self.assertEqual(updated["pairs"], data["pairs"])
        self.assertIn({"name": "P16", "url": None}, updated["profiles"])
        self.assertNotIn(f"{16:032x}", json.dumps(updated))
        self.assertEqual(updated["pairs"]["ADC"]["lane_games"], 1)

    async def test_unassigned_and_undated_games_and_revoked_peers(self):
        self.game(7, "2026-12-11 01:02", "blue", roles=False)
        self.game(8, "unknown", "red")
        self.db.execute("UPDATE players SET pcl_profile_key=NULL WHERE discord_id=16")
        self.scope.side_effect = [(1, 1, list(range(11, 21))), (1, 1, [11, 12])]
        data = await self.request()
        self.assertEqual(data["matches"], [dict(day="2026-12-11", side="blue", role=None, won=True)])
        self.assertEqual(data["roles"][3]["games"], 1)
        self.assertEqual(data["pairs"]["Overall"]["opponents"], [])
        self.assertEqual(data["pairs"]["Overall"]["games"], 2)
        self.assertEqual(data["pairs"]["Overall"]["wins"], 1)

    async def test_no_target_selection_session_loss_and_return_review(self):
        await self.request(400, discord_id="12")
        self.auth.current.return_value = None
        await self.request(401)
        self.auth.current.return_value = ("14", "", "")
        await self.request(403)
        self.auth.current.return_value = ("11", "", "")
        self.scope.side_effect = [(1, 1, [11]), (1, 1, [])]
        await self.request(403)
        self.scope.side_effect = Changed("guild unavailable")
        await self.request(503)
