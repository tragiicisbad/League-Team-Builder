"""Offline Discord wire, authorization, scheduling and preview regression checks."""

import asyncio
import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands
from test_staff_dashboard import fixture
from test_staff_dashboard_lifecycle import interaction

import season_center as ui
import season_management as store
from pcl_ratings import ROLES
from seasonal_titles import calculate
from staff_dashboard_views import Denied, Page


class Scheduling(unittest.TestCase):
    def test_calendar_months(self):
        for start, end in [
            ("2023-11-30", "2024-02-29"),
            ("2024-11-30", "2025-02-28"),
            ("2024-01-31", "2024-04-30"),
            ("2026-12-15", "2027-03-15"),
        ]:
            t = datetime.fromisoformat(start + "T19:40:00+00:00")
            self.assertEqual(store.deadline(t).isoformat(), end + "T19:40:00+00:00")
        self.assertEqual(store.deadline(datetime.fromisoformat("2026-03-07T17:00:00-08:00")).hour, 1)

    def test_public_countdown(self):
        self.assertIn("pending", store.countdown({}))
        for days, state in [(10, "Active"), (7, "week"), (1, "hours"), (0, "awaiting"), (-5, "awaiting")]:
            text = store.countdown(dict(end=2200000), 2200000 - days * 86400)
            self.assertIn(state, text)
            self.assertEqual(":R>" in text, days > 0)

    def test_reset_and_fill(self):
        scores = [1705, 1870, 1645, 2435, 2175, 1995]
        base = dict.fromkeys(ROLES, 1600)
        self.assertEqual(
            store.project(scores, "Fill", "Mid", "standard", None), [2180, 1800, 1600, 2400, 2100, 1900]
        )
        self.assertEqual(store.project(scores, "Mid", "ADC", "carry", None), scores)
        self.assertEqual(store.project(scores, "Mid", "ADC", "baseline", base), [1600] * 6)
        for key in ("baseline", "soft"):
            self.assertIsNone(store.project(scores, "Mid", "ADC", key, None))
        base.update(Jungle=1800, Mid=2000)
        self.assertEqual(
            store.project([0, 2000, 1500, 2000, 1601, 1603], "Top", "Bot", "soft", base),
            [1700, 1800, 1650, 2000, 1600, 1602],
        )

    def test_queue_and_draft(self):
        for key in ("players", "waitlist", "message_id", "locked", "blue", "red", "ready"):
            self.assertTrue(store.queue_issues({key: True}))
            self.assertFalse(store.queue_issues({key: True, "queue_type": "mayram"}))
        self.assertFalse(store.queue_issues({}))


