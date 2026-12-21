import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
from test_staff_dashboard import fixture
import staff_dashboard as sd
from staff_dashboard_views import Page, Denied, Dashboard, report
import staff_dashboard_queue as games


def model(value, alerts=None):
    return sd.ui.Snapshot("Operational", {key: value for key, *_ in sd.ui.SECTIONS}, alerts or [], False)


def confirm_button(view):
    return next(b for b in view.walk_children() if isinstance(b, discord.ui.Button) and b.label.startswith("Confirm"))


def interaction(actor=6):
    return NS(id=987, user=NS(id=actor), guild_id=1, channel_id=8, message=NS(id=9),
              is_expired=lambda: False, response=NS(is_done=lambda: True, defer=AsyncMock()),
              followup=NS(send=AsyncMock()), edit_original_response=AsyncMock())


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s, self.g, self.ch = fixture()
        self.cfg = dict(enabled=False, message=None, channel=None, revision=0,
                        preferences={}, candidate=None, digest=None, placeholder=None, attempted=None)
        self.posts = {}
        self.data = "Initial"

        @asynccontextmanager
        async def exclusive(gid):
            async def save(**kwargs):
                self.cfg.update(kwargs)
            yield self.cfg, save

        async def send(content="", view=None):
            mid = len(self.posts)+9
            msg = NS(author=self.g.me, id=mid, content=content, embeds=[], components=[])

            async def edit(view, **kwargs):
                msg.content, msg.embeds = "", []
                msg.flags = discord.MessageFlags(components_v2=True)
                msg.components = [discord.components._component_factory(c) for c in view.to_components()]
                return msg
            if view:
                await edit(view)
            msg.edit = AsyncMock(side_effect=edit)
            self.posts[mid] = msg
            return msg

        async def fetch(mid):
            if not self.posts.get(mid):
                raise discord.NotFound(NS(status=404, reason="missing"), "missing")
            return self.posts[mid]

        async def overview(*args):
            return model(self.data)

        self.ch.send.side_effect = send
        self.ch.fetch_message.side_effect = fetch
        for item in (patch.object(sd.store, "exclusive", exclusive), patch.object(sd, "overview", overview),
                     patch.object(sd.store, "config", return_value=self.cfg)):
            item.start()
            self.addCleanup(item.stop)

    async def test_concurrent_publish_manual_refresh_restart_and_change(self):
        await asyncio.gather(*(self.s.publish(self.g, 8) for _ in range(4)))
        self.assertEqual(self.ch.send.await_count, 1)
        post = self.posts[9]
        post.edit.assert_awaited_once()
        restarted = sd.Service(self.s.bot, self.s.app)
        await restarted.publish(self.g)
        post.edit.assert_awaited_once()
        self.data = "Queue changed"
        await restarted.publish(self.g)
        self.assertEqual(post.edit.await_count, 2)
        self.assertEqual(len(self.posts), 1)

    async def test_failed_legacy_upgrade_is_retried_in_place(self):
        legacy = await self.ch.send(sd.MARK + str(self.g.id))
        legacy.embeds = [sd.card("Legacy")]
        self.cfg.update(enabled=True, channel=8, message=legacy.id, preferences={"interval": 75})
        with patch.object(legacy, "edit", AsyncMock(side_effect=discord.RateLimited(2))):
            with self.assertRaises(discord.RateLimited):
                await self.s.publish(self.g)
        self.assertEqual(legacy.embeds[0].title, "Legacy")
        await self.s.publish(self.g)
        self.assertEqual(self.cfg["message"], legacy.id)
        self.assertEqual(self.cfg["preferences"], {"interval": 75})
        self.assertTrue(sd.ui.managed(legacy))
        self.assertFalse(legacy.content or legacy.embeds)
        self.ch.send.assert_awaited_once()

    async def test_v2_marker_and_author_required(self):
        await self.s.publish(self.g, 8)
        msg = self.posts[9]
        for obj, key, value in ((msg, "author", NS(id=300)), (msg.components[0], "id", 99)):
            with patch.object(obj, key, value), self.assertRaises(Denied):
                await self.s.publish(self.g)
        msg.edit.assert_awaited_once()
        self.ch.send.assert_awaited_once()

    async def test_automatic_alert_appearance_and_removal(self):
        await self.s.publish(self.g, 8)
        msg = self.posts[9]
        with patch.object(sd, "overview", AsyncMock(return_value=model(self.data, [("Exceptions", 3, "Exceptions")]))):
            await self.s.publish(self.g)
            self.assertIn("Review (3)", str(msg.components[0].to_dict()))
        await self.s.publish(self.g)
        self.assertNotIn("Review (", str(msg.components[0].to_dict()))
        self.assertEqual(msg.edit.await_count, 3)
        self.ch.send.assert_awaited_once()

    async def test_deleted_post_recovery(self):
        await self.s.publish(self.g, 8)
        self.posts[9] = None
        await self.s.publish(self.g)
        self.assertEqual(self.cfg["message"], 10)
        self.assertTrue(sd.ui.managed(self.posts[10]))

    async def test_disabled_does_not_reappear(self):
        await self.s.publish(self.g, 8)
        await self.s.publish(self.g, disable=True)
        await self.s.publish(self.g)
        self.assertIn("inactive", str(self.posts[9].components[0].to_dict()))
        self.assertFalse(self.posts[9].embeds)
        self.assertFalse(self.cfg["enabled"])
        self.ch.send.assert_awaited_once()

    async def test_disable_then_enable_reuses_redacted_post(self):
        await self.s.publish(self.g, 8)
        await self.s.publish(self.g, disable=True)
        await self.s.publish(self.g, 8)
        self.assertEqual(self.cfg["message"], 9)
        self.ch.send.assert_awaited_once()
        self.assertTrue(self.posts[9].components)

    async def test_post_send_interruption_recovers_marker(self):
        marker = sd.MARK + str(self.g.id)
        msg = await self.ch.send(marker)
        self.cfg["candidate"] = 8

        async def history(**kwargs):
            yield msg

        self.ch.history = history
        await self.s.publish(self.g, 8)
        self.ch.send.assert_awaited_once()
        self.assertTrue(sd.ui.managed(msg))

    async def test_destination_becomes_unsafe_during_refresh(self):
        await self.s.publish(self.g, 8)
        with patch.object(sd, "validate", side_effect=[self.ch, Denied("unsafe")]):
            with self.assertRaises(Denied):
                await self.s.publish(self.g)
        self.assertFalse(self.posts[9].embeds)

    async def test_setup_admin_only(self):
        actor = self.g.fetch_member.return_value
        actor.send = AsyncMock()
        ctx = NS(guild=self.g, author=actor)
        with patch.object(self.s, "wizard", AsyncMock()) as wizard:
            await self.s.command(ctx, "setup")
            wizard.assert_not_awaited()
            actor.guild_permissions.administrator = True
            with patch.object(sd.store, "setup"):
                await self.s.command(ctx, "setup")
            wizard.assert_awaited_once()

    async def test_personal_home_never_edits_shared_panel(self):
        await self.s.publish(self.g, 8)
        i = interaction()
        i.guild = self.g
        await self.s.view.dispatch(i, "Refresh")
        i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        home = i.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(home.actor, i.user.id)
        self.posts[9].edit.assert_awaited_once()

    async def test_rate_limit_during_edit_reuses_identity(self):
        await self.s.publish(self.g, 8)
        self.data = "Changed"
        post = self.posts[9]
        old = post.edit
        post.edit = AsyncMock(side_effect=discord.RateLimited(1))
        with self.assertRaises(discord.RateLimited):
            await self.s.publish(self.g)
        post.edit = old
        await self.s.publish(self.g)
        self.assertIn("Changed", str(post.components[0].to_dict()))
        self.ch.send.assert_awaited_once()

    async def test_public_after_publication_redacts_only_owned_message(self):
        await self.s.publish(self.g, 8)
        self.ch.permissions_for.side_effect = lambda _: discord.Permissions.all()
        with self.assertRaises(Denied):
            await self.s.publish(self.g)
        self.assertFalse(self.posts[9].embeds)
        self.assertIsNone(self.cfg["message"])

    async def test_replacement_checks_before_redaction(self):
        await self.s.publish(self.g, 8)
        self.g.fetch_channel.side_effect = discord.NotFound(NS(status=404, reason="missing"), "gone")
        with self.assertRaises(discord.NotFound):
            await self.s.publish(self.g, 17)
        self.assertEqual(self.cfg["channel"], 8)
        self.assertIn("Initial", str(self.posts[9].components[0].to_dict()))

    async def test_stale_setting_confirmation(self):
        await self.s.publish(self.g, 8)
        with self.assertRaises(Denied):
            await self.s.publish(self.g, disable=True, expected=0)
        self.assertTrue(self.cfg["enabled"])

    async def test_cross_channel_and_replaced_shared_post(self):
        await self.s.publish(self.g, 8)
        i = interaction()
        await self.s.authorize(self.g, 6, False, i, shared=True)
        for key, value in (("guild_id", 42), ("channel_id", 12), ("message", NS(id=90))):
            with patch.object(i, key, value), self.assertRaises(Denied):
                await self.s.authorize(self.g, 6, False, i, shared=True)

    async def test_role_revocation_stops_confirmation(self):
        await self.s.publish(self.g, 8)
        p, i = Page(self.s, self.g, 6, "Queue"), interaction()
        execute = AsyncMock()
        await p.confirm(i, "Clear", "10 active", execute)
        confirm = i.edit_original_response.await_args.kwargs["view"]
        self.s.app.is_admin_member.return_value = False
        await confirm_button(confirm).callback(i)
        execute.assert_not_awaited()
        i.followup.send.assert_awaited_once()

    async def test_personal_sessions_expire_and_cannot_cross(self):
        await self.s.publish(self.g, 8)
        i = interaction()
        page = Page(self.s, self.g, 6, "Queue")
        second = Page(self.s, self.g, 7, "Queue")
        with self.assertRaises(Denied):
            await second.guard(i)
        page.stop()
        with self.assertRaises(Denied):
            await page.guard(i)
        self.g.fetch_member.return_value = NS(id=7)
        await second.guard(interaction(7))
        self.assertFalse(second.is_finished())
        home = Dashboard(self.s, model("A"), actor=7)
        self.assertTrue(set(b.custom_id for b in self.s.view.children).isdisjoint(
            b.custom_id for b in home.walk_children() if b.is_dispatchable()))

    async def test_error_redaction(self):
        i = interaction()
        await report(i, ValueError("PRIVATE_PASSWORD"))
        self.assertNotIn("PRIVATE_PASSWORD", str(i.followup.send.await_args))
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])

    async def test_single_worker(self):
        self.s.worker = asyncio.Event().wait
        await asyncio.gather(self.s.ready(), self.s.ready())
        original = self.s.task
        await self.s.ready()
        self.assertIs(original, self.s.task)
        original.cancel()

    async def test_setup_preview_has_no_side_effect(self):
        actor = NS(id=6, send=AsyncMock())
        self.g.text_channels = [self.ch]
        self.ch.name = "private"
        await self.s.wizard(self.g, actor, self.cfg)
        wizard = actor.send.await_args.kwargs["view"]
        self.assertLessEqual(len(wizard.to_components()), 5)
        self.ch.send.assert_not_awaited()

    async def test_disabled_unauthorized_and_unconfigured(self):
        with self.assertRaises(Denied):
            await self.s.authorize(self.g, 6, False, interaction())
        self.s.app.membership_guild_id = lambda: None
        with self.assertRaises(Denied):
            await self.s.authorize(self.g, 6)


