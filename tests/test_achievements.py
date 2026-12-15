from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

import achievement_admin as admin
import achievement_catalog as catalog
import achievement_discord as ui
import achievement_engine as engine
import achievement_notifications as notices
from achievement_storage import ownership
from player_analytics import CURRENT
from player_relationships import Game, decode
from relationship_discord import PlayerView

IDS = tuple(range(1, 11))
ROLES = catalog.ROLES * 2
PAST = ("Winter", "2026-01-01 12:00")


def game(n=1, win=True, role="Top", season=CURRENT, ids=IDS):
    played = (datetime(2026, 1, 1) + timedelta(minutes=n)).strftime("%Y-%m-%d %H:%M")
    return Game(season, n, played, "blue" if win else "red", ids, (role, *ROLES[1:]))


def calculate(games):
    rows = [
        (g.season, g.number, g.played, g) if g else (CURRENT, i + 1, game(i + 1).played, None)
        for i, g in enumerate(games)
    ]
    return engine.project(rows, {1})[1]


def won(games):
    return calculate(games)["unlocked"]


class Engine(unittest.TestCase):
    def test_catalog_and_deferred(self):
        self.assertGreaterEqual(len(catalog.CATALOG), 100)
        self.assertGreaterEqual(len(catalog.titles), 50)
        self.assertFalse(set(catalog.DEFERRED) & {a.name for a in catalog.definitions})
        self.assertEqual(len(catalog.CATALOG), len({(a.metric, a.goal) for a in catalog.definitions}))

    def test_validation(self):
        a, b = catalog.definitions[:2]
        for fields in [
            dict(id=b.id),
            dict(rarity=6),
            dict(goal=-1),
            dict(title="unknown"),
            dict(requires=("missing",)),
            dict(metric="manual_rating"),
            dict(description=""),
            dict(version=0),
        ]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                catalog.validate([replace(a, **fields), b], catalog.titles)
        with self.assertRaises(ValueError):
            catalog.validate([replace(a, requires=(b.id,)), replace(b, requires=(a.id,))], catalog.titles)

    def test_first_and_version(self):
        self.assertIn("games_1", won([game(win=False)]))
        self.assertNotIn("wins_1", won([game(win=False)]))
        with patch.dict(engine.CATALOG, {"wins_1": replace(catalog.CATALOG["wins_1"], version=2)}):
            self.assertEqual(won([game()])["wins_1"]["career"], 2)

    def test_role_normalization_and_missing(self):
        g = decode((1, game().played, "blue", *CURRENT, IDS, ("Bot", *ROLES[1:]), "open", None, None))
        self.assertIn("ADC_1", won([g]))
        self.assertNotIn("ADC_1", won([game(role=None)]))
        result = won([game(n, role=r) for n, r in enumerate(catalog.ROLES, 1)])
        self.assertTrue({"roles_1", "role_wins_1", "five_5", "circle_5", "chosen_5"} <= result.keys())

    def test_seasons(self):
        games = [game(i, season=PAST) for i in range(1, 51)] + [game(i + 50) for i in range(1, 51)]
        result = won(games)
        self.assertIn("games_100", result)
        self.assertIn("consistent_2", result)
        self.assertEqual(len(result["season_games_25"]), 2)
        self.assertNotIn("season_games_100", result)

    def test_order_and_gaps(self):
        self.assertIn("run_3", won([game(3), game(), game(2)]))
        for sequence in (
            [game(), None, game(3), game(4)],
            [game(), game(2, False), game(3), game(4)],
            [game(), replace(game(2), played="bad"), game(3)],
        ):
            self.assertNotIn("run_3", won(sequence))
        self.assertNotIn("shared_run_10", won([game(i) for i in range(1, 10)] + [None, game(11)]))

    def test_relationships(self):
        result = calculate([game(i) for i in range(1, 26)])
        self.assertTrue(
            {
                "duo_25",
                "shared_run_10",
                "beat_25",
                "rival_run_5",
                "power_20",
                "loyal_10",
                "repeat_1",
                "mirror_1",
                "world_1",
            }
            <= result["unlocked"].keys()
        )
        self.assertEqual(result["progress"]["friends_25"], 4)
        self.assertEqual(result["progress"]["foes_50"], 5)
        self.assertNotIn("even_1", result["unlocked"])

    def test_peak_survives_falling_rate(self):
        result = won([game(i, i <= 15) for i in range(1, 45)])
        self.assertIn("power_20", result)
        self.assertNotIn("power_20", won([game(i, i <= 14) for i in range(1, 45)]))

    def test_comebacks_and_rivalries(self):
        self.assertTrue(
            {"revenge_1", "arc_1", "even_1"} <= won([game(i, i > 10) for i in range(1, 21)]).keys()
        )
        swapped = (1, 6, 7, 8, 9, 2, 3, 4, 5, 10)
        self.assertIn("frenemies_10", won([game(i, ids=IDS if i <= 10 else swapped) for i in range(1, 21)]))

    def test_shared_title_source_and_ownership(self):
        data = calculate([game(i) for i in range(1, 26)])
        self.assertIn("The Regular", ownership(data))
        del data["unlocked"]["games_10"]
        self.assertIn("The Regular", ownership(data))
        del data["unlocked"]["season_games_25"]
        self.assertNotIn("The Regular", ownership(data))

    def test_title_filters_and_prior_season_integrity(self):
        data = calculate([game(i) for i in range(1, 26)])
        for mode in ("Seasonal", "Permanent", "Any"):
            self.assertEqual(sum(a.title == "The Regular" for a in ui.rows_for(data, "Titles", mode, {})), 1)
        games = [game(i, season=PAST) for i in (1, 2, 3)] + [replace(game(4), played="invalid")]
        self.assertIn("run_3", won(games))
        self.assertNotIn("run_5", won(games))

    def test_hidden_denominator(self):
        before = ui.completion({})
        self.assertEqual(before[1], sum(not a.secret for a in catalog.definitions))
        after = ui.completion({"mirror_1": {"career": 1}})
        self.assertEqual(after[:2], (1, before[1] + 1))
        self.assertFalse(ui.rows_for({}, "Secrets", "Any", {}))
        self.assertFalse(any(a.secret for a in ui.rows_for({}, "Closest", "Any", {})))

    def test_leaderboard(self):
        roster = {3: {"games_1": {}}, 2: {"games_1": {}}, 1: {"season_games_1": {"current": 1}}}
        for mode in ui.BOARD:
            self.assertEqual(ui.rank_board(roster, mode)[0][0], 1)
        self.assertEqual([uid for uid, _ in ui.rank_board(roster, "Total")], [1, 2, 3])


