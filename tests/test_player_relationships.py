import asyncio
from datetime import datetime
from fractions import Fraction
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

import player_relationships as stats
import relationship_discord as ui
from player_analytics import ALL, CURRENT
from pcl_ratings import ROLES

PAST = ("S1", "2026-08-01 00:00")
IDS = tuple(range(1, 11))
LANES = tuple(ROLES * 2)


def row(mid=1, winner="blue", season=CURRENT, ids=IDS, roles=LANES, mode="open", played="2026-08-05 17:00"):
    return mid, played, winner, *season, ids, roles, mode, None, None


def legacy(team, **fields):
    return json.dumps([dict(discord_id=str(i), name=f"Old{i}", assigned_role=LANES[i - 1], **fields) for i in team])


def fixture(n=10):
    return stats.unique_games([row(i + 1, "red" if i % 3 == 1 else "blue") for i in range(n)])


class RelationshipTests(unittest.TestCase):
    def test_sides_outcomes_and_identity(self):
        for winner in ("red", "blue"):
            games = stats.unique_games([row(winner=winner)])
            for uid in IDS:
                result = stats.summarize(games, uid)
                self.assertEqual((len(result.teammates), len(result.opponents)), (4, 5))
                self.assertNotIn(uid, result.teammates | result.opponents)
                for other, record in (result.teammates | result.opponents).items():
                    self.assertEqual((other <= 5) == (uid <= 5), other in result.teammates)
                    self.assertEqual(record.wins, int((uid <= 5) == (winner == "blue")))

    def test_switch_teams_roles_and_season_reset(self):
        games = stats.unique_games([
            row(1, season=PAST), row(1, "red", ids=(6, 2, 3, 4, 5, 1, 7, 8, 9, 10),
                                      roles=LANES[:5] + ("Bot",) + LANES[6:])])
        result = stats.summarize(games, 1)
        self.assertEqual(result.games, 2)
        self.assertEqual(result.teammates[2].wins, 1)
        self.assertEqual(result.opponents[2].wins, 1)
        self.assertEqual(stats.summarize(games, 1, CURRENT, "ADC").games, 1)
        self.assertEqual(stats.summarize(games, 1, PAST, "Top").games, 1)
        self.assertEqual(stats.summarize(games, 1, CURRENT, "Top").games, 0)
        self.assertEqual(stats.pair_stats(games, 1, 2, False, PAST).record.games, 0)

    def test_direct_opponents_for_every_role_on_both_sides(self):
        games = stats.unique_games([row(roles=tuple("Bot" if x == "ADC" else x for x in LANES))])
        for i, role in enumerate(LANES):
            summary = stats.summarize(games, IDS[i], role=role)
            self.assertEqual(summary.opponents, {IDS[(i+5) % 10]: stats.Record(1, int(i < 5))})
            self.assertEqual(len(summary.teammates), 4)
            self.assertEqual(len(stats.summarize(games, IDS[i]).opponents), 5)

    def test_swaps_seasons_missing_and_ambiguous_lanes(self):
        games = stats.unique_games([
            row(1, season=PAST), row(2, "red", ids=IDS[:5] + (7, 6) + IDS[7:]),
            row(3, roles=LANES[:5] + (None,) + LANES[6:]),
            row(4, roles=LANES[:6] + ("Top",) + LANES[7:])])
        current = stats.summarize(games, 1, CURRENT, "Top")
        self.assertEqual(current.opponents, {7: stats.Record(1, 0)})
        self.assertEqual(current.teammates[2].games, 3)
        self.assertEqual(stats.summarize(games, 1, PAST, "Top").opponents, {6: stats.Record(1, 1)})

    def test_unknown_roles_count_only_unfiltered(self):
        games = stats.unique_games([row(roles=None), row(2, roles=("unknown",) + LANES[1:])])
        self.assertEqual(stats.summarize(games, 1).games, 2)
        self.assertFalse(stats.summarize(games, 1, role="Top").games)
        self.assertFalse(stats.pair_stats(games, 1, 2, True).combinations)

    def test_bad_inputs_and_modes(self):
        for bad in (row(ids=IDS[:-1]), row(ids=IDS[:-1] + (1,)), row(winner="pending"), row(ids=None),
                    row(mode="mayram"), row(mode="test"), row(mode="other"), row(ids=(None,) + IDS[1:]),
                    row(ids=(0,) + IDS[1:]), row(mid=0)):
            self.assertIsNone(stats.decode(bad))
        for mode in ("open", "captains", "emerald", "diamond"):
            self.assertIsNotNone(stats.decode(row(mode=mode)))

    def test_duplicates_conflicts_and_distinct_repeats(self):
        self.assertEqual(len(stats.unique_games([row(), row(), row(2)])), 2)
        self.assertEqual(stats.unique_games([row(), row(winner="red"), row()]), [])

    def test_legacy_requires_ids_and_ignores_renames(self):
        prefix = row(ids=None, roles=None, mode=None)[:8]
        for left in ("invalid", json.dumps(["Top: Old"] * 5), legacy(IDS[:5], queue_type="mayram"),
                     legacy(IDS[:5], mode=[])):
            self.assertFalse(stats.decode((*prefix, left, legacy(IDS[5:]))))
        game = stats.decode((*prefix, legacy(IDS[:5]).replace("Old", "Renamed"), legacy(IDS[5:])))
        self.assertEqual(game.ids, IDS)
        self.assertEqual(stats.summarize([game], 1).teammates[2].wins, 1)

    def test_tournament_evidence_must_be_unique_and_complete(self):
        team = [(uid, lane, f"Player{uid}") for uid, lane in zip(IDS, LANES)]
        evidence = ("blue", datetime(2026, 8, 5, 16, 0), team)
        names = [f"<:role:123> {role}: {name}" for _, role, name in team]
        old = (*row(mode=None, roles=None, ids=None)[:8], json.dumps(names[:5]), json.dumps(names[5:]))
        self.assertEqual(stats.decode(stats.corroborate(old, [evidence])[1]).ids, IDS)
        self.assertIsNone(stats.corroborate(old, [evidence, evidence]))
        self.assertIsNone(stats.corroborate(old, [("red", *evidence[1:])]))
        self.assertIsNone(stats.corroborate(old, [("blue", datetime(2025, 1, 1), team)]))
        self.assertIsNone(stats.corroborate((*old[:-1], "[]"), [evidence]))

    def test_threshold_exact_rates_and_frequency(self):
        board = {3: stats.Record(9, 9), 4: stats.Record(10, 6), 2: stats.Record(20, 12), 1: stats.Record(20, 12)}
        self.assertEqual(stats.ranking(board, "high"), [1, 2, 4])
        self.assertEqual(stats.ranking(board, "frequent"), [1, 2, 4, 3])
        self.assertEqual(board[2].rate, Fraction(3, 5))
        self.assertEqual(ui.percent(5, 16), "31.3%")
        self.assertEqual(stats.highlights(board), (1, 1, None))
        board[4] = stats.Record(2001, 1001)
        board[2] = stats.Record(2000, 1000)
        self.assertEqual(stats.ranking(board, "even")[0], 2)
        self.assertEqual(stats.ranking(board, "low")[0], 2)
        self.assertEqual(stats.ranking(board, "high"), [1, 4, 2])

    def test_symmetric_results_do_not_award_opposite_titles(self):
        self.assertEqual(stats.highlights({1: stats.Record(10, 5)}), (1, None, None))
        self.assertEqual(stats.highlights({1: stats.Record(10, 3)}), (1, None, 1))
        self.assertEqual(stats.highlights({1: stats.Record(1, 0)}), (1, None, None))
        self.assertEqual(stats.highlights({}), (None, None, None))

    def test_ordering_streaks_and_role_combinations(self):
        games = stats.unique_games([row(i, "blue" if win == "W" else "red")
                                   for i, win in enumerate("WWLLLWWWWL", 1)])
        for other, together in ((2, True), (6, False)):
            pair = stats.pair_stats(games[::-1], 1, other, together)
            self.assertEqual((pair.current, pair.longest_wins, pair.longest_losses), (-1, 4, 3))
            self.assertEqual(pair.recent[:3], (False, True, True))
            self.assertEqual(pair.record, stats.Record(10, 6))
            self.assertEqual(pair.first, "2026-08-05")
            self.assertEqual(pair.combinations["Top", LANES[other - 1]].wins, 6)
        self.assertEqual(stats.pair_stats(games, 6, 1, False).current, 1)

    def test_missing_dates_or_cross_season_tie_omit_ordered_fields(self):
        for bad in (row(2, played=None), row(2, season=PAST)):
            pair = stats.pair_stats(stats.unique_games([row(), bad]), 1, 2, True)
            self.assertEqual(pair.record.games, 2)
            self.assertFalse(pair.recent)
            self.assertIsNone(pair.first)

    def test_empty_self_and_low_samples(self):
        self.assertEqual(stats.summarize([], 1).games, 0)
        with self.assertRaises(ValueError):
            stats.pair_stats([], 1, 1, False)
        pair = stats.pair_stats(fixture(9), 1, 2, True)
        self.assertIn("Requires 10", str(ui.pair_embed(pair, "A", "B", True, [], "All").to_dict()))
        pair = stats.pair_stats(fixture(), 1, 2, True)
        self.assertIn("Top + Jungle", str(ui.pair_embed(pair, "A", "B", True, [], "All").to_dict()))

    def test_large_record_set(self):
        summary = stats.summarize(fixture(10000), 1)
        self.assertEqual(sum(x.games for x in summary.teammates.values()), 40000)
        self.assertEqual(sum(x.games for x in summary.opponents.values()), 50000)


