"""Private dashboard routes. Session data is captured by each rendered Page."""

import asyncio
from collections import Counter
from datetime import date

import discord

import self_management
import staff_audit as audit
import staff_audit_read as ledger
from staff_dashboard_views import Denied, Page, private


def child(p, name="Audit Center"):
    return Page(p.service, p.guild, p.actor, name, parent=p.refresh)


def stamp(value):
    return f"<t:{int(value.timestamp())}:f>" if value else "Unavailable"


def who(uid):
    return f"<@{uid}>" if uid else "System or unattributed"


def summary(filters):
    return (
        " • ".join(
            (
                f"{k.title()} <@{v}>"
                if k in ("actor", "target")
                else k.replace("_", " ").title()
                if v is True
                else f"{k.replace('_', ' ').title()} {discord.utils.escape_markdown(str(v))}"
            )
            for k, v in filters.items()
            if v is not None
        )
        or "Last 7 days"
    )


def options(values):
    return {v: v.title() for v in values}


def total(rows, **conditions):
    return sum(r["n"] for r in rows if all(r[k] == v for k, v in conditions.items()))


async def center(p, i, period="Last 7 days"):
    f = {"period": period}
    p.refresh = lambda j: center(child_back(p), j, period)
    rows = await asyncio.to_thread(ledger.fetch, p.guild.id, f, group=True)
    actors = {r["actor"] for r in rows if r["actor"]}
    p.embed.description = (
        f"**{period}** · {total(rows)} events · {len(actors)} recorded staff\n"
        "-# Partial historical coverage · UTC"
    )
    for cat in ("Players", "Verification", "Tickets", "Matches"):
        count = total(rows, category=cat)
        if count:
            p.section(
                f"**{cat}** · {count} events",
                "View",
                lambda j, c=cat: history(child(p), j, **f, category=c),
            )
    p.section(
        f"**Self-actions** · {total(rows, self_action=True)}",
        "Review",
        lambda j: history(child(p), j, **f, self_action=True),
    )
    issues = " · ".join(
        f"{total(rows, outcome=x)} {x}" for x in ("failed", "pending", "unconfirmed")
    )
    outstanding = sum(r.get("outstanding", 0) for r in rows)
    if outstanding:
        p.button(
            f"Role sync ({outstanding})",
            lambda j: history(child(p), j, **f, sync=True),
            1,
        )
    p.section(issues, "Inspect", lambda j: history(child(p), j, **f, issues=True))
    p.select(
        "Reporting period",
        options(ledger.PERIODS),
        lambda j, v: center(child_back(p), j, v),
        0,
    )
    p.button("Search history", lambda j: history(child(p), j, **f), 1)
    p.button(
        "Staff activity", lambda j: productivity(child(p, "Staff activity"), j, f), 1
    )
    p.button("Retention", lambda j: retention(child(p, "Retention"), j), 1)
    await p.show(i)


def child_back(p):
    return Page(p.service, p.guild, p.actor, p.module, parent=p.parent)


async def retention(p, i):
    p.refresh = lambda j: retention(child_back(p), j)
    data = await asyncio.to_thread(ledger.diagnostics, p.guild.id)
    p.embed.description = (
        f"Two calendar months · UTC\nOldest visible event · {stamp(data['oldest'])}\n"
        f"Last cleanup · {stamp(data['cleaned'])}\nExpired in batch · {data['removed'] or 0}\n"
        f"Outstanding failure · {stamp(data['failure']) if data['failure'] else 'None recorded'}"
    )
    await p.show(i)


async def productivity(p, i, f, offset=0):
    p.refresh = lambda j: productivity(child_back(p), j, f, offset)
    rows = await asyncio.to_thread(ledger.fetch, p.guild.id, f, group=True)
    humans = [r for r in rows if r["actor"]]
    counts = Counter()
    for r in humans:
        counts[r["actor"]] += r["n"]
    lines = [
        summary(f),
        (
            f"{len(counts)} staff · {total(humans)} attributed events · "
            f"{total(rows) - total(humans)} automated or unknown (excluded)"
        ),
        "-# Recorded activity only. Counts overlap and do not measure performance.",
    ]
    if f.get("actor"):
        lines.append(
            " · ".join(f"{total(humans, outcome=x)} {x}" for x in ledger.OUTCOMES)
        )
        lines.append(
            f"{total(humans, self_action=True)} self-actions · {total(humans, undo=True)} undo attempts"
        )
        entries = [
            f"{r['category']} · {audit.reason_text(r['action'])} · {r['outcome']} **{r['n']}**"
            for r in humans
        ]
    else:
        entries = [
            f"{who(uid)} · {count} events · {total(humans, actor=uid, outcome='success')} successful"
            for uid, count in counts.most_common()
        ]
    lines.extend(entries[offset : offset + 10] or ["No staff activity recorded."])
    p.embed.description = "\n".join(lines)
    p.member(
        lambda j, uid: productivity(child(p, "Staff activity"), j, dict(f, actor=uid)),
        0,
        "Select staff member",
    )
    p.select(
        "Reporting period",
        options(ledger.PERIODS),
        lambda j, v: productivity(child_back(p), j, dict(f, period=v)),
        1,
    )
    p.button("Events", lambda j: history(child(p), j, **f), 2)
    paginate(
        p, offset, len(entries), 10, lambda j, n: productivity(child_back(p), j, f, n)
    )
    await p.show(i)


