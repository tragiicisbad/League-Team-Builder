"""Private Components V2 callbacks and the shared dashboard projection."""
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import discord

import staff_dashboard_layout as layout
import suggestion_store as db
import suggestions as ui
from test_suggestions import APP, CFG, Guild


def button(view, label):
    assert len(view.children) == 1 and isinstance(view.children[0], discord.ui.Container)
    assert view.content_length() <= 4000 and view.total_children_count <= 40
    return next(b for b in view.walk_children() if getattr(b, "label", None) == label)


class ReviewTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = Guild()
        self.guild.fetch_member = AsyncMock(return_value=self.guild.member(22))
        self.dashboard = NS(app=APP, bot=NS(), authorize=AsyncMock(), publish=AsyncMock())
        self.service = ui.Suggestions(self.dashboard)
        self.service.health = "Running"
        self.session = ui.Session(self.service, 22, True)
        self.session.num = 7
        self.i = NS(
            guild=self.guild, guild_id=1, user=NS(id=22), id=100,
            response=NS(defer=AsyncMock(), is_done=lambda: True),
            followup=NS(send=AsyncMock()), edit_original_response=AsyncMock(),
        )
        self.row = dict(num=7, status=db.FINAL, can_dismiss=True, revision=8,
                        review_version=0, delivery={}, approvals=[], denials=0,
                        title="Synthetic", details="Details", display="Member",
                        error=None, deadline=None)
        for name, value in (("read", self.row), ("settings", CFG), ("browse", []),
                            ("summary", {"eligible": 1, "review": 1, db.FINAL: 1})):
            self.enterContext(patch.object(db, name, return_value=value))
        self.change = self.enterContext(patch.object(db, "change_review"))

    async def test_moderator_dismiss_and_restore(self):
        for role in (21, 22):
            for action in ("dismiss", "restore_review", "dismiss_all"):
                ui.allow(APP, self.guild.member(role), CFG, action)
        for action in (*db.DECISIONS, "implement"):
            with self.assertRaises(db.Invalid):
                ui.allow(APP, self.guild.member(22), CFG, action)
        dismiss = button(await self.session.detail(1), "Acknowledge & Dismiss")
        self.assertEqual(dismiss.style, discord.ButtonStyle.success)
        self.row.update(can_dismiss=False, acknowledged_at=discord.utils.utcnow(),
                        acknowledged_by=22, review_version=1)
        await dismiss.callback(self.i)
        self.i.response.defer.assert_awaited_once()
        self.change.assert_called_once_with(1, 22, "dismiss", 0, 100, ((7, 8, 0),))
        view = self.i.edit_original_response.await_args.kwargs["view"]
        restore = button(view, "Restore to Review")
        self.assertEqual(restore.style, discord.ButtonStyle.secondary)
        self.i.id = 101
        await restore.callback(self.i)
        self.change.assert_called_with(1, 22, "restore_review", 0, 101, ((7, 8, 1),))
        self.assertEqual(self.dashboard.publish.await_count, 2)
        self.assertEqual(self.dashboard.authorize.await_count, 2)

    async def test_confirmation_and_live_permission_recheck(self):
        page = await self.session.listing(1)
        self.assertTrue(any(o.value == "acknowledged" for item in page.walk_children()
                            if isinstance(item, discord.ui.Select) for o in item.options))
        targets = ((1, 3, 0), (7, 8, 0))
        with patch.object(db, "preview_reviews", return_value=targets):
            await button(page, "Acknowledge All Completed").callback(self.i)
        self.change.assert_not_called()
        confirm = self.i.edit_original_response.await_args.kwargs["view"]
        self.assertIn("**2**", confirm.children[0].children[0].content)
        self.guild.fetch_member.return_value = self.guild.member(20)
        await button(confirm, "Confirm dismissal").callback(self.i)
        self.change.assert_not_called()
        self.i.followup.send.assert_awaited_once()
        self.guild.fetch_member.return_value = self.guild.member(21)
        await button(confirm, "Confirm dismissal").callback(self.i)
        self.change.assert_called_once_with(1, 22, "dismiss_all", 0, 100, targets)

    async def test_no_player_or_foreign_session_access(self):
        self.guild.fetch_member.return_value = self.guild.member(20)
        for action in ("dismiss", "restore_review", "preview_dismiss", "dismiss_all"):
            await self.session.go(action, self.i, target=(7, 8, 0))
        self.i.user.id = 21
        await self.session.go("dismiss", self.i, target=(7, 8, 0))
        self.change.assert_not_called()
        self.assertEqual(self.i.followup.send.await_count, 5)

    def test_attention_tracks_only_actionable_counts(self):
        state = {"PANEL": 1, db.PENDING: 1, db.ACTIVE: 2, db.FINAL: 3, "review": 3}
        data = {"Suggestions": state}
        def snapshot():
            return layout.snapshot(data, "Queue", "Players", True, [True], {})
        self.assertEqual(next(snapshot().sections())[-1], "Review (3)")
        state.update(review=0, acknowledged=3)
        self.assertFalse(snapshot().alerts)
        self.assertNotIn("Attention", [x[0] for x in snapshot().sections()])
        self.assertIn("3 awaiting decision", snapshot().details["Statistics"])
        state["failures"] = 1
        data["Voice"] = {"failures": 2}
        self.assertEqual(next(snapshot().sections())[-1], "Review (3)")
        data["Suggestions"] = None
        self.assertTrue(snapshot().critical)
