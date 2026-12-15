from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
from discord.ext import commands

import queue_commands as controls
from queue_enforcement import Policy, Status


NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
EVENTS = tuple((str(n), NOW - timedelta(hours=3-n), Policy(True).serialize()) for n in (1, 2, 3))
ACTIVE = Status(EVENTS, NOW + timedelta(minutes=30), False, 3, None)


class StaffTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.actor = NS(id=31, bot=False)
        self.guild = NS(id=10, fetch_member=AsyncMock(return_value=self.actor))
        self.access = Mock(return_value=True)
        guild_id = patch.object(controls, "membership_guild_id", return_value=10)
        guild_id.start()
        self.addCleanup(guild_id.stop)

    def test_preview_forgiveness_does_not_extend_or_bypass(self):
        proposed = controls.preview(ACTIVE, "forgive", "1", NOW)
        self.assertEqual(proposed.until, NOW + timedelta(minutes=10))
        self.assertEqual(len(proposed.misses), 2)
        held = controls.replace(ACTIVE, review=True)
        cleared = controls.preview(held, "clear", None, NOW)
        self.assertTrue(cleared.review)
        self.assertIsNone(cleared.until)
        self.assertEqual(cleared.misses, EVENTS)
        self.assertTrue(controls.preview(cleared, "forgive", "2", NOW).review)
        self.assertIsNone(controls.preview(cleared, "resolve", None, NOW).restriction)
        with self.assertRaises(ValueError):
            controls.preview(ACTIVE, "forgive", "invalid", NOW)

    def test_confirmation_requires_reason_and_separate_actor(self):
        for actor, note in [(30, "Self"), (31, " ")]:
            with self.assertRaises(ValueError):
                controls.apply(Mock(), 10, 30, actor, "clear", None, ACTIVE, note, NOW)

    async def test_unauthorized_and_revoked_staff(self):
        for uid in (31, 30):
            self.access.return_value = uid == 31
            with self.assertRaises(ValueError):
                await controls.authorize(self.guild, 31, uid, self.access)
        view = controls.Decision(self.guild, 31, self.access, 30, "forgive", ACTIVE)
        self.assertEqual(len(view.children[0].options), 3)
        confirm = controls.Confirm(view, "1", "Fixture")
        interaction = NS(user=self.actor, response=NS(defer=AsyncMock()), edit_original_response=AsyncMock())
        with patch.object(controls, "apply") as apply:
            await confirm.confirm.callback(interaction)
            apply.assert_not_called()
        self.assertIn("Staff access", str(interaction.edit_original_response.await_args.kwargs["view"].to_components()))
        view.stop()

    async def test_registration_and_private_delivery(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        controls.register(bot, self.access, lambda uid: None)
        for name in ("cooldown", "strikes", "queuestatus", "forgive", "clearcooldown", "resolvequeuereview",
                     "queuepenalties"):
            self.assertIsNotNone(bot.get_command(name))
        ctx = NS(guild=self.guild, author=NS(id=30, send=AsyncMock()), send=AsyncMock(), interaction=None)
        with patch.object(bot, "get_guild", return_value=self.guild), patch.object(controls, "connect"), \
                patch.object(controls.penalties, "status", return_value=ACTIVE):
            await bot.get_command("strikes").callback(ctx)
            ctx.author.send.assert_awaited_once()
            ctx.send.assert_not_awaited()
            ctx.interaction = object()
            await bot.get_command("cooldown").callback(ctx)
            self.assertTrue(ctx.send.await_args.kwargs["ephemeral"])
        await bot.close()

    async def test_dashboard_rechecks_permissions_on_navigation(self):
        dashboard = controls.Dashboard(self.guild, 31, self.access)
        self.access.return_value = False
        interaction = NS(user=self.actor, response=NS(send_message=AsyncMock(), edit_message=AsyncMock()))
        await dashboard.move(interaction, 1)
        interaction.response.edit_message.assert_not_awaited()
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])
        dashboard.stop()