class GameActions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s, self.g, self.channel = fixture()
        self.s.bot.get_channel = lambda cid: self.channel
        self.a = self.s.app
        a = self.a
        a.queue_message_id, a.queue_channel_id, a.active_queue_type = 22, 8, "open"
        a.QUEUE_TYPES = {"open": "Open"}
        a.player_queue, a.waitlist_queue = dict.fromkeys(range(1,11)), {11: {}}
        a.ready_check, a.queue_expire_at, a.queue_started_at, a.captain_draft = None, None, None, None
        a.queue_expiration_text = lambda: None
        a.last_teams_message_id, a.last_teams_channel_id = 123456789012345678, 8
        a.last_result_rollback = None
        a.queue_test_mode, a.queue_locked = False, True
        a.last_blue_team, a.last_red_team = [[dict(discord_id=i, name=str(i)) for i in slots]
                                           for slots in (range(1,6), range(6,11))]
        a.riot = NS(pending_game=lambda: None)
        a.result_lock, a.team_generation_lock = asyncio.Lock(), asyncio.Lock()
        a.build_teams_embed = lambda title: sd.card(title)
        a.record_result = AsyncMock()
        a.stop_queue_expire_task, a.cancel_ready_check = Mock(), Mock()
        a.refill_active_queue_from_waitlist, a.touch_queue_activity = Mock(), Mock()
        a.update_queue_message, a.clear_5v5_queue_state_unlocked = AsyncMock(), AsyncMock()
        self.s.authorize = AsyncMock()
        for name in ("reserve", "finish", "rows"):
            m = patch.object(sd.store, name, return_value=[])
            m.start()
            self.addCleanup(m.stop)

    async def button(self, label, view=None):
        i = interaction()
        if not view:
            view = Page(self.s, self.g, 6, "Queue")
            await games.queue(view, i)
        button = next(b for b in view.children if getattr(b, "label", None) == label)
        await button.callback(i)
        return i.edit_original_response.await_args.kwargs["view"]

    async def test_moderators_get_history_link_and_no_result_controls(self):
        self.a.last_match_history_message_id = 212
        self.a.last_match_history_channel_id = 54
        for actor in (6,7):
            p = Page(self.s,self.g,actor,"Matches")
            i = interaction(actor)
            await games.matches(p,i)
            wire = str(i.edit_original_response.await_args.kwargs["view"].to_components())
            self.assertIn("https://discord.com/channels/1/54/212",wire)
            self.assertIn("Repair result post",wire)
            self.assertNotIn("Blue victory",wire)
            self.assertNotIn("Red victory",wire)
        self.a.record_result.assert_not_awaited()

    async def test_queue_repair_controls_preserve_roster_and_reject_stale_generation(self):
        a = self.a
        a.last_teams_message_id, a.queue_locked = None, False
        a.ready_check = dict(id="old", confirmed={1, 2})
        a.discover_expired_checks = AsyncMock()
        a.repair_ready_check, a.retry_retirements = AsyncMock(return_value=True), AsyncMock()
        diagnostics = await self.button("Queue Diagnostics")
        self.assertIn("2/10", str(diagnostics.to_components()))
        confirm = await self.button("Repair Ready Check")
        a.ready_check = dict(id="new", confirmed={1})
        await confirm_button(confirm).callback(interaction())
        a.repair_ready_check.assert_not_awaited()
        confirm = await self.button("Repair Ready Check")
        await confirm_button(confirm).callback(interaction())
        a.repair_ready_check.assert_awaited_once_with(a.ready_check, self.channel)
        confirm = await self.button("Refresh Queue Panel")
        await confirm_button(confirm).callback(interaction())
        a.update_queue_message.assert_awaited_once_with(refresh_only=True)
        a.ready_check = None
        draft = a.captain_draft = NS(mutex=asyncio.Lock(), channel=self.channel, repair=AsyncMock(return_value=True))
        for label, resume in (("Refresh Draft Controls", False), ("Resume Interrupted Draft", True)):
            confirm = await self.button(label)
            await confirm_button(confirm).callback(interaction())
            draft.repair.assert_awaited_with(resume)
        self.assertEqual(list(a.player_queue), list(range(1, 11)))
        a.clear_5v5_queue_state_unlocked.assert_not_awaited()

    async def test_clear_rejects_changed_waitlist(self):
        confirm = await self.button("Clear")
        self.assertIn("10 active", str(confirm.to_components()))
        self.assertIn("1 waiting", str(confirm.to_components()))
        self.a.waitlist_queue[12] = {}
        await confirm_button(confirm).callback(interaction())
        self.a.clear_5v5_queue_state_unlocked.assert_not_awaited()

    async def test_wait_for_teams_receipt_before_unlocking(self):
        self.a.last_teams_message_id = None
        self.a.pending_team_post = dict(panel=22)
        page = Page(self.s, self.g, 6, "Queue")
        await games.queue(page, interaction())
        self.assertNotIn("Unlock", [getattr(b, "label", None) for b in page.children])
        page = Page(self.s, self.g, 6, "Matches")
        await games.matches(page, interaction())
        self.assertIn("Teams locked", page.embed.description)

    async def test_lock_and_unlock(self):
        a = self.a
        a.last_teams_message_id = None
        a.queue_locked = False
        for label, result in (("Lock", True), ("Unlock", False)):
            confirm = await self.button(label)
            await confirm_button(confirm).callback(interaction())
            self.assertEqual(a.queue_locked, result)
        a.refill_active_queue_from_waitlist.assert_called_once()

    async def test_rollback_limited_to_exact_successor(self):
        a = self.a
        a.queue_locked, a.last_teams_message_id = False, None
        last = dict(match_id=6, successor=(22, tuple(a.player_queue), (11,)))
        self.assertTrue(games.reversible(a, last))
        a.player_queue.pop(1)
        self.assertFalse(games.reversible(a, last))

    async def test_wrong_tournament(self):
        self.a.riot.pending_game = lambda: {"snapshot": dict(guild_id=2, blue=[], red=[])}
        with self.assertRaises(Denied):
            games.source(self.a, 1)


