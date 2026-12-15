"""Private Audit Center sessions through real discord.py component routing."""

import asyncio
from datetime import datetime, timezone
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

import discord
from discord.ext import commands
from test_staff_dashboard import fixture
from test_staff_dashboard_lifecycle import interaction

import staff_audit as audit
import staff_audit_read as ledger
import staff_audit_views as ui
from staff_dashboard_views import Denied, Page


def event(**overrides):
    return dict(
        {
            "ref": "a" * 20,
            "created": datetime.now(timezone.utc),
            "actor": 6,
            "target": "7",
            "self_action": False,
            "source": "Player editor",
            "category": "Players",
            "action": "Rating updated",
            "prior": {"rating": 1000},
            "resulting": {"rating": 1050},
            "outcome": "success",
            "original": None,
            "reversed_by": None,
            "reason": "Correction",
            "editable": True,
            "sync_pending": False,
            "ticket": None,
            "game": None,
            "total": 8,
            "origin": "Staff",
        },
        **overrides,
    )


class AuditTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s, self.g, _ = fixture()
        self.g.name = "Fixture"
        self.s.app.result_lock = asyncio.Lock()
        self.i = interaction()
        self.i.data = {}
        self.i.extras = {}
        ui.install(self.s)
        self.p = Page(self.s, self.g, 6, "Audit Center")
        self.enterContext(
            patch(
                "staff_dashboard.store.config",
                return_value={"enabled": True, "channel": 8},
            )
        )
        self.enterContext(
            patch(
                "staff_dashboard.validate",
                return_value=self.g.fetch_channel.return_value,
            )
        )
        self.fetch = self.enterContext(
            patch.object(ledger, "fetch", return_value=[event()] * 5)
        )
        self.preview = self.enterContext(
            patch.object(
                audit,
                "preview",
                return_value=("Rating updated", {"rating": 1000}, {"rating": 1050}, 6),
            )
        )

    def view(self):
        kwargs = self.i.edit_original_response.await_args.kwargs
        self.assertEqual(
            kwargs["allowed_mentions"].to_dict(),
            discord.AllowedMentions.none().to_dict(),
        )
        view = kwargs["view"]
        self.assertIsInstance(view.children[0], discord.ui.Container)
        self.assertLessEqual(view.total_children_count, 40)
        self.assertLessEqual(view.content_length(), 4000)
        return view

    def button(self, label):
        return next(
            b for b in self.view().walk_children() if getattr(b, "label", None) == label
        )

    async def test_real_nested_dispatch_combined_filters_and_back(self):
        await ui.history(self.p, self.i, target=7, category="Players")
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        bot._connection.store_view(self.view(), 9)
        done = asyncio.Event()
        self.i.edit_original_response.side_effect = lambda **kw: done.set()
        b = self.button("Inspect")
        self.i.data["custom_id"] = b.custom_id
        bot._connection._view_store.dispatch_view(b.type.value, b.custom_id, self.i)
        await asyncio.wait_for(done.wait(), 3)
        self.i.response.defer.assert_awaited_once()
        self.assertIn("+50", str(self.view().to_components()))
        await self.button("Back").callback(self.i)
        self.assertEqual(self.fetch.call_args.args[1]["target"], 7)
        await self.button("Next").callback(self.i)
        self.assertEqual(self.fetch.call_args.args[2], 5)
        self.assertEqual(self.fetch.call_args.args[1]["category"], "Players")
        await bot.close()

    async def test_reauth_before_confirm_and_private_denial(self):
        await ui.detail(self.p, self.i, "a" * 20)
        await self.button("Undo change").callback(self.i)
        confirm = self.button("Confirm undo")
        self.s.app.is_admin_member.return_value = False
        with patch.object(audit, "reverse") as reverse:
            await confirm.callback(self.i)
            reverse.assert_not_called()
        self.assertTrue(self.i.followup.send.await_args.kwargs["ephemeral"])

    async def test_other_user_cross_guild_expiry_and_moderator_self(self):
        for bad in (interaction(77), interaction(), interaction()):
            if bad.user.id == 6:
                bad.guild_id = 2
            with self.assertRaises(Denied):
                await self.p.guard(bad)
        expired = interaction()
        expired.is_expired = lambda: True
        with self.assertRaises(Denied):
            await self.p.guard(expired)
        self.fetch.return_value = [event(target="6", self_action=True)]
        await ui.detail(self.p, self.i, "a" * 20)
        self.assertNotIn("Undo change", str(self.view().to_components()))
        self.assertIn("self-action", str(self.view().to_components()))

    async def test_private_export_and_limit(self):
        await ui.history(self.p, self.i, category="Players")
        self.fetch.return_value = [event(action="  =unsafe", reason="confidential")]
        await self.button("CSV").callback(self.i)
        kw = self.i.followup.send.await_args.kwargs
        self.assertTrue(kw["ephemeral"])
        contents = kw["file"].fp.read()
        self.assertIn(b"'  =unsafe", contents)
        self.assertNotIn(b"confidential", contents)
        self.fetch.return_value = [event()] * 501
        with self.assertRaises(ValueError):
            ledger.export(1, {})

    async def test_overview_limits_and_productivity(self):
        self.fetch.return_value = [
            {
                "n": 2,
                "actor": 6,
                "action": "Rating updated",
                "category": c,
                "outcome": "success",
                "self_action": False,
                "undo": False,
            }
            for c in ledger.CATEGORIES
        ]
        self.fetch.return_value.append(
            {
                "n": 13,
                "actor": None,
                "category": "Queue",
                "outcome": "failed",
                "self_action": False,
            }
        )
        await ui.center(self.p, self.i)
        await self.button("Staff activity").callback(self.i)
        body = str(self.view().to_components())
        self.assertIn("22 attributed", body)
        self.assertIn("13 automated", body)
        self.fetch.return_value = []
        await self.button("Events").callback(self.i)
        self.assertIn("No matching", str(self.view().to_components()))

    async def test_conflict_and_unsupported_history(self):
        self.preview.side_effect = audit.Conflict("Changed")
        await ui.detail(self.p, self.i, "a" * 20)
        self.assertIn("Undo unavailable", str(self.view().to_components()))
        self.fetch.return_value = [event(editable=False)]
        await ui.detail(Page(self.s, self.g, 6, "Audit Center"), self.i, "a" * 20)
        self.assertNotIn("Undo change", str(self.view().to_components()))

    def test_sanitization_and_bound_parameters(self):
        self.assertIsNone(audit.reason_text(""))
        self.assertEqual(audit.reason_text("secret: example"), "Redacted")
        self.assertEqual(len(audit.reason_text("ok " * 100)), 120)
        db = Mock()
        db.execute.return_value.fetchone.return_value = {"present": False}
        sql, params = ledger.query(
            db,
            1,
            {
                "kind": "bad' SQL",
                "ticket": 88,
                "actor": 6,
                "target": 12,
                "game": 123,
                "outcome": "recorded",
                "period": "Today",
                "self_action": True,
            },
        )
        self.assertNotIn("bad' SQL", sql)
        self.assertEqual(params["kind"], "bad' SQL")
        self.assertIn("interval '2 months'", sql)
        self.assertNotIn("interval '60 days'", sql)
