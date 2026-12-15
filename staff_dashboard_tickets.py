"""Permission-filtered jump points to the original ticket interactions."""
import asyncio
import discord
import self_management as self_mgmt
import database
import ticket_completion
from ticketing import ManageTicket
import staff_dashboard_storage as store
from staff_dashboard_views import Denied, Page

FILTERS = {
    "All": "TRUE", "Open": "status='open'", "Unclaimed": "claimed_by IS NULL",
    "Claimed": "claimed_by IS NOT NULL", "Waiting for staff": "state='staff'",
    "Waiting for player": "state='player'", "Hold": "state='hold' OR review='hold'",
    "Manual review": "manual", "Verification": "verified_by IS NULL AND status='open'",
    "New signup": "review IS NULL AND verified_by IS NULL", "Ratings needed": "NOT rated AND verified_by IS NULL",
    "Missing evidence": "NOT evidence AND NOT linked AND verified_by IS NULL", "Account conflict": "conflict",
    "Returning": "review IS NOT NULL", "Reassessment": "reassess AND rank_key IS NULL",
    "Moderation review": "moderation='unchecked'", "Role sync retry": "(review='syncing' AND sync_attempts>0) OR rating_sync",
    "Auto-close": "completion='scheduled'", "Recovery": "status='closing' OR failure",
    "Archive failure": "archive_failure AND archive_message_id IS NULL",
    "Cleanup failure": "cleanup_failure AND cleanup_pending",
}
SORT = {"Oldest": "created_at", "Newest": "created_at DESC", "Longest waiting": "since",
        "Recent workflow activity": "activity DESC"}
BASE = """WITH active AS (
    SELECT t.*,i.verified_by,w.state,w.due,c.state completion,c.message_id,c.deadline,
    r.status review,r.reassess,r.rank_key,r.moderation,r.sync_attempts,
    coalesce(to_timestamp(w.started),t.created_at) since,
    greatest(t.created_at,to_timestamp(w.started),r.updated_at,to_timestamp(c.verified_at),
             t.close_requested_at,events.activity) activity,
    EXISTS(SELECT FROM ticket_review_reasons WHERE ticket_id=t.id) manual,
    EXISTS(SELECT FROM ticket_review_reasons WHERE ticket_id=t.id AND
           (reason ILIKE '%%account%%' OR reason ILIKE '%%ownership%%')) conflict,
    EXISTS(SELECT FROM ticket_ratings WHERE ticket_id=t.id) rated,
    EXISTS(SELECT FROM ticket_profiles WHERE ticket_id=t.id) evidence,
    EXISTS(SELECT FROM approved_opgg_profiles WHERE discord_id=t.owner_id) linked,
    EXISTS(SELECT FROM pending_rating_sync s WHERE s.guild_id=t.guild_id AND s.discord_id=t.owner_id
           AND s.payload::jsonb->'details'->>'Ticket'=t.id::text) rating_sync,
    EXISTS(SELECT FROM native_ticket_close_cleanup j WHERE j.ticket_id=t.id
           AND j.status IN ('pending','deleting')) cleanup_pending,
    events.archive_failure,events.cleanup_failure,events.archive_failure OR events.cleanup_failure failure
    """ + store.TICKET_JOINS + """ LEFT JOIN (
        SELECT guild_id,split_part(event_key,':',2) tid,max(created_at) activity,bool_or(title='Transcript archival failure') archive_failure,
        bool_or(title='Ticket cleanup failure') cleanup_failure FROM ticket_activity
        WHERE event_key LIKE 'ticket:%%' AND split_part(event_key,':',2) IN
        (SELECT id::text FROM native_tickets WHERE status IN ('open','closing','creating')
         UNION SELECT ticket_id::text FROM native_ticket_close_cleanup WHERE status IN ('pending','deleting'))
        GROUP BY guild_id,tid
    ) events ON events.guild_id=t.guild_id AND events.tid=t.id::text WHERE t.guild_id=%s AND t.kind='signup'
    AND (t.status IN ('open','closing','creating') OR EXISTS(
        SELECT FROM native_ticket_close_cleanup j WHERE j.ticket_id=t.id AND j.status IN ('pending','deleting')))
    ) """


