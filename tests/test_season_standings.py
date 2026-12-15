import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from fractions import Fraction
from pathlib import Path
import discord
from discord.ext import commands
from seasonal_titles import Standing, TITLES, calculate, winners
import seasonal_title_discord as ui
import seasonal_title_admin as admin


def board(i=0):
    return dict(
        name="S" * 80,
        id=str(i),
        archived="2026-02-12" if i else "",
        games=25,
        participants=10,
        awards=winners([Standing(7, 2500, 20, 5, 300, 10, 2), Standing(8, 900, 5, 20, -300, 2, 10)]),
    )


class Rules(unittest.TestCase):
    def test_exactly_ten_and_independent(self):
        a = board()["awards"]
        self.assertEqual(len(a), 10)
        self.assertEqual(
            [k for k, v in a.items() if v["uid"] == 8], ["liability", "inter", "freefall", "cursed"]
        )
        self.assertTrue(
            all(
                a[k]["uid"] == 7
                for k in ("champion", "conqueror", "prodigy", "grinder", "climber", "unstoppable")
            )
        )

    def test_zero_and_signs(self):
        self.assertTrue(all(v["uid"] is None for v in winners([Standing(1, 5000)]).values()))
        a = winners([Standing(1, 10, 0, 1, 0)])
        for key in ("conqueror", "unstoppable", "freefall", "climber", "liability", "prodigy"):
            self.assertIsNone(a[key]["uid"])

    def test_threshold_and_exact(self):
        for k in ("prodigy", "liability"):
            self.assertIsNone(winners([Standing(1, 10, 18, 1)])[k]["uid"])
            self.assertEqual(winners([Standing(1, 10, 19, 1), Standing(2, 10, 10, 9)])[k]["uid"], 1)
        a = winners([Standing(1, 2000, 10001, 10001), Standing(2, 800, 10001, 10000)])
        self.assertEqual(a["prodigy"]["uid"], 2)
        self.assertEqual(a["liability"]["uid"], 1)

    def test_every_ordering_key(self):
        for delta in (7, -7):
            p = Standing(1, 2000, 15, 5, delta, 6, 4)
            r = Fraction(3, 4)
            expected = [
                (2000, 15, r, 20),
                (15, r, 2000),
                (r, 20, 15, 2000),
                (20, 15, 2000),
                (-r, 20, 5),
                (5, -r, 20),
                (7, r, 15) if delta > 0 else None,
                (7, 5, -r) if delta < 0 else None,
                (6, 15, r),
                (4, 5, -r),
            ]
            self.assertEqual([f(p) for _, _, f in TITLES.values()], expected)

    def test_incumbent_then_id(self):
        a, b = Standing(5, 900, 1), Standing(3, 900, 1)
        self.assertEqual(winners([a, b])["conqueror"]["uid"], 3)
        self.assertEqual(winners([a, b], winners([b]))["conqueror"]["uid"], 3)
        a.w = 2
        self.assertEqual(winners([a, b], winners([b]))["conqueror"]["uid"], 5)
        a.w = 0
        self.assertEqual(winners([a, b], winners([a]))["conqueror"]["uid"], 3)

    def test_official_49_beats_48_without_any_rosters(self):
        a, b = Standing(7, 1200, 25, 24, 2), Standing(9, 2200, 24, 24, -1)
        report = calculate([a, b], winners([b]), complete=False)
        awards = report["awards"]
        self.assertEqual(awards["grinder"]["uid"], 7)
        self.assertEqual(awards["grinder"]["text"], "49 games")
        self.assertEqual(awards["climber"]["uid"], 7)
        self.assertEqual(awards["freefall"]["uid"], 9)
        self.assertEqual(awards["champion"]["uid"], 9)
        self.assertEqual(awards["conqueror"]["uid"], 7)
        self.assertEqual(awards["inter"]["uid"], 9)
        self.assertEqual(report["unavailable"], ["unstoppable", "cursed"])

    def test_short_season_only_rate_minimum(self):
        p = Standing(1, 1200, 1, 0, 88, 1)
        a = calculate([p])["awards"]
        for key in ("champion", "grinder", "conqueror", "climber", "unstoppable"):
            self.assertEqual(a[key]["uid"], 1)
        self.assertIsNone(a["prodigy"]["uid"])

    def test_individual_audit(self):
        member = NS(id=1, display_name="Sample", roles=[NS(name="Verified")], bot=False)
        p = Standing(1, 800, 25, 24, 32, 5, 3, 1)
        b = calculate([p])
        b["audit"] = ((1, 800, 25, 24, 32, 5, 3, 1, True, True, False), [p])
        embed = admin.player_diagnostics(b, member)
        self.assertIn("25/49", embed.fields[1].name)
        self.assertEqual(embed.fields[5].value, "Eligible · #1 · Holding")
        b["audit"] = ((1, 800, 25, 24, 32, 5, 3, 1, False, True, True), [])
        self.assertIn("Return approval pending", admin.player_diagnostics(b, member).fields[0].value)


