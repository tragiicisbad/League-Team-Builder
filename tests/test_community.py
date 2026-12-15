"""Offline Components V2 and reporting tests, using synthetic data only."""

import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands
from test_suggestions import APP
from test_suggestions import Guild as BaseGuild

import community_discord as ui
import community_reports as r
import community_service as svc
import community_store as s

CFG = {
    "enabled": True,
    "announce": True,
    "verified": 20,
    "channel": 10,
    "news": 12,
    "limits": r.DEFAULTS,
    "minimum": 5,
}


class Guild(BaseGuild):
    chunked = True
    unavailable = False

    def __init__(self):
        super().__init__()
        self.get_role(20).members = []
        ch = self.channels[10]
        ch.permissions_for = lambda target: (
            discord.Permissions.all()
            if target.id in (20, 21, 22, 99)
            else discord.Permissions.none()
        )


def click(uid=20):
    guild = Guild()
    user = guild.member(uid)
    guild.fetch_member = AsyncMock(return_value=user)
    return NS(
        guild=guild,
        user=user,
        guild_id=1,
        id=50,
        message=NS(id=60),
        channel_id=10,
        data={},
        response=NS(defer=AsyncMock(), is_done=lambda: True),
        followup=NS(send=AsyncMock()),
        edit_original_response=AsyncMock(),
    )


