"""A departure retry must still have proof of the complete private transcript."""

import json
import unittest
from unittest.mock import AsyncMock, patch

import test_ticketing as fixtures
from ticketing import TicketError, TicketService


class DepartureArchiveTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TicketTests.asyncSetUp
    interaction = fixtures.TicketTests.interaction
    panel_click = fixtures.TicketTests.panel_click
    ticket_click = fixtures.TicketTests.ticket_click
    create_ticket = fixtures.TicketTests.create_ticket
    player_message = fixtures.TicketTests.player_message

    async def interrupted_departure(self):
        self.ticket = await self.create_ticket()
        self.source = self.guild.channels[self.ticket.channel_id]
        self.archive = self.guild.channels[self.config.archive_id]
        self.player_message(self.ticket, 87, "A" * 600000)
        self.player_message(self.ticket, 88, "B" * 600000)
        del self.guild.members[self.ticket.owner_id]
        self.source.delete_failure = True
        await self.service.handle_membership(self.guild, [self.ticket], False)
        self.assertEqual(self.store.departure_state(self.ticket), "deleting")
        self.assertEqual(len(self.archive.uploads), 2)
        self.assertFalse(self.store.transcript_parts(self.ticket))
        self.source.delete_failure = False
        self.source.delete = AsyncMock(wraps=self.source.delete)
        return tuple(self.archive.messages.values())

    async def retry(self):
        restarted = TicketService(self.bot, self.config, self.signup, fixtures.TestStore())
        tickets = restarted.departure_tickets(self.guild.id, self.ticket.owner_id)
        await restarted.handle_membership(self.guild, tickets, False)
        self.assertEqual(len(self.archive.uploads), 2)

    async def assert_retained(self):
        await self.retry()
        self.source.delete.assert_not_awaited()
        self.assertIn(self.source.id, self.guild.channels)
        self.assertNotIn(self.store.departure_state(self.ticket), ("deleted", "missing"))

    async def assert_recovered_once(self):
        await self.retry()
        await self.retry()
        self.source.delete.assert_awaited_once()
        self.assertNotIn(self.source.id, self.guild.channels)
        self.assertEqual(self.store.departure_state(self.ticket), "deleted")
        with self.connect() as conn:
            events = conn.execute("SELECT details FROM ticket_activity WHERE title='Ticket deleted'").fetchall()
        self.assertEqual(len(events), 1)
        self.assertIn("2 of 2", json.loads(events[0][0])["Archive check"])

    async def test_missing_second_part_then_restored_after_restart(self):
        _, second = await self.interrupted_departure()
        del self.archive.messages[second.id]
        await self.assert_retained()
        await self.assert_retained()
        with self.connect() as conn:
            rows = conn.execute("SELECT details, notify_staff FROM ticket_activity "
                                "WHERE event_key LIKE '%:departure-archive-check'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0][1])
        fields = json.loads(rows[0][0])
        self.assertIn("part 2 of 2", fields["Archive check"])
        self.assertIn("retained", fields["Status"])
        self.assertNotIn("BBBBB", rows[0][0])
        self.archive.messages[second.id] = second
        await self.assert_recovered_once()

    async def test_staff_retry_uses_receipt_and_preserves_old_multipart_jobs(self):
        ticket = await self.create_ticket()
        channel = self.guild.channels[ticket.channel_id]
        archive = self.guild.channels[self.config.archive_id]
        self.player_message(ticket, 87, "A" * 600000)
        self.player_message(ticket, 88, "B" * 600000)
        channel.delete_failure = True
        with self.assertRaises(TicketError):
            await self.service.close(self.ticket_click(ticket, self.guild.staff), ticket)
        closed = self.store.pending_deletions(self.guild.id)[0]
        channel.delete_failure = False
        second = archive.messages[json.loads(self.store.close_job(ticket).part_ids)[1]]
        with patch.object(second.attachments[0], "id", 42), self.assertRaises(TicketError):
            await self.service.finish_staff_close(self.guild, closed)
        self.assertIn(channel.id, self.guild.channels)
        # Simulate a pre-upgrade job. The complete list of message IDs still has to pass.
        with self.connect() as conn:
            conn.execute("DELETE FROM native_ticket_archive_receipts WHERE ticket_id=%s", (ticket.id,))
        with patch.object(second, "attachments", []), self.assertRaises(TicketError):
            await self.service.finish_staff_close(self.guild, closed)
        self.assertIn(channel.id, self.guild.channels)
        await self.service.finish_staff_close(self.guild, closed)
        self.assertNotIn(channel.id, self.guild.channels)
        self.assertEqual(len(archive.uploads), 2)

    async def test_receipt_binds_both_channels_and_ordered_unique_uploads(self):
        await self.interrupted_departure()
        ticket = self.store.find("id=%s", self.ticket.id)[0]
        source, dest, count, raw = self.store.archive_receipt(ticket)
        parts = json.loads(raw)
        self.assertEqual((source, dest, count), (self.source.id, self.archive.id, 2))
        for receipt in ((source+1, dest, count, raw), (source, dest+1, count, raw),
                        (source, dest, count, json.dumps(parts[::-1])),
                        (source, dest, count, json.dumps([parts[0], parts[0]]))):
            with patch.object(fixtures.TestStore, "archive_receipt", return_value=receipt):
                await self.assert_retained()
        await self.assert_recovered_once()

    async def test_replaced_or_incomplete_second_part(self):
        first, second = await self.interrupted_departure()
        with patch.dict(self.archive.messages, {second.id: first}):
            await self.assert_retained()
        with patch.object(second, "attachments", []):
            await self.assert_retained()
        with patch.object(second.attachments[0], "size", second.attachments[0].size - 1):
            await self.assert_retained()
        await self.assert_recovered_once()

    async def test_same_name_and_size_with_new_attachment_id_is_not_proof(self):
        _, second = await self.interrupted_departure()
        with patch.object(second.attachments[0], "id", second.attachments[0].id + 1):
            await self.assert_retained()
        await self.assert_recovered_once()

    async def test_member_rejoins_during_final_archive_check(self):
        _, second = await self.interrupted_departure()
        fetch = self.archive.fetch_message

        async def rejoin_on_last_part(message_id):
            message = await fetch(message_id)
            if message_id == second.id:
                self.guild.members[self.ticket.owner_id] = self.guild.owner
            return message

        with patch.object(self.archive, "fetch_message", rejoin_on_last_part):
            await self.assert_retained()
        self.assertEqual(self.store.departure_state(self.ticket), "cancelled")

    async def test_first_part_must_still_be_the_original_bot_transcript(self):
        first, _ = await self.interrupted_departure()
        with patch.object(first, "content", "Changed marker"):
            await self.assert_retained()
        with patch.object(first, "author", self.guild.staff):
            await self.assert_retained()
        with patch.object(first.attachments[0], "filename", "other-ticket.txt"):
            await self.assert_retained()
        await self.assert_recovered_once()

    async def test_older_archive_without_complete_receipt_stays_for_staff(self):
        await self.interrupted_departure()
        with self.connect() as conn:
            conn.execute("DELETE FROM native_ticket_archive_receipts WHERE ticket_id=%s", (self.ticket.id,))
        await self.assert_retained()
        await self.assert_retained()

    async def test_partial_or_unreadable_receipt_does_not_authorize_deletion(self):
        await self.interrupted_departure()
        with self.connect() as conn:
            parts, = conn.execute("SELECT parts FROM native_ticket_archive_receipts WHERE ticket_id=%s",
                                  (self.ticket.id,)).fetchone()
        for value in (json.dumps(json.loads(parts)[:1]), "{", "null"):
            with self.connect() as conn:
                conn.execute("UPDATE native_ticket_archive_receipts SET parts=%s WHERE ticket_id=%s",
                             (value, self.ticket.id))
            await self.assert_retained()
