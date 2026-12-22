"""Participant consent for the existing result writer. Never settles a prediction.

The bot has one queue owner; all changes and result dispatch use its result_lock.
Votes are checkpointed in bot_queue_state with the match and roster revision.
"""
from contextvars import ContextVar
from types import SimpleNamespace
import logging
import time

import captain_auction
import match_posts

THRESHOLD = 7
SIDES = ("blue", "red")
_SOURCE = ContextVar("participant_result_source", default=None)


def confirmed(match, winner):
    return _SOURCE.get() == (match, winner)


def slots(ns):
    committed = ns.get("committed_match")
    foreground = dict(teams_message=ns.get("last_teams_message_id"),
                      history_message=ns.get("last_match_history_message_id"),
                      history_channel=ns.get("last_match_history_channel_id"),
                      history_problem=ns.get("history_problem"),
                      revision=ns.get("match_revision", 0),
                      locked=ns.get("queue_locked"), test_mode=ns.get("queue_test_mode"),
                      blue=ns.get("last_blue_team", []), red=ns.get("last_red_team", []),
                      queue_type=ns.get("active_queue_type"), committed_result=committed)
    return ((foreground, None), (ns.get("other_game") or {}, ns.get("other_game")))


def roster(game):
    blue, red = game.get("blue", []), game.get("red", [])
    if (not game.get("locked") or not game.get("teams_message") or game.get("test_mode")
            or game.get("committed_result") or len(blue) != 5 or len(red) != 5):
        return set()
    players = blue + red
    if any(not isinstance(p, dict) or p.get("test_player") or type(p.get("discord_id")) is not int
           or p["discord_id"] <= 0 for p in players):
        return set()
    ids = {p["discord_id"] for p in players}
    return ids if len(ids) == 10 else set()


def key(game):
    return f"{game['teams_message']}:{game.get('revision', 0)}"


def entry(ns, game):
    state = ns.get("result_vote_state")
    saved = state.get(key(game), {}) if isinstance(state, dict) else {}
    if not isinstance(saved, dict):
        saved = {}
    ballots = saved.get("votes")
    if not isinstance(ballots, dict):
        ballots = {}
    ids = roster(game)
    # Keep only currently eligible roster IDs and recognized sides on recovery.
    votes = {str(uid): ballots.get(str(uid)) for uid in ids
             if ballots.get(str(uid)) in SIDES}
    return dict(votes=votes, last=saved.get("last"))


def counts(saved):
    return tuple(sum(v == side for v in saved["votes"].values()) for side in SIDES)


def consensus(saved):
    return next((side for side, count in zip(SIDES, counts(saved)) if count >= THRESHOLD), None)


def snapshot(ns):
    """Only persist the two current roster revisions; old votes never reopen on rollback."""
    return {key(game): saved for game, _ in slots(ns) if roster(game)
            and (saved := entry(ns, game))["votes"]}


def summary(ns, other=None):
    game = other if other is not None else slots(ns)[0][0]
    if not roster(game):
        return None
    blue, red = counts(entry(ns, game))
    return (f"**Player confirmation:** 🔵 {blue}/7 • 🔴 {red}/7 • {blue + red}/10 voted\n"
            "Seven matching votes record the result. Staff may confirm immediately.")


def selected(ns, mid, channel):
    return next(((game, other) for game, other in slots(ns) if roster(game)
                 and not game.get("history_problem") and mid and channel
                 and game.get("history_message") == mid and game.get("history_channel") == channel
                 and str(game["teams_message"]) not in ns.get("pending_results", {})), None)


def guild_allowed(ns, guild, channel):
    if not guild or not channel or not ns.get("queue_snapshot_restored"):
        return False
    configured = ns.get("match_guild_id")
    return bool(configured and guild.id == configured() and match_posts.allowed(guild, channel))


def prediction_pending(ns, guild, game):
    """Read only: voting cannot expose results during an open prediction window.

    The existing writer still owns all closing, refunds, matching and settlement.
    """
    if game.get("queue_type") == "mayram":
        return False
    service = ns.get("prediction_service")
    if not service:
        return captain_auction.enabled()  # wait until startup recovery is complete
    with ns["connect"]() as db:
        row = db.execute("SELECT state, deadline FROM pcl_pools WHERE guild=%s AND post=%s",
                         (guild.id, game["teams_message"])).fetchone()
    if row:
        return row[0] == "open" and time.time() < row[1]
    # A rematch may publish its prediction panel asynchronously. Never vote on an
    # unpublished rematch; check the saved series instead of inferring from a date.
    if any(p.get("series_label") for p in game["blue"]):
        with ns["connect"]() as db:
            row = db.execute("SELECT data FROM pcl_series_games WHERE guild=%s AND data->>'ready_id'=%s AND status='playing'",
                             (guild.id, str(game["teams_message"]))).fetchone()
        if row:
            import json
            data = json.loads(row[0]) if isinstance(row[0], str) else row[0]
            return not data.get("published") or time.time() < (data.get("teams_finalized") or time.time()) + 120
        return True  # no unambiguous published series evidence
    return False


