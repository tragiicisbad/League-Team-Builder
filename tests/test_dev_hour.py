import unittest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import discord

import dev_hour as ui
import dev_hour_store as db
from staff_dashboard_views import Page, Denied

NOW = datetime(2026, 3, 1, 23, tzinfo=timezone.utc)


def config():
    state = db.defaults()
    db.change(state, NOW, "configure", (12, "Sunday", "18:00", "America/New_York", None), 1)
    return state


def note(s, kind="Feature", when=NOW):
    db.change(s, when, "add", ("queue", None, kind, "Role records", "Cole"), 1)


class Scheduling(unittest.TestCase):
    def test_default_spring_and_fall(self):
        s = config()
        self.assertEqual(s["due"], (NOW + timedelta(hours=167)).timestamp())
        fall = datetime(2026, 10, 25, 22, tzinfo=timezone.utc)
        self.assertEqual(db.next_slot(fall, "Sunday", "18:00", s["zone"]),
                         (fall + timedelta(hours=169)).timestamp())
        with self.assertRaises(Denied):
            db.next_slot(fall, "Friday", "25:03", "Mars/PCL")

    def test_missed_schedule_hold_edit_approve(self):
        s = config()
        note(s)
        db.advance(s, NOW + timedelta(days=8))
        note(s, "Fix", NOW + timedelta(days=9))
        later = NOW + timedelta(days=24)
        db.advance(s, later)
        self.assertEqual(len(s["queue"]), 1)
        self.assertIn("v0.1.0", db.digest(s))
        db.change(s, later, "edit", ("draft", 0, "Overhaul", "Weekly results", "Team"), 2)
        self.assertIn("v1.0.0", db.digest(s))
        db.change(s, later, "approve", (), 2)
        db.advance(s, later)
        self.assertIn("v1.0.1", db.digest(s))
        db.change(s, later, "remove", ("draft", 0), 2)
        with self.assertRaises(Denied):
            db.change(s, later, "approve", (), 2)

    def test_disabled_and_empty_weeks(self):
        s = config()
        db.advance(s, NOW + timedelta(days=19))
        self.assertFalse(s["draft"])
        db.change(s, NOW, "disable", (), 1)
        with self.assertRaises(Denied):
            note(s)
        self.assertFalse(s["active"])

    def test_public_projection(self):
        r = dict(num=8, title="@everyone <@123>", yes=6, no=4, channel=22, poll=33,
                 status=db.FINAL, outcome="PASSED", note="private", actor=456)
        body = db.poll_body(1, r)
        for text in ("private", "456", "@", "<"):
            self.assertNotIn(text, body)
        for text in ("Awaiting Admin review", "6", "4", "channels/1/22/33"):
            self.assertIn(text, body)
        for changes in (dict(yes=None), dict(no=None), dict(yes=4), dict(yes=2),
                        dict(status="COMMUNITY_VOTING"), dict(outcome=None), dict(poll=None)):
            self.assertIsNone(db.poll_body(1, dict(r, **changes)))


class Delivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.perms = NS(view_channel=True, send_messages=True, embed_links=True,
                        read_message_history=True, mention_everyone=True)
        self.role = NS(id=9, mention="<@&9>", managed=False, is_default=lambda: False,
                       permissions=discord.Permissions.none(), mentionable=False)
        self.guild = NS(id=1, me=NS(id=42), get_role=lambda _: self.role)
        self.channel = NS(id=12, name="dev-hour", guild=self.guild, type=discord.ChannelType.text,
                          permissions_for=lambda _: self.perms, send=AsyncMock(return_value=NS(id=55)))
        self.guild.fetch_channel = AsyncMock(return_value=self.channel)
        self.row = dict(guild=1, key="poll-7", message=None, channel=12, body="Awaiting Admin review",
                        ping=9, created=NOW, attempted=False)

    async def test_mention_and_recovery_then_edit(self):
        row = self.row
        self.assertEqual(await ui.deliver(self.guild, row), 55)
        sent = self.channel.send.call_args.kwargs
        self.assertEqual(sent["allowed_mentions"].to_dict()["roles"], [9])
        self.assertEqual(sent["allowed_mentions"].to_dict()["parse"], [])
        msg = NS(id=55, author=self.guild.me, embeds=[sent["embed"]], edit=AsyncMock())

        async def history(**kwargs):
            yield msg

        self.channel.history = history
        row["attempted"] = True
        self.assertEqual(await ui.deliver(self.guild, row), 55)
        self.channel.send.assert_awaited_once()
        msg.edit.assert_not_called()
        self.channel.fetch_message = AsyncMock(return_value=msg)
        row.update(message=55, body="Approved by Admin")
        self.assertEqual(await ui.deliver(self.guild, row), 55)
        self.assertEqual(msg.edit.call_args.kwargs["allowed_mentions"].to_dict()["parse"], [])
        msg.author = NS(id=99)
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, row)

    async def test_permissions_and_guild(self):
        self.perms.send_messages = False
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, self.row)
        self.perms.send_messages = True
        self.role.managed = True
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, self.row)
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, dict(self.row, guild=2))
        self.channel.send.assert_not_called()

    async def test_dashboard_private_preview(self):
        s = config()
        note(s)
        db.advance(s, NOW + timedelta(days=8))
        member = NS(guild_permissions=NS(administrator=True))
        service = NS(app=None, authorize=AsyncMock(return_value=member))
        page = Page(service, self.guild, 1, "Dev Hour")
        i = NS(user=NS(id=1), is_expired=lambda: False, edit_original_response=AsyncMock())
        with patch.object(db, "state", return_value=(s, None)):
            await ui.dashboard(page, i)
        rendered = str(i.edit_original_response.call_args.kwargs["view"].to_components())
        for text in ("Approve and publish", "Configure and enable", "Role records", "Cole"):
            self.assertIn(text, rendered)
        self.channel.send.assert_not_called()
        page.stop()

    async def test_disabled_no_delivery(self):
        with patch.object(db, "state", return_value=(db.defaults(), None)), patch.object(db, "claim") as claim:
            await ui.process(self.guild)
        claim.assert_not_called()

