"""Offline component payloads, nested dispatch and requester isolation."""

import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch
import discord
from discord.ext import commands
from discord.http import handle_message_parameters
from player_analytics import CURRENT
from profile_card import ProfileCard, recent
import player_relationships as stats
from test_player_analytics import record, ARCHIVED
from test_player_relationships import fixture
from test_season_standings import board
from pcl_ratings import ROLES

URL = "https://op.gg/lol/summoners/na/Fixture-NA1"


def card(actor=1, n=12, avatar=True, live_origin=None):
    people = {i: NS(id=i, display_name=f"Player {i}") for i in range(1, 11)}
    guild = NS(id=100, get_member=people.get)
    member = people[7]
    member.guild = guild
    if avatar:
        member.display_avatar = NS(url="https://cdn.discordapp.com/embed/avatars/1.png")
    p = dict(
        rating=2268,
        wins=25,
        losses=24,
        season_rating_change=-30,
        streak=2,
        role_ratings=dict(zip(ROLES, [2105, 2000, 2430, 1897, 2005])),
        primary_role="Mid",
        secondary_role="Top",
        avoided_role="Jungle",
    )
    rows = [record(i, "red" if i % 3 else "blue", ARCHIVED if i < 4 else CURRENT) for i in range(n, 0, -1)]
    view = ProfileCard(
        actor,
        member,
        player=p,
        records=rows,
        rank_icon=lambda _: "<:emerald:123456789012345679>",
        role_icon=lambda key: f"<:{key}:123456789012345671>",
        lookup=Mock(return_value=URL),
        url=URL,
        live_origin=live_origin,
        honours="Season 1 — 👑 The Champion · 2,450 MMR",
        mayram=dict(rating=1000, wins=0, losses=0, streak=0),
    )
    view.render()
    return view


def text(view):
    return "\n".join(x.content for x in view.walk_children() if isinstance(x, discord.ui.TextDisplay))


def control(view, label):
    return next(
        x
        for x in view.walk_children()
        if getattr(x, "placeholder", None) == label or getattr(x, "label", None) == label
    )


def click(uid=1, values=None):
    return NS(
        id=99,
        user=NS(id=uid),
        message=NS(id=77),
        response=AsyncMock(),
        edit_original_response=AsyncMock(),
        data={"values": values or []},
        extras={},
    )


async def choose(view, label, choice=None):
    item = control(view, label)
    i = click(view.state.actor_id)
    if choice:
        i.data["values"] = [next(o.value for o in item.options if o.label.startswith(choice))]
        item._refresh_state(i, i.data)
    await item.callback(i)
    i.response.defer.assert_awaited_once()
    i.edit_original_response.assert_awaited_once()
    assert "embed" not in i.edit_original_response.await_args.kwargs


NAV = "Explore player statistics"


