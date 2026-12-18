import ast
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import discord
from discord_rank_roles import rank_role_name
from pcl_ratings import rank_for_rating

import return_state as state
import returning
from ticket_activity import setup_activity
from ticketing import TicketError
from test_ticketing import SQLiteConnection


NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
TICKET = SimpleNamespace(id=7, guild_id=10, owner_id=30, marker="fixture")


class ReturnTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", factory=SQLiteConnection)
        self.addCleanup(self.db.close)
        state.setup(self.db)
        setup_activity(self.db)
        self.db.executescript("CREATE TABLE players(discord_id BIGINT); INSERT INTO players VALUES(30);")
        self.player = dict(primary_role="Mid", secondary_role="ADC", avoided_role="Top",
                           role_ratings={role: 900 for role in returning.ROLES}, rating=900,
                           approved="https://op.gg/lol/summoners/na/Fixture-TEST")

    def cycle(self, delta=timedelta(days=2)):
        left = NOW - delta if delta is not None else None
        state.transition(self.db, 10, 30, None, False, None, left, True, False)
        state.transition(self.db, 10, 30, (False, NOW), True, NOW, None, None, True)
        return state.bind(self.db, TICKET)

    def case(self, **kwargs):
        r = state.current(self.db, 10, 30)
        return replace(returning.Case(r, (self.player, (), (), (7, 1)), False, False, False, (), False, False),
                       **kwargs)

    def manual(self, decision, **kwargs):
        return returning.update(self.db, self.case(), 31, "manual", decision=decision, reason="Checked records", **kwargs)

    def test_one_click_accepts_current_ratings_and_evidence_without_rewriting_history(self):
        for delta in (None, timedelta(days=90)):
            self.cycle(delta)
            initial = self.case()
            saved = returning.update(self.db, initial, 31, "approve")
            self.assertEqual((saved.reviewed_key, saved.rank_key), (initial.key, initial.key))
            self.assertEqual(saved.moderation, initial.review.moderation)
            self.assertFalse(self.case().blockers)
            self.player["rating"] += 1
            self.assertTrue(self.case().blockers)
            with self.assertRaises(TicketError):
                returning.update(self.db, initial, 31, "approve")

    def test_direct_approval_cannot_override_safety_blocks_or_denial(self):
        self.cycle()
        for flag in ("restricted", "conflict", "pending", "held", "prior_ticket"):
            with self.subTest(flag=flag), self.assertRaises(TicketError):
                returning.update(self.db, self.case(**{flag: True}), 31, "approve")
        saved = returning.update(self.db, self.case(), 31, "decline")
        self.assertEqual(saved.status, "declined")
        for action in ("approve", "decline"):
            with self.assertRaises(TicketError):
                returning.update(self.db, self.case(), 31, action)

    def test_threshold_exact_utc_and_unknown(self):
        for delta, expected in [(timedelta(days=90, microseconds=-1), False), (timedelta(days=90), True),
                                (timedelta(days=91), True), (None, False)]:
            with self.subTest(delta=delta):
                r = self.cycle(delta)
                self.assertEqual(bool(r.reassess), expected)
                self.assertEqual(r.away, delta)
                self.assertTrue(self.case().blockers)
                self.manual("clear")
                self.assertEqual(bool(self.case().blockers), expected)
                if expected:
                    returning.update(self.db, self.case(), 31, "rank")
                    self.assertFalse(self.case().blockers)
        self.assertIsNone(state.absence(NOW.replace(tzinfo=None), NOW))
        self.assertIsNone(state.absence(NOW, NOW - timedelta(hours=1)))
        self.assertEqual(state.absence(NOW.astimezone(timezone(timedelta(hours=4))), NOW), timedelta())

    def test_continuous_member_and_offline_rejoin(self):
        for previous in (None, (True, NOW)):
            state.transition(self.db, 10, 30, previous, True, NOW, None, None, False)
            self.assertIsNone(state.current(self.db, 10, 30))
        state.transition(self.db, 10, 30, (True, NOW - timedelta(hours=1)), True, NOW, None, None, False)
        self.assertIsNone(self.case().review.away)
        self.assertTrue(state.blocked(self.db, 10, 30))
        self.assertFalse(state.blocked(self.db, 99, 30))

    def test_repeat_join_is_idempotent_and_stale_approval_cannot_commit(self):
        initial = self.cycle()
        state.transition(self.db, 10, 30, (True, NOW), True, NOW, None, None, True)
        self.assertEqual(self.case().review, initial)
        self.manual("clear")
        expected = self.case()
        self.assertNotEqual(self.cycle().cycle, initial.cycle)
        with self.assertRaises(TicketError):
            returning.update(self.db, expected, 31, "approve")
        self.assertEqual(self.db.execute("SELECT count(*) FROM pcl_return_reviews").fetchone(), (2,))

    def test_ban_and_suspension_require_rationale_and_never_leak(self):
        for flag in ("Discord ban", "suspension"):
            review = self.cycle()
            case = self.case(history=(flag,))
            for decision, reason in (("clear", "checked"), ("history", " ")):
                with self.assertRaises(TicketError):
                    returning.update(self.db, case, 31, "manual", decision=decision, reason=reason)
            returning.update(self.db, case, 31, "manual", decision="history", reason="private resolution")
            self.assertFalse(self.case().blockers)
            embed = returning.welcome(TICKET, self.player, review, self.player["approved"], False)
            self.assertNotIn(flag, str(embed.to_dict()))
            self.assertNotIn("private resolution", str(embed.to_dict()))
            self.assertIn("[OP.GG]", str(embed.to_dict()))

    def test_active_restriction_persists_across_cycles_and_hold(self):
        self.cycle()
        self.manual("restricted")
        self.manual("hold")
        self.cycle()
        for decision in ("clear", "history", "lifted"):
            with self.assertRaises(TicketError):
                self.manual(decision)
        self.manual("lifted", admin=True)
        self.assertTrue(self.case(restricted=True).blockers)
        self.assertTrue(self.case(held=True).blockers)
        self.assertTrue(self.case(pending=True).blockers)

    def test_missing_evidence_requires_explicit_override_and_changes_invalidate(self):
        self.cycle()
        self.player["approved"] = None
        with self.assertRaises(TicketError):
            self.manual("clear")
        self.manual("clear", override="NO OP.GG")
        self.assertFalse(self.case().blockers)
        self.assertTrue(self.case(conflict=True).blockers)
        self.player["approved"] = "https://op.gg/lol/summoners/na/Replacement-TEST"
        self.assertTrue(self.case().blockers)
        self.manual("clear")
        self.player["rating"] += 50
        self.assertTrue(self.case().blockers)

    def test_new_disciplinary_signal_revokes_check(self):
        self.cycle()
        self.manual("clear")
        state.signal(self.db, 10, 30, "Discord timeout")
        self.assertTrue(self.case().blockers)

    def test_request_hold_and_decline_keep_access_blocked(self):
        self.cycle()
        self.manual("request")
        self.assertEqual(self.case().review.status, "hold")
        returning.update(self.db, self.case(), 31, "decline", reason="private")
        self.assertEqual(self.case().review.status, "declined")
        self.assertTrue(state.blocked(self.db, 10, 30))

    def test_queue_admission_rejects_before_mutation(self):
        self.cycle()
        tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
        functions = [n for n in tree.body if getattr(n, "name", "") in
                     {"add_to_queue_or_waitlist", "prepare_queue_player", "place_queue_player"}]
        namespace = {"awaiting_return": lambda uid, member: state.blocked(self.db, 10, uid)}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)
        with self.assertRaisesRegex(ValueError, "staff approval"):
            namespace["add_to_queue_or_waitlist"](30, self.player)