async def dispatch(ns, guild, channel, game, other, winner, uid, interaction=None):
    # The existing rating writer, rematch, prediction and voice paths are unchanged.
    # Credit the threshold voter; the public pending card shows the quorum.
    actor = getattr(interaction, "user", None) if interaction else guild.get_member(uid)
    if actor is None:
        async def no_dm(*args, **kwargs):
            return None
        actor = SimpleNamespace(id=uid, send=no_dm)
    ctx = SimpleNamespace(channel=channel, guild=guild, send=channel.send,
                          author=actor, interaction=interaction)
    token = _SOURCE.set((game["teams_message"], winner))
    try:
        if other is not None:
            return await ns["record_other_result"](ctx, winner, other)
        pending = ns["riot"].pending_game() if game.get("queue_type") != "mayram" else None
        if pending and pending["status"] != "pending":
            return False
        if pending:
            return await ns["record_tournament_result"](ctx, winner, pending)
        return await ns["record_result"](ctx, winner)
    finally:
        _SOURCE.reset(token)


async def vote(ns, interaction, winner):
    uid = getattr(interaction.user, "id", None)
    guild, channel = interaction.guild, interaction.channel
    mid = getattr(interaction.message, "id", None)
    selection = selected(ns, mid, getattr(channel, "id", None))
    if (winner not in SIDES or not selection or uid not in roster(selection[0])
            or getattr(interaction.user, "bot", False) or not guild_allowed(ns, guild, channel)):
        return await interaction.response.send_message(
            "Only players in this active match may vote. Staff can confirm results.", ephemeral=True)
    initial = key(selection[0])
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        async with ns["result_lock"]:
            selection = selected(ns, mid, channel.id)
            if (not selection or key(selection[0]) != initial or uid not in roster(selection[0])
                    or not guild_allowed(ns, guild, channel) or ns["team_generation_lock"].locked()):
                return await interaction.followup.send("This match changed. Review the current card.", ephemeral=True)
            game, other = selection
            if prediction_pending(ns, guild, game):
                return await interaction.followup.send("Wait until predictions close before voting on the result.", ephemeral=True)
            # Save before acknowledgement or changing ratings. Scope the new map to active games.
            old = ns.get("result_vote_state", {})
            saved = entry(ns, game)
            saved["votes"][str(uid)] = winner
            saved["last"] = uid
            state = snapshot(ns)
            state[initial] = saved
            ns["result_vote_state"] = state
            ns.setdefault("result_vote_attempts", set()).intersection_update(state)
            try:
                ns["save_queue_snapshot"]()
            except Exception:
                ns["result_vote_state"] = old
                raise
            agreed = consensus(saved)
            if agreed:
                ns.setdefault("result_vote_attempts", set()).add(initial)
                # If the changed vote wasn't on the winning side, use an agreeing voter for credit.
                actor = uid if saved["votes"].get(str(uid)) == agreed else next(
                    int(v) for v, side in saved["votes"].items() if side == agreed)
                recorded = await dispatch(ns, guild, channel, game, other, agreed, actor,
                                          interaction if actor == uid else None)
                text = f"{agreed.title()} victory confirmed by seven players." if recorded else (
                    "Seven votes agree, but recording is pending. Staff can review the current card.")
            else:
                await ns["sync_history"](guild, other=other)
                blue, red = counts(saved)
                text = f"Your vote: {winner.title()}. Blue {blue}/7 · Red {red}/7. You can change your vote."
    except Exception:
        logging.exception("Participant result vote could not finish for message %s", mid)
        text = "Voting could not finish. Check the current result card before retrying; staff can review it."
    await interaction.followup.send(text, ephemeral=True)


async def recover(ns):
    """Retry a durable quorum once per process after a crash, using the normal writer."""
    if not ns.get("queue_snapshot_restored") or not snapshot(ns):
        return
    bot = ns["bot"]
    guild = bot.get_guild(ns["match_guild_id"]())
    channel = match_posts.history(guild)
    if not guild_allowed(ns, guild, channel):
        return
    async with ns["result_lock"]:
        if ns["team_generation_lock"].locked():
            return
        attempts = ns.setdefault("result_vote_attempts", set())
        for game, other in slots(ns):
            if not roster(game) or not game.get("history_message") or key(game) in attempts:
                continue
            selection = selected(ns, game["history_message"], channel.id)
            if not selection or key(selection[0]) != key(game):
                continue
            game, other = selection
            saved = entry(ns, game)
            winner = consensus(saved)
            if not winner or prediction_pending(ns, guild, game):
                continue
            uid = saved["last"]
            if saved["votes"].get(str(uid)) != winner:
                uid = next(int(v) for v, side in saved["votes"].items() if side == winner)
            attempts.add(key(game))
            try:
                await dispatch(ns, guild, channel, game, other, winner, uid)
            except Exception:
                logging.exception("Durable player quorum needs staff review for match %s", game["teams_message"])
