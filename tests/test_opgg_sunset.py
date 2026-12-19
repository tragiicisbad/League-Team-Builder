"""Exercise the live cleanup sequence without a Discord connection."""
from contextlib import nullcontext
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import opgg_sunset as sunset


class Cleanup(IsolatedAsyncioTestCase):
    def setUp(self):
        self.marker, self.verified, self.other = object(), object(), object()
        self.member = NS(id=10, bot=False, roles=[self.marker, self.verified, self.other])
        self.guild = NS(id=1, fetch_member=AsyncMock(return_value=self.member), channels=[])
        self.tickets = Mock()
        self.tickets.store.guard.return_value = nullcontext()
        self.app = NS(queue_snapshot_restored=True, queue_locked=False, other_game=None)
        self.order = []
        async def remove(role, **kwargs):
            self.order.append(role)
            self.member.roles.remove(role)
        self.member.remove_roles = AsyncMock(side_effect=remove)
        self.enterContext(patch.object(sunset, "connect", return_value=nullcontext(None)))
        self.enterContext(patch.object(sunset, "lock_account_links"))
        self.enroll = self.enterContext(patch.object(sunset, "enroll",
            side_effect=lambda *args: self.order.append("checkpoint") or True))

    async def revoke(self):
        return await sunset.revoke(self.guild, 10, self.marker, self.verified, self.tickets, self.app)

    async def test_checkpoint_and_verified_before_marker(self):
        self.assertTrue(await self.revoke())
        self.assertEqual(self.order, ["checkpoint", self.verified, self.marker])
        self.assertEqual(self.member.roles, [self.other])
        self.assertTrue(await self.revoke())
        self.enroll.assert_called_once()

    async def test_recovery_after_partial_role_removal(self):
        self.member.remove_roles.side_effect = None
        self.assertFalse(await self.revoke())
        self.assertIn(self.marker, self.member.roles)
        self.member.remove_roles.assert_awaited_once_with(self.verified, reason=sunset.REASON)

    async def test_unmarked_and_busy_members_untouched(self):
        self.app.other_game = {"players": {10: {}}}
        self.assertFalse(await self.revoke())
        self.app.other_game = None
        self.member.roles.remove(self.marker)
        self.assertTrue(await self.revoke())
        self.enroll.assert_not_called()
        self.member.remove_roles.assert_not_awaited()

    async def test_completed_review_never_revoked_again(self):
        self.enroll.side_effect = None
        self.enroll.return_value = False
        self.assertTrue(await self.revoke())
        self.assertEqual(self.order, [self.marker])
        self.assertIn(self.verified, self.member.roles)
