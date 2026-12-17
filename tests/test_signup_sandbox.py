import asyncio
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
import pcl_ui

from pcl_ratings import normalized_preference
from signup_sandbox import EXAMPLE, SECOND_EXAMPLE, SandboxStore, SignupSandbox, parse_test_scenario
from test_ticketing import Category, Channel, Guild, Message, SQLiteConnection, TestStore
from ticketing import TicketConfig, TicketError, TicketService


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.connect = lambda: sqlite3.connect(Path(temp.name) / "test.db", factory=SQLiteConnection)
        for target, value in (("signup_sandbox.connect", self.connect), ("ticketing.connect", self.connect),
                              ("ticketing.discord.TextChannel", Channel), ("ticketing.discord.CategoryChannel", Category)):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.guild = Guild()
        self.admin = self.guild.admin
        self.bot = SimpleNamespace(user=self.guild.me, wait_until_ready=AsyncMock(),
                                   get_guild=lambda _: self.guild, add_view=Mock())
        self.tickets = TicketService(self.bot, TicketConfig(10, 11, 12, 13, frozenset({20})), Mock(), TestStore())
        self.tickets.store.setup()
        self.store = SandboxStore()
        self.store.setup()
        self.store.setup()
        self.signup = AsyncMock()
        self.sandbox = SignupSandbox(self.tickets, self.signup, self.store)

    def scenario(self, *args):
        return parse_test_scenario(args, normalized_preference)[1]

    def session(self, actor=None):
        return self.store.find(self.guild.id, (actor or self.admin).id)

    async def open(self, *args):
        return await self.sandbox.open(self.guild, self.admin, self.scenario(*args))

    def interaction(self, channel, message=None, actor=None):
        return SimpleNamespace(guild=self.guild, guild_id=self.guild.id, channel=channel, channel_id=channel.id,
                               user=actor or self.admin, message=message,
                               response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock(),
                                                        edit_message=AsyncMock(), send_modal=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()))

    async def submit(self, channel, content, actor=None):
        channel.next_id += 1
        message = Message(channel.next_id, actor or self.admin, content)
        message.guild = self.guild
        message.channel = channel
        message.reply = AsyncMock()
        await self.sandbox.submit(message)
        return message

    async def test_fictional_return_scenarios_are_isolated(self):
        for name in ("returning", "returning90", "returningreview", "returningmissing", "returningunknown"):
            await self.open(name)
            session = self.session()
            self.assertIn("fictional return review", str(self.sandbox.embed(session).to_dict()))
            self.assertEqual(bool(session.state["profiles"]), name != "returningmissing")
            with self.connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM pcl_return_reviews").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM native_tickets").fetchone(), (0,))
            await self.sandbox.clear(self.guild, self.admin.id)

    async def test_noopgg_apply_cancel_confirm_and_staff_submission(self):
        channel = await self.open("noopgg")

        def click():
            interaction = self.interaction(channel)
            interaction.edit_original_response = AsyncMock()
            return interaction

        async def preview():
            welcome = channel.messages[self.session().welcome_id]
            interaction = self.interaction(channel, welcome)
            await welcome.control("peak").callback(interaction)
            view = interaction.followup.send.call_args.kwargs["view"]
            self.addCleanup(view.stop)
            for index, value in ((0, "Platinum"), (1, "IV")):
                select = view.children[index]
                select._values = [value]
                await select.callback(click())
            return view

        def button(view, label):
            return next(item for item in view.children if getattr(item, "label", None) == label)

        view = await preview()
        self.assertEqual(tuple(view.ratings.values()), (1200, 1200, 1200, 1400, 1600))
        self.assertIn("OP.GG Profile Missing", {field.name for field in view.embed().fields})
        self.assertFalse(button(view, "Apply Ratings").disabled)
        await button(view, "Apply Ratings").callback(click())
        self.assertFalse(self.session().state["verified"])
        self.assertEqual(self.session().state["overall"], 1480)

        view = await preview()
        require = button(view, "Apply & Verify")
        self.assertFalse(require.disabled)
        start = click()
        await require.callback(start)
        confirm = start.followup.send.call_args.kwargs["view"]
        await confirm.cancel.callback(click())
        await confirm.confirm.callback(click())
        self.assertFalse(self.session().state["verified"])
        start = click()
        await require.callback(start)
        confirm = start.followup.send.call_args.kwargs["view"]
        await confirm.confirm.callback(self.interaction(channel, actor=self.guild.owner))
        self.assertFalse(self.session().state["verified"])
        await confirm.confirm.callback(click())
        self.assertTrue(self.session().state["verified"])
        self.assertTrue(self.session().state["override"])
        self.assertIn("overridden by staff", str(self.sandbox.embed(self.session()).to_dict()))

        await self.sandbox.clear(self.guild, self.admin.id)
        channel = await self.open("noopgg")
        view = await preview()
        start = click()
        await button(view, "Apply & Verify").callback(start)
        obsolete = start.followup.send.call_args.kwargs["view"]
        start = click()
        await button(view, "Submit OP.GG").callback(start)
        modal = start.response.send_modal.call_args.args[0]
        modal.url._value = "https://example.test/"
        await modal.on_submit(click())
        self.assertFalse(self.session().state["profiles"])
        modal.url._value = EXAMPLE
        await modal.on_submit(click())
        self.assertEqual(self.session().state["staff_profiles"], [EXAMPLE])
        self.assertEqual(view.proposal.peak_rank, "Platinum IV")
        self.assertNotIn("OP.GG Profile Missing", {field.name for field in view.embed().fields})
        stale = click()
        await obsolete.confirm.callback(stale)
        stale.response.send_message.assert_awaited_once()
        self.assertFalse(self.session().state.get("verified"))
        await button(view, "Apply & Verify").callback(click())
        self.assertTrue(self.session().state["verified"])
        self.assertFalse(self.session().state["override"])
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM ticket_profiles").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT count(*) FROM ticket_activity").fetchone(), (0,))

    async def test_ranked_history_fixtures_only_prefill_with_complete_evidence(self):
        for scenario in ("peak", "partial", "decay", "master", "providerdown"):
            with self.subTest(scenario=scenario):
                channel = await self.open(scenario)
                welcome = channel.messages[self.session().welcome_id]
                click = self.interaction(channel, welcome)
                await welcome.control("peak").callback(click)
                preview = click.followup.send.call_args.kwargs["view"]
                self.addCleanup(preview.stop)
                self.assertTrue(any(item.url and "leagueofgraphs.com" in item.url
                                    for item in preview.children if isinstance(item, discord.ui.Button)))
                self.assertIn("Simulated evidence", str(preview.embed().to_dict()))
                if scenario in ("peak", "decay"):
                    self.assertEqual(preview.proposal.peak_rank, "Platinum I")
                    self.assertEqual(preview.ratings, dict(Top=1500, Jungle=1500, Mid=1900, ADC=1700, Support=1500))
                    change = next(item for item in preview.children if getattr(item, "label", None) == "Change Peak")
                    await change.callback(self.interaction(channel))
                    self.assertIsNone(preview.proposal)
                elif scenario == "master":
                    self.assertEqual(preview.proposal.minimum_rating, 2800)
                    self.assertEqual(preview.history.peak.lp, 401)
                    self.assertEqual(preview.ratings, dict(Top=2800, Jungle=2800, Mid=3200, ADC=3000, Support=2800))
                else:
                    self.assertIsNone(preview.proposal)
                    self.assertTrue(any(isinstance(item, discord.ui.Select) for item in preview.children))
                self.assertFalse(self.session().state.get("ratings"))
                if scenario == "peak":
                    await self.submit(channel, SECOND_EXAMPLE)
                    latest = self.session()
                    self.assertNotIn("history_fixture", self.sandbox.context(latest)[0])
                await self.sandbox.clear(self.guild, self.admin.id)

    def test_arguments_and_scenarios(self):
        self.assertEqual(self.scenario()["roles"], ("Mid", "ADC", "Jungle"))
        self.assertEqual(self.scenario("TOP", "Jungle", "Support")["roles"], ("Top", "Jungle", "Support"))
        self.assertEqual(self.scenario("fill")["roles"][1], "Fill")
        self.assertEqual(self.scenario("top", "FILL", "Mid")["roles"], ("Top", "Fill", "Mid"))
        self.assertEqual(self.scenario("mid","bot","fill")["roles"], ("Mid","ADC","Fill"))
        self.assertIsNone(self.scenario("fresh")["roles"])
        self.assertEqual(len(self.scenario("multiple")["profiles"]), 2)
        self.assertEqual(self.scenario("unranked")["name"], "unranked")
        for option in ("CLEAR", "help"):
            self.assertEqual(parse_test_scenario([option], normalized_preference), (option.lower(), None))
        for invalid in (("top",), ("top", "top", "mid"), ("foo", "mid", "none"), ("mid", "bot", "none")):
            with self.subTest(invalid=invalid), self.assertRaises(TicketError):
                self.scenario(*invalid)

    async def test_private_independent_sessions_and_no_production_records(self):
        normal = self.tickets.store.reserve(self.guild.id, self.admin.id)
        channel = await self.open()
        self.assertIs(await self.open("fresh"), channel)
        self.assertFalse(channel.overwrites[self.guild.default_role].view_channel)
        self.assertTrue(channel.overwrites[self.admin].view_channel)
        self.assertTrue(channel.overwrites[self.guild.me].view_channel)
        self.assertNotIn(self.guild.staff_role, channel.overwrites)
        self.assertTrue(channel.messages[self.session().welcome_id].pinned)
        with self.assertRaises(TicketError):
            await self.sandbox.open(self.guild, self.guild.owner, self.scenario())
        other = self.guild.outsider
        other.guild_permissions.administrator = True
        second_channel = await self.sandbox.open(self.guild, other, self.scenario("fresh"))
        self.assertIsNot(channel, second_channel)
        with self.assertRaises(TicketError):
            await self.sandbox.current(self.interaction(channel, channel.messages[self.session().welcome_id], other))
        await self.sandbox.clear(self.guild, other.id)
        self.assertIn(channel.id, self.guild.channels)
        self.assertNotIn(second_channel.id, self.guild.channels)
        self.assertEqual(self.tickets.store.active(self.guild.id, self.admin.id), [normal])
        with self.connect() as conn:
            for table in ("ticket_profiles", "ticket_intake", "native_ticket_transcript_parts", "native_ticket_departures"):
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table}").fetchone(), (0,))

    async def test_concurrent_open_reserves_one_session(self):
        original = self.guild.create_text_channel
        creating = asyncio.Event()
        finish = asyncio.Event()

        async def create(*args, **kwargs):
            creating.set()
            await finish.wait()
            return await original(*args, **kwargs)

        with patch.object(self.guild, "create_text_channel", create):
            first = asyncio.create_task(self.open())
            await creating.wait()
            try:
                with self.assertRaises(TicketError):
                    await self.open("fresh")
            finally:
                finish.set()
                channel = await first
        self.assertIs(await self.open(), channel)
        self.assertEqual(len(self.guild.created), 1)

    async def test_fresh_signup_and_account_evidence_in_both_orders(self):
        for order in ("opgg_first", "signup_first"):
            with self.subTest(order=order):
                channel = await self.open("fresh")
                original = self.session()
                welcome = channel.messages[original.welcome_id]
                self.assertIn("⬜ Signup completed", pcl_ui.text(welcome))
                if order == "opgg_first":
                    await self.submit(channel, EXAMPLE)
                    self.assertIn("✅ OP.GG received", pcl_ui.text(welcome))
                await welcome.control("signup").callback(self.interaction(channel, welcome))
                save = self.signup.call_args.kwargs["test_save"]
                await save(self.interaction(channel), "Mid", "ADC", "Jungle")
                if order == "signup_first":
                    await self.submit(channel, EXAMPLE)
                self.assertIn("✅ Signup completed", pcl_ui.text(welcome))
                self.assertIn("✅ OP.GG received", pcl_ui.text(welcome))
                await self.submit(channel, EXAMPLE + "/?discard=1")
                self.assertEqual(len(self.session().state["profiles"]), 1)
                await self.submit(channel, SECOND_EXAMPLE, self.guild.owner)
                self.assertEqual(len(self.session().state["profiles"]), 1)
                await self.submit(channel, SECOND_EXAMPLE)
                self.assertIn("Multiple distinct accounts", self.sandbox.context(self.session())[2])
                await self.sandbox.clear(self.guild, self.admin.id)

    async def test_adjust_apply_verify_reset_and_isolation(self):
        channel = await self.open()
        welcome = channel.messages[self.session().welcome_id]
        click = self.interaction(channel, welcome)
        await welcome.control("peak").callback(click)
        view = click.followup.send.call_args.kwargs["view"]
        self.addCleanup(view.stop)

        async def press(name):
            click = self.interaction(channel)
            click.edit_original_response = AsyncMock()
            await next(item for item in view.children if getattr(item, "label", "") == name).callback(click)
            return click

        for index, value in enumerate(("Platinum", "I")):
            select = view.children[index]
            select._values = [value]
            await select.callback(self.interaction(channel))
        self.assertIn("1780", str(view.embed().to_dict()))
        modal = (await press("Adjust Ratings")).response.send_modal.call_args.args[0]
        for index, item in enumerate(modal.children):
            item._value = "1600" if index == 0 else item.default
        await modal.on_submit(self.interaction(channel))
        self.assertNotIn("ratings", self.session().state)
        self.assertEqual(view.ratings["Top"], 1600)
        applied = await press("Apply & Verify")
        applied.edit_original_response.assert_awaited_once()
        self.assertTrue(self.session().state["verified"])
        self.assertEqual(self.session().state["ratings"]["Top"], 1600)
        self.assertIn("✅ Verified", str(self.sandbox.embed(self.session()).to_dict()))
        self.assertTrue(welcome.control("peak").disabled)
        await welcome.control("signup").callback(self.interaction(channel, welcome))
        self.signup.assert_not_awaited()
        with self.connect() as conn:
            for table in ("ticket_activity", "ticket_intake", "ticket_ratings", "native_tickets"):
                self.assertEqual(conn.execute(f"SELECT count(*) FROM {table}").fetchone(), (0,))
        welcome.delete = AsyncMock()
        await welcome.control("reset").callback(self.interaction(channel, welcome))
        self.assertNotIn("verified", self.session().state)

    async def test_manual_unranked_review(self):
        channel = await self.open("unranked")
        welcome = channel.messages[self.session().welcome_id]
        click = self.interaction(channel, welcome)
        await welcome.control("peak").callback(click)
        view = click.followup.send.call_args.kwargs["view"]
        self.addCleanup(view.stop)

        def button(name):
            return next(i for i in view.children if getattr(i, "label", "") == name)

        await button("No Qualifying Peak").callback(self.interaction(channel))
        self.assertTrue(button("Apply & Verify").disabled)
        click = self.interaction(channel)
        await button("Adjust Ratings").callback(click)
        modal = click.response.send_modal.call_args.args[0]
        for field in modal.children:
            field._value = "900"
        await modal.on_submit(self.interaction(channel))
        self.assertTrue(button("Apply & Verify").disabled)
        await button("Resolve Review").callback(click)
        modal = click.response.send_modal.call_args.args[0]
        modal.note._value = "Reviewed unranked fixture"
        await modal.on_submit(self.interaction(channel))
        self.assertFalse(button("Apply & Verify").disabled)
        click.edit_original_response = AsyncMock()
        await button("Apply & Verify").callback(click)
        embed = str(self.sandbox.embed(self.session()).to_dict())
        self.assertIn("no qualifying peak", embed)
        self.assertNotIn("✅ Peak rank confirmed", embed)

    async def test_shared_peak_ui_platinum_master_change_and_cancel(self):
        channel = await self.open()
        welcome = channel.messages[self.session().welcome_id]
        click = self.interaction(channel, welcome)
        await welcome.control("peak").callback(click)
        view = click.followup.send.call_args.kwargs["view"]
        self.addCleanup(view.stop)
        tier = view.children[0]
        tier._values = ["Platinum"]
        await tier.callback(self.interaction(channel))
        division = view.children[1]
        division._values = ["I"]
        await division.callback(self.interaction(channel))
        self.assertEqual(view.proposal.player_id, 0)
        self.assertEqual([lane.rating for lane in view.proposal.lanes], [1500, 1500, 1900, 1700, 1500])
        self.assertIn("TEST MODE", view.embed().title)
        await view.children[0].callback(self.interaction(channel))
        tier = view.children[0]
        tier._values = ["Master"]
        await tier.callback(self.interaction(channel))
        lp_click = self.interaction(channel)
        await view.children[1].callback(lp_click)
        modal = lp_click.response.send_modal.call_args.args[0]
        modal.lp._value = "201"
        await modal.on_submit(self.interaction(channel))
        self.assertEqual(view.proposal.peak_rating, 3000)
        self.assertEqual(view.ratings, dict(Top=2800, Jungle=2800, Mid=3000, ADC=2800, Support=2800))
        await view.children[-1].callback(self.interaction(channel))
        self.assertTrue(view.is_finished())

    async def test_review_scenarios_and_stale_views_after_edit_and_reset(self):
        for name, reason in (("multiple", "Multiple distinct"), ("unranked", "No qualifying"), ("fill", None)):
            channel = await self.open(name)
            session = self.session()
            welcome = channel.messages[session.welcome_id]
            if name == "fill":
                click = self.interaction(channel, welcome)
                await welcome.control("peak").callback(click)
                view = click.followup.send.call_args.kwargs["view"]
                self.addCleanup(view.stop)
                tier = view.children[0]
                tier._values = ["Iron"]
                await tier.callback(self.interaction(channel))
                division = view.children[1]
                division._values = ["IV"]
                await division.callback(self.interaction(channel))
                self.assertFalse(view.proposal.review_reasons)
                self.assertEqual(list(view.ratings.values()), [0] * 5)
            else:
                self.assertIn(reason, self.sandbox.context(session)[2][0])

            original_context = self.sandbox.context(session)
            save = self.sandbox.signup_callback(session)
            stale_save = self.sandbox.signup_callback(session)
            await save(self.interaction(channel), "Top", "Support", "Mid")
            self.assertNotEqual(await self.sandbox.peak_context(self.interaction(channel), session), original_context)
            await stale_save(self.interaction(channel), "Jungle", "Top", "Mid")
            self.assertEqual(self.session().state["roles"][0], "Top")
            welcome.delete = AsyncMock()
            await welcome.control("reset").callback(self.interaction(channel, welcome))
            self.assertEqual(self.session().state, self.session().original)
            self.assertNotEqual(self.session().welcome_id, welcome.id)
            with self.assertRaises(TicketError):
                await self.sandbox.peak_context(self.interaction(channel), session)
            await self.sandbox.clear(self.guild, self.admin.id)

    async def test_close_confirmation_cannot_close_after_reset(self):
        channel = await self.open()
        welcome = channel.messages[self.session().welcome_id]
        confirm_click = self.interaction(channel, welcome)
        await welcome.control("close").callback(confirm_click)
        confirmation = confirm_click.response.send_message.call_args.kwargs["view"]
        self.addCleanup(confirmation.stop)
        welcome.delete = AsyncMock()
        await welcome.control("reset").callback(self.interaction(channel, welcome))
        stale = self.interaction(channel)
        await confirmation.confirm.callback(stale)
        self.assertIn("stale", stale.followup.send.call_args.args[0])
        self.assertIn(channel.id, self.guild.channels)
        current = channel.messages[self.session().welcome_id]
        confirm_click = self.interaction(channel, current)
        await current.control("close").callback(confirm_click)
        confirmation = confirm_click.response.send_message.call_args.kwargs["view"]
        await confirmation.confirm.callback(self.interaction(channel))
        self.assertNotIn(channel.id, self.guild.channels)
        self.assertIsNone(self.session())

    async def test_recovery_and_safe_cleanup(self):
        channel = await self.open()
        original_topic = channel.topic
        original_id = self.session().welcome_id
        channel.messages.pop(original_id)
        recovered = SignupSandbox(self.tickets, self.signup, SandboxStore())
        await recovered.recover()
        self.assertNotEqual(original_id, self.session().welcome_id)
        self.assertTrue(channel.messages[self.session().welcome_id].pinned)
        channel.topic = "regular-channel"
        with self.assertRaises(TicketError):
            await recovered.clear(self.guild, self.admin.id)
        self.assertIn(channel.id, self.guild.channels)
        channel.topic = original_topic
        channel.delete_failure = True
        with self.assertRaises(discord.Forbidden):
            await recovered.clear(self.guild, self.admin.id)
        self.assertTrue(self.session().closing)
        channel.delete_failure = False
        await recovered.recover()
        self.assertIsNone(self.session())
        self.assertNotIn(channel.id, self.guild.channels)
