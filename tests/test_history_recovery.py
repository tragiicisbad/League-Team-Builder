from dataclasses import replace
from datetime import datetime
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

import historical_identity_recovery as h
import history_recovery_discord as ui
from player_analytics import Participant
import player_relationships as stats
import relationship_discord as views
from test_player_relationships import fixture, row, IDS, LANES, PAST


def raw(*, blue=None, red=None, key=1, **values):
    names = [f"{r}: Old{i}" for i, r in enumerate(LANES)]
    fields = dict(ids=None, roles=None, mode=None)
    fields.update(values)
    return (*row(**fields)[:8], json.dumps(blue if blue is not None else names[:5]),
            json.dumps(red if red is not None else names[5:]), key, None, None, None, {}, None)


def match():
    team = tuple(Participant(f"Old{i}") for i in IDS)
    choices = tuple(h.classify(p, (i,)) for p, i in zip(team, IDS))
    return h.Match(1, stats.CURRENT, 1, "2026-06-01", "stamp", team, choices, {}, None)


def audit():
    a = h.Audit(matches={1: match()}, registry={i: f"New{i}" for i in IDS})
    m = a.matches[1]
    a.groups[m.season, m.team[0].name, m.choices[0]].append((1, 0))
    return a


class IdentityTests(unittest.TestCase):
    def test_candidate_types_never_auto_confirm(self):
        p = Participant("ＡlIce")
        self.assertEqual(h.normalize(p.name), h.normalize(" alice "))
        self.assertNotEqual(h.normalize("Alicé"), h.normalize(p.name))
        self.assertEqual(h.alias_key("★ [Diamond II] Ａlice ★"), "alice")
        self.assertEqual(h.alias_key(" A    B "), "a b")
        for ids, kind in [((), "unresolved"), ((2,), "probable"), ((2, 4), "ambiguous")]:
            self.assertEqual(h.classify(p, ids).kind, kind)
        self.assertEqual(h.classify(p, (2,), ("reject", 2, 5)).kind, "unresolved")
        self.assertEqual(h.classify(p, (2,), ("confirm", 3, 5)).uid, 3)
        self.assertEqual(h.classify(Participant("Other", None, 1), (2,), ("confirm", 3, 5)).uid, 1)
        self.assertFalse(match().ready)

    def test_legacy_duplicates_modes_invalid_and_collision(self):
        base = raw()
        for bad, status in [
            (raw(blue=[]), "incomplete"), (raw(mode="test"), "unsupported"),
            (raw(winner="rolled_back"), "invalid"), (raw(mode="mayram"), "unsupported"),
            (raw(blue=["TestTop"]*5), "unsupported"), (raw(ids=IDS, mode="open", blue=[]), "incomplete"),
            (raw(blue=[{"discord_id": 1}]*5), "conflict"),
            (raw(blue=[{"mode": "test"}]*5, ids=IDS, mode="open"), "unsupported"),
            (raw(ids=IDS[:-1]+(1,), mode="open"), "conflict"),
        ]:
            self.assertEqual(list(h.resolve([bad], {}))[0][-1], status)
        self.assertEqual(len(list(h.resolve([base, base], {}))), 1)
        self.assertEqual(list(h.resolve([base, raw(winner="red")], {}))[0][-1], "conflict")
        self.assertEqual(len(list(h.resolve([base, raw(season=PAST, key=-1)], {}))), 2)

    def test_tournament_evidence_complete_mixed_and_conflicting(self):
        team = [(uid, role, f"Old{i}") for i, (uid, role) in enumerate(zip(IDS, LANES))]
        snapshot = ("blue", datetime(2026, 8, 5, 16), team)
        def resolve(source, copies=1):
            return next(h.resolve([source], {1: [snapshot]*copies}))
        self.assertEqual(resolve(raw())[2].provenance, ("snapshot",)*10)
        self.assertEqual(resolve(raw(), 2)[-1], "conflict")
        mixed = [{"name": name, "assigned_role": role} for _, role, name in team[:5]]
        mixed[0]["discord_id"] = 1
        result = resolve(raw(blue=mixed))
        self.assertIsNone(result[2])
        self.assertEqual(result[3].ids, IDS)
        mixed[0]["discord_id"] = 42
        self.assertEqual(resolve(raw(blue=mixed))[-1], "conflict")
        source = raw()
        active = (*source[:11], h.fingerprint(source), (32, *IDS[1:]), ("confirmed",)*10)
        self.assertEqual(resolve(active)[-1], "conflict")

    def test_partial_and_duplicate_links_not_eligible(self):
        source = raw()
        for ids in [IDS[:-1], (*IDS[:-1], 1)]:
            active = (*source[:11], h.fingerprint(source), ids, ("confirmed",)*10)
            self.assertIsNone(next(h.resolve([active], {}))[2])
        active = (*source[:11], h.fingerprint(source), IDS, ("confirmed",)*10)
        game = next(h.resolve([source, active], {}))[2]
        self.assertEqual(game.provenance, ("confirmed",)*10)
        result = stats.summarize([game], 1)
        self.assertEqual((len(result.teammates), len(result.opponents)), (4, 5))

    def test_manual_scope_and_self_approval(self):
        a = audit()
        with self.assertRaises(h.ReviewError):
            h.preview(a, 3, "confirm", slots=[(1, 0)], uid=777)
        m = a.matches[1]
        m.choices = (h.classify(m.team[0], (1, 2)), *m.choices[1:])
        solo = h.preview(a, 1, "confirm", slots=[(1, 0)], uid=1)
        self.assertEqual(solo.actor, solo.uid)
        with self.assertRaises(h.ReviewError):
            h.commit(solo, 1, authorize=lambda uid: False)
        plan = h.preview(a, 3, "confirm", slots=[(1, 0)], uid=2)
        self.assertEqual(plan.slots, ((1, 0),))
        self.assertFalse(m.ready)
        with self.assertRaises(h.ReviewError):
            h.commit(replace(plan, expires=0), 3)
        with self.assertRaises(h.ReviewError):
            h.commit(plan, 4)
        with self.assertRaises(h.ReviewError):
            h.preview(a, 3, "apply")

    def test_provisional_sort_and_filters(self):
        board = {1: stats.Record(1, 1), 2: stats.Record(9, 6), 3: stats.Record(10, 3),
                 4: stats.Record(9, 7), 5: stats.Record(9, 6)}
        self.assertEqual(stats.provisional(board, "high"), [4, 2, 5, 1])
        self.assertEqual(stats.provisional(board, "low"), [2, 5, 4, 1])
        self.assertEqual(stats.ranking(board, "high"), [3])
        games = fixture(9) + [replace(fixture(1)[0], season=PAST, roles=("ADC", *LANES[1:]))]
        self.assertTrue(stats.ranking(stats.summarize(games, 1).teammates, "high"))
        for scope in (stats.summarize(games, 1, stats.CURRENT), stats.summarize(games, 1, role=LANES[0])):
            self.assertIn("9/10", views.progress(scope.teammates[2]))
            self.assertFalse(stats.ranking(scope.teammates, "high"))
        self.assertIn("filters", views.empty(NS(has_games=True), True))
        self.assertIn("historical", views.empty(NS(has_records=True), False))
        self.assertIn("5v5", views.empty(NS(has_records=False), False))


