from datetime import datetime, timedelta, timezone
import os
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord

import queue_enforcement as penalties


NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)


class PolicyTests(unittest.TestCase):
    def test_production_default_is_scoped_and_overridable(self):
        production = dict(RAILWAY_SERVICE_ID=penalties.PCL_SERVICE,
                          RAILWAY_ENVIRONMENT_ID=penalties.PCL_ENVIRONMENT,
                          PCL_MEMBERSHIP_GUILD_ID="10")
        with patch.dict(os.environ, production, clear=True):
            self.assertEqual(penalties.policy(), penalties.Policy(True))
        for change in (dict(RAILWAY_SERVICE_ID="other"), dict(RAILWAY_ENVIRONMENT_ID="preview"),
                       dict(PCL_QUEUE_ENFORCEMENT="false"), dict(PCL_QUEUE_ENFORCEMENT=""),
                       dict(PCL_MEMBERSHIP_GUILD_ID=""), dict(PCL_QUEUE_COOLDOWNS="bad")):
            with self.subTest(change=change), patch.dict(os.environ, dict(production, **change), clear=True):
                self.assertFalse(penalties.policy().enabled)

    def test_off_by_default_and_invalid_config(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(penalties.policy().enabled)
            self.assertIsNone(penalties.restriction(10))
            os.environ.update(PCL_QUEUE_ENFORCEMENT="true", PCL_MEMBERSHIP_GUILD_ID="10",
                              PCL_QUEUE_COOLDOWNS="5,15,45")
            self.assertEqual(penalties.policy().minutes, (0, 5, 15, 45))
            os.environ["PCL_QUEUE_COOLDOWNS"] = "5,-2,3"
            self.assertFalse(penalties.policy().enabled)

    def test_escalation(self):
        for count, minutes in enumerate((0, 10, 30, 60, 0, 0), 1):
            review, length, until = penalties.escalate(count, penalties.Policy(True), NOW)
            self.assertEqual(review, count >= 5)
            self.assertEqual(length, minutes)
            self.assertEqual(until, NOW + timedelta(minutes=minutes) if minutes else None)
            embed = penalties.notification(count, minutes, until, review)
            if until:
                self.assertIn(f"<t:{int(until.timestamp())}:R>", embed.description)
            elif review:
                self.assertIn("contact staff", embed.description)
            else:
                self.assertIn("No cooldown", embed.description)

    def test_delivery_uncertainty_exemptions(self):
        policy = penalties.Policy(True)
        channel = Mock()
        channel.guild.unavailable = False
        member = channel.guild.get_member.return_value
        member.bot = False
        member.is_timed_out.return_value = False
        permissions = channel.permissions_for.return_value
        permissions.add_reactions = False
        check = dict(guild=10, id="check", mode="open", deadline=NOW.timestamp(),
                     policy=policy, eligible={1}, uncertain=False)
        with patch.object(penalties, "policy", return_value=policy), patch.object(penalties, "record") as record:
            db = Mock()
            penalties.enforce(db, channel, check, [1, 2], NOW)
            record.assert_called_once_with(db, 10, 1, "check", "open", policy, NOW)
            record.reset_mock()
            penalties.enforce(db, channel, dict(check, uncertain=True), [1], NOW)
            penalties.enforce(db, channel, check, [1], NOW + timedelta(seconds=20))
            permissions.read_message_history = False
            penalties.enforce(db, channel, check, [1], NOW)
            penalties.enforce(db, channel, dict(check, policy=None), [1], NOW)
            record.assert_not_called()


class Delivery(unittest.IsolatedAsyncioTestCase):
    async def test_forbidden_dm_never_posts_in_channel(self):
        guild = Mock(id=10)
        member = NS(send=AsyncMock(side_effect=discord.Forbidden(NS(status=403, reason="Forbidden"), "blocked")))
        guild.fetch_member = AsyncMock(return_value=member)
        with patch.object(penalties, "connect") as connect, patch.object(penalties, "audit") as audit:
            db = connect.return_value.__enter__.return_value
            db.execute.return_value.fetchone.return_value = (30, "key", "open", 1, 0, None, False)
            self.assertTrue(await penalties.deliver(guild))
            audit.assert_called_once_with(db, 10, 30, "key", "Queue notification delivery failed", Queue="open")
            guild.send.assert_not_called()
