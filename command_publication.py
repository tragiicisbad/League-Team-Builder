"""Fail-closed Discord permission checks and resumable managed card reconciliation."""
import hashlib
import time
import uuid

import discord

import command_catalog as catalog
import pcl_ui

NAMES = {"player": "📘・player-commands", "staff": "🔒・staff-commands"}
DENY = ("send_messages", "send_messages_in_threads", "create_public_threads", "create_private_threads",
        "add_reactions", "send_polls", "attach_files", "manage_channels", "manage_messages",
        "manage_roles", "manage_webhooks", "manage_threads", "use_application_commands")
BUTTON = "pcl:command-directory:restricted:v1"


class Unsafe(Exception):
    """Only fixed, display-safe messages belong here."""


def roles(guild, app):
    ids = []
    for name in (app.VERIFIED_ROLE_NAME, *app.STAFF_ROLE_NAMES):
        matches = [role for role in guild.roles if role.name == name and role != guild.default_role]
        if len(matches) != 1 or matches[0].managed:
            raise Unsafe("Missing or ambiguous Verified or staff role. Check server roles.")
        if name == app.VERIFIED_ROLE_NAME and matches[0].permissions.administrator:
            raise Unsafe("Verified grants Administrator. Secure the role before publication.")
        ids.append(matches[0].id)
    if len(ids) < 2 or len(set(ids)) != len(ids):
        raise Unsafe("Distinct player and staff roles required.")
    return ids


def overrides(guild, ids, audience):
    read = dict(view_channel=True, read_message_history=True)
    mapping = {guild.default_role: discord.PermissionOverwrite(
        view_channel=False, read_message_history=False, **dict.fromkeys(DENY, False)),
        guild.me: discord.PermissionOverwrite(**read, send_messages=True, embed_links=True,
                                              manage_roles=True, manage_channels=True)}
    for uid in ids[1:] if audience == "staff" else ids:
        role = guild.get_role(uid)
        if not role:
            raise Unsafe("Directory role missing.")
        mapping[role] = discord.PermissionOverwrite(**read)
    return mapping


def validate(channel, guild, ids, audience):
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id or channel.is_news():
        raise Unsafe("Select a standard text channel in this server.")
    actual = channel.overwrites
    base = actual.get(guild.default_role)
    if not base or base.view_channel is not False or any(getattr(base, k) is not False for k in DENY):
        raise Unsafe("Deny public visibility, posting and management on @everyone.")
    allowed = set(ids[1:] if audience == "staff" else ids)
    for target, overwrite in actual.items():
        if target.id == guild.me.id:
            continue
        if target.id not in allowed and overwrite.view_channel:
            raise Unsafe("Unexpected role or member visibility.")
        if any(getattr(overwrite, k) for k in DENY):
            raise Unsafe("Unexpected posting or management override.")
        if target.id != guild.id and target.id not in allowed:
            raise Unsafe("Remove unexpected permission overrides before adoption.")
    for uid in allowed:
        role = guild.get_role(uid)
        if not role or role not in actual or not actual[role].view_channel:
            raise Unsafe("Required role access is missing.")
        effective = channel.permissions_for(role)
        if not effective.read_message_history:
            raise Unsafe("Required role cannot read history.")
    bot = channel.permissions_for(guild.me)
    if not all(getattr(bot, k) for k in ("view_channel", "read_message_history", "send_messages",
                                         "embed_links", "manage_roles", "manage_channels")):
        raise Unsafe("Bot needs channel access, history, sending, embeds and channel and role management.")
    return channel


async def fetch(guild, cid):
    try:
        return await guild.fetch_channel(cid)
    except discord.NotFound as exc:
        if exc.code != 10003:
            raise
        return None


def marker(channel, slot):
    return f"pcl-directory/{channel.id}/{slot['token']}"


def owned(message, channel, slot):
    return (message.author.id == channel.guild.me.id and message.channel.id == channel.id
            and not message.webhook_id and pcl_ui.marked(message, marker(channel, slot)))


async def locate(channel, slot):
    if mid := slot.get("id"):
        try:
            message = await channel.fetch_message(mid)
        except discord.NotFound as exc:
            if exc.code == 10008:
                return None
            raise
        if message.id != mid or not owned(message, channel, slot):
            raise Unsafe("Managed post ownership mismatch. Check the selected destination.")
        return message
    if not slot.get("sending"):
        return None
    # A successful send may have lost its HTTP response or database checkpoint.
    async for message in channel.history(limit=None):
        if owned(message, channel, slot):
            return message


async def withdraw(channel, slots):
    failed = False
    for slot in slots:
        try:
            message = await locate(channel, slot)
            if message:
                view = catalog.render(["Directory paused."], marker(channel, slot))
                if not pcl_ui.current(message, view):
                    await message.edit(view=view, allowed_mentions=pcl_ui.NONE)
        except (discord.HTTPException, Unsafe):
            failed = True
    if failed:
        raise Unsafe("Redaction incomplete. Secure the channel and check managed message access.")