class TicketActions(unittest.IsolatedAsyncioTestCase):
    from test_ticketing import TicketTests as base
    asyncSetUp = base.asyncSetUp
    create_ticket = base.create_ticket
    verified_job = base.verified_job
    interaction = base.interaction
    panel_click = base.panel_click

    def allow(self, ticket):
        channel = self.guild.channels[ticket.channel_id]
        original = channel.permissions_for
        channel.permissions_for = lambda m: (discord.Permissions.all() if m in
            (self.guild.staff, self.guild.other_staff) else original(m))
        return channel

    async def test_channel_acl_claim_reassign_and_stale_menu(self):
        from ticketing import ManageTicket, TicketError
        ticket = await self.create_ticket()
        click = self.interaction(900, 901, self.guild.staff)
        with self.assertRaises(TicketError):
            await self.service.claim(click, selected=ticket)
        channel = self.allow(ticket)
        await self.service.claim(click, selected=ticket)
        claimed = self.store.active(10)[0]
        self.assertEqual(claimed.claimed_by, self.guild.staff.id)
        menu = ManageTicket(self.service, claimed, self.store.management_version(claimed), channel.name)
        with self.assertRaises(TicketError):
            await self.service.manage_ticket(self.interaction(900, 901, self.guild.other_staff), menu,
                                             "unclaim", selected=claimed)
        await self.service.manage_ticket(self.interaction(900, 901, self.guild.staff), menu,
            "assign", self.guild.other_staff.id, selected=claimed)
        self.assertEqual(self.store.active(10)[0].claimed_by, self.guild.other_staff.id)
        with self.assertRaises(TicketError):
            await self.service.close(click, claimed, selected=claimed)

    async def test_original_countdown_and_generation_required(self):
        import ticket_completion as completion
        ticket, message = await self.verified_job()
        self.allow(ticket)
        with self.connect() as db:
            job = completion.load(db, ticket)
        click = self.interaction(900, 901, self.guild.staff)
        await completion.control(click, self.service, "cancel", selected=ticket, expected_job=job)
        with self.assertRaises(completion.TicketError):
            await completion.control(self.interaction(900, 901, self.guild.staff), self.service, "resume",
                                     selected=ticket, expected_job=job)
        with self.connect() as db:
            updated = completion.load(db, ticket)
        self.assertEqual(updated.state, "cancelled")
        await completion.control(self.interaction(900, 901, self.guild.staff), self.service, "resume",
                                 selected=ticket, expected_job=updated)
        with self.connect() as db:
            self.assertEqual(completion.load(db, ticket).state, "scheduled")

    async def test_no_deletion_on_archive_failure(self):
        ticket = await self.create_ticket()
        self.allow(ticket)
        with patch.object(self.service, "archive", side_effect=OSError("offline")) as archive:
            with self.assertRaises(OSError):
                await self.service.close(self.interaction(900, 901, self.guild.staff), ticket, selected=ticket)
        archive.assert_awaited_once()
        self.assertIn(ticket.channel_id, self.guild.channels)
