"""Private staff controls for confirmed departures before a Captains match."""
import discord

import draft_departure
from staff_dashboard_views import Denied, Page


def phase(a):
    d = a.captain_draft
    if not d:
        return "Ready check"
    if getattr(d, "format_vote", None):
        return "Queue format vote"
    if d.auction and not d.auction["closed"]:
        return "Captain bidding"
    if not d.started:
        return "First pick or side" if d.priority_captain is not None else "Captain selection"
    return f"Pick {d.turn + 1} of {len(d.order)}" if d.turn < len(d.order) else "Lineup confirmation"


def position(a, uid):
    d = a.captain_draft
    if not d:
        return "Ready" if uid in a.ready_check["confirmed"] else "Awaiting ready"
    if d.auction and not d.auction["closed"]:
        return "In lobby"
    if uid in d.captains:
        return ("Blue captain", "Red captain")[d.captains.index(uid)] if d.started else "Captain"
    for side, team in zip(("Blue", "Red"), d.teams):
        if uid in team:
            return f"{side} team"
    return "Undrafted" if d.started else "In lobby"


def options(a):
    choices = []
    for n, (uid, player) in enumerate(a.player_queue.items(), 1):
        name = (a.captain_draft.draft_name(uid) if a.captain_draft else
                " ".join(str(player["name"]).split()) or "Player")
        choices.append(discord.SelectOption(label=f"{n:02} · {name}"[:100], value=str(uid),
                                            description=position(a, uid)))
    return choices


def overview(a):
    return (f"**Game #{a.game_number} · {phase(a)}**\n"
            "Use this for emergencies. Confirm the player has to leave. No personal details are needed.\n\n"
            "Choose an active player to review the reset. Nothing changes until you confirm.")


def prompt(a, uid):
    seat = list(a.player_queue).index(uid) + 1
    label = a.captain_draft.draft_label(uid) if a.captain_draft else f"<@{uid}>"
    reset = ("The whole draft restarts. Captains and pick order can change. All side choices, picks, "
             "roles and confirmations reset. No bid is charged for this draft." if a.captain_draft else
             "The current ready check ends. All ready responses reset.")
    return (f"**Game #{a.game_number} · {phase(a)}**\n"
            f"Remove {label} from this lobby · #{seat:02} · {position(a, uid)}\n\n"
            f"**What resets**\n{reset}\n\n"
            "**Who stays**\nThe other nine keep their places. The first eligible waitlisted player who fits "
            "joins them. Everyone else keeps their order. If nobody fits, the lobby waits.\n\n"
            "**All 10 must ready up again** before a fresh draft. This action cannot be undone.")


def check(a, expected):
    if not draft_departure.available(a) or draft_departure.token(a) != expected:
        raise Denied("The lobby changed. Refresh Queue and check the current roster.")


async def picker(page, i, expected):
    a = page.app
    check(a, expected)
    # "Open queue" and "Queue" share a route. Reserve one canonical audit module.
    detail = Page(page.service, page.guild, page.actor, "Queue", admin=page.admin, parent=page.refresh)
    detail.embed.title = "Mark departure"
    detail.embed.description = overview(a)
    select = discord.ui.Select(placeholder="Choose the player who had to leave", options=options(a), row=0)
    targets = {option.value: int(option.value) for option in select.options}

    async def review(j):
        check(a, expected)
        values = j.data.get("values", [])
        if len(values) != 1 or values[0] not in targets:
            raise Denied("Choose one active player from this lobby.")
        uid = targets[values[0]]
        await detail.confirm(j, "departure", prompt(a, uid),
                             lambda k: draft_departure.mark(detail, k, expected, uid),
                             target=uid, previous=f"Game #{a.game_number} · {phase(a)} · {position(a, uid)}")

    select.callback = lambda j: detail.run(j, review)
    detail.add_item(select)
    await detail.show(i)


def add(page):
    a = page.app
    if draft_departure.available(a):
        expected = draft_departure.token(a)
        effect = "restart the whole draft" if a.captain_draft else "reset the ready check"
        page.section(f"**Captains Draft · {phase(a)}**\nEmergency departures {effect}.",
                     "Mark departure", lambda i: picker(page, i, expected))
    elif a.last_teams_message_id or getattr(a, "pending_team_post", None):
        page.embed.add_field(name="Captains Draft", value="Teams are locked. Mark departure is unavailable.",
                             inline=False)
