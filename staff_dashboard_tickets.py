"""Permission-filtered jump points to the original ticket interactions."""
import asyncio
import discord
import staff_dashboard_storage as store
from staff_dashboard_views import Denied, Page

FILTERS = {
    "All": "TRUE", "Open": "status='open'", "Unclaimed": "claimed_by IS NULL",
    "Claimed": "claimed_by IS NOT NULL", "Waiting for staff": "state='staff'",
    "Waiting for player": "state='player'", "Hold": "state='hold' OR review='hold'",
    "Manual review": "manual", "Verification": "verified_by IS NULL AND status='open'",
    "New signup": "review IS NULL AND verified_by IS NULL", "Ratings needed": "NOT rated AND verified_by IS NULL",
    "Missing evidence": "NOT evidence AND verified_by IS NULL", "Account conflict": "conflict",
    "Returning": "review IS NOT NULL", "Reassessment": "reassess AND rank_key IS NULL",
    "Moderation review": "moderation='unchecked'", "Role sync retry": "review='syncing' AND sync_attempts>0",
    "Auto-close": "completion='scheduled'", "Recovery": "status='closing' OR failure",
    "Archive failure": "archive_failure AND archive_message_id IS NULL",
    "Cleanup failure": "cleanup_failure AND status='closing'",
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
    events.archive_failure,events.cleanup_failure,events.archive_failure OR events.cleanup_failure failure
    """ + store.TICKETS.replace(" WHERE t.guild_id", """ LEFT JOIN (
        SELECT guild_id,split_part(event_key,':',2) tid,max(created_at) activity,bool_or(title='Transcript archival failure') archive_failure,
        bool_or(title='Ticket cleanup failure') cleanup_failure FROM ticket_activity
        WHERE event_key LIKE 'ticket:%%' AND split_part(event_key,':',2) IN
        (SELECT id::text FROM native_tickets WHERE status IN ('open','closing','creating'))
        GROUP BY guild_id,tid
    ) events ON events.guild_id=t.guild_id AND events.tid=t.id::text WHERE t.guild_id""") + " AND t.kind='signup') "


def listing(gid, category, order, owner, assigned, start):
    where = FILTERS[category]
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
    if not service or guild.id != service.config.guild_id or not service.is_staff(actor):
        raise Denied("Native ticket support permissions required.")
    category = category or {"Unclaimed tickets": "Unclaimed", "Returning players": "Returning",
                            "Verification": "Verification"}.get(page.module, "All")
    data = await asyncio.to_thread(listing, guild.id, category, order, owner, assigned, start)
    total = data[0]["total"] if data else 0
    page.embed.description = (f"**{category} · {total}**  |  {order}\n"
        "Open the checklist for Claim, Manage Ticket, verification, return review or Close. "
        "Use the countdown for Cancel or Resume. Hidden channels are omitted.")
    if owner or assigned:
        page.embed.description += f"\n{'Owner' if owner else 'Assigned to'} <@{owner or assigned}>"

    async def browse(j, cat=category, sort=order, who=owner, staff=assigned, pos=0):
        await tickets(Page(page.service, guild, page.actor, page.module), j, cat, sort, who, staff, pos)

    page.refresh = lambda j: browse(j, pos=start)
    page.select("Filter or see totals", {k: k for k in FILTERS}, lambda j, k: browse(j, k, order, None, None), 0)
    page.select("Sort", {k: k for k in SORT}, lambda j, k: browse(j, category, k), 1)
    page.member(lambda j, uid: browse(j, "All", order, uid, None), 2, "Find ticket owner")

    async def moderator(j):
        picker = Page(page.service, guild, page.actor, "Tickets", parent=page.refresh)
        picker.member(lambda k, uid: browse(k, "All", order, None, uid), label="Assigned moderator")
        await picker.show(j)

    page.button("Assigned to", moderator, 3)
    if start:
        page.button("Previous", lambda j: browse(j, pos=start-5), 3)
    if start + 5 < total:
        page.button("Next", lambda j: browse(j, pos=start+5), 3)
    for row in data:
        if not row["channel_id"] or not row["welcome_id"]:
            continue
        found = await asyncio.to_thread(service.store.find, "id=%s AND guild_id=%s AND welcome_id=%s",
                                        row["id"], guild.id, row["welcome_id"])
        if not found or found[0].status not in ("open", "closing"):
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
    await page.show(i)


def install(service):
    for name in ("Tickets", "Verification", "Unclaimed tickets", "Returning players"):
        service.routes[name] = tickets
