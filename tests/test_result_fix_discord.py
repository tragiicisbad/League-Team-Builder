"""Authorization and revalidation for changing a completed result."""
import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

from queue_history_fixture import Server
import result_fix as fix
import result_fix_discord as ui


class ResultControls(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = NS(match_guild_id=lambda: 42, queue_snapshot_restored=True,
                      player_queue=dict.fromkeys(range(6)), MAX_QUEUE_SIZE=10,
                      result_lock=asyncio.Lock(), team_generation_lock=asyncio.Lock(),
                      queue_start_lock=asyncio.Lock(), queue_creation_lock=asyncio.Lock(),
                      other_game=None, queue_locked=False, last_teams_message_id=None,
                      ready_check=None, captain_draft=None, pending_results={},
                      committed_match=None, pending_team_post=None)
        self.guild = Server()
        self.ctx = self.guild.context(self.guild.history)
        self.ctx.message = NS(reference=NS(message_id=123, channel_id=11))
        self.review = NS(request=fix.Request(42, 99, 11, 123, 152, "blue"))
        self.interaction = NS(user=self.guild.staff, response=AsyncMock(), edit_original_response=AsyncMock())

    def test_admin_only_and_guild_bound(self):
        member = self.guild.staff
        self.assertTrue(ui.authorized(self.app, self.guild, member))
        member.guild_permissions.administrator = False
        member.roles = [NS(name="Moderator", id=78)]
        self.assertFalse(ui.authorized(self.app, self.guild, member))
        member.roles[0].name = ui.ADMIN_ROLE_NAME
        self.assertTrue(ui.authorized(self.app, self.guild, member))
        member.bot = True
        self.assertFalse(ui.authorized(self.app, self.guild, member))
        member.bot = False
        member.guild = NS(id=41)
        self.assertFalse(ui.authorized(self.app, self.guild, member))

    async def test_open_signup_only(self):
        ui.idle(self.app)
        for name in ("other_game", "queue_locked", "last_teams_message_id", "ready_check", "captain_draft",
                     "pending_results", "committed_match", "pending_team_post"):
            with self.subTest(name=name), patch.object(self.app, name, True), self.assertRaises(ValueError):
                ui.idle(self.app)
        for lock in (self.app.queue_creation_lock, self.app.queue_start_lock, self.app.team_generation_lock):
            async with lock:
                with self.assertRaises(ValueError):
                    ui.idle(self.app)
        self.app.player_queue = dict.fromkeys(range(10))
        with self.assertRaises(ValueError):
            ui.idle(self.app)

    async def test_bad_arguments_or_unrelated_post_cannot_preview(self):
        with patch.object(fix, "run") as run:
            for args in (("152", "green", ""), ("152", "blue", "extra"), ("", "blue", "")):
                await ui.request(self.app, self.ctx, *args)
            self.ctx.channel = self.guild.queues
            await ui.request(self.app, self.ctx, "152", "blue", "")
            self.ctx.channel = self.guild.history
            self.ctx.message.reference = None
            await ui.request(self.app, self.ctx, "152", "blue", "")
            run.assert_not_called()

    async def test_another_user_timeout_cancel_and_reuse(self):
        view = ui.Confirmation(self.app, self.ctx, self.review)
        self.assertFalse(await view.interaction_check(NS(user=NS(id=100))))
        self.assertTrue(await view.interaction_check(self.interaction))
        with patch.object(ui.time, "monotonic", return_value=view.deadline):
            self.assertFalse(await view.interaction_check(self.interaction))
        await view.cancel.callback(self.interaction)
        with patch.object(fix, "run") as run:
            await view.confirm.callback(self.interaction)
            run.assert_not_called()

    async def test_recheck_demotion_and_new_game_at_confirmation(self):
        self.guild.fetch_member = AsyncMock(return_value=self.guild.staff)
        for demoted in (True, False):
            self.guild.staff.guild_permissions.administrator = not demoted
            self.app.other_game = None if demoted else {"active": True}
            view = ui.Confirmation(self.app, self.ctx, self.review)
            with patch.object(ui, "verify_card", new_callable=AsyncMock), patch.object(fix, "run") as run:
                await view.confirm.callback(self.interaction)
                run.assert_not_called()
                self.assertIn("No change", self.interaction.edit_original_response.await_args.kwargs["content"])
