import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
import discord
import staff_dashboard as sd
from staff_dashboard_views import Denied


def fixture():
    role = Mock(spec=discord.Role, id=10)
    role.name = "Moderator"
    role.permissions.administrator = False
    everyone = Mock(spec=discord.Role, id=1)
    everyone.name = "@everyone"
    everyone.permissions.administrator = False
    member = NS(id=6, guild_permissions=NS(administrator=False))
    guild = NS(id=1, me=NS(id=2), roles=[everyone, role], default_role=everyone,
               fetch_member=AsyncMock(return_value=member), chunked=False)
    channel = Mock(spec=discord.TextChannel, guild=guild, id=8, overwrites={})
    channel.permissions_for.side_effect = lambda x: discord.Permissions.all() if x != everyone else discord.Permissions.none()
    guild.fetch_channel = AsyncMock(return_value=channel)
    app = NS(STAFF_ROLE_NAMES=["Moderator"], is_admin_member=Mock(return_value=True),
             membership_guild_id=lambda: 1, VERIFIED_ROLE_NAME="Verified")
    return sd.Service(NS(user=guild.me), app), guild, channel


class Foundation(unittest.IsolatedAsyncioTestCase):
    async def test_private_and_public(self):
        s, g, ch = fixture()
        self.assertIs(sd.validate(s.app, g, ch), ch)
        ch.permissions_for.side_effect = lambda _: discord.Permissions.all()
        with self.assertRaises(Denied):
            sd.validate(s.app, g, ch)

    async def test_missing_management_permission(self):
        s, g, ch = fixture()
        original = ch.permissions_for.side_effect
        def permissions(target):
            result = original(target)
            if target == g.me:
                result.manage_messages = False
            return result
        ch.permissions_for.side_effect = permissions
        with self.assertRaises(Denied):
            sd.validate(s.app, g, ch)

    async def test_member_override(self):
        s, g, ch = fixture()
        ch.overwrites = {Mock(id=7): discord.PermissionOverwrite(view_channel=True)}
        with self.assertRaises(Denied):
            sd.validate(s.app, g, ch)

    async def test_roles_and_server(self):
        s, g, ch = fixture()
        await s.authorize(g, 6)
        with self.assertRaises(Denied):
            await s.authorize(g, 6, True)
        s.app.is_admin_member.return_value = False
        with self.assertRaises(Denied):
            await s.authorize(g, 6)
        with self.assertRaises(Denied):
            await s.authorize(NS(id=3), 6)

    async def test_view_limits(self):
        s, g, ch = fixture()
        self.assertTrue(s.view.is_persistent())
        self.assertEqual(len(set(x.custom_id for x in s.view.children)), 14)
        self.assertLessEqual(len(s.view.to_components()), 5)

    async def test_unrelated_message(self):
        s, g, ch = fixture()
        ch.fetch_message.return_value = NS(id=99, author=g.me, content="other")
        with self.assertRaises(Denied):
            await s.owned(ch, 99)

class Games(unittest.TestCase):
    def test_stale_queue_match_and_swap(self):
        from staff_dashboard_queue import snapshot, check
        a = NS(queue_message_id=4, queue_channel_id=8, active_queue_type="open",
               player_queue={1: {}, 2: {}}, waitlist_queue={}, queue_locked=False,
               ready_check={"id": "first"}, queue_expire_at=None, last_teams_message_id=9,
               last_teams_channel_id=3, queue_test_mode=False, captain_draft=None,
               last_blue_team=[dict(discord_id=1, assigned_role="Top")], last_red_team=[])
        before = snapshot(a)
        check(a, before)
        for key, value in (("queue_message_id", 5), ("ready_check", {"id": "second"}),
                           ("waitlist_queue", {4: {}}), ("queue_locked", True),
                           ("last_teams_message_id", 10), ("player_queue", {2: {}, 1: {}})):
            with self.subTest(key=key), patch.object(a, key, value), self.assertRaises(Denied):
                check(a, before)
        a.last_blue_team[0]["assigned_role"] = "Mid"
        with self.assertRaises(Denied):
            check(a, before)

