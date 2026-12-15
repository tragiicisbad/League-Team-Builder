import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import self_management as policy


class SelfManagementTests(unittest.TestCase):
    def setUp(self):
        self.guild = NS(id=10, owner_id=1)
        self.member = NS(id=2, guild=self.guild, bot=False, roles=[],
                         guild_permissions=NS(administrator=False))
        ctx = patch.object(policy, "membership_guild_id", return_value=10)
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_self_policy_is_independent_of_ordinary_staff_access(self):
        staff = Mock(return_value=True)
        for name in ("Moderator", "Customs Admin", "Admin Helper", "Verified", "admin"):
            self.member.roles = [NS(name=name, id=123)]
            self.assertFalse(policy.allowed(self.guild, self.member, 2, staff))
        staff.assert_not_called()
        self.assertTrue(policy.allowed(self.guild, self.member, 3, staff))
        self.member.roles = [NS(name="Admin", id=123)]
        self.assertTrue(policy.allowed(self.guild, self.member, 2, staff))
        self.assertFalse(policy.allowed(self.guild, self.member, 3, lambda _: False))
        self.member.roles = []
        self.member.guild_permissions.administrator = True
        self.assertTrue(policy.allowed(self.guild, self.member, 2, staff))
        self.member.guild_permissions.administrator = False
        self.guild.owner_id = 2
        self.assertTrue(policy.allowed(self.guild, self.member, 2, staff))

    def test_wrong_guild_and_bots_cannot_authorize(self):
        self.member.guild_permissions.administrator = True
        self.assertIsNone(policy.grant(NS(id=11), self.member))
        self.member.bot = True
        self.assertIsNone(policy.grant(self.guild, self.member))
        self.member.bot = False
        self.guild.id = 11
        self.assertIsNone(policy.grant(self.guild, self.member))

