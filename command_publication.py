"""Fail-closed Discord permission checks and resumable managed card reconciliation."""
import hashlib
import time
import uuid

import discord

import command_catalog as catalog
import command_permissions as permissions
from command_permissions import DENY, Unsafe, validate
import pcl_ui

NAMES = {"player": "📘・player-commands", "staff": "🔒・staff-commands"}
BUTTON = "pcl:command-directory:restricted:v1"


def resolve(guild, app, choices=None):
    ids, ambiguous = [], []
    for name in (app.VERIFIED_ROLE_NAME, *app.STAFF_ROLE_NAMES):
        matches = [role for role in guild.roles if role.name == name and role != guild.default_role and not role.managed]
        if not matches:
            raise Unsafe(f"{name} role could not be found. Check the server's role names.")
        if len(matches) > 1:
            ambiguous.append(name)
            matches = [r for r in matches if r.id == (choices or {}).get(name)]
            if not matches:
                ids.append(None)
                continue
        if name == app.VERIFIED_ROLE_NAME and matches[0].permissions.administrator:
            raise Unsafe("Verified grants Administrator. Secure the role before publication.")
        ids.append(matches[0].id)
    return ids, ambiguous


def roles(guild, app, choices=None):
    ids, ambiguous = resolve(guild, app, choices)
    if None in ids:
        raise Unsafe(f"Multiple roles named {' or '.join(ambiguous)}. Select the intended role in setup.")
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


async def check_cache(guild):
    """Never plan against a gateway cache that disagrees with Discord."""
    def signature(roles):
        return {(r.id, r.name, r.permissions.value, r.managed) for r in roles}

    if signature(await guild.fetch_roles()) != signature(guild.roles):
        raise Unsafe("Server roles changed. Wait for Discord to update and reopen setup.")
    me = guild.me
    live = await guild.fetch_member(me.id) if me else None
    if not live or live.id != me.id or live.roles != me.roles:
        raise Unsafe("Bot membership changed. Wait for Discord to update and retry.")


async def review(guild, plan):
    await check_cache(guild)
    result = {}
    if plan.get("player") == plan.get("staff"):
        raise Unsafe("Select two different channels.")
    for audience in NAMES:
        try:
            channel = await fetch(guild, plan[audience])
        except discord.Forbidden as exc:
            raise Unsafe(f"The bot cannot read <#{plan[audience]}>. Grant View Channel there.") from exc
        if channel is None or channel.id != plan[audience]:
            raise Unsafe(f"Selected {audience} channel is missing. Choose another existing destination.")
        item = permissions.inspect(channel, guild, plan["roles"], audience)
        item["synced"] = False
        parent = None
        if item["parent"]:
            try:
                parent = await fetch(guild, item["parent"])
            except discord.Forbidden:
                # A child can be accessible without access to its category.
                item["synced"] = None
            item["synced"] = permissions.snapshot(parent) == item["before"] if parent else None
        if item["changes"] and not item["problem"]:
            me = guild.me
            available = me.guild_permissions.value
            if parent:
                available |= parent.permissions_for(me).value
            direct = [me, *me.roles]
            if not any(channel.overwrites_for(role).manage_roles for role in direct):
                required = 0
                for key, pair in item["changes"].items():
                    old = item["before"].get(key, [0, 0])
                    required |= (pair[0] ^ old[0]) | (pair[1] ^ old[1])
                missing = [k.replace("_", " ") for k, bit in permissions.BITS.items() if bit & required & ~available]
                if missing:
                    item["problem"] = (f"Grant the bot a Manage Roles override in <#{channel.id}> "
                                       f"to change {', '.join(sorted(missing))}.")
        result[audience] = item
    return result


async def rollback(guild, attempt):
    """Undo only writes whose targets still match this operation's proposed values."""
    skipped = []
    for audience, key in reversed(attempt["attempted"]):
        item = attempt["review"][audience]
        try:
            channel = await fetch(guild, item["id"])
            permissions.check_channel(channel, guild)
            active = permissions.snapshot(channel).get(key)
            original = item["before"].get(key)
            if active == original:
                continue
            if active != item["changes"][key] or channel.category_id != item["parent"]:
                skipped.append([audience, key])
                continue
            await permissions.write(guild, channel.id, key, original)
        except (discord.HTTPException, Unsafe, OSError):
            skipped.append([audience, key])
    attempt.update(status="partial" if skipped else "rolled back", skipped=skipped)