class Center(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s, self.g, self.ch = fixture()
        self.s.season_wake = asyncio.Event()
        self.s.authorize = AsyncMock(return_value=NS(guild_permissions=NS(administrator=True)))
        self.g.me.guild_permissions = discord.Permissions.all()
        self.g.get_channel = lambda cid: self.ch
        self.g.fetch_member.return_value = NS(
            id=6, guild_permissions=NS(administrator=False), roles=[NS(name="Admin")]
        )
        self.a = self.s.app
        self.a.bot = self.s.bot
        self.a.queue_snapshot_restored = True
        self.a.queue_snapshot = lambda: {}
        self.a.result_lock, self.a.team_generation_lock, self.a.queue_creation_lock = (
            asyncio.Lock(),
            asyncio.Lock(),
            asyncio.Lock(),
        )
        self.a.captain_draft = self.a.ready_check = None
        self.p = Page(self.s, self.g, 6, ui.CENTER)
        self.i = interaction()
        self.i.guild = self.g
        self.cfg = dict(
            number=1,
            name="Winter",
            next_number=2,
            next_name="Spring",
            end=2200000000,
            channel=8,
            policy="standard",
            ceremony="manual",
        )
        rows = [
            dict(uid=n, before=[1234] * 6, after=[1200] * 6, missing=True, wins=6, losses=4)
            for n in range(27)
        ]
        self.plan = dict(
            board=dict(calculate([]), id="one", name="Winter", registered=27, archived=""),
            cfg=self.cfg,
            policy="standard",
            revision=1,
            token="abc",
            rows=rows,
            blocks=[],
            gaps=0,
            claimed=0,
            destination=None,
            matches=27,
            wrapped=27,
            tracking=False,
            starts=0,
            observed=0,
        )
        for obj, key, result in [
            (ui, "members", [6]),
            (ui.staff, "summary", {}),
            (store, "preview", self.plan),
            (ui.database, "membership_guild_id", 1),
        ]:
            objpatch = patch.object(obj, key, return_value=result)
            objpatch.start()
            self.addCleanup(objpatch.stop)

    async def test_rating_recovery_private_preview(self):
        guild = self.g
        member = NS(id=77, guild=guild, bot=False, roles=[], display_name="Fixture")
        admin = guild.fetch_member.return_value
        guild.fetch_member.side_effect = lambda uid: member if uid == 77 else admin
        item = NS(uid=77, name="Fixture", total=1800, created=datetime.now(), ticket=None,
                  failed_at=None, reason="Forbidden", blocked="", stale=False, key="demo",
                  payload={"verify": False, "total": 1800, "source": "!edit",
                           "details": {"Staff": "<@6>", "Ticket": "None"}})
        self.a.rank_for_rating = lambda value: "Platinum I"
        self.a.rank_role_name = lambda label: label.split()[0]
        self.a.RANK_ROLE_NAMES = ["Platinum"]
        guild.roles = []
        with patch.object(ui.rating_sync_recovery.ratings, "transaction", return_value=(1, 0, item)):
            await ui.show(self.p, self.i, "Rating Sync")
            view = self.i.edit_original_response.await_args.kwargs["view"]
            self.assertIn("Expected one Platinum role", str(view.to_components()))
            self.assertNotIn("Review recovery", str(view.to_components()))
            guild.roles = [NS(name="Platinum", is_assignable=lambda: True)]
            await ui.show(self.p, self.i, "Rating Sync")
            view = self.i.edit_original_response.await_args.kwargs["view"]
            self.assertIn("Fixture", str(view.to_components()))
            self.assertIn("Forbidden", str(view.to_components()))
            button = next(b for b in view.walk_children() if getattr(b, "label", "") == "Review recovery")
            await button.callback(self.i)
            confirm = self.i.edit_original_response.await_args.kwargs["view"]
            self.assertIn("Confirm recovery", str(confirm.to_components()))
            self.assertLessEqual(confirm.total_children_count, 40)
            self.assertEqual(len(confirm.children), 1)

    async def test_uncertain_member_lookup_is_not_departure(self):
        for code in (10004, 10003):
            self.g.fetch_member.side_effect = discord.NotFound(NS(status=404, reason="unknown"), {"code": code})
            with self.assertRaises(discord.NotFound):
                await ui.rating_sync_recovery.lookup(self.g, 77)

    async def test_private_rating_recovery_dispatch(self):
        self.plan.update(pending_ratings=1, blocks=["1 unfinished rating write"])
        await ui.show(self.p, self.i, "Readiness")
        view = self.i.edit_original_response.await_args.kwargs["view"]
        button = next(b for b in view.walk_children() if getattr(b, "label", "") == "Resolve Rating Sync")
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        bot._connection.store_view(view, self.i.message.id)
        with patch.object(
            ui.rating_sync_recovery.ratings, "transaction", return_value=(0, 0, None)
        ) as read:
            j = interaction()
            j.guild = self.g
            j.data = {"custom_id": button.custom_id}
            bot._connection._view_store.dispatch_view(button.type.value, button.custom_id, j)
            for _ in range(50):
                if j.edit_original_response.await_count:
                    break
                await asyncio.sleep(0.01)
            j.response.defer.assert_awaited_once()
            layout = j.edit_original_response.await_args.kwargs["view"]
            self.assertIn("0 unfinished rating writes", str(layout.to_components()))
            self.assertEqual(len(layout.children), 1)
            read.assert_called_once()
            self.g.fetch_member.return_value.roles = [NS(name="Moderator")]
            with self.assertRaises(Denied):
                await ui.show(self.p, self.i, "Rating Sync")
            read.assert_called_once()
            await ui.show(self.p, self.i, "Readiness")
            self.assertNotIn("Resolve Rating Sync", str(self.i.edit_original_response.await_args.kwargs["view"].to_components()))
        await bot.close()

    async def test_wire_and_dispatch(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        for screen in [*ui.STEPS, "Announcements", "Leaderboard", "Center"]:
            await ui.show(self.p, self.i, screen, guided=screen in ui.STEPS)
            view = self.i.edit_original_response.await_args.kwargs["view"]
            self.assertEqual(len(view.children), 1)
            self.assertLessEqual(view.total_children_count, 40)
            self.assertLessEqual(view.content_length(), 4000)
            self.assertIsInstance(view.children[0], discord.ui.Container)
            self.assertTrue(view.to_components())
            self.addCleanup(view.stop)
        bot._connection.store_view(view, self.i.message.id)
        button = next(b for b in view.walk_children() if getattr(b, "label", "") == "Guided rollover")
        j = interaction()
        j.guild = self.g
        j.data = {"custom_id": button.custom_id}
        bot._connection._view_store.dispatch_view(button.type.value, button.custom_id, j)
        for _ in range(50):
            if j.edit_original_response.await_count:
                break
            await asyncio.sleep(0.01)
        self.assertIn("Identity", str(j.edit_original_response.await_args.kwargs["view"].to_components()))
        j.response.defer.assert_awaited_once()

    async def test_access_expiry_and_result_lock(self):
        with patch.object(ui.database, "full_season_rollover", return_value="receipt") as roll:
            for phrase, expires in [("ROLLOVER SEASON 1 ", 1e20), ("ROLLOVER SEASON 1", 0)]:
                with self.assertRaises(Denied):
                    await ui.execute(self.p, self.i, self.plan, phrase, expires)

            async def attempt():
                return await ui.execute(self.p, self.i, self.plan, "ROLLOVER SEASON 1", 1e20)

            self.g.fetch_member.return_value.roles = [NS(name="Moderator")]
            with self.assertRaises(Denied):
                await attempt()
            self.g.owner_id = 6
            async with self.a.result_lock:
                with self.assertRaises(ui.Changed):
                    await attempt()
            self.a.captain_draft = object()
            with self.assertRaises(ui.Changed):
                await attempt()
            self.a.captain_draft = None
            roll.assert_not_called()
            self.g.owner_id = 2
            self.g.fetch_member.return_value.roles = [NS(name="Admin")]
            self.assertEqual(await attempt(), "receipt")
            self.assertIsNone(self.a.last_result_rollback)
            self.assertFalse(self.a.bot.season_transition)
            roll.assert_called_once()

    async def test_filters_and_unconfigured(self):
        self.assertEqual(len(list(ui.rating_lines(self.plan["rows"], "down", None))), 27)
        self.assertEqual(len(list(ui.rating_lines(self.plan["rows"], "all", 7))), 1)
        self.assertIn("27 registered", store.aggregate(self.plan["rows"]))
        self.plan["cfg"] = {}
        await ui.show(self.p, self.i, "Identity")
        wire = str(self.i.edit_original_response.await_args.kwargs["view"].to_components())
        self.assertIn("Season details", wire)
        self.assertNotIn("Save settings", wire)

    async def test_single_administrator_wizard_and_typed_modal(self):
        self.i.response.send_modal = AsyncMock()
        self.i.guild = self.g
        with (
            patch.object(store, "configure") as settings,
            patch.object(store, "archive", return_value=None),
            patch.object(ui.database, "full_season_rollover", return_value="receipt") as roll,
        ):
            await ui.show(self.p, self.i, "Identity", guided=True)
            for step in ui.STEPS:
                layout = self.i.edit_original_response.await_args.kwargs["view"]
                self.assertIn(step if step != "Ceremony" else "ceremony", str(layout.to_components()))
                target = next(
                    c
                    for c in layout.walk_children()
                    if isinstance(c, discord.ui.Button)
                    and c.label.startswith(("Next •", "Save and continue", "10 •"))
                )
                await target.callback(self.i)
            self.assertEqual(settings.call_count, 4)
            modal = self.i.response.send_modal.await_args.args[0]
            roll.assert_not_called()
            modal.phrase._value = "ROLLOVER SEASON 1"
            await modal.on_submit(self.i)
            roll.assert_called_once_with(gid=1, members=[6], token="abc", actor=6)

    async def test_archives_without_readiness_or_active_members(self):
        with patch.object(store, "preview", side_effect=ui.psycopg.OperationalError()), \
             patch.object(store, "archive", return_value=None) as read:
            await ui.show(self.p, self.i)
            view = self.i.edit_original_response.await_args.kwargs["view"]
            button = next(b for b in view.walk_children() if getattr(b, "label", "") == "Archives")
            await button.callback(self.i)
            read.assert_called_once_with(self.g.id, 0)
            self.assertIn("No completed seasons", str(self.i.edit_original_response.await_args.kwargs["view"].to_components()))

    async def test_rollover_errors_private_and_sanitized(self):
        failure = ui.psycopg.errors.UndefinedColumn("secret player details")
        failure.rollover_step = "player and match archive"
        with patch.object(ui.database, "full_season_rollover", side_effect=failure) as write, \
             patch.object(store, "transition_status", return_value="active") as check, \
             self.assertLogs(level="ERROR") as logs:
            modal = ui.Confirm(self.p, self.plan, 1e20, AsyncMock())
            modal.phrase._value = "ROLLOVER SEASON 1"
            await modal.on_submit(self.i)
            check.assert_called_once_with(self.g.id, "one")
            write.assert_called_once()
            message = self.i.followup.send.await_args
            self.assertTrue(message.kwargs["ephemeral"])
            self.assertIn("No receipt", message.args[0])
            self.assertIn("42703", message.args[0])
            self.assertIn("player and match archive", str(logs.output))
            self.assertNotIn("secret", str(logs.output) + message.args[0])

    async def test_commit_ack_lost_and_lookup_unavailable(self):
        with patch.object(ui.database, "full_season_rollover", side_effect=ui.psycopg.OperationalError()) as write, \
             patch.object(store, "transition_status", side_effect=["committed", ui.psycopg.OperationalError()]), \
             self.assertLogs(level="WARNING"):
            self.a.last_result_rollback = object()
            result = await ui.execute(self.p, self.i, self.plan, "ROLLOVER SEASON 1", 1e20)
            self.assertEqual(result, "one")
            self.assertIsNone(self.a.last_result_rollback)
            self.assertTrue(self.s.season_wake.is_set())
            write.assert_called_once()
            with self.assertRaisesRegex(Denied, "Do not retry"):
                ui.commit_or_check("other", gid=1)
            self.assertEqual(write.call_count, 2)

    async def test_permission_loss_after_summary(self):
        self.i.response.send_modal = AsyncMock()
        await ui.show(self.p, self.i, "Summary", guided=True)
        layout = self.i.edit_original_response.await_args.kwargs["view"]
        button = next(c for c in layout.walk_children() if getattr(c, "label", "").startswith("10 •"))
        await button.callback(self.i)
        modal = self.i.response.send_modal.await_args.args[0]
        modal.phrase._value = "ROLLOVER SEASON 1"
        self.g.fetch_member.return_value.roles = [NS(name="Moderator")]
        with patch.object(ui.database, "full_season_rollover") as roll:
            await modal.on_submit(self.i)
            roll.assert_not_called()
            self.i.followup.send.assert_awaited_once()