class Discord(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ctx = NS(author=NS(id=7), guild=NS(get_member=lambda uid: None))
        self.data = [board(i) for i in range(41)]

    async def test_profile_and_hall(self):
        with patch.object(ui, "boards", AsyncMock(return_value=self.data)):
            self.assertFalse(await ui.profile_text(999, None))
            value = await ui.profile_text(7, None)
            self.assertIn("Provisional", value)
            self.assertLess(len(value), 1024)
        view = ui.BoardView(self.ctx, "live")
        for mode in ["live", "past", "hall", "all", "rules", "champion", ("record", 7)]:
            view.move(mode)
            e = view.draw(self.data)
            self.assertLess(len(e), 6000)
            ui.pcl_ui.card(e, view)
            self.assertEqual(view.to_components()[0]["type"], 17)
            self.assertLessEqual(len(view.children), 25)
            self.assertTrue(all(len(getattr(item, "options", [])) <= 25 for item in view.children))
            if mode == "all":
                self.assertIn("240 finalized", e.description)
            if mode == "champion":
                self.assertIn("40", e.fields[0].name)
                self.assertIn("Page 1 / 5", e.footer.text)
        self.assertIn("240 finalized", e.description)
        self.assertEqual(len(ui.board_embed(board(1), True).fields), 10)

    async def test_authorization_expiry_and_stale_control(self):
        run = AsyncMock(return_value="Confirmed.")
        for actor, auth, expires in [(9, True, False), (7, False, False), (7, True, True), (7, True, False)]:
            v = admin.Private(self.ctx, [(discord.Embed(), "Confirm", run)])
            v.render()
            button = v.children[0]
            if expires:
                v.expires = 0
            i = NS(user=NS(id=actor), response=AsyncMock(), edit_original_response=AsyncMock())
            with patch.object(admin, "authorized", AsyncMock(return_value=auth)):
                await button.callback(i)
                await button.callback(i)
        run.assert_awaited_once()

    async def test_eligible_accounts(self):
        guild = NS(id=10, chunked=True, unavailable=False, roles=[NS(name="Verified")])
        guild.members = [
            NS(id=1, bot=True, roles=guild.roles),
            NS(id=2, bot=False, roles=[]),
            NS(id=3, bot=False, roles=guild.roles),
        ]
        with patch.object(ui.database, "membership_guild_id", return_value=10):
            self.assertEqual(ui.members(guild), [3])
            guild.chunked = False
            with self.assertRaises(ui.store.Changed):
                ui.members(guild)

    async def test_late_history_page_has_valid_controls(self):
        view = ui.BoardView(self.ctx, "champion")
        view.page = 4
        view.draw(self.data)
        for child in view.children:
            if isinstance(child, discord.ui.Select):
                self.assertGreater(len(child.options), 0)
        self.assertTrue(all(len(row["components"]) <= 5 for row in view.to_components()))
        self.assertLessEqual(len(view.to_components()), 5)

    async def test_admin_preview_private_and_read_only(self):
        self.ctx.author.send = AsyncMock()
        with (
            patch.object(admin, "authorized", AsyncMock(return_value=True)),
            patch.object(
                admin,
                "boards",
                AsyncMock(return_value=[dict(self.data[0], version=1, issues={}, unavailable=[])]),
            ) as load,
        ):
            await admin.panel(self.ctx, "preview")
            load.assert_awaited_once_with(self.ctx.guild, False)
        view = self.ctx.author.send.call_args.kwargs["view"]
        self.assertEqual([item.label for item in view.children], ["Close"])

    async def test_audit_denied_before_snapshot(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        ui.register(bot)
        with (
            patch.object(admin, "authorized", AsyncMock(return_value=False)),
            patch.object(ui.store, "read") as load,
        ):
            await bot.get_command("seasonalaudit").callback(self.ctx, NS(id=99))
            load.assert_not_called()

    async def test_registry_and_retirement(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        ui.register(bot)
        self.assertEqual(
            set(bot.all_commands),
            set(
                "help title titles hof halloffame seasonalaudit seasonalpreview seasonalstatus seasonalannounce seasonalrefresh".split()
            ),
        )
        self.assertTrue(callable(bot.staff_dashboard_seasonal_titles.read))
        self.assertNotIn("achievement", Path("bot.py").read_text(encoding="utf8").lower())
        self.assertFalse(list(Path(".").glob("achievement_*.py")))