class PrivateReview(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = NS(id=42, fetch_member=AsyncMock(return_value=NS(guild_permissions=NS(administrator=True))))
        self.enterContext(patch.object(ui.database, "membership_guild_id", return_value=42))
        self.session = ui.Session(self.guild, 55, AsyncMock())
        self.session.audit = audit()

    async def test_private_gate_expiry_stale_and_revoked_permissions(self):
        await self.session.show()
        panel = self.session.current
        action = AsyncMock()
        click = NS(user=NS(id=88), guild=None, response=AsyncMock(), followup=AsyncMock())
        await panel.dispatch(click, action)
        click.user.id = 55
        self.guild.fetch_member.return_value.guild_permissions.administrator = False
        await panel.dispatch(click, action)
        self.guild.fetch_member.return_value.guild_permissions.administrator = True
        await self.session.show("review", mode="probable")
        await panel.dispatch(click, action)
        self.session.current.deadline = 0
        await self.session.current.dispatch(click, action)
        self.assertFalse(action.called)
        self.guild.id = 99
        self.assertFalse(await ui.authorized(self.guild, 55))

    async def test_read_only_aliases_and_closed_dm(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        ui.register_history(bot)
        for name in ("historyrecover", "historyundo", "historyrecoverylog", "historyaudit"):
            command = bot.get_command(name)
            self.assertEqual(len(command.checks), 2)
        ctx = NS(guild=self.guild, author=NS(id=55, send=AsyncMock()), invoked_with="historyrecover", send=AsyncMock())
        with patch.object(h, "audit_history", return_value=audit()), patch.object(h, "commit") as commit:
            await command.callback(ctx)
            self.assertFalse(ctx.send.called)
            ctx.author.send.side_effect = discord.Forbidden(NS(status=403, reason="closed"), {"code": 50007})
            await command.callback(ctx)
            self.assertIn("Private delivery", ctx.send.call_args.args[0])
            commit.assert_not_called()

    async def test_review_buttons_and_preview_without_mutation(self):
        await self.session.show("review")
        click = NS(user=NS(id=55), guild=None, response=AsyncMock(), followup=AsyncMock())
        with patch.object(h, "commit") as commit:
            await next(c for c in self.session.current.children if getattr(c,"label",None)=="Approve Page").callback(click)
            commit.assert_not_called()
        click.response.send_modal.assert_not_called()
        self.assertTrue(any(c.label.startswith("I reviewed") for c in self.session.current.children))

    async def test_owner_named_administrator_and_moderator(self):
        member = self.guild.fetch_member.return_value
        for owner, admin, role, expected in [(55, False, "", True), (1, True, "", True),
                (1, False, "Admin", True), (1, False, "Customs Admin", False),
                (1, False, "Moderator", False), (1, False, "", False)]:
            self.guild.owner_id = owner
            member.guild_permissions.administrator = admin
            member.roles = [NS(name=role)]
            self.assertEqual(await ui.authorized(self.guild, 55), expected)
            session = ui.Session(self.guild, 55, AsyncMock())
            example = audit()
            example.registry[55] = "Reviewer"
            plan = h.preview(example, 55, "confirm", slots=[(1, 0)], uid=55)
            self.assertEqual(plan.uid, plan.actor)

            def commit(plan, actor, challenge, directory, *, authorize):
                self.assertEqual(authorize(actor), expected)
            with patch.object(h, "commit", side_effect=commit) as save:
                await session.save(plan)
                save.assert_called_once()

    async def test_private_registration_search_and_server_picker(self):
        a = self.session.audit
        a.directory = {1: (False, ("Ａlpha",)), 2: (True, ("Bot",))}
        self.assertEqual(ui.browse(a, "alpha"), [1])
        self.assertEqual(ui.browse(a), [1])
        self.assertIn(3, ui.browse(a, "New3", True))
        slots = [(1, 0)]
        await self.session.show("picker", slots=slots)
        panel = self.session.current
        self.assertFalse(any(isinstance(c, discord.ui.UserSelect) for c in panel.children))
        bridge = ui.GuildPicker(panel, slots)
        click = NS(user=NS(id=55), guild_id=42, response=AsyncMock(), followup=AsyncMock())
        await bridge.children[0].callback(click)
        native = click.followup.send.call_args.kwargs
        self.assertTrue(native["ephemeral"])
        self.assertIsInstance(native["view"].children[0], discord.ui.UserSelect)
        member = self.guild.fetch_member.return_value
        member.guild, member.id, member.bot = self.guild, 1, True
        with self.assertRaises(h.ReviewError):
            await panel.choose_player(slots, 1)
        member.bot = False
        select = native["view"].children[0]
        with patch.object(discord.ui.UserSelect, "values", new=[member]):
            await select.callback(click)
        self.assertIn("Save Identity", [c.label for c in self.session.current.children])
        self.assertFalse(await bridge.allowed(click))

    async def test_ten_groups_and_exclusions(self):
        a = self.session.audit
        m = a.matches[1]
        self.session.uid = 1
        for i, c in enumerate(m.choices):
            a.groups[m.season, m.team[i].name, c] = [(1,i)]
        await self.session.show("review", excluded=(1, 2))
        result = self.session.message.edit.call_args.kwargs
        self.assertEqual(len(result["view"]._presentation["embed"].fields), 10)
        self.assertLess(len(result["view"]._presentation["embed"]), 6000)
        self.assertFalse(result["allowed_mentions"].users)
        self.assertIn("Self-confirmation", str(result["view"]._presentation["embed"].to_dict()))
        self.assertLessEqual(len(result["view"].to_components()), 5)
        plan = h.page_preview(a, 1, [(g, i not in (1,2)) for i,g in enumerate(a.groups)])
        self.assertEqual(sum(enabled for _,enabled in plan.selections), 8)
        self.assertEqual(plan.slots[0], (1,0))

    async def test_mixed_lists_pagination_progress_and_sample_filter(self):
        guild = NS(id=42, get_member=lambda i: NS(display_name=f"Name{i}"))
        member = NS(id=1, guild=guild, display_name="First")
        board = {i: stats.Record(9, 6) for i in range(2, 10)}
        board[11] = stats.Record(10, 1)
        report = stats.Report(set(board) | {1}, [], stats.Summary(20, board, board), None)
        with patch.object(views, "load_report", return_value=report):
            for name in views.BOARDS:
                view = views.PlayerView(55, member, board=name, overview=discord.Embed())
                view.switch(views.TAB)
                view.board = name
                embed = await view.relationships()
                self.assertIn("#1", embed.fields[0].name)
                self.assertIn("9/10", embed.fields[1].value)
                self.assertNotIn("#", embed.fields[1].name)
                self.assertIn("1/2", embed.footer.text)
                view.cycle_samples()
                self.assertEqual(len((await view.relationships()).fields), 1)
                view.cycle_samples()
                self.assertIn("Provisional", (await view.relationships()).fields[0].value)
                view.stop()