class RelationshipInteractions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = NS(id=42, fetch_member=AsyncMock(side_effect=discord.NotFound(NS(status=404, reason="Gone"),
                                                                                  {"code": 10007})))
        self.members = {n: NS(id=n, display_name=f"Member{n}", guild=self.guild) for n in range(1, 25)}
        self.guild.get_member = self.members.get
        self.games = fixture()
        self.registered = set(self.members)
        self.urls = {}
        self.archives = [PAST]
        self.reader = self.enterContext(patch.object(ui, "load_report", side_effect=self.report))
        self.links = self.enterContext(patch.object(ui, "approved_profile_urls", side_effect=lambda ids: self.urls))
        self.bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        ui.register_relationships(self.bot)
        self.ctx = NS(guild=self.guild, author=self.members[1], send=AsyncMock())

    def report(self, uid, season, role, other, together, *, guild_id):
        self.assertEqual(guild_id, self.guild.id)
        return stats.Report(self.registered, self.archives, stats.summarize(self.games, uid, season, role),
                            stats.pair_stats(self.games, uid, other, together, season, role) if other else None)

    def click(self, actor=1):
        return NS(user=NS(id=actor), response=AsyncMock(), edit_original_response=AsyncMock())

    def view(self):
        view = ui.PlayerView(1, self.members[1], overview=discord.Embed(title="Profile", description="old link"))
        self.addCleanup(view.stop)
        view.render()
        return view

    def button(self, view, label):
        return next(child for child in view.children if getattr(child, "label", None) == label)

    async def choose(self, view, placeholder, label):
        menu = next(child for child in view.walk_children() if getattr(child, "placeholder", None) == placeholder)
        option = next(o for o in menu.options if o.label.startswith(label))
        menu._refresh_state(NS(), {"values": [option.value]})
        click = self.click()
        await menu.callback(click)
        if isinstance(view, discord.ui.LayoutView):
            return view.to_components()
        return click.edit_original_response.await_args.kwargs["embed"]

    async def command(self, key, *targets):
        await self.bot.get_command(key).callback(self.ctx, *targets)
        message = self.ctx.send.await_args
        self.assertFalse(message.kwargs["allowed_mentions"].users)
        if view := message.kwargs.get("view"):
            self.addCleanup(view.stop)
        return message

    async def test_four_tabs_owner_stale_and_expiry(self):
        view = self.view()
        self.assertEqual([c.label for c in view.children], list(view.tabs))
        button = self.button(view, ui.TAB)
        stranger = self.click(2)
        await button.callback(stranger)
        stranger.response.send_message.assert_awaited_once()
        self.reader.assert_not_called()
        a, b = self.click(), self.click()
        await asyncio.gather(button.callback(a), button.callback(b))
        a.response.defer.assert_awaited_once()
        b.response.send_message.assert_awaited_once()
        self.assertIn("Partner in Crime", str(a.edit_original_response.await_args.kwargs["embed"].to_dict()))
        view.message = AsyncMock()
        await view.on_timeout()
        expired = self.click()
        await self.button(view, "Overview").callback(expired)
        expired.response.send_message.assert_awaited_once()
        self.assertTrue(all(c.disabled for c in view.children))

    async def test_profile_lane_rival_and_frequency_follow_direct_opponents(self):
        self.games = fixture(11) + stats.unique_games([
            row(i, "red", ids=IDS[:5] + (11,) + IDS[6:]) for i in range(12, 22)])
        view = self.view()
        await self.button(view, ui.TAB).callback(self.click())
        embed = await self.choose(view, "Selected player's assigned role", "Top")
        fields = {f.name: f.value for f in embed.fields}
        self.assertIn("Member11", fields["⚔️ Lane Rival · Top"])
        self.assertIn("Member6", fields["🔁 Most Frequent Lane Opponent"])
        for board in ("Rivals", "Frequent Opponents"):
            listing = await self.choose(view, "Relationship statistics", board)
            self.assertEqual(len(listing.fields), 2)
            self.assertNotIn("Member7", str(listing.fields))
        self.games = fixture(3)
        small = await self.choose(view, "Relationship statistics", "Overview")
        rival = next(f for f in small.fields if "Lane Rival" in f.name)
        self.assertIn("3/10", rival.value)
        self.registered.remove(6)
        hidden = await self.choose(view, "Selected player's assigned role", "Top")
        self.assertIn("No visible Top vs Top", hidden.description)
        self.assertNotIn("Lane Rival", str(hidden.fields))
        all_roles = await self.choose(view, "Selected player's assigned role", "All Roles")
        self.assertNotIn("Lane Rival", str(all_roles.fields))
        self.assertIn("Most Frequent Opponent", str(all_roles.fields))

    async def test_pagination_filters_and_many_archives(self):
        self.games += stats.unique_games([row(n, ids=tuple(range(1, 6)) + tuple(range(11, 16))) for n in range(11, 21)])
        self.archives = [(f"Past {n}", "2025-01-01 11:00") for n in range(60)]
        view = self.view()
        await self.button(view, ui.TAB).callback(self.click())
        embed = await self.choose(view, "Relationship statistics", "Rivals")
        self.assertEqual(len(embed.fields), 6)
        self.assertIn("10 qualifying", embed.footer.text)
        self.assertLessEqual(len(view.to_components()), 5)
        next_click = self.click()
        await self.button(view, "Next").callback(next_click)
        self.assertIn("Page 2/2", next_click.edit_original_response.await_args.kwargs["embed"].footer.text)
        await self.choose(view, "Selected player's assigned role", "Jungle")
        self.assertEqual((view.role, view.page), ("Jungle", 0))
        await self.choose(view, "Season", "Older seasons")
        await self.choose(view, "Season", "Past 35")
        self.assertEqual(view.season, self.archives[35])
        await self.choose(view, "Season", "Current Season")
        self.assertEqual(view.season, CURRENT)
        for board in ui.BOARDS:
            await self.choose(view, "Relationship statistics", board)
            self.assertEqual(view.board, board)

    async def test_approved_pair_links_refresh_and_preserve_profile_links(self):
        url = "https://op.gg/lol/summoners/na/Player-NA1"
        self.urls = {1: url}
        view = self.view()
        await self.button(view, ui.TAB).callback(self.click())
        back = self.click()
        await self.button(view, "Overview").callback(back)
        description = back.edit_original_response.await_args.kwargs["embed"].description
        self.assertIn(url, description)
        self.assertIn("League of Graphs", description)
        result = await self.command("duo", "<@2>")
        self.assertIn(url, str(result.kwargs["view"].to_components()))
        self.urls.clear()
        embed = await self.choose(result.kwargs["view"], "Season", "Current Season")
        self.assertNotIn("op.gg", str(embed))
        self.assertEqual(self.links.call_count, 3)

    async def test_departure_registration_and_return_no_name_matching(self):
        self.members.pop(2)
        self.registered.remove(3)
        message = await self.command("synergy")
        shown = str(message.kwargs["view"].to_components())
        self.assertNotIn("Member2", shown)
        self.assertNotIn("Member3", shown)
        self.assertIn("Unavailable players hidden", shown)
        self.members[2] = NS(id=2, display_name="NewName", guild=self.guild)
        await message.kwargs["view"].relationships()
        self.assertIn("NewName", str(message.kwargs["view"].to_components()))
        result = await self.command("duo", "<@3>")
        self.assertIn("registration", str(result.kwargs["view"].to_components()))
        self.links.assert_not_called()

    async def test_safe_names_and_command_variants(self):
        self.members[2].display_name = "@everyone <@99> **x** ](https://evil.org)"
        for key in ("synergy", "rivals"):
            for args in ((), ("<@2>",)):
                message = await self.command(key, *args)
                text = str(message.kwargs["view"].to_components())
                for unsafe in ("@everyone", "<@99>", "https://evil", "**x**"):
                    self.assertNotIn(unsafe, text)
        for key, second in (("duo", 2), ("versus", 6)):
            for args in ((f"<@{second}>",), ("<@1>", f"<@!{second}>")):
                message = await self.command(key, *args)
                self.assertIn("10", str(message.kwargs["view"].to_components()))
                self.assertIn("All Time", str(message.kwargs["view"].to_components()))
                self.assertEqual(self.reader.call_args.args[3:], (second, key == "duo"))

    async def test_invalid_commands_and_deleted_member(self):
        for args in ((), ("<@1>",), ("1", "1"), ("ambiguous",), ("999",), ("1", "2", "3")):
            result = await self.command("versus", *args)
            self.assertTrue(result.args[0])
        self.reader.assert_not_called()
        result = await self.command("versus", "6")
        self.members.pop(6)
        await result.kwargs["view"].relationships()
        self.assertIn("Player unavailable",str(result.kwargs["view"].to_components()))

    async def test_failure_does_not_leak_and_profile_can_navigate_back(self):
        self.reader.side_effect = RuntimeError("SECRET")
        view = self.view()
        click = self.click()
        await self.button(view, ui.TAB).callback(click)
        embed = click.edit_original_response.await_args.kwargs["embed"]
        self.assertNotIn("SECRET", str(embed.to_dict()))
        self.assertIn("unavailable", embed.title)
        self.assertFalse(self.button(view, "Overview").disabled)
