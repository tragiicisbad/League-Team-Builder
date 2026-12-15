from datetime import date
import unittest

from opgg_profiles import league_of_graphs_url, profiles_from_message
from ranked_history import HistoryReport, Observation, evaluate_peak, simulated_history


class RankedHistoryTests(unittest.TestCase):
    def test_profile_routes_and_account_boundaries(self):
        cases = {
            "https://www.op.gg/summoners/NA/Example%20Player%23NA1/?q=1":
                "https://www.leagueofgraphs.com/summoner/na/Example%2BPlayer-NA1",
            "https://op.gg/lol/summoners/ph/S%C3%B8ren%20Bjergs-Bjerg":
                "https://www.leagueofgraphs.com/summoner/sg/S%C3%B8ren%2BBjergs-Bjerg",
            "https://th.op.gg/summoners/th/Example-TH2":
                "https://www.leagueofgraphs.com/summoner/sg/Example-TH2",
            "https://op.gg/lol/summoners/vn/%E6%9D%B1%E4%BA%AC-VN1":
                "https://www.leagueofgraphs.com/summoner/vn/%E6%9D%B1%E4%BA%AC-VN1",
            "https://op.gg/lol/summoners/na/Ambiguous": None,
            "https://op.gg/lol/summoners/na/Plus%2BName-NA1": None,
            "https://op.gg/lol/summoners/na/%2F%2Fevil-NA1": None,
            "https://evil.example/lol/summoners/na/Player-NA1": None,
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(league_of_graphs_url(url), expected)
        first = next(iter(cases))
        profiles, _ = profiles_from_message(first + " op.gg/lol/summoners/na/example%20player-na1")
        self.assertEqual(len(profiles), 1)

    def setUp(self):
        self.end = date(2026, 12, 14)
        self.start = date(2025, 12, 14)

    def report(self, observations, **overrides):
        return HistoryReport("Fixture", tuple(observations), **(
            dict(coverage=(self.start, self.end), identity_resolved=True, complete=True) | overrides))

    def test_boundary_queues_and_demotion(self):
        first = Observation(self.start, "Emerald", "IV")
        current = Observation(self.end, "Gold", "II")
        evidence = evaluate_peak(self.end, (self.report((
            Observation(date(2025, 12, 13), "Challenger", lp=900),
            first,
            Observation(date(2026, 2, 3), "Platinum", "I"),
            Observation(date(2026, 4, 2), "Diamond", "I", queue="RANKED_FLEX_SR"),
            current,
            Observation(date(2026, 12, 15), "Grandmaster", lp=800),
        ), current=current),))
        self.assertEqual(evidence.status, "Historical peak confirmed")
        self.assertEqual((evidence.peak, evidence.current), (first, current))
        self.assertEqual(evaluate_peak(date(2028, 2, 29), ()).start, date(2027, 2, 28))

    def test_partial_unranked_unresolved_and_conflicting(self):
        rank = Observation(self.start, "Platinum", "II")
        better = Observation(self.end, "Platinum", "I")
        partial = self.report((rank, Observation(None, "Diamond", "I")))
        self.assertEqual(evaluate_peak(self.end, (partial,)).status, "Partial historical coverage")
        self.assertEqual(evaluate_peak(self.end, (partial,)).peak, rank)
        self.assertEqual(evaluate_peak(self.end, (self.report((rank,)), self.report((better,)))).status,
                         "Conflicting historical evidence")
        self.assertEqual(evaluate_peak(self.end, (self.report((rank,), identity_resolved=False),)).status,
                         "Account identity unresolved")
        flex = Observation(self.start, "Diamond", "I", queue="RANKED_FLEX_SR")
        self.assertEqual(evaluate_peak(self.end, (self.report((flex,)),)).status, "No qualifying Solo/Duo history")
        self.assertEqual(evaluate_peak(self.end, (self.report((), complete=False, current=rank),)).status,
                         "Current rank available only")
        self.assertEqual(simulated_history("providerdown").status, "External provider unavailable")

    def test_master_lp_precision_and_unresolved_tier_comparison(self):
        higher = Observation(self.start, "Master", lp=401)
        lower = Observation(self.end, "Master", lp=400)
        self.assertEqual(evaluate_peak(self.end, (self.report((higher, lower)),)).peak.lp, 401)
        third = Observation(self.end, "Challenger", lp=390)
        self.assertIsNone(evaluate_peak(self.end, (self.report((higher, third)),)).peak)