async def configure(guild, app, state, plan, save):
    """Checkpoint the intent first. Topic tokens recover interrupted channel creation."""
    if roles(guild, app) != plan["roles"]:
        raise Unsafe("Roles changed. Reopen setup.")
    category = await fetch(guild, plan["category"])
    if not isinstance(category, discord.CategoryChannel):
        raise Unsafe("Choose an existing category.")
    destinations = {}
    for audience in NAMES:
        cid = plan.get(audience)
        if cid:
            channel = validate(await fetch(guild, cid), guild, plan["roles"], audience)
            if channel.category_id != category.id:
                raise Unsafe("Choose destinations in the selected category.")
            destinations[audience] = channel
    if len({ch.id for ch in destinations.values()}) != len(destinations):
        raise Unsafe("Select two different channels.")
    state["plan"] = plan
    await save()
    for audience, name in NAMES.items():
        if audience in destinations:
            continue
        token = f"PCL command reference • {plan['token']}-{audience}"
        try:
            channels = await guild.fetch_channels()
        except discord.InvalidData:
            # One unsupported Discord channel type can abort bulk parsing.
            rows = await guild._state.http.get_all_guild_channels(guild.id)
            if not rows or not all(row.get("name") and row.get("id") for row in rows):
                raise Unsafe("Incomplete channel inventory.")
            channels = [await guild.fetch_channel(int(row["id"])) for row in rows
                        if row["name"] == name or row.get("topic") == token]
        prior = [c for c in channels if getattr(c, "topic", None) == token]
        if len(prior) > 1 or (not prior and any(c.name == name for c in channels)):
            raise Unsafe("Existing channel found. Explicitly select a safe channel or resolve the name conflict.")
        if prior:
            channel = prior[0]
        else:
            channel = await guild.create_text_channel(name, category=category, topic=token,
                overwrites=overrides(guild, plan["roles"], audience), reason="Confirmed PCL command directory")
        if channel.category_id != category.id:
            raise Unsafe("Unexpected channel category.")
        destinations[audience] = validate(channel, guild, plan["roles"], audience)
        plan[audience] = channel.id
        await save()
        if channel.topic == token:
            await channel.edit(topic="PCL command reference")
    for audience in NAMES:
        old = state.get(audience)
        if old and old != plan[audience]:
            channel = await fetch(guild, old)
            if channel:
                await withdraw(channel, state["slots"][audience])
            state["slots"][audience] = []
    state.update(plan, enabled=True, revision=state.get("revision", 0)+1)
    state.setdefault("slots", {a: [] for a in NAMES})
    state.pop("plan", None)
    await save()


def viewer():
    return discord.ui.Button(label="View Restricted Commands", custom_id=BUTTON, style=discord.ButtonStyle.primary)


async def reconcile(guild, app, state, inventory, save, *, audit=False):
    destinations = {}
    issue = None
    for audience in ("staff", "player"):
        channel = await fetch(guild, state[audience])
        if channel is None:
            issue = Unsafe("Channel missing. Use setup to select or create its replacement.")
            continue
        try:
            if roles(guild, app) != state["roles"]:
                raise Unsafe("Directory roles changed. Confirm the new roles in setup.")
            destinations[audience] = validate(channel, guild, state["roles"], audience)
        except Unsafe as exc:
            await withdraw(channel, state["slots"][audience])
            issue = exc
    if issue:
        raise issue
    if audit:
        return
    # First invalidate obsolete cards across both audiences. Never publish to
    # another audience while an old, more permissive reference still exists.
    jobs = []
    for audience, channel in destinations.items():
        slots = state["slots"][audience]
        desired = catalog.cards(inventory, audience)
        # Append new categories instead of rewriting an entire channel when
        # one sorts near the beginning. Keep continuation pages contiguous.
        order = state.setdefault("order", {}).setdefault(audience, [])
        categories = inventory.entries[audience]
        order[:] = [key for key in order if key in categories] + sorted(set(categories) - set(order))
        desired = {key: desired[key] for key in sorted(
            desired, key=lambda key: order.index(key.rsplit("/", 1)[0]))}
        messages = []
        for slot in list(slots):
            msg = await locate(channel, slot)
            if msg and slot.get("category") not in desired:
                await msg.delete()
                slots.remove(slot)
                await save()
            elif msg:
                slot["id"] = msg.id
                messages.append(msg)
            else:
                slots.remove(slot)
        # Stable positions matter in a scroll-only directory. After a middle
        # deletion reuse the surviving message IDs and append only the deficit.
        while len(slots) < len(desired):
            slots.append({"token": uuid.uuid4().hex})
            messages.append(None)
        for slot, msg, (key, lines) in zip(slots, messages, desired.items()):
            button = viewer() if audience == "staff" and key == "Administration/1" else None
            view = catalog.render(lines, marker(channel, slot), button)
            digest = hashlib.sha256(pcl_ui.fingerprint(view.to_components()).encode()).hexdigest()
            changed = not msg or not pcl_ui.current(msg, view)
            if msg and changed:
                # Remove transferred or newly hidden invocations before adding replacements.
                before = set(pcl_ui.text(msg).splitlines())
                after = set("\n".join(lines).splitlines())
                if any(line.startswith(("`", "Aliases ", "Examples ")) and line not in after for line in before):
                    await withdraw(channel, [slot])
            if changed:
                jobs.append((channel, audience, slot, msg, view, digest))
            else:
                slot["hash"] = digest
            slot.update(category=key, viewer=bool(button))
        await save()
    for channel, audience, slot, msg, view, digest in jobs:
        if roles(guild, app) != state["roles"]:
            raise Unsafe("Role change interrupted publication.")
        validate(await fetch(guild, channel.id), guild, state["roles"], audience)
        if msg:
            post = await msg.edit(view=view, allowed_mentions=pcl_ui.NONE)
        else:
            slot["sending"] = True
            await save()
            post = await channel.send(view=view, allowed_mentions=pcl_ui.NONE)
        if not owned(post, channel, slot) or not pcl_ui.current(post, view):
            raise Unsafe("Could not verify the published directory card.")
        slot.pop("sending", None)
        slot.update(id=post.id, hash=digest)
        await save()
    state.update(last=int(time.time()), error="", edits=len(jobs))
    await save()
