"""No production credentials or live Discord connections."""
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import role_sync as sync


class RoleSync(IsolatedAsyncioTestCase):
    def setUp(self):
        self.v, self.m, self.extra = NS(name="Verified"), NS(name="Missing OP.GG", id=7), NS(name="Other")
        self.pair = self.v, self.m
        self.state = sync.Evidence(True, True, 4, None, False, False, None, False, 9, 3, True, 7, True)
        self.guild = NS(id=1, owner_id=8, me=NS(top_role=9), roles=list(self.pair))
        perms = NS(administrator=False, manage_roles=False, manage_guild=False,
                   moderate_members=False, ban_members=False, kick_members=False)
        self.member = NS(id=2, guild=self.guild, bot=False, guild_permissions=perms,
                         roles=[self.extra], joined_at=2, top_role=1, pending=False,
                         is_timed_out=lambda: False, add_roles=AsyncMock(), remove_roles=AsyncMock())
        self.guild.fetch_member = AsyncMock(return_value=self.member)
        self.tickets = NS(config=NS(guild_id=1), is_staff=lambda m: False,
                          store=NS(guard=lambda gid: nullcontext()))
        self.app = NS(native_tickets=self.tickets, in_active_game=lambda uid: False, queue_snapshot_restored=True)

    def ops(self, **changes):
        return sync.plan_for(self.app, self.member, replace(self.state, **changes), self.pair)[0]

    def test_explicit_current_approval_only(self):
        self.assertEqual(self.ops(), ("add",))
        for change in [dict(created=1), dict(present=False), dict(checked=1),
                       dict(registered=False), dict(retired=True), dict(submission="rejected"),
                       dict(verified=False), dict(review="unknown"), dict(review="hold")]:
            self.assertEqual(self.ops(**change), ())
        self.assertEqual(self.ops(review="approved", submission="rejected"), ("add",))

    def test_pending_and_legacy_approval_keep_access(self):
        self.member.roles.extend(self.pair)
        for status in ("pending", "approved", "linked"):
            self.assertEqual(self.ops(submission=status, verified=False), ("clear",))
        self.assertEqual(self.ops(verified=False, ticket=None), ("clear",))
        self.assertEqual(self.ops(finished=False), ())
        self.assertEqual(self.ops(marker_id=6), ())

    def test_removals(self):
        self.member.roles.append(self.v)
        for change in [dict(retired=True), dict(review="pending"), dict(review="hold"),
                       dict(review="declined"), dict(restricted=True), dict(registered=False),
                       dict(submission="rejected"), dict(verified=False)]:
            self.assertEqual(self.ops(**change), ("remove",))
        self.assertEqual(self.ops(), ())

    def test_staff_and_game_protection(self):
        self.member.roles.append(NS(name="Moderator"))
        self.assertEqual(self.ops(), ())
        self.member.roles.pop()
        self.app.in_active_game = lambda uid: True
        self.assertEqual(self.ops(), ())
        self.app.in_active_game = lambda uid: False
        self.member.guild_permissions.manage_roles = True
        self.assertEqual(self.ops(), ())

    def test_target_never_falls_back_to_bulk(self):
        self.assertEqual(sync.parse("<@!12>"), ("preview", 12))
        self.assertEqual(sync.parse("apply <@12>"), ("apply", 12))
        self.assertEqual(sync.parse("apply"), ("apply", None))
        for bad in ("apply @everyone", "apply <@2> <@3>", "apply -1", "apply typo", "apply 0"):
            with self.assertRaises(ValueError):
                sync.parse(bad)

    async def run_one(self, state):
        with patch.object(sync, "evidence", return_value={2: state}):
            expected = sync.decision(self.member, self.state, *self.pair)
            return await sync.apply_one(self.app, self.guild, 3, 2, expected, self.pair)

    async def test_approval_changed(self):
        self.assertEqual(await self.run_one(replace(self.state, retired=True)), "changed, skipped")
        self.member.add_roles.assert_not_awaited()

    async def test_partial_failure_preserves_marker(self):
        self.state = replace(self.state, retired=True)
        self.member.roles.extend(self.pair)
        self.assertEqual(await self.run_one(self.state), "verify manually")
        self.member.remove_roles.assert_awaited_once()
        self.assertIs(self.member.remove_roles.await_args.args[0], self.v)

    async def test_restore_only_verified_with_audit_reason(self):
        self.member.add_roles.side_effect = lambda r, **kw: self.member.roles.append(r)
        self.assertEqual(await self.run_one(self.state), "applied")
        self.assertEqual(self.member.roles, [self.extra, self.v])
        self.assertIn("by 3", self.member.add_roles.await_args.kwargs["reason"])

    async def test_previews_scoped_expire_and_are_consumed(self):
        import discord
        from discord.ext import commands
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        sync.register(bot, self.app)
        command = bot.get_command("syncroles")
        self.assertEqual(len(command.checks), 2)
        actor = NS(id=3, guild_permissions=NS(administrator=True))
        ctx = NS(guild=self.guild, author=actor, send=AsyncMock(), channel=NS(id=4))
        self.guild.fetch_roles = AsyncMock(return_value=list(self.pair))
        self.guild.fetch_member.side_effect = {2: self.member, 3: actor}.__getitem__
        with (patch.object(sync, "membership_guild_id", return_value=1),
              patch.object(sync, "roles", return_value=self.pair),
              patch.object(sync, "evidence", return_value={2:self.state}),
              patch.object(sync, "report", AsyncMock()),
              patch.object(sync, "time", Mock()) as clock,
              patch.object(sync, "apply_one", AsyncMock()) as write):
            clock.monotonic.return_value = 1
            run = command.callback
            await run(ctx, request="<@2>")
            await run(ctx, request="apply")
            await run(ctx, request="preview 2")
            clock.monotonic.return_value = 302
            await run(ctx, request="apply 2")
            await run(ctx, request="preview 2")
            ctx.channel.id = 5
            await run(ctx, request="apply 2")
            write.assert_not_awaited()
            await run(ctx, request="preview 2")
            await run(ctx, request="apply 2")
            await run(ctx, request="apply 2")
            write.assert_awaited_once()

    def cutoff(self):
        return replace(self.state, retired=True, review="pending", recovery_cycle="first", joined=2)

    def test_cutoff_protection_and_membership(self):
        self.state = self.cutoff()
        self.assertEqual(self.ops(), ("restore",))
        for change in (dict(registered=False), dict(review="declined"), dict(review="hold"),
                       dict(submission="rejected"), dict(submission="pending"), dict(restricted=True),
                       dict(present=False), dict(joined=1), dict(finished=False), dict(recovery_cycle=None)):
            self.assertEqual(self.ops(**change), ())
        self.member.roles.append(self.v)
        self.assertEqual(self.ops(), ("resolve",))
        self.app.in_active_game = lambda uid: True
        self.assertEqual(self.ops(), ())

    async def test_recovery_failure_never_finishes_review(self):
        state = self.cutoff()
        expected = sync.decision(self.member, state, *self.pair)
        with (patch.object(sync, "evidence", return_value={2:state}),
              patch.object(sync, "complete_recovery", return_value=False) as finish):
            async def run(cycle):
                return await sync.apply_one(self.app, self.guild, 3, 2, expected, self.pair, cycle)
            self.assertEqual(await run("stale"), "changed, skipped")
            self.member.add_roles.assert_not_awaited()
            self.assertIn("unconfirmed", await run("first"))
            finish.assert_not_called()
            self.member.add_roles.side_effect = lambda r, **kw: self.member.roles.append(r)
            self.member.remove_roles.side_effect = lambda r, **kw: self.member.roles.remove(r)
            with self.assertRaises(RuntimeError):
                await run("first")
            self.assertNotIn(self.v, self.member.roles)

    async def test_bulk_recovery_bound_to_preview_and_excludes_removals(self):
        import discord
        from discord.ext import commands
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        sync.register(bot, self.app)
        actor = NS(id=3, guild_permissions=NS(administrator=True))
        ctx = NS(guild=self.guild, author=actor, send=AsyncMock(), channel=NS(id=4))
        roster = {uid: NS(**dict(vars(self.member), id=uid, roles=[], add_roles=AsyncMock()))
                  for uid in (2, 5, 6, 7)}
        for m in roster.values():
            m.add_roles.side_effect = lambda role, m=m, **kw: m.roles.append(role)
        roster[6].roles.append(self.v)
        roster[7].add_roles.side_effect = RuntimeError("Discord unavailable")
        states = {uid: replace(self.cutoff(), recovery_cycle=str(uid)) for uid in roster}
        states[6] = replace(self.state, review="declined")
        async def members(**kw):
            for m in roster.values():
                yield m
        self.guild.fetch_members = members
        self.guild.fetch_roles = AsyncMock(return_value=list(self.pair))
        self.guild.fetch_member.side_effect = {**roster, 3:actor}.__getitem__
        with (patch.object(sync, "membership_guild_id", return_value=1),
              patch.object(sync, "roles", return_value=self.pair),
              patch.object(sync, "evidence", return_value=states),
              patch.object(sync, "report", AsyncMock()) as report,
              patch.object(sync, "complete_recovery", return_value=True) as finish):
            run = bot.get_command("syncroles").callback
            await run(ctx, request="recover")
            self.assertIn("apply recover", report.await_args.args[1])
            await run(ctx, request="apply")
            await run(ctx, request="preview")
            await run(ctx, request="apply recover")
            finish.assert_not_called()
            await run(ctx, request="preview recover")
            self.assertFalse(roster[2].roles)
            await run(ctx, request="apply recover")
            await run(ctx, request="apply recover")
            self.assertEqual([c.args[1] for c in finish.call_args_list], [2, 5])
            self.assertEqual([m.roles for m in roster.values()], [[self.v], [self.v], [self.v], []])
            self.member.remove_roles.assert_not_awaited()

    async def test_closed_return_requires_matching_private_preview(self):
        import discord
        from discord.ext import commands
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        sync.register(bot, self.app)
        run = bot.get_command("syncroles").callback
        actor = NS(id=3, guild_permissions=NS(administrator=True), send=AsyncMock())
        ctx = NS(guild=self.guild, author=actor, send=AsyncMock(), channel=NS(id=4))
        self.guild.fetch_member.side_effect = {2:self.member, 3:actor}.__getitem__
        case = NS(review=NS(ticket_id=9, status="pending", reassess=False), history=(),
                  context=({"approved":"private-profile", "rating":900, "primary_role":"Mid"}, (), ()))
        with (patch.object(sync, "membership_guild_id", return_value=1),
              patch.object(sync, "connect", side_effect=lambda: nullcontext(None)),
              patch("returning.repair_closed_return", return_value=case) as repair):
            await run(ctx, request="apply return 2")
            repair.assert_not_called()
            await run(ctx, request="preview return <@2>")
            self.assertIn("private-profile", actor.send.await_args.args[0])
            self.assertNotIn("private-profile", str(ctx.send.await_args_list))
            ctx.channel.id = 5
            await run(ctx, request="apply return 2")
            self.assertEqual(repair.call_count, 1)
            await run(ctx, request="preview return 2")
            await run(ctx, request="apply return 2")
            repair.assert_called_with(None, self.member, 3, case)
            await run(ctx, request="apply return 2")
            self.assertEqual(repair.call_count, 3)
