"""Keep the PCL Emerald and Below label independent of queue admission."""
import asyncio
import logging
import os

import discord

from database import connect
from pcl_ratings import RANK_RATINGS
from pcl_roles import VERIFIED_ROLE_NAME

NAME = "Chuds"
GUILD_ID = 1515283503657259108


def eligible_ids():
    with connect() as conn:
        rows = conn.execute("SELECT discord_id FROM players WHERE rating < %s",
                            (RANK_RATINGS["Diamond IV"],))
        return {row[0] for row in rows}


def safe(guild, role):
    return (role.name == NAME and role.is_assignable() and not role.managed
            and not role.permissions.value
            and not any(not ch.overwrites_for(role).is_empty() for ch in guild.channels))


async def sync(guild):
    if (guild.id != GUILD_ID or os.getenv("RAILWAY_GIT_BRANCH", "main") != "main"
            or os.getenv("RAILWAY_SERVICE_ID") != "5efa954f-8741-41f3-8c42-713dd90f8c16"
            or os.getenv("RAILWAY_ENVIRONMENT_ID") != "38e525fd-1664-4fab-9c23-845ce92e9633"):
        return
    verified = [r for r in guild.roles if r.name == VERIFIED_ROLE_NAME]
    if len(verified) != 1 or not guild.me.guild_permissions.manage_roles:
        logging.warning("Chuds sync needs one Verified role and Manage Roles")
        return
    eligible = await asyncio.to_thread(eligible_ids)
    matches = [r for r in guild.roles if r.name == NAME]
    if not matches:
        matches = [r for r in await guild.fetch_roles() if r.name == NAME]
    if not matches:
        matches = [await guild.create_role(name=NAME, permissions=discord.Permissions.none(),
                                           mentionable=False, reason="PCL Emerald and Below")]
    if len(matches) != 1 or not safe(guild, matches[0]):
        logging.warning("Chuds must be unique, assignable and permission-free")
        return
    role = matches[0]
    for member in guild.members:
        wanted = not member.bot and verified[0] in member.roles and member.id in eligible
        if wanted == (role in member.roles):
            continue
        current = guild.get_role(role.id)
        if not current or not safe(guild, current):
            return  # Includes a newly created role still awaiting the gateway event.
        change = member.add_roles if wanted else member.remove_roles
        try:
            await change(current, reason="PCL Emerald and Below rating sync")
        except discord.HTTPException as exc:
            logging.warning("Chuds member update deferred (%s)", exc.status)
