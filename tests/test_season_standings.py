import unittest
from season_standings import season_leaders, build_standings_embed


class SeasonStandingsTests(unittest.TestCase):
    def test_winrate_minimum_and_ties(self):
        rows = [(1,1200,1,0,10),(2,1500,8,2,100),(3,1400,4,1,100)]
        categories = season_leaders(rows)
        self.assertEqual([p['id'] for p in categories[0][1]],['2','3'])
        self.assertEqual([p['id'] for p in categories[1][1]],['2'])
        self.assertEqual([p['id'] for p in categories[2][1]],['2'])
        self.assertEqual([p['id'] for p in categories[3][1]],['2'])
        self.assertEqual([p['id'] for p in categories[4][1]],['2','3'])

    def test_reset_season_has_no_leaders(self):
        self.assertTrue(all(not leaders for _,leaders,_ in season_leaders([(1,2000,0,0,0)])))
        self.assertEqual(len(build_standings_embed([]).fields),5)

    def test_no_positive_gains_has_no_rating_gain_winner(self):
        self.assertFalse(season_leaders([(1,1000,0,5,-100)])[4][1])

    def test_ties_fit_discord_fields(self):
        embed = build_standings_embed([(i,1000,5,0,50) for i in range(100)])
        self.assertTrue(all(len(field.value) <= 1024 for field in embed.fields))