def listing(gid, category, order, owner, assigned, start):
    where = "(" + FILTERS[category] + ")"
    args = [gid]
    for key, value in (("owner_id", owner), ("claimed_by", assigned)):
        if value:
            where += f" AND {key}=%s"
            args.append(value)
    return store.rows(BASE + f"""SELECT *, count(*) OVER() total FROM active WHERE {where}
        ORDER BY {SORT[order]},id LIMIT 5 OFFSET %s""", *args, start)


async def tickets(page, i, category=None, order="Oldest", owner=None, assigned=None, start=0):
    guild, service = page.guild, page.app.native_tickets
    actor = await page.guard(i)
    if not service or guild.id != service.config.guild_id:
        raise Denied("Native ticket support permissions required.")
    if not service.is_staff(actor):
        if not self_mgmt.grant(guild, actor) or owner not in (None, actor.id):
            raise Denied("Native ticket support permissions required.")
        # An Admin role outside the configured support set can only query their own case.
        owner = actor.id
    category = category or {"Unclaimed tickets": "Unclaimed", "Returning players": "Returning",
                            "Verification": "Verification", "Awaiting staff": "Waiting for staff",
                            "Exceptions": "Manual review", "Cleanup": "Recovery", "Rank review": "Reassessment"}.get(page.module, "All")
    data = await asyncio.to_thread(listing, guild.id, category, order, owner, assigned, start)
    total = data[0]["total"] if data else 0
    summary = str(total) if not owner else "Visible tickets"
    page.embed.description = (f"**{category} · {summary}**  |  {order}\n"
        "Open the checklist for Claim, Manage Ticket, verification, return review or Close. "
        "Use the countdown for Cancel or Resume. Recorded indicators only. Hidden channels are omitted.")
    if owner or assigned:
        page.embed.description += f"\n{'Owner' if owner else 'Assigned to'} <@{owner or assigned}>"

    async def browse(j, cat=category, sort=order, who=owner, staff=assigned, pos=0):
        await tickets(Page(page.service, guild, page.actor, page.module, parent=page.parent), j, cat, sort, who, staff, pos)

    page.refresh = lambda j: browse(j, pos=start)
    page.select("Filter or see totals", {k: k for k in FILTERS}, lambda j, k: browse(j, k, order, None, None), 0)
    page.select("Sort", {k: k for k in SORT}, lambda j, k: browse(j, category, k), 1)
    visible = {}

    async def moderator(j, owner_search=False):
        picker = Page(page.service, guild, page.actor, "Tickets", parent=page.refresh)
        if owner_search:
            picker.member(lambda k, uid: browse(k, "All", order, uid, None), label="Ticket owner")
        else:
            picker.member(lambda k, uid: browse(k, "All", order, None, uid), label="Assigned moderator")
        await picker.show(j)

    page.button("Assigned to", moderator, 3)
    page.button("Find owner", lambda j: moderator(j, True), 3)
    if start:
        page.button("Previous", lambda j: browse(j, pos=start-5), 3)
    if not owner and start + 5 < total:
        page.button("Next", lambda j: browse(j, pos=start+5), 3)
    for row in data:
        if not row["channel_id"] or not row["welcome_id"]:
            continue
        found = await asyncio.to_thread(service.store.find, "id=%s AND guild_id=%s AND welcome_id=%s",
                                        row["id"], guild.id, row["welcome_id"])
        if not found or found[0].status not in ("open", "closing", "closed"):
            continue
        try:
            channel = await service.managed_ticket_channel(guild, found[0])
            if not channel or channel.id != row["channel_id"]:
                continue
            perms = channel.permissions_for(actor)
            if not perms.view_channel or not perms.read_message_history:
                continue
            if await asyncio.to_thread(service.store.departure_state, found[0]) in ("pending", "deleting"):
                continue
        except Exception:
            continue
        if found[0].status == "open" and self_mgmt.allowed(guild, actor, found[0].owner_id, service.is_staff):
            visible[str(found[0].id)] = found[0]
        root = f"https://discord.com/channels/{guild.id}/{channel.id}"
        link = f"[Open checklist]({root}/{row['welcome_id']})"
        if row["message_id"]:
            link += f" · [Countdown]({root}/{row['message_id']})"
        due = row["deadline"] if row["completion"] == "scheduled" else row["due"] if row["state"] == "player" else None
        assignee = f"<@{row['claimed_by']}>" if row["claimed_by"] else "Unclaimed"
        flags = [row["state"], row["review"], row["completion"], "Manual" if row["manual"] else None,
                 "Archived" if row["archive_message_id"] else "No archive recorded"]
        page.embed.add_field(name=f"#{row['id']} · {'Return' if row['review'] else 'Signup'} · {row['status']}",
            value=f"<@{row['owner_id']}> · {assignee} · " + " · ".join(filter(None, flags)) +
            f"\nOpened <t:{int(row['created_at'].timestamp())}:R> · Activity <t:{int(row['activity'].timestamp())}:R>"
            + (f" · Due <t:{int(due)}:R>" if due else "") + "\n" + link, inline=False)
    page.select("Manage ticket", {key: f"#{key} · {ticket.owner_id}" for key, ticket in visible.items()},
                lambda j, key: manage(page, j, visible[key]), 2)
    await page.show(i)


