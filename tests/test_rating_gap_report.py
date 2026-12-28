"""Offline analytics regressions. Every input here is a synthetic fixture."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import draft_analysis_export as exporter
import rating_gap_report as gaps
from test_draft_analysis_export import tracked


def build(index=1, mode="Draft", differences=(200, -400, 10, 0, -10), **changes):
    key = f"Result #{index}"
    match = dict(MatchID=key, Mode=mode, Winner="Blue", BlueMMR=str(7500+sum(differences)),
                 RedMMR="7500", RatingEvidence="locked", SeriesStatus="original",
                 LineupChanged="False", SwapCount="0")
    match.update(changes)
    players = []
    for s in gaps.SIDES:
        for role, d in zip(gaps.ROLES, differences):
            players.append(dict(id=key, side=s, player=f"P{len(players)+1:04d}", role=role,
                                won=str(s == match["Winner"]), preMMR=str(1500+(d if s == "Blue" else 0))))
    return match, players


def game(*args, **kwargs):
    return gaps.parse(*build(*args, **kwargs), [])


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src, self.out = Path(tmp.name)/"source", Path(tmp.name)/"out"

    def test_empty_export(self):
        exporter.write(self.src, exporter.convert([]))
        result = gaps.run(self.src, self.out)
        self.assertEqual(result["groups"], {})
        self.assertIn("No qualifying", (self.out/"report.html").read_text())
        self.assertEqual(len((self.out/"matchups.csv").read_text().splitlines()), 1)

    def test_prior_export_and_privacy(self):
        matches, players, picks, stats = exporter.convert([tracked()])
        players[0]["currentSolo"] = "<script>bad()</script>"
        exporter.write(self.src, (matches, players, picks, stats))
        summary = gaps.run(self.src, self.out)
        self.assertEqual(summary["coverage"]["complete_orders"], 1)
        self.assertEqual(summary["coverage"]["automatic_slots"], 1)
        self.assertEqual(summary["coverage"]["scorable_first_picks"], 0)
        self.assertEqual(set(summary["groups"]), {"Draft · Other"})
        for path in self.out.iterdir():
            data = path.read_text()
            self.assertNotIn("<script>", data)
            self.assertNotIn(players[0]["player"], data)
        with self.assertRaises(FileExistsError):
            gaps.run(self.src, self.out)

    def test_unchanged_red_first_and_blue_priority(self):
        matches, players, picks, _ = exporter.convert([tracked()])
        m = {k: str(v) for k, v in matches[0].items() if v is not None}
        m.update(SwapCount="0", PriorityChoice="blue")

        def strings(rows):
            return [{k: str(v) if v is not None else "" for k, v in r.items()} for r in rows]

        g = gaps.parse(m, strings(players), strings(picks))
        rules = gaps.summarize([g], 1000)["rules"]
        self.assertEqual(rules["First pick"]["wins"], 1)
        self.assertEqual(rules["First on Red"]["wins"], 1)
        self.assertEqual(rules["First on Blue"]["calls"], 0)
        self.assertEqual(rules["Priority winner"]["losses"], 1)
        self.assertEqual(rules["Chose a side"]["losses"], 1)
        self.assertEqual(g.manual, 7)
        m["SwapCount"] = "2"
        changed = gaps.parse(m, strings(players), strings(picks))
        self.assertEqual(changed.cohort, "Changed")
        self.assertNotIn("First pick", changed.edge)
        picks[0]["Decision"] = 2
        with self.assertRaises(ValueError):
            gaps.parse(m, strings(players), strings(picks))

    def test_team_and_role_can_disagree(self):
        g = game()
        report = gaps.summarize([g], 200)
        self.assertEqual(g.edge["Team total"], -200)
        self.assertEqual(report["team"]["150–250"]["losses"], 1)
        self.assertEqual(report["roles"]["Top"]["Exactly 200"]["wins"], 1)
        self.assertEqual(report["roles"]["Top"]["Other four behind"]["wins"], 1)
        self.assertEqual(report["roles"]["ADC"]["All gaps"]["tied"], 1)
        self.assertEqual(report["roles"]["Top"]["Gold lead at 15"]["unknown"], 1)
        self.assertEqual(report["both_sides"]["losses"], 1)
        self.assertEqual(gaps.summarize([g], 300)["unanswered"]["losses"], 1)
        self.assertAlmostEqual(report["rules"]["Team total"]["wilson95_pct"][1], 79.3)
        self.assertEqual(report["balanced"]["Top"]["Exactly 200"]["calls"], 0)
        self.assertEqual(report["balanced"]["Jungle"]["All gaps"]["calls"], 1)

    def test_opposing_equal_extremes_and_shared_wins(self):
        g = game(differences=(1000, -1000, 200, 300, 400))
        report = gaps.summarize([g], 1000)
        self.assertEqual(report["both_sides"]["tied"], 1)
        pooled = report["roles"]["All roles"]["All gaps"]
        self.assertEqual((pooled["calls"], pooled["games_called"]), (5, 1))
        self.assertIsNone(pooled["wilson95_pct"])
        self.assertEqual(report["roles"]["Top"]["1,000–1,999"]["wins"], 1)

    def test_unknowns_and_real_zeroes(self):
        missing = gaps.parse(dict(build()[0], RatingEvidence="unknown", BlueMMR=""), [], [])
        equal = game(index=2, differences=(0, 0, 0, 0, 0))
        report = gaps.summarize([missing, equal], 1000)
        self.assertEqual(report["team"]["All gaps"]["unknown"], 1)
        self.assertEqual(report["team"]["All gaps"]["tied"], 1)
        self.assertIsNone(report["team"]["All gaps"]["pct"])
        self.assertEqual(report["roles"]["All roles"]["All gaps"]["tied"], 5)
        self.assertEqual(report["roles"]["All roles"]["All gaps"]["unknown"], 5)
        self.assertTrue(all(row["higher_role_team_won"] is None for row in gaps.matchup_rows([missing, equal])))

    def test_paired_gold_is_an_independent_outcome(self):
        m, p = build()
        p[0]["LaneGoldDiff15"], p[5]["LaneGoldDiff15"] = "-100", "100"
        p[1]["LaneGoldDiff15"] = p[6]["LaneGoldDiff15"] = "0"
        g = gaps.parse(m, p, [])
        stats = gaps.summarize([g], 1000)
        self.assertEqual(stats["roles"]["Top"]["Gold lead at 15"]["losses"], 1)
        self.assertEqual(stats["roles"]["Top"]["All gaps"]["wins"], 1)
        self.assertEqual(stats["gold_by_gap"]["Top"]["Exactly 200"]["losses"], 1)
        self.assertEqual(stats["gold_by_gap"]["Jungle"]["400–999"]["tied"], 1)
        self.assertEqual(stats["coverage"]["lane_gold_observed"], 2)
        rows = list(gaps.matchup_rows([g]))
        self.assertEqual([r["higher_role_at_15"] for r in rows], ["Behind", "Tied", None, None, None])
        for value in ("", "50"):
            p[5]["LaneGoldDiff15"] = value
            with self.assertRaises(ValueError):
                gaps.parse(m, p, [])

    def test_distinct_modes_and_historical_groups(self):
        games = [game(i+1, mode) for i, mode in enumerate(gaps.MODES)]
        games += [game(5, "Draft", SwapCount=""), game(6, "Draft", RatingEvidence="wrapped"),
                  game(7, "Open", SwapCount="2"), game(8, "Open", SignupMode="Draft")]
        report = gaps.analyze(games, 3, 1000)
        self.assertEqual(report["excluded_rematches"], 3)
        self.assertEqual(report["groups"]["Draft · Other"]["coverage"]["games"], 2)
        self.assertEqual(report["groups"]["Open · Changed"]["coverage"]["games"], 1)
        self.assertEqual(report["groups"]["Open · Switched"]["coverage"]["games"], 1)
        self.assertEqual(len(report["groups"]), 7)
        for value in (0, -1, 1000001, True):
            with self.assertRaises(ValueError):
                gaps.analyze(games, 0, value)

    def test_integrity_before_output(self):
        exporter.write(self.src, exporter.convert([tracked()]))
        manifest = self.src/"coverage.json"
        counts = json.loads(manifest.read_text())
        counts["picks"] += 1
        manifest.write_text(json.dumps(counts))
        with self.assertRaises(ValueError):
            gaps.run(self.src, self.out)
        self.assertFalse(self.out.exists())

    def test_unknown_modes_duplicate_seats_and_total_disagreement(self):
        for mutate in (lambda m, p: m.update(Mode="???"), lambda m, p: m.update(RedMMR="7600"),
                       lambda m, p: p[0].update(won="False"), lambda m, p: p[1].update(role="Top"),
                       lambda m, p: p[1].update(player=p[0]["player"]), lambda m, p: p[1].update(preMMR=""),
                       lambda m, p: m.update(FirstPickSide="Blue"), lambda m, p: m.update(Winner="")):
            m, p = build()
            mutate(m, p)
            with self.assertRaises(ValueError):
                gaps.parse(m, p, [])

    def test_rematches_excluded_and_duplicate_results_rejected(self):
        matches, players, picks, stats = exporter.convert([tracked()])
        matches[0].update(SeriesStatus="rematch")
        exporter.write(self.src, (matches, players, picks, stats))
        self.assertEqual(gaps.load(self.src), ([], 1))
        with (self.src/"matches.csv").open("a", newline="") as f:
            csv.DictWriter(f, fieldnames=exporter.MATCH).writerow(matches[0])
        (self.src/"coverage.json").write_text(json.dumps(dict(stats, matches=2)))
        with self.assertRaises(ValueError):
            gaps.load(self.src)