async def adopt(guild, app, state, plan, save):
    items = await review(guild, plan)
    if items != plan.get("review"):
        raise Unsafe("Permissions or channel settings changed. Reopen setup to review the new changes.")
    for item in items.values():
        if item["problem"]:
            raise Unsafe(item["problem"])
    # A former staff destination must never become readable by players while
    # it still contains staff cards, even during a failed destination swap.
    if state.get("staff") == plan["player"] or (
            state.get("staff") == plan["staff"] and items["staff"]["changes"]):
        await withdraw(await fetch(guild, state["staff"]), state["slots"]["staff"])
    attempt = dict(review=items, attempted=[], status="applying")
    state["permission_attempt"] = attempt
    await save()
    try:
        for audience, item in items.items():
            expected = dict(item["before"])
            for key, pair in item["changes"].items():
                channel = await fetch(guild, item["id"])
                current = permissions.inspect(channel, guild, plan["roles"], audience)
                if (current["before"] != expected or current["parent"] != item["parent"]
                        or current["roles"] != item["roles"]):
                    raise Unsafe("Permissions changed during setup. Review the updated destinations.")
                attempt["attempted"].append([audience, key])
                await save()
                await permissions.write(guild, channel.id, key, pair)
                expected[key] = pair
        await check_cache(guild)
        if roles(guild, app, plan.get("choices")) != plan["roles"]:
            raise Unsafe("Directory roles changed during setup.")
        for audience, item in items.items():
            channel = validate(await fetch(guild, item["id"]), guild, plan["roles"], audience)
            if channel.category_id != item["parent"] or permissions.snapshot(channel) != {
                    **item["before"], **item["changes"]}:
                raise Unsafe("Channel settings changed. Reopen setup and review permissions.")
        attempt["status"] = "verified"
        await save()
    except Exception as exc:
        await rollback(guild, attempt)
        await save()
        reason = str(exc) if isinstance(exc, Unsafe) else (
            f"Check Manage Roles and the bot's permissions in <#{item['id']}>.")
        outcome = "Some changes need review." if attempt["skipped"] else "Changes rolled back."
        raise Unsafe(f"{reason} {outcome} Reopen setup.") from exc


async def configure(guild, app, state, plan, save):
    """Channel creation is opt-in. An adoption never enters the creation loop."""
    if roles(guild, app, plan.get("choices")) != plan["roles"]:
        raise Unsafe("Roles changed. Reopen setup.")
    creating = plan.get("mode") == "create"
    if creating:
        await check_cache(guild)
        category = await fetch(guild, plan["category"])
        if not isinstance(category, discord.CategoryChannel) or category.guild.id != guild.id:
            raise Unsafe("Choose an existing category.")
    elif not all(plan.get(a) for a in NAMES):
        raise Unsafe("Select both existing text channels first.")
    state["plan"] = plan
    await save()
    if not creating:
        await adopt(guild, app, state, plan, save)
    for audience, name in NAMES.items():
        if plan.get(audience):
            if creating:
                existing = validate(await fetch(guild, plan[audience]), guild, plan["roles"], audience)
                if existing.category_id != category.id:
                    raise Unsafe("Creation was interrupted. Select the original category or use existing channels.")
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
        validate(channel, guild, plan["roles"], audience)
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
    for audience in NAMES:
        if state.get(audience) and state[audience] != plan[audience]:
            state["slots"][audience] = []
    state.update({k: plan.get(k) for k in ("category", "choices", "roles", *NAMES)},
                 enabled=True, revision=state.get("revision", 0)+1)
    state.setdefault("slots", {a: [] for a in NAMES})
    state.pop("plan", None)
    await save()


def viewer():
    return discord.ui.Button(label="View Restricted Commands", custom_id=BUTTON, style=discord.ButtonStyle.primary)


async def reconcile(guild, app, state, inventory, save, *, audit=False):
    destinations = {}
    issue = cache_error = None
    try:
        await check_cache(guild)
    except Unsafe as exc:
        cache_error = exc
    for audience in ("staff", "player"):
        try:
            channel = await fetch(guild, state[audience])
        except discord.Forbidden:
            issue = Unsafe(f"The bot cannot read the {audience} directory. Restore View Channel in <#{state[audience]}>.")
            continue
        if channel is None:
            issue = Unsafe("Channel missing. Use setup to select or create its replacement.")
            continue
        try:
            if cache_error:
                raise cache_error
            if roles(guild, app, state.get("choices")) != state["roles"]:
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
        if roles(guild, app, state.get("choices")) != state["roles"]:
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