def install(service):
    for name in ("Tickets", "Verification", "Unclaimed tickets", "Returning players",
                 "Awaiting staff", "Exceptions", "Cleanup", "Rank review"):
        service.routes[name] = tickets


async def manage(parent, i, ticket):
    """Only selections returned by the live, ACL-filtered list can reach this page."""
    service = parent.app.native_tickets
    await service.dashboard_ticket(i, ticket)
    p = Page(parent.service, parent.guild, parent.actor, "Tickets", parent=parent.refresh)
    p.refresh = parent.refresh
    channel = await service.managed_ticket_channel(p.guild, ticket)
    menu = ManageTicket(service, ticket, service.store.management_version(ticket), channel.name)
    with database.connect() as db:
        job = ticket_completion.load(db, ticket)
    root = f"https://discord.com/channels/{p.guild.id}/{ticket.channel_id}"
    p.embed.description = (f"**Ticket #{ticket.id}** · <@{ticket.owner_id}>\n"
        f"[Checklist, evidence & verification]({root}/{ticket.welcome_id})\n"
        "Post a request in the ticket before Await Player. Await Staff releases a hold.")
    if job and job.message_id:
        p.embed.description += f"\n[Countdown · {job.state}]({root}/{job.message_id})"

    async def request(j, name, value=None):
        async def apply(k):
            if name == "claim":
                result = await service.claim(k, selected=ticket)
            elif name == "close":
                result = await service.close(k, ticket, value or None, selected=ticket)
            elif name in ("cancel", "resume"):
                result = await ticket_completion.control(k, service, name, selected=ticket, expected_job=job)
            else:
                result = await service.manage_ticket(k, menu, name, value, selected=ticket)
            return result[0] + (f" · <@{value}>" if name == "assign" else "")
        detail = f"Ticket #{ticket.id} · <@{ticket.owner_id}>"
        if name == "close":
            detail += "\nArchive privately and delete the original channel after the transcript is verified?"
        elif value:
            detail += f"\n{name} → {value}"
        await p.confirm(j, name, detail, apply, ticket.id, ticket.claimed_by)

    if ticket.claimed_by is None:
        p.button("Claim", lambda j: request(j, "claim"), 1)
    elif ticket.claimed_by == p.actor:
        p.member(lambda j, uid: request(j, "assign", uid), 0, "Reassign to another support moderator")
        for name, label in (("unclaim", "Unclaim"), ("staff", "Await staff"), ("player", "Await player"),
                            ("hold", "Hold")):
            p.button(label, lambda j, name=name: request(j, name), 1)
        p.form("Rename", [("New ticket name", channel.name)], lambda j, text: request(j, "rename", text), 1)
    else:
        p.embed.description += f"\nAssigned to <@{ticket.claimed_by}> · claimant controls restricted."
    if job and job.message_id and job.state in ("scheduled", "cancelled"):
        key = "cancel" if job.state == "scheduled" else "resume"
        p.button(key.title() + " auto-close", lambda j: request(j, key), 2)
    p.button("Ticket history", lambda j: p.service.audit(
        Page(p.service, p.guild, p.actor, "Audit Center", parent=p.refresh), j, ticket=ticket.id), 2)
    p.form("Close ticket", [("Private reason for ticket log?", None)], lambda j, why: request(j, "close", why), 2)
    await p.show(i)
