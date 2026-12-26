"""Offline checks of the explorer against the shared identity resolver."""

from datetime import date, datetime
import unittest
from unittest.mock import patch

from historical_identity_recovery import fingerprint
import match_explorer_data as data
from player_analytics import ALL, CURRENT
from test_history_recovery import raw
from test_player_relationships import IDS, LANES, PAST


NAMES = {uid: f"Registered {uid}" for uid in IDS}


def result(*, ratings=(8260, 8200, 30), **changes):
    values = dict(ids=IDS, roles=LANES, mode="open")
    values.update(changes)
    return (*raw(**values)[:14], *ratings)


def project(*rows, season=ALL, names=NAMES, uid=None, start=None, end=None, evidence=None):
    return data._project(rows, evidence or {}, names, season, uid, start, end)


class Projection(unittest.TestCase):
    def test_shared_roster_entries_do_not_survive_a_new_read(self):
        first, second = project(result(mid=1), result(mid=2))
        self.assertIs(first.blue[0], second.blue[0])
        hidden, = project(result(mid=1), names={})
        self.assertIsNone(hidden.blue[0].discord_id)

    def test_assignments_normalize_bot_and_missing_role_without_preferences(self):
        roles = (None, "Jungle", "Unknown", "Bot", "Support", *LANES[5:])
        game, = project(result(roles=roles, winner="red", ratings=(None, 8800, 35)))
        self.assertEqual([p.role for p in game.blue], [None, "Jungle", None, "ADC", "Support"])
        self.assertEqual(game.red[0], data.Player("Registered 6", "Top", 6))
        self.assertEqual((game.blue_rating, game.red_rating, game.base_change), (None, 8800, 35))
        self.assertEqual(game.winner, "red")
        self.assertNotIn("Old", repr(game))

    def test_season_local_keys_and_conflicting_copies(self):
        second = (PAST[0], "2026-08-02 00:00")
        rows = [result(season=PAST, key=-2), result(season=second, key=-1), result()]
        self.assertEqual([m.key for m in project(*rows)], [(CURRENT, 1), (second, 1), (PAST, 1)])
        self.assertEqual(project(*rows, season=second), project(rows[1]))
        self.assertEqual(project(rows[0], rows[0]), project(rows[0]))
        for changed in [result(winner="red"), result(ratings=(8260, 8200, 45))]:
            self.assertFalse(project(rows[2], changed))

    def test_inclusive_recorded_day_and_unknown_timestamps(self):
        day = date(2026, 8, 5)
        rows = [result(mid=i, played=text) for i, text in enumerate((
            "2026-08-04 23:59", "2026-08-05 00:00", "2026-08-05 23:59", "2026-08-06 00:00",
            "2026-08-05 23:59", "2026-08-05", "2026-02-30 11:13", "", "2026-08-05+04:00"), 1)]
        self.assertEqual([m.match_id for m in project(*rows, start=day, end=day)], [5, 3, 2, 6])
        self.assertEqual(len(project(*rows, start=day)), 5)
        self.assertEqual(len(project(*rows, end=day)), 5)
        self.assertTrue(all(m.played is None for m in project(*rows)[-3:]))

    def test_exclude_pending_unsupported_duplicate_and_synthetic_results(self):
        for row in (result(winner="cancelled"), result(mode="mayram"), result(mode="test"),
                    result(mode="unknown"), result(ids=(*IDS[:9], 1)), result(ids=(900002, *IDS[1:])),
                    result(blue=["incomplete"]), result(ids=None, mode=None)):
            self.assertFalse(project(row))
        self.assertFalse(project(result(), uid=12))

    def test_legacy_requires_complete_activated_unchanged_identity(self):
        row = result(ids=None, roles=None, mode=None)
        active = (*row[:11], fingerprint(row), IDS, ("confirmed",) * 10, *row[14:])
        self.assertEqual(project(active, uid=1)[0].blue[0].discord_id, 1)
        for invalid in (row, (*active[:2], "red", *active[3:]),
                        (*active[:12], (900001, *IDS[1:]), *active[13:]),
                        (*active[:13], ("probable",) * 10, *active[14:])):
            self.assertFalse(project(invalid))

    def test_unambiguous_tournament_only_and_across_season_conflict(self):
        team = [(uid, role, f"Old{i}") for i, (uid, role) in enumerate(zip(IDS, LANES))]
        evidence = {1: [("blue", datetime(2026, 8, 5, 16), team)]}
        game = result(ids=None, roles=None, mode=None)
        self.assertEqual(project(game, evidence=evidence)[0].blue[1].discord_id, 2)
        copy = result(ids=None, roles=None, mode=None, season=PAST, key=-1)
        self.assertFalse(project(game, copy, evidence=evidence, season=CURRENT))

    def test_structured_legacy_does_not_display_original_roster_names(self):
        blue = [{"name": "Former alias", "role": "Bot", "discord_id": uid} for uid in IDS[:5]]
        red = [{"name": "Different alias", "discord_id": uid} for uid in IDS[5:]]
        game, = project(result(blue=blue, red=red, ids=None, mode=None), names={2: "Visible"})
        self.assertEqual(game.blue[0], data.Player("Unavailable", "ADC", None))
        self.assertEqual(game.blue[1], data.Player("Visible", "ADC", 2))
        self.assertNotIn("alias", repr(game))
        self.assertIsNone(game.red[0].role)


