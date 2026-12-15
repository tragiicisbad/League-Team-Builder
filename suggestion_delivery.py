"""Discord projection and crash recovery. One leased writer per suggestion."""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime, timedelta

import discord
from discord import ui

import pcl_ui
import suggestion_store as db
from pcl_roles import STAFF_ROLE_NAMES, VERIFIED_ROLE_NAME
from suggestion_store import Invalid
from ticket_activity import restrict_staff_channel

ROLES = dict(
    zip(("admin", "moderator", "verified"), [*STAFF_ROLE_NAMES, VERIFIED_ROLE_NAME])
)
CHANNELS = {
    "panel": "Suggestions",
    "staff": "Private staff log",
    "public": "Announcements",
}
LABELS = {
    "submit": "＋ Submit Suggestion",
    "approve": "Approve",
    "deny": "Deny",
    "veto": "Admin Veto",
    "yes": "Yes",
    "no": "No",
    "accept": "Approve Implementation",
    "defer": "Defer",
    "reject": "Reject",
}
NONE = discord.AllowedMentions.none()
log = logging.getLogger(__name__)


def escape(s):
    return (
        discord.utils.escape_mentions(discord.utils.escape_markdown(s))
        .replace("<", "‹")
        .replace(">", "›")
    )


def tag(n):
    return f"PCL-{n:03}"


def links(r):
    d = r["delivery"]
    return " • ".join(
        f"[{label}](https://discord.com/channels/{r['guild']}/{d[k + '_channel']}/{d[k]})"
        for k, label in (("review", "Staff review"), ("poll", "Community vote"))
        if d.get(k)
    )


def submission(r):
    return f"**{escape(r['title'])}**\nSuggested by {escape(r['display'])}\n\n{escape(r['details'])}"


def review(r):
    d = r["delivery"]
    approvals = r["approvals"]
    count = len(approvals)
    voters = ", ".join(f"<@{a}>" for a in approvals)
    roles = d.get("review_roles", [])
    header = " ".join(f"<@&{rid}>" for rid in roles)
    text = (
        header + "\n\n" if header else ""
    ) + f"## 💡 Community Suggestion · {tag(r['num'])}\n{submission(r)}\n\n"
    text += f"**Staff approval**  {'🟩' * count}{'⬜' * (3 - count)} {count}/3 • {r['denials']} against"
    if voters:
        text += f"\nApproved by {voters}"
    text += "\n**" + r["status"].replace("_", " ").title() + "**"
    if r["deadline"]:
        if r.get("outcome") == "PASSED":
            text += "\nCommunity vote passed"
        text += (
            "\nPublished • " + links(r) + f" • <t:{int(r['deadline'].timestamp())}:R>"
        )
        if r["closed"]:
            pct = f"{r['percent']:.1f}%" if r["percent"] is not None else "—"
            text += (
                f"\nYes {r['yes']} • No {r['no']} • {pct} approval • {r['total']} votes"
            )
        elif "participation" in d:
            text += f"\n{d['participation']} votes so far"
    return text


def card(marker, text, actions, disabled=False):
    root, head = pcl_ui.identity(marker)
    view = ui.LayoutView(timeout=None)
    box = ui.Container(
        ui.TextDisplay(text, id=head), accent_colour=pcl_ui.TEAL, id=root
    )
    if actions:
        buttons = []
        for key in actions:
            style = (
                discord.ButtonStyle.success
                if key in ("approve", "yes", "accept")
                else discord.ButtonStyle.danger
                if key in ("veto", "reject")
                else discord.ButtonStyle.secondary
            )
            buttons.append(
                ui.Button(
                    label=LABELS[key],
                    custom_id="pcl:suggest:" + key,
                    disabled=disabled,
                    style=style,
                )
            )
        box.add_item(ui.ActionRow(*buttons))
    view.add_item(box)
    view.stop()
    return view


def native(ch):
    return bool(
        ch.type == discord.ChannelType.text
        and getattr(discord, "Poll", None)
        and getattr(ch.permissions_for(ch.guild.me), "send_polls", False)
    )