class Views(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = NS(id=42, owner_id=1, fetch_member=AsyncMock())
        self.member = NS(id=1, display_name="Test", guild=self.guild, bot=False, roles=[NS(name="Verified")])
        self.guild.members = [self.member]
        self.enterContext(patch.object(ui.database, "membership_guild_id", return_value=42))
        data = calculate([game(i) for i in range(1, 101)])
        data["awarded"] = {k: ["2026-01-01", True] for k in data["unlocked"]}
        self.result = (data, None, 0, False, {1: data["unlocked"]})
        self.read = self.enterContext(patch.object(ui, "read", return_value=self.result))

    async def test_components_filters_and_details(self):
        view = PlayerView(1, self.member, overview=discord.Embed())
        view.switch(ui.TAB)
        for cat in (*ui.CATEGORIES, "Board", "Settings"):
            view.category = cat
            for mode in ui.FILTERS:
                view.sample = mode
                embed = await ui.collection(view)
                self.assertLessEqual(len(view.to_components()), 5)
                self.assertLess(len(embed), 6000)
                self.assertNotEqual(embed.title, "Collection unavailable")
        view.category = "All"
        view.detail = "games_1"
        embed = await ui.collection(view)
        self.assertIn("historical", str(embed.to_dict()))
        self.assertTrue(any(getattr(x, "label", "") == "Equip Title" for x in view.children))
        view.actor_id = 2
        await ui.collection(view)
        self.assertFalse(any(getattr(x, "label", "") == "Equip Title" for x in view.children))
        view.stop()

    async def test_secret_requirement_private_and_incomplete_members(self):
        view = PlayerView(1, self.member)
        view.category = "Secrets"
        view.detail = "mirror_1"
        embed = await ui.collection(view)
        self.assertNotIn(catalog.CATALOG["mirror_1"].description, str(embed.to_dict()))
        self.assertTrue(any(getattr(i, "label", "") == "Private details" for i in view.children))
        self.guild.chunked = False
        self.assertEqual((await ui.collection(view)).title, "Member list incomplete")
        view.stop()

    async def test_fifth_tab_and_pagination(self):
        view = PlayerView(1, self.member, overview=discord.Embed())
        view.render()
        self.assertEqual(view.children[-1].label, "Achievements")
        click = NS(user=NS(id=2), response=AsyncMock(), edit_original_response=AsyncMock())
        await view.children[-1].callback(click)
        self.read.assert_not_called()
        click.user.id = 1
        await view.children[-1].callback(click)
        self.assertIn("Collection", click.edit_original_response.call_args.kwargs["embed"].title)
        view.category = "All"
        await ui.collection(view)
        next_page = next(i for i in view.children if getattr(i, "label", "") == "Next")
        await next_page.callback(click)
        self.assertEqual(view.page, 1)
        await next_page.callback(click)
        self.assertEqual(view.page, 1)
        view.stop()

    async def test_admin_and_eligibility(self):
        self.guild.fetch_member.return_value = NS(guild_permissions=NS(administrator=False))
        self.assertFalse(await admin.allowed(self.guild, 2))
        self.assertTrue(await admin.allowed(self.guild, 1))
        self.member.roles = []
        self.assertFalse(ui.members(self.guild))
        self.member.roles = [NS(name="Verified")]
        self.member.bot = True
        self.assertFalse(ui.members(self.guild))

    async def test_notifications_and_registry(self):
        embed, view = notices.private_message(self.member, ["games_1", "wins_1"])
        self.assertIn("2 achievements", embed.title)
        self.assertEqual(len(view.children), 2)
        view.stop()
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        ui.register(bot)
        admin.register(bot)
        for key in (
            "ach",
            "progress",
            "titles",
            "equiptitle",
            "unequiptitle",
            "achboard",
            "rarest",
            "achievementsettings",
            "achievementaudit",
            "achievementlog",
            "achievementreconcile",
            "achievementbackfill",
            "achievementadmin",
            "achievementstatus",
        ):
            self.assertIsNotNone(bot.get_command(key))
