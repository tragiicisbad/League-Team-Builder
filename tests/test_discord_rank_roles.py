"""Discord boundary checks using only synthetic accounts."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import audit_rank_roles as audit
import discord_rank_roles as roles
import rating_sync_recovery as recovery
from pcl_ratings import MASTER_TIERS, STANDARD_RANKS, rank_for_rating


class RankRoleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.diamond, self.shared, self.verified, self.other = [
            NS(name=name, is_assignable=lambda: True)
            for name in ("Diamond", "Masters+", "Verified", "Mid")
        ]
        self.guild = NS(id=1, roles=[self.diamond, self.shared, self.verified, self.other],
                        me=NS(guild_permissions=NS(manage_roles=True)))
        self.member = NS(id=2, bot=False, guild=self.guild, roles=[self.verified, self.other, self.diamond])
        self.member.add_roles = AsyncMock(side_effect=lambda *rs, **kw: self.member.roles.extend(rs))
        self.member.remove_roles = AsyncMock(side_effect=lambda *rs, **kw: [self.member.roles.remove(r) for r in rs])
        self.guild.fetch_member = AsyncMock(return_value=self.member)

    def test_labels_and_required_roles(self):
        for label in STANDARD_RANKS:
            self.assertEqual(roles.rank_role_name(label), label.split()[0])
        for tier in MASTER_TIERS:
            self.assertNotIn(tier, roles.REQUIRED_RANK_ROLES)
            for label in (tier, f"{tier} 375 LP"):
                self.assertEqual(roles.rank_role_name(label), "Masters+")
        self.assertEqual(rank_for_rating(2799), "Diamond I")
        self.assertEqual(rank_for_rating(2800), "Master")

    async def test_promotion_repeat_and_demotion(self):
        for rating in (2800, 3400, 4800):
            self.assertTrue(await roles.sync_member_rank_role(self.member, rating))
            self.assertEqual(self.member.roles, [self.verified, self.other, self.shared])
        self.member.add_roles.assert_awaited_once()
        self.member.remove_roles.assert_awaited_once()
        for rating in (2799, 2600, 2500, 2400):
            self.assertTrue(await roles.sync_member_rank_role(self.member, rating))
            self.assertEqual(self.member.roles, [self.verified, self.other, self.diamond])

    async def test_recovery_requires_only_shared_and_saved_verification(self):
        item = NS(total=3200, blocked="", ticket=None, stale=False, payload={"verify": True})
        self.member.roles.remove(self.verified)
        self.guild.roles.remove(self.shared)
        self.assertIsNone(recovery.plan(roles, item, self.member)[0])
        with self.assertLogs(level="WARNING"):
            self.assertFalse(await roles.sync_member_rank_role(self.member, item.total))
        self.member.remove_roles.assert_not_awaited()
        self.guild.roles.append(self.shared)
        action, _ = recovery.plan(roles, item, self.member)
        self.assertEqual(action, "Complete")
        self.assertTrue(await roles.sync_member_rank_role(self.member, item.total))
        self.assertFalse(recovery.synchronized(roles, item, self.member, action))
        self.member.roles.append(self.verified)
        self.assertTrue(recovery.synchronized(roles, item, self.member, action))

    async def test_private_audit_and_guarded_repair(self):
        row = (2, 3000, False, False)
        self.assertEqual(await audit.inspect_account(self.guild, row), "repairable")
        for blocked in ((2, 3000, True, False), (2, 3000, False, True)):
            self.assertIn("review", await audit.inspect_account(self.guild, blocked, True))
        with patch.object(audit, "accounts", return_value=[]):
            self.assertIn("changed", await audit.inspect_account(self.guild, row, True))
        self.member.add_roles.assert_not_awaited()
        with patch.object(audit, "accounts", return_value=[row]):
            self.assertEqual(await audit.inspect_account(self.guild, row, True), "repaired")
            self.assertEqual(await audit.inspect_account(self.guild, row, True), "matched")
        self.assertEqual(audit.status((2, 2700, False, False), self.member), "repairable")
        self.member.add_roles.assert_awaited_once()