async def destination(guild, cfg, key, cid=None):
    label = CHANNELS[key]
    try:
        ch = await guild.fetch_channel(cid or cfg[key])
    except discord.NotFound as exc:
        if cid and cid != cfg[key] and key != "public" and exc.code == 10003:
            return None  # Confirmed deleted former panel or log destination.
        raise Invalid(f"{label} missing. Check the configured channel.") from None
    except discord.HTTPException:
        raise Invalid(
            f"{label} inaccessible. Check channel selection and View Channel."
        ) from None
    if ch.guild.id != guild.id or ch.type not in (
        discord.ChannelType.text,
        discord.ChannelType.news,
    ):
        raise Invalid(f"Select a server text channel for {label}.")
    for perm in ("view_channel", "read_message_history", "send_messages"):
        if not getattr(ch.permissions_for(guild.me), perm):
            raise Invalid(f"Bot needs {perm.replace('_', ' ')} in {label}.")
    if key == "staff":
        if any(
            target.id != guild.me.id
            and not isinstance(target, discord.Role)
            and overwrite.view_channel
            for target, overwrite in ch.overwrites.items()
        ):
            raise Invalid(
                "Private staff log • remove individual View Channel grants and use the selected staff roles."
            )
        try:
            restrict_staff_channel(ch, guild, {cfg["admin"], cfg["moderator"]})
        except ValueError as e:
            raise Invalid(f"{label} • {e}") from None
    for role in ("admin", "moderator") if key == "staff" else ("verified",):
        obj = guild.get_role(cfg.get(role, 0))
        if not obj or obj.name != ROLES[role]:
            raise Invalid(f"Select the existing {ROLES[role]} role.")
        p = ch.permissions_for(obj)
        if not (p.view_channel and p.read_message_history):
            raise Invalid(
                f"{ROLES[role]} needs View Channel and Read Message History in {label}."
            )
    return ch


async def diagnose(guild, cfg):
    if any(not cfg.get(k) for k in (*CHANNELS, *ROLES)):
        raise Invalid("Select three channels and all three PCL roles.")
    if len({cfg[k] for k in CHANNELS}) != 3:
        raise Invalid("Select three distinct channels.")
    warning = ""
    for key in CHANNELS:
        ch = await destination(guild, cfg, key)
        if key == "staff" and not ch.permissions_for(guild.me).mention_everyone:
            blocked = [
                ROLES[k]
                for k in ("admin", "moderator")
                if not guild.get_role(cfg[k]).mentionable
            ]
            if blocked:
                warning = (
                    f"\n⚠ Reviews still post, but the bot cannot notify {', '.join(blocked)}. "
                    f"Grant the bot Mention Everyone in <#{ch.id}> to notify staff."
                )
    return (
        "Native polls"
        if native(ch)
        else "Button votes • native polls need a regular text channel and Send Polls."
    ) + warning


def tally(raw):
    # discord.py normalizes missing data to zero. Inspect Discord's finalization
    # flag first. Discord omits individual answers with zero votes.
    poll = raw.get("poll") or {}
    data = poll.get("results") or {}
    answers = poll.get("answers", [])
    if (
        [a["poll_media"]["text"] for a in answers] != ["Yes", "No"]
        or poll.get("allow_multiselect")
        or data.get("is_finalized") is not True
        or not isinstance(data.get("answer_counts"), list)
    ):
        raise Invalid(
            "Discord poll unavailable or still counting. Retry after finalization."
        )
    counts = {}
    ids = [a["answer_id"] for a in answers]
    for a in data["answer_counts"]:
        if (
            a["id"] not in ids
            or a["id"] in counts
            or type(a["count"]) is not int
            or a["count"] < 0
        ):
            raise Invalid("Unexpected Discord tally. Check poll.")
        counts[a["id"]] = a["count"]
    return tuple(counts.get(i, 0) for i in ids)


def heading(r):
    return f"📢 PCL | Community Vote · {tag(r['num'])}"


