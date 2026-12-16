"""Discord permission policy and ownership checks for temporary PCL voice channels."""

import discord
from ticket_activity import restrict_staff_channel

SIDES = ("blue", "red")
BOT = ("view_channel", "connect", "move_members", "manage_channels", "manage_roles")
SPECTATOR_DENIES = (
    "stream",
    "use_soundboard",
    "use_external_sounds",
    "send_messages",
    "send_voice_messages",
    "add_reactions",
    "use_application_commands",
    "use_external_apps",
    "use_embedded_activities",
    "set_voice_channel_status",
    "send_messages_in_threads",
    "create_public_threads",
    "create_private_threads",
    "create_instant_invite",
    "send_polls",
)
DEFAULTS = dict(enabled=False, balanced=True, captains=True, delay=60, recall=15)


class Issue(Exception):
    """Only controlled, player-free explanations may be displayed."""


def require(condition, message):
    if not condition:
        raise Issue(message)


def require_perms(perms, flags, place):
    missing = [f.replace("_", " ") for f in flags if not getattr(perms, f)]
    require(not missing, f"Grant the bot {', '.join(missing)} in {place}.")


def roles(g, cfg, names):
    verified = g.get_role(cfg.get("verified"))
    staff = [r for r in g.roles if r.name in names and r != g.default_role]
    require(
        verified
        and verified != g.default_role
        and verified not in staff
        and not verified.managed
        and not verified.permissions.administrator,
        "Select a separate, non-admin Verified role.",
    )
    require(staff, "Restore a configured staff role before enabling voice.")
    require(len(staff) + 13 <= 100, "Too many staff roles for channel permission overrides.")
    return verified, staff


def log_channel(g, cfg, names):
    channel = g.get_channel(cfg.get("log"))
    require(isinstance(channel, discord.TextChannel), "Choose a staff-only log text channel.")
    staff = [r for r in g.roles if r.name in names]
    try:
        restrict_staff_channel(channel, g, {r.id for r in staff})
    except ValueError:
        raise Issue("Restrict logs to staff and grant the bot View, Read History, Send and Embed.") from None
    require(any(channel.permissions_for(r).view_channel for r in staff), "Grant staff access to voice logs.")
    return channel


def general(g, cfg):
    channel = g.get_channel(cfg.get("general"))
    require(isinstance(channel, discord.VoiceChannel), "Restore or select the General voice channel.")
    require_perms(channel.permissions_for(g.me), ("view_channel", "connect", "move_members"), "General")
    return channel


def validate(bot, g, cfg, names, needed=2, *, setup=True):
    require(
        bot.is_ready() and g.me and not g.unavailable,
        "Wait for the Discord gateway and guild to synchronize.",
    )
    require(
        bot.intents.members and bot.intents.voice_states and bot.intents.guilds,
        "Enable guild, member and voice state intents.",
    )
    require(1 <= cfg["delay"] <= 3600 and 1 <= cfg["recall"] <= 3600, "Delays must be 1–3600 seconds.")
    verified, staff = roles(g, cfg, names)
    if setup or needed:
        room = general(g, cfg)
        require(
            room.permissions_for(verified).view_channel and room.permissions_for(verified).connect,
            "Grant Verified members View Channel and Connect in General.",
        )
    category = g.get_channel(cfg.get("category"))
    require(isinstance(category, discord.CategoryChannel), "Select a destination category.")
    require_perms(
        g.me.guild_permissions,
        (*BOT, *SPECTATOR_DENIES, "speak", "use_voice_activation"),
        "server roles for channel creation",
    )
    require_perms(category.permissions_for(g.me), BOT, "the destination category")
    require(
        len(category.channels) + needed <= 50 and len(g.channels) + needed <= 500,
        "Free channel capacity in the category or server.",
    )
    if setup:
        log_channel(g, cfg, names)
    return category


def name(g, game, side):
    base = "🔵 Blue Team" if side == "blue" else "🔴 Red Team"
    if game.get("game_number") in (1, 2):
        base += f" • Game {game['game_number']}"
    if game["mode"] == "captains":
        uid = game["captains"][SIDES.index(side)]
        if uid is None and game.get("test_mode"):
            return base + " • Test Captain"
        captain = g.get_member(uid)
        label = getattr(captain, "display_name", None) or game.get("names", {}).get(side)
        require(label, "Restore captain membership or repair the roster.")
        base += " • " + " ".join(label.split())
    return base[:96]


def closed(g):
    return {
        g.default_role: discord.PermissionOverwrite(
            view_channel=False, connect=False, speak=False, **dict.fromkeys(SPECTATOR_DENIES, False)
        ),
        g.me: discord.PermissionOverwrite(
            view_channel=True, connect=True, move_members=True, manage_channels=True
        ),
    }


def policy(g, game, side, names):
    _, staff = roles(g, game["cfg"], names)
    rules = closed(g)
    # Open only active team rooms. Member overrides below still exclude the opposing roster.
    rules[g.default_role].update(
        view_channel=True, connect=True, speak=True, use_voice_activation=True, read_message_history=False
    )
    for role in staff:
        rules[role] = discord.PermissionOverwrite(
            view_channel=True, connect=True, speak=True, use_voice_activation=True
        )
    for team in SIDES:
        for uid in game[team]:
            own = team == side
            member = g.get_member(uid) or discord.Object(uid)
            rules[member] = discord.PermissionOverwrite(
                view_channel=own,
                connect=own,
                speak=own,
                stream=own,
                use_voice_activation=own,
                send_messages=own,
                read_message_history=own,
            )
    return rules


def signature(overwrites):
    return {
        (isinstance(k, discord.Role), k.id): tuple(p.value for p in v.pair()) for k, v in overwrites.items()
    }


def check(g, ch, game, side, rules):
    require(signature(ch.overwrites) == signature(rules), "Channel overrides changed. Repair permissions.")
    require_perms(ch.permissions_for(g.me), BOT, "managed team channels")
    for team in SIDES:
        for uid in game[team]:
            member = g.get_member(uid)
            if member and not member.guild_permissions.administrator and not member.is_timed_out():
                p = ch.permissions_for(member)
                require(
                    (p.connect and p.view_channel and p.speak and p.stream)
                    if team == side
                    else not (p.connect or p.view_channel),
                    "Participant permissions conflict. Check roles and timeouts.",
                )


async def fetch(g, uid, kind):
    try:
        ch = await g.fetch_channel(uid)
    except discord.NotFound as exc:
        if exc.code == 10003:
            return None
        raise
    require(
        isinstance(ch, kind) and ch.guild.id == g.id and ch.id == uid,
        "Channel identity mismatch. Check the configured server.",
    )
    return ch


def private_voice(channel, managed):
    # Covers the gap before an ID receipt is written, including gateway replay.
    return channel.id in managed or any(
        not isinstance(target, discord.Role) and override.view_channel is not None
        for target, override in channel.overwrites.items()
    )