class ManagedRoles(unittest.IsolatedAsyncioTestCase):
    def test_final_roles_must_be_unambiguous_complete_and_current(self):
        from return_roles import confirm
        player = dict(primary_role="ADC", rating=1600)
        names = ["Verified", rank_role_name(rank_for_rating(1600)), "Bot", "Mid", "Unrelated"]
        roles = [SimpleNamespace(id=i, name=name) for i, name in enumerate(names)]
        member = SimpleNamespace(guild=SimpleNamespace(roles=roles), roles=roles[:3] + roles[4:])
        confirm(member, player)
        for missing in roles[:3]:
            member.roles = [role for role in roles[:3] if role != missing]
            with self.assertRaises(TicketError):
                confirm(member, player)
        member.roles = roles
        with self.assertRaises(TicketError):
            confirm(member, player)
        member.roles = roles[:3]
        roles.append(SimpleNamespace(id=99, name="Verified"))
        with self.assertRaises(TicketError):
            confirm(member, player)

    async def test_sync_requires_observed_rank_and_primary_before_verified(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
        functions = [n for n in tree.body if getattr(n, "name", "") == "sync_return"]
        rank = rank_for_rating(1600).split()[0]
        queue_sync = AsyncMock(return_value=True)
        assign = AsyncMock()
        namespace = dict(TicketError=TicketError, sync_member_rank_role=AsyncMock(return_value=True),
                         sync_member_primary_queue_role=queue_sync, assign_verified=assign)
        exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)
        fresh = SimpleNamespace(id=30, joined_at=NOW, is_timed_out=lambda: False, roles=[])
        member = SimpleNamespace(id=30, joined_at=NOW, guild=SimpleNamespace(fetch_member=AsyncMock(return_value=fresh)))
        player = dict(primary_role="Bot", rating=1600)
        member.guild.roles = []
        with self.assertRaises(TicketError):
            await namespace["sync_return"](member, 31, player)
        assign.assert_not_awaited()
        member.guild.roles = [SimpleNamespace(name=name, id=i) for i, name in enumerate([rank, "Bot", "Verified"])]
        fresh.guild = member.guild
        queue_sync.return_value = False
        with self.assertRaisesRegex(TicketError, "Queue role sync failed"):
            await namespace["sync_return"](member, 31, player)
        assign.assert_not_awaited()
        queue_sync.return_value = True
        with self.assertRaisesRegex(TicketError, "did not confirm"):
            await namespace["sync_return"](member, 31, player)
        assign.assert_not_awaited()
        fresh.roles = member.guild.roles[:2]
        await namespace["sync_return"](member, 31, player)
        queue_sync.assert_awaited_with(member, "ADC")
        assign.assert_awaited_once_with(fresh, 31)