class Community(IsolatedAsyncioTestCase):
    def test_periods_and_dst(self):
        now = datetime(2028, 3, 14, 12, tzinfo=r.ET)
        self.assertEqual(now.utcoffset(), timedelta(hours=-4))
        self.assertEqual(r.window(now, 7).utcoffset(), timedelta(hours=-5))
        data = ui.sample()
        data["cycles"][0]["start"] = now - timedelta(days=60)
        data["events"] = [
            dict(
                data["events"][1],
                at=datetime.fromtimestamp(now.timestamp() - 14 * 86400 + n, r.ET),
                ids=list(range(a, a + 10)),
            )
            for n, a in [(1, 1), (-1, 21)]
        ]
        report = r.build(data, CFG, now=now)
        self.assertIn("10 active", svc.body(report))
        self.assertIn("20 participants", svc.body(report))
        self.assertEqual(
            r.window(datetime(2028, 11, 6, tzinfo=r.ET), 3).utcoffset(),
            timedelta(hours=-4),
        )

    def test_privacy_and_ranks(self):
        data = ui.sample()
        data["players"] = data["players"][:4]
        self.assertIn("Insufficient", svc.body(r.build(data, CFG, 2)))
        self.assertNotIn(
            "Fiction",
            svc.body(r.build(data, CFG, 7, names={i: "Fiction" for i in range(21)})),
        )
        self.assertEqual(
            {a: b for a, b, _ in r.ranks([2399, 2400, 2800], True, 1)}["Diamond IV"],
            1,
        )
        self.assertIsNone(
            next(v for k, v, _ in r.ranks([2400], False, 5) if k == "Diamond")
        )
        self.assertEqual(ui.parse("250,100,100"), [100, 250])
        self.assertEqual(ui.parse(""), [])
        for text in ["0", "-1", "foo"]:
            with self.assertRaises(s.Invalid):
                ui.parse(text)
        with self.assertRaises(s.Invalid):
            ui.parse("4", True)

    def test_lanes_and_modes(self):
        rows = ui.sample()["events"]
        lanes = list(zip(r.ROLES * 2, [1000] * 5 + [1100] * 5))
        a = dict(rows[1], lanes=lanes, winner="blue")
        b = dict(rows[2], blue=900, red=900, winner="red")
        c = dict(rows[3], winner="red")
        data = r.balance([a, b, c])
        self.assertEqual(data["unequal"], 2)
        self.assertEqual(data["upsets"], {c["ref"]: 500})
        self.assertEqual(data["within"], [True])
        self.assertEqual(data["lanes"], [100] * 5)
        sample = ui.sample()
        self.assertEqual(r.progress(sample, datetime.now(r.ET), r.DEFAULTS)[0][1], 33)
        self.assertEqual(r.progress(sample, datetime.now(r.ET), r.DEFAULTS)[-1][1], 5)
        self.assertEqual(s.role("bot"), "ADC")
        self.assertEqual(s.role("fill"), "Fill")
        self.assertIsNone(s.role("None"))
        self.assertFalse(s.eligible(900001))
        self.assertEqual(r.person({1: 4, 2: 4}, {1: "one"}), "4 · 2 tied")

    async def test_access_and_channel(self):
        g = Guild()
        self.assertTrue(svc.authorized(APP, g.member(20), CFG))
        self.assertFalse(svc.authorized(APP, g.member(1), CFG))
        self.assertTrue(svc.authorized(APP, g.member(22), CFG, "staff"))
        self.assertFalse(svc.authorized(APP, g.member(22), CFG, "admin"))
        self.assertTrue(svc.authorized(APP, g.member(21), CFG, "admin"))
        self.assertTrue(svc.authorized(APP, g.member(1, True), CFG, "admin"))
        await svc.destination(g, CFG)
        g.channels[10].permissions_for = lambda _: discord.Permissions.all()
        with self.assertRaises(s.Invalid):
            await svc.destination(g, CFG)
        g.channels[10].permissions_for = lambda _: discord.Permissions.none()
        with self.assertRaises(s.Invalid):
            await svc.destination(g, CFG)
        g.chunked = False
        with self.assertRaises(s.Invalid):
            svc.members(g, CFG)

    async def test_all_layouts(self):
        session = ui.Session(NS(), 20, staff=True)
        session.demo = True
        for page in range(10):
            i = click()
            i.data = {"values": [str(page)]}
            view, files = await session.explore(i, {"settings": CFG}, "page", None)
            self.assertEqual([item["type"] for item in view.to_components()], [17])
            self.assertLessEqual(view.total_children_count, 40)
            self.assertLessEqual(view.content_length(), 4000)
            json.dumps(r.build(ui.sample(), CFG, page))
            if page == 1:
                self.assertTrue(files[0].fp.read().startswith(b"\x89PNG"))
            if page == 7:
                self.assertFalse(files)
        view = svc.card(svc.MARK, svc.overview(None, CFG), 1)
        self.assertIn("Awaiting", str(view.to_components()))
        with patch.object(ui.community_charts, "draw", side_effect=OSError):
            self.assertFalse(await ui.attach(view, r.build(ui.sample(), CFG, 1)))

    async def test_session_ownership_and_ack(self):
        a = ui.Session(NS(app=APP), 20)
        b = ui.Session(NS(app=APP), 21)
        state = {"settings": CFG, "panel": {"message": 60}}
        i = click()

        def config(g):
            assert i.response.defer.await_count
            return state

        with (
            patch.object(s, "config", side_effect=config),
            patch.object(s, "load", return_value=ui.sample()),
        ):
            i.data = {"values": ["4"]}
            await a.go("page", i)
            self.assertEqual(a.page, 4)
            self.assertEqual(b.page, 0)
            i.edit_original_response.assert_awaited_once()
            await b.go("page", i)
            self.assertEqual(b.page, 0)
            i.guild.fetch_member.return_value = i.guild.member(1)
            await a.go("home", i)
            self.assertEqual(a.page, 4)
            self.assertEqual(i.followup.send.await_count, 2)

    async def test_registry_real_dispatch(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        dash = NS(bot=bot, app=APP, routes={})
        ui.install(dash)
        self.assertIn("Community Statistics", dash.routes)
        bot.community_stats.ready = AsyncMock()
        for _ in range(2):
            await bot.extra_events["on_ready"][0]()
        self.assertEqual(len(bot.persistent_views), 1)
        i = click()
        with (
            patch.object(
                s, "config", return_value={"settings": CFG, "panel": {"message": 60}}
            ),
            patch.object(s, "load", return_value=None),
        ):
            bot._connection._view_store.dispatch_view(2, svc.EXPLORE, i)
            for _ in range(40):
                if i.edit_original_response.await_count:
                    break
                await asyncio.sleep(0.01)
            i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            i.edit_original_response.assert_awaited_once()
        await bot.close()

    async def test_setup_stays_private_and_validates_live_roles(self):
        state = {
            "settings": CFG,
            "revision": 1,
            "panel": {},
            "state": "Active",
            "updated": None,
            "failures": 0,
            "error": None,
        }
        svc_stub = NS(app=APP, health="Running")
        i = click(21)
        sess = ui.Session(svc_stub, 21, staff=True)
        with (
            patch.object(s, "config", return_value=state),
            patch.object(s, "save") as save,
        ):
            await sess.go("settings", i, new=True)
            view = i.edit_original_response.await_args.kwargs["view"]
            self.assertEqual(len(view.to_components()), 1)
            self.assertEqual(
                sum(
                    isinstance(item, discord.ui.ChannelSelect)
                    for item in view.walk_children()
                ),
                2,
            )
            self.assertEqual(
                sum(
                    isinstance(item, discord.ui.RoleSelect)
                    for item in view.walk_children()
                ),
                1,
            )
            await sess.go("threshold", i, value=("Games", "4,9"))
            self.assertEqual(sess.draft["limits"]["Games"], [4, 9])
            self.assertEqual(CFG["limits"]["Games"], r.DEFAULTS["Games"])
            i.guild.fetch_member.return_value = i.guild.member(22)
            await sess.go("save", i)
            save.assert_not_called()
            i.followup.send.assert_awaited_once()
            await sess.go("status", i)
            self.assertIn(
                "Storage online",
                str(i.edit_original_response.await_args.kwargs["view"].to_components()),
            )

    async def test_cadence_avoids_idle_edits(self):
        g = Guild()
        state = {"settings": CFG, "revision": 1, "panel": {}, "due": False}
        service = svc.Service(NS(app=APP, bot=None))
        with (
            patch.object(
                s, "exclusive", return_value=__import__("contextlib").nullcontext()
            ),
            patch.object(s, "config", return_value=state),
            patch.object(s, "verified"),
            patch.object(s, "deliveries", return_value=[]),
            patch.object(svc, "publish", new_callable=AsyncMock) as publish,
        ):
            await service.tick(g)
            publish.assert_not_awaited()
            state["due"] = True
            await service.tick(g)
            publish.assert_awaited_once()
        with patch.object(s, "database") as database:
            s.finish(1, 2, "snapshot")
            self.assertIn(
                timedelta(minutes=25),
                database.connect.return_value.__enter__.return_value.execute.call_args.args[
                    1
                ],
            )

    def test_assignment_capture_and_rejected_modes(self):
        roster = [
            {
                "discord_id": n + 1,
                "assigned_role": "Bot",
                "role_ratings": {"Bot": 1200},
                "primary_role": "Mid",
                "secondary_role": "ADC",
            }
            for n in range(10)
        ]
        with patch.object(s, "record") as capture:
            s.game(None, 1, 10, "unsupported", "red", roster, 1, 2, 400)
            s.game(None, 1, 11, "open", "red", roster[:9], 1, 2, 400)
            s.game(None, 1, 12, "open", "red", roster[:9] + roster[:1], 1, 2, 400)
            capture.assert_not_called()
            s.game(None, 1, 13, "open", "red", roster, 6000, 6000, 400)
            fact = capture.call_args.args[-1]
            self.assertEqual(fact["assignments"], ["Secondary"] * 10)
            self.assertEqual(fact["lanes"][0], ("ADC", 1200))

    def test_large_sample_and_small_sample(self):
        data = ui.sample()
        data["events"] = []
        data["players"] = []
        self.assertIn("No completed", svc.overview(data, CFG))
        self.assertNotIn("None%", svc.overview(data, CFG))
        data["players"] = [
            (n, 100 * n + 1, 0, "Fill", "Top", None, None, False) for n in range(33)
        ] * 6
        report = r.build(data, CFG, 2, option="divisions")
        self.assertLess(len(svc.body(report)), 3600)
        self.assertIn("Master+", svc.body(report))
        self.assertIn("Challenger", svc.body(report))