def matches(msg, bot_id, marker, r, mode):
    if msg.author.id != bot_id:
        return False
    if mode == "native":
        return msg.content.startswith(heading(r) + "\n") and msg.poll is not None
    return pcl_ui.marked(msg, marker)


async def sync_message(guild, cfg, r, key, view=None, *, notify=False):
    n = r["num"]
    g = guild.id
    d = r["delivery"]
    poll = key == "poll"
    target = "public" if poll else "staff" if n else "panel"
    channel_key = key + "_channel"
    intent = key + "_intent"
    marker = f"pcl:suggestions:{g}:{n}:{key}"
    mode = d.get("mode") if poll else None
    ch = await destination(guild, cfg, target, d.get(channel_key))
    msg = None
    if ch and d.get(key):
        try:
            msg = await ch.fetch_message(d[key])
        except discord.NotFound as exc:
            if poll or exc.code != 10008:
                raise Invalid(
                    "Managed message unavailable. Restore access and retry. Polls are never replaced."
                ) from None
        if msg and not matches(msg, guild.me.id, marker, r, mode):
            raise Invalid("Message ownership mismatch. Check the configured channel.")
    elif ch and d.get(intent):
        after = datetime.fromtimestamp(d[intent] - 60, UTC)
        async for item in ch.history(limit=None, after=after):
            if matches(item, guild.me.id, marker, r, mode):
                msg = item
                break
    if not poll and (ch is None or ch.id != cfg[target]):
        new = await destination(guild, cfg, target)
        if msg:
            await msg.delete()
        ch, msg = new, None
        d.pop(intent, None)
        d.pop(key, None)
    if poll and not mode:
        mode = d["mode"] = "native" if native(ch) else "buttons"
    if poll and mode == "buttons":
        deadline = r["deadline"] or (
            (msg.created_at if msg else discord.utils.utcnow()) + timedelta(days=1)
        )
        prefix = "Closed" if r["closed"] else "Ends"
        view = card(
            marker,
            heading(r)
            + "\n"
            + submission(r)
            + f"\n\n**Should PCL implement this suggestion?**\n{prefix} <t:{int(deadline.timestamp())}:R>",
            ["yes", "no"],
            bool(r["closed"]),
        )
    if msg:
        if view and not pcl_ui.current(msg, view):
            await msg.edit(view=view, allowed_mentions=NONE)
    else:
        d.pop(key, None)
        d[channel_key] = ch.id
        d.setdefault(intent, discord.utils.utcnow().timestamp())
        await asyncio.to_thread(db.checkpoint, g, n, d, "send " + key)
        nonce = hashlib.sha256(f"{marker}:{d[intent]}".encode()).hexdigest()[:24]
        kwargs = {"allowed_mentions": NONE, "nonce": nonce}
        if notify and target == "staff" and r["status"] == db.PENDING:
            kwargs["allowed_mentions"] = discord.AllowedMentions(
                everyone=False,
                users=False,
                replied_user=False,
                roles=[discord.Object(id=cfg[k]) for k in ("admin", "moderator")],
            )
        if mode == "native":
            ballot = discord.Poll(
                question="Should PCL implement this suggestion?",
                duration=timedelta(hours=24),
                multiple=False,
            )
            ballot.add_answer(text="Yes")
            ballot.add_answer(text="No")
            try:
                msg = await ch.send(
                    heading(r) + "\n" + submission(r),
                    poll=ballot,
                    suppress_embeds=True,
                    **kwargs,
                )
            except discord.HTTPException as exc:
                if (
                    exc.status not in (400, 403)
                    or exc.code in (50001, 50013)
                    and not ch.permissions_for(guild.me).send_messages
                ):
                    raise
                d["mode"] = "buttons"
                await asyncio.to_thread(
                    db.checkpoint, g, n, d, "native poll declined, use buttons"
                )
                return await sync_message(guild, cfg, r, key)
        else:
            msg = await ch.send(view=view, **kwargs)
    if d.get(key) != msg.id:
        d[key] = msg.id
        d.pop(intent, None)
        end = (
            msg.created_at + timedelta(hours=24)
            if mode == "buttons"
            else msg.poll.expires_at
            if poll
            else None
        )
        if poll and not end:
            raise Invalid("Poll deadline unavailable. Retry to reconcile.")
        await asyncio.to_thread(db.checkpoint, g, n, d, "published " + key, end)
    return msg


