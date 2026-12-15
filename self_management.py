"""Target-scoped administrative authorization. Never use for system permissions."""
from dataclasses import dataclass

from database import membership_guild_id
from pcl_roles import ADMIN_ROLE_NAME


@dataclass(frozen=True)
class SelfGrant:
    guild_id: int
    actor_id: int

    def covers(self, guild_id, target):
        return (self.guild_id, self.actor_id) == (guild_id, target)


def grant(guild, actor):
    """Use a freshly fetched member at each commit. Never cache this across interactions."""
    if (not guild or getattr(actor, "bot", False)
            or getattr(getattr(actor, "guild", guild), "id", None) != guild.id
            or membership_guild_id() not in (None, guild.id)):
        return None
    if (actor.id == getattr(guild, "owner_id", None)
            or getattr(getattr(actor, "guild_permissions", None), "administrator", False) is True
            or any(getattr(role, "name", None) == ADMIN_ROLE_NAME and role.id != guild.id
                   for role in getattr(actor, "roles", ()))):
        return SelfGrant(guild.id, actor.id)
    return None


def allowed(guild, actor, target, ordinary_check):
    if not guild or getattr(actor, "bot", False):
        return False
    if actor.id == target:
        return grant(guild, actor) is not None
    return ordinary_check(actor)


async def fresh_grant(guild, actor_id, target=None):
    if target is not None and target != actor_id:
        return None
    member = await guild.fetch_member(actor_id)
    return grant(guild, member) if member.id == actor_id else None


def authorized(proof, guild_id, target):
    return isinstance(proof, SelfGrant) and proof.covers(guild_id, target)


def audit(actor, target):
    if actor != target:
        return {}
    return {"Administrative self-action": "Yes", "Administrator": f"<@{actor}>", "Target": f"<@{target}>"}