class TicketDashboard(unittest.IsolatedAsyncioTestCase):
    async def test_filter_values_are_bound(self):
        import staff_dashboard_tickets as t
        with patch.object(t.store, "rows") as rows:
            t.listing(1, "Returning", "Newest", 789, None, 0)
            sql, *args = rows.call_args.args
            self.assertNotIn("789", sql)
            self.assertEqual(args, [1, 789, 0])
            with self.assertRaises(KeyError):
                t.listing(1, "unsupported", "Newest", None, None, 0)

    async def test_moderator_requires_support(self):
        import staff_dashboard_tickets as t
        s, g, _ = fixture()
        s.app.native_tickets = NS(config=NS(guild_id=1), is_staff=lambda actor: False)
        with self.assertRaises(Denied):
            await t.tickets(NS(app=s.app, guild=g, guard=AsyncMock()), Mock())

class StaffLeaderboard(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import staff_dashboard_analytics as analytics
        from pcl_ratings import rank_for_rating
        from staff_dashboard_views import Page
        from test_staff_dashboard_lifecycle import interaction

        service, guild, _ = fixture()
        service.authorize = AsyncMock()
        service.routes = {}
        service.app.season_standings_board = None
        service.app.rank_for_rating = rank_for_rating
        service.app.rank_emoji = lambda rank: f":{rank.split()[0].lower()}:"
        self.query = service.app.get_leaderboard_page = Mock()
        self.scope = self.enterContext(patch.object(analytics.seasonal, "scope", return_value=(1,)))
        self.click = interaction()
        with (patch.object(analytics.store, "config", return_value={"preferences": {}}),
              patch.object(analytics.store, "summary", return_value={}),
              patch.object(analytics.store, "rows", side_effect=[
                  [dict(players=0, samples=0, frequent=None)], [dict(total=0)]])):
            await analytics.statistics(Page(service, guild, 6, "Statistics"), self.click)

    async def press(self, label):
        response = self.click.edit_original_response
        view = response.await_args.kwargs["view"]
        response.reset_mock()
        await next(b for b in view.walk_children() if getattr(b, "label", None) == label).callback(self.click)
        return str(response.await_args.kwargs["view"].to_components())

    async def test_current_rating_overrides_stored_rank_at_thresholds(self):
        cases = [(2800, "Master"), (2799, "Diamond I"), (2400, "Diamond IV"),
                 (2399, "Emerald I"), (2000, "Emerald IV"), (1999, "Platinum I")]
        self.query.return_value = [(f"Player {rating}", "Gold III", rating, "Mid", "Top", 7, 3)
                                   for rating, _ in cases]
        text = await self.press("Leaderboard")
        self.assertNotIn("Gold III", text)
        for pos, (rating, rank) in enumerate(cases, 1):
            emoji = f":{rank.split()[0].lower()}:"
            self.assertIn(f"{pos}. Player {rating} · {emoji} {rank} · {rating}", text)

    async def test_page_boundary_and_membership_guard(self):
        rows = [(f"P{i}", "Master", 1000-i, "Top", "Mid", 5, 5) for i in range(11)]
        self.query.side_effect = [rows, rows[10:]]
        self.assertNotIn("P10", await self.press("Leaderboard"))
        self.query.assert_called_once_with(11, 0)
        self.assertIn("11. P10 · :silver: Silver III · 990", await self.press("Next"))
        self.query.assert_called_with(11, 10)
        self.scope.return_value = None
        self.assertIn("Standings paused", await self.press("Previous"))
        self.assertEqual(self.query.call_count, 2)


class Diagnostics(unittest.IsolatedAsyncioTestCase):
    async def test_ranges(self):
        import staff_dashboard_diagnostics as health
        self.assertEqual(health.options("60", "-8", "3")["offset"], -8)
        for args in [(1, 0, 1), (120, 42, 1), (120, 1, 0), ("abc", 0, 2)]:
            with self.assertRaises(Denied):
                health.options(*args)

    async def test_achievements_capability(self):
        import staff_dashboard_diagnostics as health
        s, g, ch = fixture()
        cfg = dict(preferences={}, channel=8, revision=5, enabled=True)
        for present in (False, True):
            page = sd.Page(s, g, 6, "Settings")
            page.guard = AsyncMock(return_value=NS(guild_permissions=NS(administrator=True)))
            if present:
                s.bot.staff_dashboard_achievements = AsyncMock()
            with patch.object(sd.store, "config", return_value=cfg):
                await health.settings(page, AsyncMock())
            self.assertEqual("Achievements" in [b.label for b in page.children], present)
            self.assertLessEqual(len(page.to_components()), 5)