async def reconcile(guild, cfg, r):
    g, n = guild.id, r["num"]
    marker = f"pcl:suggestions:{g}:{n}:review"
    if not n:
        text = (
            "## 💡 PCL | Community Suggestions\nHave an idea to improve PCL? Submit it for staff review.\n"
            "Approved ideas go to a 24-hour community vote. Your Discord name will appear with your idea."
        )
        if not cfg["enabled"]:
            text += "\n**Submissions paused**"
        await sync_message(
            guild, cfg, r, "review", card(marker, text, ["submit"], not cfg["enabled"])
        )
        return 300
    if r["status"] == db.PUBLISH:
        # Freeze staff controls even if poll delivery needs a later retry.
        # A lost review channel must not strand an already approved ballot.
        try:
            await sync_message(
                guild,
                cfg,
                r,
                "review",
                card(marker, review(r), ["approve", "deny", "veto"], True),
            )
        except (Invalid, discord.HTTPException) as exc:
            log.warning("Suggestion %s review pending: %s", n, type(exc).__name__)
    if r["status"] in (db.PUBLISH, db.ACTIVE):
        msg = await sync_message(guild, cfg, r, "poll")
        r.update(await asyncio.to_thread(db.read, g, n))
        if r["deadline"] <= discord.utils.utcnow():
            counts = None
            if r["delivery"]["mode"] == "native":
                counts = tally(
                    await msg.channel._state.http.get_message(msg.channel.id, msg.id)
                )
            await asyncio.to_thread(db.close, g, n, counts)
            r.update(await asyncio.to_thread(db.read, g, n))
        elif msg.poll:
            r["delivery"]["participation"] = msg.poll.total_votes
    if (
        r["closed"]
        and r["delivery"]["mode"] == "buttons"
        and not r["delivery"].get("disabled")
    ):
        await sync_message(guild, cfg, r, "poll")
        r["delivery"]["disabled"] = True
        await asyncio.to_thread(db.checkpoint, g, n, r["delivery"], "ballot disabled")
    notify = False
    delivery = r["delivery"]
    if delivery.pop("notify", None) and not delivery and r["status"] == db.PENDING:
        notify = await asyncio.to_thread(db.take_notification, g, n, cfg["revision"])
        if notify:
            delivery["review_roles"] = [cfg["admin"], cfg["moderator"]]
    final = r["status"] in (db.FINAL, "DEFERRED")
    actions = list(db.DECISIONS) if final else ["approve", "deny", "veto"]
    await sync_message(
        guild,
        cfg,
        r,
        "review",
        card(marker, review(r), actions, not final and r["status"] != db.PENDING),
        notify=notify,
    )
    if r["status"] == db.ACTIVE:
        return max(1, min(90, (r["deadline"] - discord.utils.utcnow()).total_seconds()))
    return 600 if r["status"] in (db.PENDING, db.FINAL, "DEFERRED") else None


async def process(guild, n):
    g = guild.id
    lease = await asyncio.to_thread(db.lease, g, n)
    if not lease:
        return
    try:
        cfg = await asyncio.to_thread(db.settings, g)
        row = await asyncio.to_thread(db.read, g, n)
        error = None
        try:
            delay = await reconcile(guild, cfg, row)
        except Exception as exc:  # noqa: BLE001 - retain work across API and storage outages
            delay = max(
                getattr(exc, "retry_after", 0) or 0,
                min(3600, 30 * 2 ** min(row["failures"], 7)),
            )
            error = (
                str(exc)
                if isinstance(exc, Invalid)
                else f"{type(exc).__name__} • check channel access and retry"
            )
            log.warning("Suggestions %s/%s: %s", g, n, error)
        await asyncio.to_thread(db.finish, g, n, row["revision"], delay, error)
    finally:
        await asyncio.to_thread(lease.close)
