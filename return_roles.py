"""Discord role expectations shared by return sync and final confirmation."""
from discord_rank_roles import RANK_ROLE_NAMES, rank_role_name
from pcl_ratings import normalized_preference, rank_for_rating
from ticket_completion import TicketError

QUEUE_ROLE_NAMES = ["Top", "Jungle", "Mid", "Bot", "Support", "Fill"]
QUEUE_ROLE_BY_SELECTION = {
    "Top": "Top",
    "Jungle": "Jungle",
    "Mid": "Mid",
    "ADC": "Bot",
    "Support": "Support",
    "Fill": "Fill"
}

MANAGED = set(RANK_ROLE_NAMES) | set(QUEUE_ROLE_NAMES) | {"Verified"}


def required(guild, player):
    primary = normalized_preference(player["primary_role"])
    if not primary or player["rating"] is None:
        raise TicketError("Check the saved rating and primary queue preference.")
    names = ("Verified", rank_role_name(rank_for_rating(player["rating"])), QUEUE_ROLE_BY_SELECTION[primary])
    result = {}
    for name in names:
        matches = [role for role in guild.roles if role.name == name]
        if len(matches) != 1:
            raise TicketError(f"Expected one {name} role. Check server role configuration.")
        result[name] = matches[0].id
    return result


def confirm(member, player, *, verified=True):
    expected = required(member.guild, player)
    observed = {role.id for role in member.roles if role.name in MANAGED and (verified or role.name != "Verified")}
    if not verified:
        del expected["Verified"]
    if observed != set(expected.values()):
        raise TicketError("Discord did not confirm the required roles. Check permissions and role hierarchy.")
