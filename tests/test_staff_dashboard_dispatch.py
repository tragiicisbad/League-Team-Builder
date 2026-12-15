"""Exercise discord.py's actual dispatch table with the gateway and HTTP offline."""
import asyncio
import itertools
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

import staff_dashboard as sd
from staff_dashboard_views import MODULES, Dashboard, Denied
from test_staff_dashboard_lifecycle import model

IDS = itertools.count(100)


def click(actor=6, value="Diagnostics"):
    return NS(id=next(IDS), user=NS(id=actor), guild=NS(id=1), guild_id=1,
              channel_id=8, message=NS(id=9), data={"values": [value]}, extras={},
              response=NS(defer=AsyncMock(), is_done=lambda: True),
              followup=NS(send=AsyncMock()), edit_original_response=AsyncMock())


class Dispatch(unittest.IsolatedAsyncioTestCase):
    async def start(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        # Production imports bot.py before bot.run creates its event loop.
        await asyncio.to_thread(sd.register, bot, NS(membership_guild_id=lambda: 1))
        s = bot.staff_dashboard
        s.worker = asyncio.Event().wait
        s.authorize, s.open = AsyncMock(), AsyncMock()
        await bot.extra_events["on_ready"][0]()
        self.addCleanup(s.task.cancel)
        self.bot, self.s = bot, s

    async def asyncSetUp(self):
        await self.start()

    async def dispatch(self, actor=6):
        calls = []
        for item in self.s.view.children:
            i = click(actor)
            i.data["custom_id"] = item.custom_id
            self.bot._connection._view_store.dispatch_view(item.type.value, item.custom_id, i)
            calls.append(i)
        await asyncio.sleep(0)
        self.assertEqual(sum(i.response.defer.await_count for i in calls), 14)
        for i in calls:
            i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        return calls

    async def test_import_before_bot_run_and_existing_post(self):
        self.assertIn(self.s.view, self.bot.persistent_views)
        await self.dispatch()
        self.assertEqual([c.args[2] for c in self.s.open.await_args_list], [*MODULES, "Diagnostics"])


    async def test_manual_auto_edits_reconnect_and_fresh_process(self):
        from contextlib import asynccontextmanager

        cfg = dict(channel=8, message=9, enabled=True, revision=1, preferences={}, digest=None)
        payload = dict(id="9", channel_id="8", type=0, content=sd.MARK + "1", attachments=[],
                       author=dict(id="2", username="Bot", discriminator="0", avatar=None, bot=True),
                       embeds=[], components=[], mentions=[], mention_roles=[], pinned=False, tts=False,
                       mention_everyone=False, edited_timestamp=None)

        @asynccontextmanager
        async def exclusive(gid):
            async def save(**changes):
                cfg.update(changes)
            yield cfg, save

        async def edit(channel_id, mid, *, params):
            self.assertEqual((channel_id, mid), (8, 9))
            payload.update(params.payload)
            return payload

        def message():
            return discord.Message(state=self.bot._connection, channel=self.bot.get_partial_messageable(8),
                                   data=payload)

        channel = NS(fetch_message=AsyncMock(side_effect=lambda mid: message()), send=AsyncMock())
        guild = NS(id=1, fetch_channel=AsyncMock(return_value=channel))
        self.s.owned = AsyncMock(side_effect=lambda ch, mid: message())
        with (patch.object(sd.store, "exclusive", exclusive), patch.object(sd, "validate", return_value=channel),
              patch.object(sd, "overview", AsyncMock(side_effect=lambda *_: model(str(next(IDS)), [("Ticket exceptions", 2, "Exceptions")]))),
              patch.object(self.bot.http, "edit_message", side_effect=edit) as edits):
            for kwargs in ({}, {"actor": 6}, {}):
                await self.s.publish(guild, **kwargs)
                self.assertTrue(self.s.controls_current(message(), cfg["digest"]))
                await self.dispatch()
            self.assertEqual(edits.call_count, 3)
            self.assertTrue(message().flags.components_v2)
            self.assertFalse(message().embeds)
            self.assertFalse(message().content)
            payload["components"][0]["components"][1]["accessory"]["disabled"] = True
            self.assertFalse(self.s.controls_current(message(), cfg["digest"]))
            await self.s.publish(guild)
            self.assertTrue(self.s.controls_current(message(), cfg["digest"]))
        channel.send.assert_not_awaited()
        worker = self.s.task
        for event in ("on_connect", "on_ready", "on_resumed", "on_ready"):
            await self.bot.extra_events[event][0]()
            self.assertEqual(len(self.bot.persistent_views), 1)
            self.assertIs(worker, self.s.task)
            await self.dispatch()

        # A new process can dispatch the existing wire IDs without touching Discord.
        await self.start()
        self.assertTrue(self.s.controls_current(message(), cfg["digest"]))
        for item in discord.ui.LayoutView.from_message(message()).walk_children():
            if item.is_dispatchable():
                self.bot._connection._view_store.dispatch_view(item.type.value, item.custom_id, click())
        await asyncio.sleep(0)
        self.assertEqual(self.s.open.await_count, 8)

    async def test_repeated_simultaneous_users(self):
        await asyncio.gather(*(self.dispatch(actor) for actor in (6, 7, 6, 8)))
        self.assertEqual(self.s.open.await_count, 56)
        self.assertEqual(self.s.authorize.await_count, 56)
        self.assertIn("success", self.s.health.last)

    async def test_dropdown_keeps_concurrent_selections_separate(self):
        quick = self.s.view.children[-1]
        for actor, option in enumerate(quick.options, 10):
            i = click(actor, option.value)
            self.bot._connection._view_store.dispatch_view(quick.type.value, quick.custom_id, i)
        await asyncio.sleep(0)
        self.assertEqual([(c.args[0].user.id, c.args[2]) for c in self.s.open.await_args_list],
                         [(n, opt.value) for n, opt in enumerate(quick.options, 10)])

    async def test_ack_before_rejection_and_sanitized_failures(self):
        for stage in ("authorization", "callback", "ack"):
            self.s.authorize.reset_mock(side_effect=True)
            self.s.open.reset_mock(side_effect=True)
            i = click()
            target = {"authorization": self.s.authorize, "callback": self.s.open, "ack": i.response.defer}[stage]
            target.side_effect = Denied("Access denied.") if stage == "authorization" else RuntimeError("SECRET")
            with self.assertLogs("discord.pcl.staffpanel", level="INFO") as logs:
                item = self.s.view.children[0]
                i.data["custom_id"] = item.custom_id
                self.bot._connection._view_store.dispatch_view(item.type.value, item.custom_id, i)
                await asyncio.sleep(0)
                await self.s.health.observe(i)
            i.response.defer.assert_awaited_once()
            self.assertEqual(self.s.health.last["failure"]["event"], stage + "_failed")
            self.assertNotIn("SECRET", str(logs.output) + self.s.health.summary() + str(i.followup.send.await_args))
            if stage == "ack":
                self.s.authorize.assert_not_awaited()
            if stage != "callback":
                self.s.open.assert_not_awaited()

    async def test_delayed_authorization_cannot_hold_up_ack(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def authorize(*args, **kwargs):
            entered.set()
            await release.wait()

        self.s.authorize.side_effect = authorize
        i = click()
        item = self.s.view.children[11]
        i.data["custom_id"] = item.custom_id
        self.bot._connection._view_store.dispatch_view(item.type.value, item.custom_id, i)
        await asyncio.wait_for(entered.wait(), 1)
        i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.s.open.assert_not_awaited()
        release.set()
        await asyncio.sleep(0)
        self.s.open.assert_awaited_once_with(i, i.guild, "Refresh")

    async def test_missing_callback_is_observed_without_second_ack(self):
        i = click()
        i.data["custom_id"] = "pcl:staff:v1:Refresh"
        with patch("staff_dashboard_health.asyncio.sleep", AsyncMock()), self.assertLogs("discord.pcl.staffpanel"):
            await self.s.health.observe(i)
        self.assertIn("dispatch_missing", self.s.health.summary())
        i.response.defer.assert_not_awaited()
        self.assertNotIn("success", self.s.health.last)

    async def test_registration_retry_and_expired_private_home(self):
        self.s.view.stop()
        with patch.object(self.bot, "add_view", side_effect=RuntimeError("SECRET")), self.assertLogs("discord.pcl.staffpanel"):
            self.assertFalse(self.s.register_view())
        self.assertIn("registration_failed", self.s.health.summary())
        await self.bot.extra_events["on_resumed"][0]()
        await self.dispatch()
        old = Dashboard(self.s, model("A"), actor=6)
        old.stop()
        i = click()
        with self.assertLogs("discord.pcl.staffpanel"):
            await old.dispatch(i, "Refresh")
        self.assertEqual(self.s.open.await_count, 14)
        self.assertEqual(self.s.health.last["failure"]["event"], "authorization_failed")
