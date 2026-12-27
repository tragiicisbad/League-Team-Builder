"""Staff-confirmed departures before a Captains match. Never transplant a pick."""
import asyncio
from contextlib import nullcontext
from datetime import datetime
import json
import logging
import time

import discord
import psycopg

import pcl_ui
import three_roles
from staff_dashboard_views import Denied


CHANGED = "The lobby changed. Refresh Queue and review the departure again."
ASK_STAFF = ("The draft is underway. If you have to leave, contact staff. "
             "You don't need to share personal details.")


def protected(state, uid):
    """All ten have committed, including the short handoff to captain selection."""
    if (state.get("active_queue_type") != "captains" or state.get("queue_test_mode")
            or uid not in state.get("player_queue", {})):
        return False
    check = state.get("ready_check") or {}
    return bool(state.get("captain_draft") or check.get("passed")
                or (check.get("players") and check["players"] == check["confirmed"]))


def available(a, *, owning_lock=False):
    if (a.active_queue_type != "captains" or not getattr(a, "queue_snapshot_restored", False)
            or not a.queue_message_id or a.queue_locked or a.queue_test_mode
            or a.last_teams_message_id or getattr(a, "pending_team_post", None)
            or getattr(a, "committed_match", None) or len(a.player_queue) != 10
            or getattr(a.bot, "season_transition", False) or not a.bot.is_ready()
            or (not owning_lock and a.team_generation_lock.locked())):
        return False
    expiry = a.queue_expiration_timestamp()
    if expiry and expiry <= datetime.now():
        return False
    d = a.captain_draft
    if d:
        return bool(not a.ready_check and not d.completed and not d.is_finished()
                    and d.saved and d.saved["panel"] == a.queue_message_id
                    and d.saved["expires"] > time.time() and not all(d.confirmed)
                    and tuple(a.player_queue) == tuple(d.roster))
    c = a.ready_check
    return bool(c and c.get("deadline") and c["deadline"] > time.time()
                and not c.get("passed") and c["confirmed"] != c["players"]
                and c["panel"] == a.queue_message_id and c["roster"] == tuple(a.player_queue))


def token(a):
    """Bind the private review to this game, roster, bids, check and published decisions."""
    d, c = a.captain_draft, a.ready_check
    # Bids can change without advancing the normal draft revision.
    stage = ((id(d), d.revision, d.saved["message"], json.dumps(d.auction), tuple(d.confirmed))
             if d else (c["id"], c["deadline"], frozenset(c["confirmed"])))
    return (a.game_number, a.queue_message_id, a.queue_channel_id, stage,
            json.dumps((list(a.player_queue.items()), list(a.waitlist_queue.items()))))


def notice(number):
    return (f"## Game #{number} · Draft reset\n"
            "Staff marked a departure. All picks and bids are void. No coins were charged.\n"
            "The remaining players keep their places. Once ten eligible players can cover all roles, "
            "everyone must ready up again before a new captain selection.")


def waiting_for_sub(state):
    """Scope priority to the nine survivors of this specific signup, including on restart."""
    priority = getattr(state.get("bot"), "draft_priority", None)
    return (state.get("active_queue_type") == "captains" and isinstance(priority, dict)
            and priority.get("game") == state.get("game_number")
            and len(state["player_queue"]) == 9
            and list(state["player_queue"]) == priority.get("players"))


def keep_priority(result, priority, game):
    """A replacement who misses ready must not cost a confirmed survivor their seat."""
    if not result.promoted or not isinstance(priority, dict) or priority.get("game") != game:
        return result
    retained = {u: p for u, p in result.players.items() if u not in result.promoted}
    if len(retained) != 9 or list(retained) != priority.get("players"):
        return result
    waiting = {u: result.players[u] for u in result.promoted}
    waiting.update(result.waiting)
    # recover() already checked eligibility for this ordered set.
    added = refill(retained, waiting, lambda *_: True, priority)
    result.players, result.waiting = retained, waiting
    result.promoted = tuple(p["discord_id"] for p in added)
    return result


def first_fit(players, waiting, eligible):
    for uid, player in waiting.items():
        if (uid not in players and player.get("discord_id") == uid
                and three_roles.registered(player) and three_roles.possible({**players, uid: player})
                and eligible(uid, player)):
            return uid


def refill(players, waiting, eligible, priority):
    """Keep JOIN available, but do not let the same ten reroll their own draft."""
    uid = first_fit(players, waiting,
                    lambda u, p: u != priority.get("departed") and eligible(u, p))
    if uid is None:
        return []
    players[uid] = waiting.pop(uid)
    return [players[uid]]