def paginate(p, offset, count, step, go):
    if offset:
        p.button("Previous", lambda j: go(j, max(0, offset - step)), 3)
    if offset + step < count:
        p.button("Next", lambda j: go(j, offset + step), 3)


async def history(p, i, offset=0, **filters):
    f = {"period": "Full history", **filters}

    def go(j, n=0, **changes):
        return history(child_back(p), j, n, **{**f, **changes})

    p.refresh = lambda j: go(j, offset)
    rows = await asyncio.to_thread(ledger.fetch, p.guild.id, f, offset)
    if offset and not rows:
        return await go(i)
    count = rows[0]["total"] if rows else 0
    p.embed.description = f"{summary(f)}\n" + (
        f"**{offset + 1}–{offset + len(rows)} of {count}**"
        if count
        else "No matching records."
    )
    for r in rows:
        marker = " · Self-action" if r["self_action"] else ""
        p.section(
            f"**{r['action']}** · {r['outcome']}{marker}\n{who(r['actor']) if r['actor'] else r['origin']} · {stamp(r['created'])}",
            "Inspect",
            lambda j, ref=r["ref"]: detail(child(p, "Audit record"), j, ref),
        )

    async def download(j):
        try:
            data = await asyncio.to_thread(ledger.export, p.guild.id, f)
        except ValueError:
            raise Denied("Narrow the search to 500 records or fewer.")
        await p.guard(j)
        await private(j, file=discord.File(data, filename="PCL-audit.csv"))

    async def search(j, kind, ref, ticket, game):
        if (
            ref
            and (
                len(ref) != 20 or any(c not in "0123456789abcdef" for c in ref.lower())
            )
        ) or any(
            value and (not value.isdecimal() or len(value) > 20)
            for value in (ticket, game)
        ):
            raise Denied(
                "Use the audit reference as shown, and numbers for ticket and match."
            )
        await go(
            j,
            kind=audit.reason_text(kind),
            ref=ref.lower() or None,
            ticket=ticket or None,
            game=game or None,
        )

    async def dates(j, start, end):
        try:
            if date.fromisoformat(start) >= date.fromisoformat(end):
                raise ValueError
        except ValueError:
            raise Denied("Enter a valid UTC range. The end date is exclusive.")
        await go(j, period="Full history", start=start, end=end)

    p.select("Category", options(ledger.CATEGORIES), lambda j, c: go(j, category=c), 0)
    p.select(
        "Outcome or origin",
        {**options(ledger.OUTCOMES), "self": "Self-actions", "system": "Automated"},
        lambda j, v: go(
            j,
            **(
                {"self_action": True, "automated": None}
                if v == "self"
                else {"automated": True, "self_action": None}
                if v == "system"
                else {"outcome": v, "issues": None}
            ),
        ),
        1,
    )
    p.button("People & dates", lambda j: people(child(p, "People & dates"), j, go), 2)
    p.form(
        "Search",
        [
            (k + "?", str(f.get(name) or ""))
            for k, name in (
                ("Action contains", "kind"),
                ("Audit reference", "ref"),
                ("Ticket", "ticket"),
                ("Match", "game"),
            )
        ],
        search,
        2,
    )
    p.form(
        "UTC range",
        [("Start YYYY-MM-DD", None), ("End exclusive YYYY-MM-DD", None)],
        dates,
        2,
    )
    p.button("Clear", lambda j: history(child_back(p), j), 2)
    if count:
        p.button("CSV", download, 2)
    paginate(p, offset, count, ledger.PAGE, go)
    await p.show(i)


async def people(p, i, go):
    p.refresh = lambda j: people(child_back(p), j, go)
    p.member(lambda j, v: go(j, actor=v, automated=None), 0, "Acting staff")
    p.member(lambda j, v: go(j, target=v), 1, "Affected player")
    p.select(
        "Period",
        options(ledger.PERIODS),
        lambda j, v: go(j, period=v, start=None, end=None),
        2,
    )
    await p.show(i)


def changes(before, after):
    def flatten(values):
        result = dict(values or {})
        result.update(result.pop("role_ratings", {}) or {})
        return result

    a, b = flatten(before), flatten(after)
    lines = []
    for key in sorted(a.keys() | b.keys()):
        x, y = a.get(key, "—"), b.get(key, "—")
        if x != y:
            diff = f" ({y - x:+,})" if isinstance(x, int) and isinstance(y, int) else ""
            lines.append(f"{key.replace('_', ' ').title()} · {x} → {y}{diff}")
    return "\n".join(lines)


