"""Discord role policy. PCL labels and rating conversions stay in pcl_ratings."""
import logging

import discord

from pcl_ratings import MASTER_TIERS, STANDARD_TIERS, rank_for_rating

SHARED_ROLE = "Masters+"
REQUIRED_RANK_ROLES = (*STANDARD_TIERS, SHARED_ROLE)
# Recognize old assignments for cleanup only. Never request these roles.
RANK_ROLE_NAMES = (*REQUIRED_RANK_ROLES, *MASTER_TIERS)


def rank_role_name(rank):
    tier = rank.split()[0]
    return SHARED_ROLE if tier in MASTER_TIERS else tier


async def sync_member_rank_role(member, overall_rating):
    if member is None or member.guild is None:
        return False

    expected = rank_role_name(rank_for_rating(overall_rating))
    matches = [role for role in member.guild.roles if role.name == expected]
    if len(matches) != 1:
        logging.warning("Expected one Discord rank role %s, found %d", expected, len(matches))
        return False

    target = matches[0]
    obsolete = [role for role in member.roles if role.name in RANK_ROLE_NAMES and role != target]
    try:
        if obsolete:
            await member.remove_roles(*obsolete, reason="League bot rank role sync")
        if target not in member.roles:
            await member.add_roles(target, reason="League bot rank role sync")
        return True
    except discord.Forbidden:
        logging.warning("Could not update rank role: missing Manage Roles permission or role hierarchy issue.")
    except Exception as exc:
        logging.warning("Could not update rank role %s (%s)", expected, type(exc).__name__)
    return False
