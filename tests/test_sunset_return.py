"""Regression checks for sign-up after the OP.GG grace period."""
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import returning
import ticketing
from test_ticketing import SQLiteConnection


class SunsetReturnTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", factory=SQLiteConnection)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE opgg_retired_members(guild_id,discord_id,created_at,completed);
            INSERT INTO opgg_retired_members VALUES(1,2,'2026-12-19',FALSE);
            CREATE TABLE ticket_profiles(ticket_id,identity,profile_url,game_name,tag_line,message_id,submitted_at);
            CREATE TABLE ticket_profile_sources(ticket_id,message_id,edited,deleted);
            CREATE TABLE approved_opgg_profiles(discord_id,profile_url,approved_by,approved_at);
            CREATE TABLE staff_opgg_evidence(player_id,ticket_scope,identity,profile_url,region,
                                             game_name,tag_line,submitted_by,submitted_at);
            CREATE TABLE ticket_intake(ticket_id,revision);
            INSERT INTO ticket_intake VALUES(3,1);
        """)
        self.ticket = SimpleNamespace(id=3, owner_id=2, guild_id=1, welcome_id=4)
        self.review = SimpleNamespace(ticket_id=3, status="pending", moderation="unchecked",
                                      reviewed_key=None, rank_key=None)
        self.url = "https://op.gg/lol/summoners/na/Fixture-TEST"
        self.player = dict(primary_role="Mid", secondary_role="ADC", role_ratings={"Mid": 900},
                           approved=self.url)

    def evidence(self):
        return returning.retirement_evidence(self.db, self.ticket)

    def test_fresh_independent_evidence_is_player_and_scope_bound(self):
        self.db.execute("INSERT INTO approved_opgg_profiles VALUES (2,%s,9,'2026-12-18')", (self.url,))
        self.assertIs(self.evidence(), False)
        self.db.execute("UPDATE approved_opgg_profiles SET approved_at='2026-12-20'")
        self.assertIs(self.evidence(), True)
        self.db.execute("UPDATE approved_opgg_profiles SET approved_by=2")
        self.assertIs(self.evidence(), False)
        self.db.execute("""INSERT INTO staff_opgg_evidence VALUES
            (2,4,'fixture',%s,'na','Fixture','TEST',9,'2026-12-20')""", (self.url,))
        self.assertIs(self.evidence(), False)
        self.db.execute("UPDATE staff_opgg_evidence SET ticket_scope=0")
        self.assertIs(self.evidence(), True)
        self.db.execute("UPDATE staff_opgg_evidence SET player_id=8")
        self.assertIs(self.evidence(), False)

    def test_ticket_freshness_and_withdrawn_sources(self):
        self.assertIs(self.evidence(), False)
        self.db.executescript("""
            INSERT INTO ticket_profiles VALUES(3,'old','url','player','tag',5,'2026-12-18');
            INSERT INTO ticket_profiles VALUES(4,'other','url','player','tag',6,'2026-12-20');
            INSERT INTO ticket_profiles VALUES(3,'invalid',NULL,NULL,NULL,7,'2026-12-20');
            INSERT INTO ticket_profiles VALUES(3,'edited','url','player','tag',8,'2026-12-20');
            INSERT INTO ticket_profiles VALUES(3,'deleted','url','player','tag',9,'2026-12-20');
            INSERT INTO ticket_profile_sources VALUES(3,8,TRUE,FALSE),(3,9,FALSE,TRUE);
        """)
        self.assertIs(self.evidence(), False)
        self.db.execute("UPDATE ticket_profile_sources SET edited=FALSE WHERE message_id=8")
        self.assertIs(self.evidence(), True)
        self.ticket.guild_id = 2
        self.assertIsNone(self.evidence())
        self.ticket.guild_id = 1
        self.db.execute("UPDATE opgg_retired_members SET completed=TRUE")
        self.assertIsNone(self.evidence())

    def test_approval_and_final_recheck_cannot_override_missing_evidence(self):
        case = returning.Case(self.review, (self.player, (), (), (3, 1)), False, False, False,
                              (), False, False, retirement_evidence=self.evidence())
        with self.assertRaisesRegex(ticketing.TicketError, "fresh OP.GG"):
            returning.update(self.db, case, 9, "approve", override="NO OP.GG")
        self.review.status = "syncing"
        self.assertTrue(case.approval_blockers)
        self.assertFalse(replace(case, retirement_evidence=True).approval_blockers)
        self.assertFalse(replace(case, retirement_evidence=None).approval_blockers)

    async def test_owner_can_reconfirm_same_account_on_existing_ticket(self):
        profile = ticketing.parse_profile(self.url)
        self.db.execute("INSERT INTO ticket_profiles VALUES(3,%s,%s,'Fixture','TEST',5,'2026-12-18')",
                        (profile.identity, profile.url))
        interaction = SimpleNamespace(id=10, created_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
                                      message=SimpleNamespace(id=4), user=SimpleNamespace(id=2, roles=[]))
        service = Mock()
        service.store.guard.return_value = nullcontext()
        service.current.return_value = self.ticket
        service.signup_is_open.return_value = True
        service.signup_saved = AsyncMock()
        with (patch.object(ticketing, "connect", return_value=nullcontext(self.db)),
              patch.object(ticketing.return_state, "current", return_value=self.review),
              patch.object(ticketing, "save_submission", return_value=False),
              patch.object(ticketing, "ticket_event")):
            submit = ticketing.TicketService.submit_owner_profile
            self.review.ticket_id = 99
            with self.assertRaises(ticketing.TicketError):
                await submit(service, interaction, self.ticket, self.url)
            self.review.ticket_id = 3
            await submit(service, interaction, self.ticket, self.url)
            self.assertIs(self.evidence(), True)
            self.assertEqual(self.db.execute("SELECT revision FROM ticket_intake").fetchone(), (2,))
            service.signup_saved.assert_awaited_once_with(2)
            self.db.execute("UPDATE opgg_retired_members SET completed=TRUE")
            with self.assertRaises(ticketing.TicketError):
                await submit(service, interaction, self.ticket, self.url)