class ReadBoundary(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(data, "membership_guild_id", return_value=42))
        self.db = self.enterContext(patch.object(data, "connect")).return_value.__enter__.return_value
        self.evidence = self.enterContext(patch.object(data, "tournament_evidence", return_value={}))

    def test_guild_scope_and_range_checked_before_queries(self):
        with self.assertRaises(ValueError):
            data.load(43)
        with patch.object(data, "membership_guild_id", return_value=None), self.assertRaises(ValueError):
            data.load(42)
        with self.assertRaises(ValueError):
            data.load(42, start=date(2026, 8, 2), end=date(2026, 8, 1))
        self.db.execute.assert_not_called()

    def test_hidden_or_unknown_player_does_not_result_in_unfiltered_search(self):
        for ids, player in ((set(), 1), (set(IDS), 11)):
            self.db.execute.side_effect = [None, [PAST], list(NAMES.items())]
            self.assertEqual(data.load(42, player_id=player, member_ids=ids), data.Report((PAST,), (), False))
        self.evidence.assert_not_called()

    def test_registered_names_sanitized_and_filtered_before_display(self):
        self.db.execute.side_effect = [None, [], [(1, "<@99>\u202e\n@everyone"), (2, "Hidden")], [result()]]
        game, = data.load(42, member_ids={1}).matches
        self.assertNotRegex(game.blue[0].name, "[@<>\n\u202e]")
        self.assertEqual(game.blue[1], data.Player("Unavailable", "Jungle", None))
        self.assertNotIn("Hidden", repr(game))
        self.assertIn("READ ONLY", self.db.execute.call_args_list[0].args[0])

    def test_filter_values_bound_and_no_per_player_fetch(self):
        archive = ("Archive 'with quotes'", PAST[1])
        rows = [result(mid=i, season=archive, key=-i) for i in range(1, 31)]
        self.db.execute.side_effect = [None, [archive], list(NAMES.items()), rows]
        report = data.load(42, season=archive, player_id=9, start=date(2026, 8, 5), end=date(2026, 8, 5))
        self.assertEqual(len(report.matches), 30)
        self.assertEqual(self.db.execute.call_count, 4)
        sql, params = self.db.execute.call_args.args
        self.assertNotIn(archive[0], sql)
        self.assertEqual(params, [*archive, 9, "2026-08-05", "2026-08-05", []])