async def detail(p, i, ref):
    actor = await p.guard(i)
    p.refresh = lambda j: detail(child_back(p), j, ref)
    rows = await asyncio.to_thread(
        ledger.fetch, p.guild.id, {"ref": ref, "period": "Full history"}
    )
    if not rows:
        raise Denied("Record expired or no longer available.")
    r = rows[0]
    uid = int(r["target"]) if r["target"] else None
    lines = [
        f"**{r['action']}** · {r['outcome']}",
        f"{r['category']} · {r['source']} · {stamp(r['created'])}",
        "Performed by · " + (who(r["actor"]) if r["actor"] else r["origin"]),
        f"Server · {discord.utils.escape_markdown(p.guild.name)}",
    ]
    if uid:
        lines.append("Player · " + who(uid))
    if r["self_action"]:
        lines.append("**Administrative self-action**")
    if r["outcome"] != "failed":
        lines.append(changes(r["prior"], r["resulting"]))
    if r["outcome"] == "failed":
        lines.append(
            "Operation failed. Verify the current state in the originating workflow before retrying."
        )
    if r["reason"]:
        lines.append(
            "Reason · "
            + (
                r["reason"]
                if actor.guild_permissions.administrator or actor.id == r["actor"]
                else "Private"
            )
        )
    else:
        lines.append("No reason provided.")
    for key in ("ticket", "game", "ref", "original", "reversed_by"):
        if r[key]:
            lines.append(f"{key.replace('_', ' ').title()} · {r[key]}")
    allowed = uid and self_management.allowed(
        p.guild, actor, uid, p.app.is_admin_member
    )
    if r["sync_pending"]:
        lines.append("Role synchronization outstanding.")
        if allowed:

            async def retry(j):
                async with p.app.result_lock:
                    if not self_management.allowed(
                        p.guild, await p.guard(j), uid, p.app.is_admin_member
                    ):
                        raise Denied("Editor access required.")
                    await reconcile(p, uid, ref)
                await p.refresh(j)

            p.button("Retry role sync", retry, 0)
    if allowed and r["editable"] and r["outcome"] == "success" and audit.busy(p.app):
        lines.append(
            "Undo unavailable · wait until the current draft, check or game ends."
        )
    elif allowed and r["editable"] and r["outcome"] == "success":
        try:
            await asyncio.to_thread(audit.preview, p.guild.id, ref, uid)
        except audit.Conflict as e:
            lines.append("Undo unavailable · " + str(e))
        else:
            p.button(
                "Undo change",
                lambda j: preview(child(p, "Confirm undo"), j, r),
                0,
                danger=True,
            )
    else:
        lines.append(
            "No direct undo · requires an unchanged editor receipt and editor access."
        )
    p.embed.description = "\n".join(filter(None, lines))
    await p.show(i)


async def reconcile(p, uid, link):
    try:
        await audit.sync(p.app, p.guild, uid, link)
    except Exception:  # noqa: BLE001 - the committed event remains available for sync-only recovery
        raise Denied(
            f"Reversal saved. Open {link} in audit history and retry role sync."
        )


async def preview(p, i, r, reason=None):
    uid, ref = int(r["target"]), r["ref"]
    p.refresh = lambda j: preview(child_back(p), j, r, reason)
    if not self_management.allowed(
        p.guild, await p.guard(i), uid, p.app.is_admin_member
    ):
        raise Denied("Editor access required.")
    try:
        action, before, after, actor = await asyncio.to_thread(
            audit.preview, p.guild.id, ref, uid
        )
    except audit.Conflict as e:
        raise Denied(str(e))
    if audit.busy(p.app):
        raise Denied("Wait until the active game, draft or check ends.")
    p.embed.description = (
        f"**{action}** · {ref}\n{who(actor)} → {who(uid)} · {stamp(r['created'])}\n"
        f"**Current → original values to restore**\n{changes(after, before)}\n"
        "Recalculates dependent ratings where applicable and synchronizes roles. "
        "Match history stays intact.\n" + (reason or "No reason provided.")
    )

    async def commit(j):
        async with p.app.result_lock:
            denied = None
            try:
                current = await p.guild.fetch_member(uid)
                if current.id != uid or current.bot:
                    denied = "Target identity changed."
            except discord.HTTPException:
                denied = "Cannot verify current player membership."
            member = await p.guard(j)
            try:
                link = await asyncio.to_thread(
                    audit.reverse,
                    p.app,
                    p.guild,
                    member,
                    uid,
                    ref,
                    j.id,
                    reason,
                    denied,
                )
            except audit.Conflict as e:
                raise Denied(str(e))
            await reconcile(p, uid, link)
        await detail(
            Page(p.service, p.guild, p.actor, "Reversal", parent=p.parent), j, link
        )

    p.form(
        "Add reason",
        [("Optional reason?", reason)],
        lambda j, v: preview(child_back(p), j, r, audit.reason_text(v)),
        0,
    )
    p.button("Confirm undo", commit, 0, danger=True)
    p.button("Cancel", p.parent, 0)
    await p.show(i)


def install(service):
    service.audit = history
    service.routes.update(
        {
            "Audit Center": center,
            "Action log": history,
            "Season activity": lambda p, i: history(p, i, category="Season"),
        }
    )