def _commit(a, page, interaction, uid, players, waiting, promoted):
    """One durable transition before stopping the old controls or touching live dictionaries."""
    draft, check = a.captain_draft, a.ready_check
    now = datetime.now()
    priority = dict(game=a.game_number, players=list(players), departed=uid)
    if promoted is not None:
        players[promoted] = waiting.pop(promoted)
    state = a.queue_snapshot()
    if check:
        state["retired_checks"].append(a.retirement(check, "Ready Check Cancelled"))
    state.update(players=players, waitlist=waiting, ready=None, draft=None, draft_priority=priority,
                 started=(a.queue_started_at or now).isoformat(), activity=now.isoformat())
    payload = json.dumps(state)
    result = (f"Game #{a.game_number} · Departure recorded. "
              + ("Draft and bids reset. " if draft else "Ready check reset. ")
              + (f"<@{promoted}> joined from the waitlist. All 10 must ready up again."
                 if promoted is not None else "9 places held. Waiting for a player who fits."))
    # The dashboard reserves the audit row before dispatch. Finish it in the same
    # transaction so a lost Discord response cannot mislabel a successful reset.
    with a.connect() as db:
        if db.execute("UPDATE bot_queue_state SET payload=%s WHERE id=1 AND payload=%s",
                      (payload, a.last_queue_snapshot)).rowcount != 1:
            raise Denied(CHANGED)
        if db.execute("""UPDATE pcl_staff_actions SET outcome='success', resulting=%s
                       WHERE ref=%s AND guild=%s AND actor=%s AND module='Queue'
                       AND action='departure' AND target=%s AND outcome='pending'""",
                      (result, interaction.id, page.guild.id, page.actor, str(uid))).rowcount != 1:
            raise Denied("The staff request expired. Refresh Queue.")
    a.last_queue_snapshot = payload
    a.player_queue, a.waitlist_queue = players, waiting
    a.queue_started_at = a.queue_started_at or now
    a.queue_last_activity_at = now
    a.bot.draft_priority = priority
    a.captain_draft = None
    a.blocked_signup = None
    if check:
        a.cancel_ready_check()
    if draft:
        draft.stop()
        if draft.auction_task:
            draft.auction_task.cancel()
        for view in draft.editors.values():
            view.stop()
    a.restart_queue_expire_task()
    return result


async def mark(page, interaction, expected, uid):
    a = page.app

    def validate():
        if (interaction.user.id != page.actor or not available(a) or token(a) != expected
                or uid not in a.player_queue or set(a.player_queue).intersection(a.waitlist_queue)):
            raise Denied(CHANGED)

    validate()
    draft = a.captain_draft
    players = {k: v for k, v in a.player_queue.items() if k != uid}
    waiting = dict(a.waitlist_queue)
    promoted = await asyncio.to_thread(first_fit, players, waiting, a.promotion_eligible)
    await page.service.authorize(page.guild, page.actor, interaction=interaction)
    # Same ordering as both captain surfaces, timeout and match creation. Never
    # wait for a draft while holding a match lock. Recheck after all I/O.
    async with draft.mutex if draft else nullcontext():
        async with a.result_lock:
            validate()
            async with a.team_generation_lock, a.bot.queue_write_lock:
                if a.riot.enabled() and a.riot.pending_game():
                    raise Denied("A tournament game is already pending.")
                if promoted is not None and not a.promotion_eligible(promoted, waiting[promoted]):
                    raise Denied(CHANGED)
                if not available(a, owning_lock=True) or token(a) != expected:
                    raise Denied(CHANGED)
                result = _commit(a, page, interaction, uid, players, waiting, promoted)

    # A failed edit can leave a stale card visible, never a usable old draft.
    pending = []
    if draft and draft.message:
        try:
            await draft.message.edit(attachments=[], **pcl_ui.card(
                split=True, content=notice(expected[0]), edit=True, allowed_mentions=discord.AllowedMentions.none()))
        except (discord.HTTPException, OSError):
            pending.append("old draft card")
    try:
        if not await a.update_queue_message():
            pending.append("signup")
    except (discord.HTTPException, psycopg.Error, OSError):
        logging.warning("Departure committed. Signup needs reconciliation.")
        pending.append("signup")
    return result + (" Check delivery of the " + " and ".join(pending) + "." if pending else "")

