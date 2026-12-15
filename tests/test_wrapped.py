"""Synthetic interaction and rendering checks. No gateway login or production database."""
import asyncio
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands
from discord.http import handle_message_parameters
from PIL import Image

import player_relationships as relationships
import wrapped_discord as wrapped
import wrapped_release as release
from wrapped_graphic import poster
import wrapped_store as store
from wrapped_story import pages, recap, sample

SEASON = store.Season("fixture", "Winter", "2026-12-01", 10, 10, 10, True, 1, 60, 101, True)
UID = 123456789123456789


def interaction(uid=UID):
    return NS(guild_id=42, guild=NS(id=42, me=NS(id=9)), user=NS(id=uid, bot=False,
              display_name="星際 • Aurora", display_avatar=NS(url="https://example.invalid/a.png")),
              response=NS(defer=AsyncMock(), is_done=lambda: True), followup=NS(send=AsyncMock()),
              message=NS(id=101), channel_id=60, data={}, edit_original_response=AsyncMock(),
              is_expired=lambda: False)


def wire(view):
    with handle_message_parameters(view=view) as params:
        assert params.payload["flags"] & 32768
        assert [c["type"] for c in params.payload["components"]] == [17]
        assert view.content_length() <= 4000 and view.total_children_count <= 40
        return params.payload["components"]


def button(view, label):
    return next(c for c in view.walk_children() if getattr(c, "label", None) == label)


def game(n, won=True):
    return relationships.Game(("Winter","stamp"), n, "", "blue" if won else "red",
                               tuple(range(10,20)), ("Mid",)*10)


class Stats(unittest.TestCase):
    def build(self, size, *, wins=None, games=None):
        wins = size if wins is None else wins
        row = (wins,size-wins,[2000]*6,0,"Top","ADC","None",None,None)
        return recap(10, SEASON, row, None, [], [], games if games is not None else
                     [game(n) for n in range(size)], {11: "Fictional", 18: "Second"})

    def test_samples_and_unverified_identity(self):
        self.assertNotIn("best", self.build(4))
        self.assertEqual(self.build(5)["best"], "Mid")
        self.assertFalse(any(label == "Best teammate" for label,*_ in self.build(9)["people"]))
        self.assertTrue(any(label == "Best teammate" for label,*_ in self.build(10)["people"]))
        self.assertTrue(any(label == "Toughest opponent" for label,*_ in
                            self.build(10,wins=0,games=[game(n, False) for n in range(10)])["people"]))
        self.assertEqual(self.build(5,wins=0)["evidence"], 0)
        self.assertIsNone(relationships.decode((1,"","blue","Winter","stamp",list(range(10,20)),
                                                ["Mid"]*10,"mayram",None,None)))

    def test_no_historical_sequence_or_fabricated_titles(self):
        d = self.build(5, games=[])
        self.assertFalse(d["series"] or d["titles"] or d["roles"] or d["people"])
        self.assertNotIn("start", d)
        self.assertNotIn("Peak", str(pages(d)))
        self.assertNotIn("None", str(pages(d)))
        self.assertEqual(len(pages(d)), 7)

    def test_incomplete_timeline_not_interpolated(self):
        d = recap(10, SEASON, (5,0,[1100]*6,30,"Top","ADC","None",5,0), None, [],
                  [("start",[800]*6,None,None,None,None,None)], [], {})
        self.assertFalse(d["series"])
        self.assertEqual(d["start"],800)
        self.assertNotIn("peak",d)