class Cards(unittest.IsolatedAsyncioTestCase):
    async def test_twitch_links_survive_profile_navigation_only_for_self(self):
        origin = "https://example.org"

        def links(view):
            return [item.url for item in view.walk_children()
                    if isinstance(item, discord.ui.Button) and item.url and item.url.startswith(origin)]

        self.assertEqual(links(card(actor=7)), [])
        self.assertEqual(links(card(actor=1, live_origin=origin)), [])
        own = card(actor=7, live_origin=origin)
        expected = [origin + "/#profile", origin + "/live"]
        self.assertEqual(links(own), expected)
        for tab in ("Role Statistics", "Match History", "Overview"):
            own.switch(tab)
            own.render()
            self.assertEqual(links(own), expected)
            self.assertLessEqual(own.total_children_count, 40)

    def setUp(self):
        self.boards = self.enterContext(
            patch("seasonal_title_discord.boards", AsyncMock(return_value=[board(i) for i in range(42)]))
        )

        def report(uid, season, role, *args, **kwargs):
            return stats.Report(
                set(range(1, 11)), [ARCHIVED], stats.summarize(fixture(), uid, season, role), None
            )

        self.reader = self.enterContext(patch("relationship_discord.load_report", side_effect=report))

    def validate(self, v):
        self.assertIsInstance(v, discord.ui.LayoutView)
        wire = v.to_components()
        self.assertEqual([c["type"] for c in wire], [17])
        self.assertLessEqual(len(list(v.walk_children())), 40)
        self.assertLessEqual(len(text(v).encode("utf-16-le")) // 2, 4000)
        for x in v.walk_children():
            if isinstance(x, (discord.ui.Select, discord.ui.Button)):
                self.assertIsInstance(x.parent, discord.ui.ActionRow)
                self.assertIsInstance(x.parent.parent, discord.ui.Container)
                self.assertIs(x.view, v)
            if isinstance(x, discord.ui.Select):
                self.assertTrue(1 <= len(x.options) <= 25)
        with handle_message_parameters(view=v, allowed_mentions=discord.AllowedMentions.none()) as params:
            self.assertTrue(params.payload["flags"] & 32768)
            self.assertNotIn("embeds", params.payload)
            self.assertEqual(params.payload["allowed_mentions"]["parse"], [])

    async def test_overview_and_empty(self):
        v = card()
        self.validate(v)
        self.assertEqual(len(control(v, NAV).options), 5)
        self.assertTrue(any(isinstance(x, discord.ui.Thumbnail) for x in v.walk_children()))
        for val in [
            "49 games",
            "25W / 24L",
            "2,268",
            "<:Mid:",
            "<:emerald:",
            "Season 1",
            "−30",
            "0 GP",
            "[League of Graphs]",
        ]:
            self.assertIn(val, text(v))
        self.assertEqual(text(v).count("🟢") + text(v).count("🔴"), 10)
        v = card(n=0, avatar=False)
        v.honours = v.url = ""
        v.state.player.update(wins=0, losses=0)
        v.render()
        self.validate(v)
        self.assertIn("No completed", text(v))
        self.assertNotIn("OP.GG", text(v))
        self.assertNotIn("Champion", text(v))
        self.assertFalse(any(isinstance(x, discord.ui.Thumbnail) for x in v.walk_children()))
        self.assertIn("🔴 🟢", recent([record(2, "red"), record(1)]))

    async def test_every_destination_and_filters(self):
        v = card(n=1000)
        for tab in v.state.tabs[1:]:
            await choose(v, NAV, tab)
            self.validate(v)
            self.assertEqual(v.state.tab, tab)
            self.assertEqual([o.label for o in control(v, NAV).options if o.default], [tab])
            if tab == "Role Statistics":
                await choose(v, "Filter by season", "Season 4")
                self.assertIn("3 GP", text(v))
            if tab == "Match History":
                await choose(v, "Filter by season", "All Time")
                self.assertIn("#1000", text(v))
                await choose(v, "Next")
                self.assertIn("#995", text(v))
                await choose(v, "Filter by assigned role", "ADC")
                await choose(v, "Match details", "#1000")
                self.assertIn("Team base change", text(v))
                self.assertIn("Blue team", text(v))
                self.validate(v)
                await choose(v, "Back to matches")
                await choose(v, "Filter by season", "Season 4")
                self.assertIn("#3", text(v))
            if tab == "Synergy & Rivals":
                for name in [
                    "Best Teammates",
                    "Worst Synergy",
                    "Rivals",
                    "Dominated Opponents",
                    "Frequent Opponents",
                ]:
                    await choose(v, "Relationship statistics", name)
                    self.validate(v)
                await choose(v, "Selected player's assigned role", "ADC")
                self.assertEqual(v.state.role, "ADC")
            if tab == "Seasonal Titles":
                self.assertIn("246 finalized", text(v))
                await choose(v, "Next")
                await choose(v, "Select season", "Older")
                self.validate(v)
        v.lookup.return_value = None
        await choose(v, NAV, "Overview")
        self.assertNotIn(URL, text(v))

    async def test_dispatch_via_real_nested_registry(self):
        v = card()
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        self.addCleanup(v.stop)
        for tab in ["Role Statistics", "Match History", "Synergy & Rivals", "Seasonal Titles", "Overview"]:
            bot._connection.store_view(v, 77)
            select = control(v, NAV)
            i = click(values=[tab])
            i.data["custom_id"] = select.custom_id
            bot._connection._view_store.dispatch_view(select.type.value, select.custom_id, i)
            for _ in range(100):
                if i.edit_original_response.await_count:
                    break
                await asyncio.sleep(0.005)
            i.edit_original_response.assert_awaited_once()
            self.assertEqual(v.state.tab, tab)

    async def test_owner_stale_timeout_and_isolation(self):
        a, b = card(), card(2)
        old = control(a, NAV)
        i = click(2)
        await old.callback(i)
        i.response.send_message.assert_awaited_once()
        await asyncio.gather(choose(a, NAV, "Role Statistics"), choose(b, NAV, "Match History"))
        self.assertEqual((a.state.tab, b.state.tab), ("Role Statistics", "Match History"))
        stale = click()
        await old.callback(stale)
        stale.response.send_message.assert_awaited_once()
        a.message = AsyncMock()
        await a.on_timeout()
        expired = click()
        await control(a, NAV).callback(expired)
        expired.response.send_message.assert_awaited_once()
        self.assertTrue(all(x.disabled for x in a.walk_children() if isinstance(x, discord.ui.Select)))
        self.assertFalse(control(b, NAV).disabled)

    async def test_escape_and_private_handoff(self):
        v = card()
        v.state.member.display_name = "@everyone <@123> [link](https://evil.test) **x**" * 5
        v.switch("Match History")
        self.assertIsNone(v.render())
        self.validate(v)
        for val in ["**x**", "<@123>", "https://evil", "@everyone"]:
            self.assertNotIn(val, text(v))
        v.switch("Synergy & Rivals")
        self.assertIsNone(await v.relationships())
        self.validate(v)

    async def test_shortcut_loads_history_once_and_rechecks_links(self):
        v = card()
        v.load_records = history = Mock(return_value=[record(1)])
        v.load_mayram = mayram = Mock(return_value=v.mayram)
        v.switch("Synergy & Rivals")
        await v.relationships()
        await choose(v, "Relationship statistics", "Rivals")
        history.assert_not_called()
        await choose(v, NAV, "Match History")
        self.assertIn("#1 ", text(v))
        mayram.assert_not_called()
        v.lookup.return_value = None
        await choose(v, NAV, "Overview")
        await choose(v, NAV, "Role Statistics")
        history.assert_called_once()
        mayram.assert_called_once()
        self.assertNotIn("OP.GG", text(v))
        self.assertIn("1 GP", text(v))

    async def test_historical_title_only_and_archive_paging(self):
        v = ProfileCard(1, card().state.member)
        v.switch("Seasonal Titles")
        await v.refresh()
        self.validate(v)
        self.assertIn("246 finalized", text(v))
        await choose(v, "Next")
        self.assertIn("Page 2", text(v))
        v = card()
        v.state.archives = [(f"Winter {i}", "2026") for i in range(55)]
        await choose(v, NAV, "Role Statistics")
        await choose(v, "Filter by season", "Older")
        self.validate(v)
        await choose(v, "Filter by season", "Winter 22")
        self.assertIn("Winter 22", text(v))
        self.assertIn("No games", text(v))
