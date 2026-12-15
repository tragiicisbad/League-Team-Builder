"""Directory-specific permission policy. Keep unrelated overwrite bits intact."""
import hashlib
import json

import discord

DENY = ("send_messages", "send_messages_in_threads", "create_public_threads", "create_private_threads",
        "add_reactions", "send_polls", "attach_files", "manage_channels", "manage_messages",
        "manage_roles", "manage_webhooks", "manage_threads", "use_application_commands")
READ = ("view_channel", "read_message_history")
PUBLISH = READ + ("send_messages", "embed_links")
BITS = {k: getattr(discord.Permissions, k).flag for k in set(DENY + PUBLISH)}


class Unsafe(Exception):
    """Only display-safe messages belong here."""


def snapshot(channel):
    # discord.py's public overwrites mapping can omit uncached members.
    return {f"{o.type}:{o.id}": [o.allow, o.deny] for o in channel._overwrites}


def target(key, guild):
    kind, uid = key.split(":")
    if int(uid) == guild.id:
        return "@everyone"
    return f"<@{uid}>" if kind == "1" else f"<@&{uid}>"


def effective(base, pair):
    allow, deny = pair
    return (base & ~deny) | allow


def check_channel(channel, guild):
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id or channel.is_news():
        raise Unsafe("Select an existing standard text channel in this server.")


def inspect(channel, guild, ids, audience):
    """Solve for arbitrary overlapping non-administrator roles, including future members."""
    check_channel(channel, guild)
    everyone = f"0:{guild.id}"
    bot = f"1:{guild.me.id}"
    before = snapshot(channel)
    after = dict(before)
    readers = set(ids[1:] if audience == "staff" else ids)
    if guild.default_role.permissions.administrator:
        raise Unsafe("@everyone grants Administrator. Restrict that role before setup.")
    # Integration roles tied exclusively to this bot cannot be assigned to readers.
    ordinary = {r.id: r.permissions.value for r in guild.roles
                if not r.permissions.administrator and getattr(r.tags, "bot_id", None) != guild.me.id}
    if any(not guild.get_role(uid) for uid in ids):
        raise Unsafe("Directory role removed. Reopen setup to review roles.")

    def pair(key):
        return after.get(key, [0, 0])

    def set_bit(key, bit, value):
        allow, deny = pair(key)
        after[key] = [(allow & ~bit) | (bit if value is True else 0),
                      (deny & ~bit) | (bit if value is False else 0)]

    # A role allow wins over *all* role denies. A member override wins last.
    # Remove only exceptions that would defeat the policy, even for uncached users.
    view, history = (BITS[k] for k in READ)
    # Discord suppresses Attach Files when sending is denied. Thread sending
    # is also disabled, so an inherited attachment bit needs no separate edit.
    blocked = sum(BITS[k] for k in DENY if k != "attach_files")
    for key, (allow, deny) in before.items():
        if key in (bot, everyone):
            continue
        kind, uid = map(int, key.split(":"))
        if not kind and uid not in ordinary and guild.get_role(uid):
            continue  # Administrator bypass or our bot integration
        strip = blocked | (0 if not kind and uid in readers else view)
        # Preserve individual restrictions for current non-readers. A reader
        # who later gains a role will be checked again by the monitor.
        member = guild.get_member(uid) if kind else None
        if member and not member.guild_permissions.administrator and any(r.id in readers for r in member.roles):
            deny &= ~(view | history)
        after[key] = [allow & ~strip, deny]

    base = guild.default_role.permissions.value
    # A neutral base is safe if no untrusted role can inherit visibility.
    outsiders = [uid for uid in ordinary if uid not in readers]
    if any(effective(effective(base | ordinary[uid], pair(everyone)), pair(f"0:{uid}")) & view
           for uid in outsiders):
        set_bit(everyone, view, False)

    for name in DENY:
        if name == "attach_files":
            continue
        bit = BITS[name]
        # An unrelated role can contribute a guild grant to any reader.
        grant = any(mask & bit and not pair(f"0:{uid}")[1] & bit for uid, mask in ordinary.items())
        if effective(base | (bit if grant else 0), pair(everyone)) & bit and any(
                not pair(f"0:{uid}")[1] & bit for uid in readers if uid in ordinary):
            set_bit(everyone, bit, False)

    for uid in sorted(readers.intersection(ordinary)):
        key = f"0:{uid}"
        for bit in (view, history):
            inherited = effective(base | ordinary[uid], pair(everyone))
            # Another role may explicitly deny an inherited grant.
            if not effective(inherited, pair(key)) & bit or (
                    not pair(key)[0] & bit and any(pair(f"0:{r}")[1] & bit
                                                  for r in ordinary if r != guild.id)):
                set_bit(key, bit, True)

    # Preserve the bot before tightening @everyone or any overlapping role.
    me = guild.me
    current = channel.permissions_for(me)
    if not current.administrator:
        merged = [0, 0]
        for role in me.roles:
            if role.id != guild.id:
                a, d = pair(f"0:{role.id}")
                merged[0] |= a
                merged[1] |= d
        projected = effective(effective(me.guild_permissions.value, pair(everyone)), merged)
        for name in PUBLISH + ("manage_roles",):
            bit = BITS[name]
            if name == "manage_roles" and not current.manage_roles:
                continue
            if not effective(projected, pair(bot)) & bit:
                set_bit(bot, bit, True)

    order = [bot, everyone] + sorted(k for k in after if k not in (bot, everyone))
    changes = {k: after[k] for k in order if k in after and before.get(k) != after[k]}
    problem = ""
    if changes and not current.manage_roles:
        problem = f"The bot needs View Channel and Manage Roles in <#{channel.id}> to fix permissions."
    elif len(after) > 100:
        problem = f"<#{channel.id}> would exceed Discord's channel overwrite limit."
    signature = sorted((r.id, r.permissions.value, r.name, r.managed) for r in guild.roles)
    signature.append(sorted(r.id for r in me.roles))
    return dict(id=channel.id, parent=channel.category_id, before=before, changes=changes,
                roles=hashlib.sha256(json.dumps(signature).encode()).hexdigest(), problem=problem)


def differences(item, guild):
    def label(pair, bit):
        return "Allow" if pair[0] & bit else "Deny" if pair[1] & bit else "Neutral"

    for key, proposed in item["changes"].items():
        old = item["before"].get(key, [0, 0])
        for name in sorted(BITS):
            bit = BITS[name]
            was, now = label(old, bit), label(proposed, bit)
            if was != now:
                yield f"{target(key, guild)} · {name.replace('_', ' ')} · {was} → {now}"


def validate(channel, guild, ids, audience):
    item = inspect(channel, guild, ids, audience)
    if item["changes"]:
        change = next(differences(item, guild))
        raise Unsafe(f"<#{channel.id}> needs repair. {change}. Use Fix permissions.")
    if not all(getattr(channel.permissions_for(guild.me), name) for name in PUBLISH):
        raise Unsafe(f"Check the bot's view, history, send and embed access in <#{channel.id}>.")
    return channel


async def write(guild, cid, key, pair):
    # A single target per request avoids replacing the whole channel overwrite list.
    kind, uid = map(int, key.split(":"))
    http = guild._state.http
    reason = "Administrator-confirmed PCL directory permissions"
    if pair is None:
        await http.delete_channel_permissions(cid, uid, reason=reason)
    else:
        await http.edit_channel_permissions(cid, uid, str(pair[0]), str(pair[1]), kind, reason=reason)