class Stories(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch("database.membership_guild_id", return_value=42))

    async def test_seven_pages_dispatch_on_same_ephemeral_message(self):
        client = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        view = wrapped.Story(interaction(), sample(), [SEASON], 0)
        self.enterContext(patch.object(store, "live"))
        for page in range(7):
            nodes = wire(view)
            self.assertIn(f"{page+1} / 7", str(nodes))
            self.assertNotIn(str(UID), str(nodes))
            if page == 6:
                button(view, "Download My Wrapped")
                break
            client._connection.store_view(view, 101)
            key = button(view, "Next").custom_id
            i = interaction()
            i.data = {"custom_id": key}
            client._connection._view_store.dispatch_view(2, key, i)
            for _ in range(100):
                if i.edit_original_response.await_count:
                    break
                await asyncio.sleep(.001)
            i.response.defer.assert_awaited_once_with(ephemeral=True)
            i.edit_original_response.assert_awaited_once()
            self.assertTrue(view.is_finished())
            view = i.edit_original_response.await_args.kwargs["view"]
        await button(view,"Start").callback(interaction())
        self.assertTrue(view.is_finished())

    async def test_launcher_rejects_foreign_admin_and_never_shows_stats(self):
        i = interaction(777)
        i.user.guild_permissions = NS(administrator=True)
        ctx = NS(author=NS(id=UID),guild=i.guild)
        view = wrapped.Launcher(ctx, "")
        self.assertNotIn("Aurora", str(wire(view)))
        with patch.object(store, "load") as load:
            await button(view,"Open privately").callback(i)
            load.assert_not_called()
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        i.edit_original_response.assert_not_awaited()

    async def test_private_pages_reject_wrong_owner_and_stale_revision(self):
        view = wrapped.Story(interaction(), sample(), [SEASON], 0, 6)
        with patch.object(store,"live", side_effect=store.Unavailable()), patch("wrapped_graphic.poster") as render:
            for i in [interaction(), interaction(777)]:
                for label in ("Previous", "Download My Wrapped", "Seasons"):
                    with self.assertRaises(store.Unavailable):
                        await button(view,label).callback(i)
                i.edit_original_response.assert_not_awaited()
            render.assert_not_called()

    async def test_season_selection_and_ineligible_count(self):
        seasons = [replace(SEASON,sid=str(n)) for n in range(32)]
        i = interaction()
        with patch.object(store,"live"), patch.object(store,"load",return_value=4) as load:
            view = await wrapped.load_story(i,seasons,0)
            self.assertIn("**4**",str(wire(view)))
            await button(view,"Older").callback(i)
            view = i.edit_original_response.await_args.kwargs["view"]
            wire(view)
            await view.run(i,"choose",30)
            load.assert_called_with(42,seasons[30],UID)
            self.assertTrue(view.is_finished())

    async def test_unreleased_and_stale_announcement(self):
        i = interaction()
        with patch.object(store,"list_seasons",return_value=[]):
            self.assertIn("No PCL",str(wire(await wrapped.start(i))))
        with patch.object(store,"list_seasons",return_value=[replace(SEASON,message=900)]):
            with self.assertRaises(store.Unavailable):
                await wrapped.start(i, True)

    async def test_repeat_registration_and_nested_public_dispatch(self):
        for _ in range(2):
            client = commands.Bot(command_prefix="!", intents=discord.Intents.none())
            client.staff_dashboard = NS(routes={})
            wrapped.register(client)
            for name in ("on_ready","on_resumed","on_ready"):
                await client.extra_events[name][-1]()
            self.assertEqual(len(client.persistent_views),1)
            view = release.announcement(42, SEASON)
            self.assertIn(release.BUTTON, str(wire(view)))
            self.assertNotIn("Aurora", str(wire(view)))
            self.assertNotIn(release.BUTTON,str(wire(release.announcement(42,SEASON,False))))
            self.assertFalse(client.get_command("wrapped").ignore_extra)
            self.assertEqual(len(client.get_command("wrappedpublish").checks),2)
            i = interaction()
            with patch.object(wrapped,"start",AsyncMock(return_value=view)) as start:
                client._connection._view_store.dispatch_view(2,release.BUTTON,i)
                await asyncio.sleep(0)
                start.assert_awaited_once_with(i,True)
                i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)

    async def test_synthetic_preview_and_admin_revocation(self):
        i = interaction()
        i.guild.fetch_member = AsyncMock(return_value=NS(id=UID,bot=False,guild_permissions=NS(administrator=False)))
        view = wrapped.Management(i,[SEASON],60)
        self.assertNotIn("Aurora", str(wire(view)))
        with self.assertRaises(store.Unavailable):
            await button(view,"Withdraw").callback(i)
        with patch.object(release,"authorize",AsyncMock()), patch.object(store,"load") as load:
            await button(view,"Synthetic preview").callback(i)
            load.assert_not_called()
            self.assertIn("FICTIONAL PREVIEW",str(wire(i.edit_original_response.await_args.kwargs["view"])))

    async def test_private_concurrent_downloads_and_missing_avatar(self):
        calls = []
        async def deliver(*,file,ephemeral,allowed_mentions):
            self.assertTrue(ephemeral)
            calls.append(file.fp.read())

        async def download(uid):
            i = interaction(uid)
            i.user.display_avatar.with_size = lambda size: NS(with_format=lambda fmt:NS(read=AsyncMock(return_value=b"invalid")))
            i.followup.send.side_effect = deliver
            view = wrapped.Story(i,sample(),[SEASON],0,6)
            await button(view,"Download My Wrapped").callback(i)
        with patch.object(store,"live") as check:
            await asyncio.gather(download(UID), download(777))
            self.assertEqual(check.call_count,4)
        self.assertEqual(calls[0],calls[1])
        for raw in calls:
            self.assertEqual(Image.open(BytesIO(raw)).size,(1080,1920))
        sparse = dict(sample(),series=[],main=None,titles=[],places=None,people=[("private","never share",4,6)])
        raw = await asyncio.to_thread(poster,sparse,"🎮Ξ"*90)
        self.assertEqual(Image.open(BytesIO(raw)).size,(1080,1920))
        self.assertEqual(raw,await asyncio.to_thread(poster,dict(sparse,people=[]),"🎮Ξ"*90))

    async def test_withdrawal_during_render_cancels_delivery(self):
        i = interaction()
        i.user.display_avatar.with_size = lambda size: NS(with_format=lambda fmt:NS(read=AsyncMock(return_value=None)))
        view = wrapped.Story(i, sample(), [SEASON], 0, 6)
        with patch.object(store, "live", side_effect=[None, store.Unavailable()]):
            with self.assertRaises(store.Unavailable):
                await button(view, "Download My Wrapped").callback(i)
        i.followup.send.assert_not_awaited()

    async def test_no_data_when_context_changes_or_session_expires(self):
        view = wrapped.Story(interaction(), sample(), [SEASON], 0)
        for change in ({"guild_id": 43}, {"is_expired": lambda: True}):
            i = interaction()
            vars(i).update(change)
            with patch.object(store, "live") as live, self.assertRaises(store.Unavailable):
                await button(view, "Summary").callback(i)
            live.assert_not_called()
            i.edit_original_response.assert_not_awaited()

    async def test_directory_metadata_and_management_confirmation(self):
        import command_catalog
        client = commands.Bot(command_prefix="!", help_command=None, intents=discord.Intents.none())
        client.staff_dashboard = NS(routes={})
        wrapped.register(client)
        inv = command_catalog.discover(client)
        self.assertFalse(inv.unknown)
        self.assertEqual((inv.count("player"), inv.count("staff")), (1,5))
        self.assertIn("PCL Wrapped", client.staff_dashboard.routes)
        i = interaction()
        for mode, season in (("publish", replace(SEASON, active=False)), ("withdraw", SEASON)):
            view = wrapped.Management(i, [season], 60, mode=mode)
            wire(view)
            with patch.object(release,"authorize",AsyncMock()), patch.object(release,"publish",AsyncMock()) as publish, \
                    patch.object(wrapped,"management",AsyncMock(return_value=view)):
                publish.assert_not_awaited()
                await button(view,"Confirm " + mode).callback(i)
                publish.assert_awaited_once_with(i.guild,season,mode,UID,60)
