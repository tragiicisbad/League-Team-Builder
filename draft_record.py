"""Match-scoped evidence. Never use this record to select or score players."""
from copy import deepcopy
from datetime import datetime, timezone
import logging

from pcl_ratings import ROLES
from three_roles import allowed, preferences

SIDES = ("blue", "red")
KEY = "_draft_record"


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def captain_form(connection, captains):
    """Private display-only standings before pick one. Distinct from player MMR."""
    import captain_standings
    with connection() as db:
        db.execute("SET TRANSACTION READ ONLY")
        standings = captain_standings.current(db)
    return [dict(standing=standings[u].rating, games=standings[u].wins + standings[u].losses)
            for u in captains]


def at_start(draft, chose_side):
    """Freeze the options the captains saw before any picks, not live profiles."""
    players = []
    for uid, player in draft.roster.items():
        ratings = player.get("role_ratings") or {}
        players.append(dict(
            player=uid, preferences=list(preferences(player)), eligible=list(allowed(player)),
            emergency=bool(player.get("emergency_fill")), rating=player.get("rating"),
            role_ratings={role: ratings.get(role) for role in ROLES},
            solo_rank=draft.rank_labels.get(uid),
        ))
    order = list(draft.captains)
    first = draft.first_pick_captain
    priority = draft.priority_captain
    auction = draft.auction or {}
    bidder = auction["bids"][-1][0] if auction.get("bids") else None
    return dict(
        version=1, kind="draft", started_at=stamp(), captains=order,
        priority_captain=priority, first_pick_captain=first,
        first_pick_side=SIDES[order.index(first)],
        priority_choice=SIDES[order.index(priority)] if chose_side else "first_pick",
        side_chooser=order[1 - order.index(first)],
        auction=bool(auction), winning_bidder=bidder if bidder in order else None,
        fallback=bool(draft.fallback_pair), roster=players,
        eligibility_order=deepcopy(getattr(draft, "eligibility_order", None)),
        participation=deepcopy(getattr(draft, "participation", None)),
        excused=sorted(getattr(draft, "excused", ())),
    )


def resume(draft, data):
    """Treat optional evidence independently of the recoverable game itself."""
    draft.pick_history = [] if not draft.started else None
    draft.draft_context = None
    if not draft.started or not data.get("draft_context"):
        return
    record = data["draft_context"]
    picks = data.get("pick_history")
    try:
        if (record["version"] != 1 or record["kind"] != "draft"
                or record["captains"] != list(draft.captains)
                or record["first_pick_captain"] != draft.first_pick_captain
                or record["priority_captain"] != draft.priority_captain
                or record["first_pick_side"] != SIDES[draft.order[0]]
                or len(record["roster"]) != 10
                or {p["player"] for p in record["roster"]} != set(draft.roster)):
            return
        draft.draft_context = deepcopy(record)
        if (not isinstance(picks, list) or len(picks) != sum(map(len, draft.teams)) - 2
                or any(type(p["automatic"]) is not bool for p in picks)):
            return
        for i, team in enumerate(draft.teams):
            if [p["player"] for p in picks if p["side"] == SIDES[i]] != team[1:]:
                return
        draft.pick_history = deepcopy(picks)
    except (KeyError, IndexError, TypeError, ValueError):
        logging.warning("Invalid optional draft evidence. Retaining the recoverable game.")


def note_pick(draft, picks, source):
    """One click can reserve later snake slots on either side. Retain both orders."""
    history = getattr(draft, "pick_history", None)
    if history is None:  # Pre-upgrade checkpoint with a missing prefix.
        return
    decision = 1 + sum(not item["automatic"] for item in history)
    now = stamp()
    for i, (slot, side, uid) in enumerate(picks):
        history.append(dict(slot=slot + 1, decision=decision, player=uid, side=SIDES[side],
                            automatic=i != 0, picked_by=draft.captains[side] if i == 0 else None,
                            source=source, at=now))


def valid_picks(record):
    """Validate explicit actions against the confirmed draft, before any staff swaps."""
    try:
        if record["version"] != 1 or record["kind"] != "draft":
            return False
        caps = record["captains"]
        first = record["first_pick_captain"]
        if (len(caps) != 2 or len(set(caps)) != 2 or record["priority_captain"] not in caps
                or first not in caps or SIDES[caps.index(first)] != record["first_pick_side"]):
            return False
        expected_choice = ("first_pick" if record["priority_captain"] == first
                           else SIDES[caps.index(record["priority_captain"])])
        if record.get("priority_choice", expected_choice) != expected_choice:
            return False
        roster = record["roster"]
        members = {p["player"]: p["side"] for p in roster}
        if (len(roster) != 10 or len(members) != 10 or
                any(type(u) is not int or u <= 0 for u in members) or
                any(members[c] != side for c, side in zip(caps, SIDES)) or
                any({p["role"] for p in roster if p["side"] == s} != set(ROLES) for s in SIDES)):
            return False
        a, b = SIDES if first == caps[0] else SIDES[::-1]
        remaining = dict(enumerate((a, b, b, a, a, b, b, a), start=1))
        seen = set(caps)
        decision = 0
        for p in record["picks"]:
            n, uid = p["slot"], p["player"]
            if (type(n) is not int or n not in remaining or type(uid) is not int or uid in seen
                    or members[uid] != p["side"] or p["side"] != remaining[n]
                    or type(p["automatic"]) is not bool or type(p["decision"]) is not int):
                return False
            picker = None if p["automatic"] else caps[SIDES.index(p["side"])]
            if p.get("picked_by", picker) != picker:
                return False
            if not p["automatic"]:
                if n != min(remaining):
                    return False
                decision += 1
            if not decision or p["decision"] != decision:
                return False
            seen.add(uid)
            del remaining[n]
        return not remaining
    except (TypeError, KeyError, ValueError, IndexError, AttributeError):
        return False


def lineup(players):
    return {p["discord_id"]: (SIDES[i // 5], p["assigned_role"])
            for i, p in enumerate(players)}


def attach(draft, blue, red):
    """Match-only copy on one captain travels through both live slots and rollback.

    A player swap moves the marker with that player. Never put this on a
    signup, the global queue, a public embed or the web draft projection.
    """
    teams = blue + red
    if any(p.get("test_player") for p in teams):
        return
    record = deepcopy(getattr(draft, "draft_context", None))
    if record is None:
        # An old active draft may still have direct priority and first-pick
        # fields. Do not regenerate the draft-time snapshot or pick sequence.
        caps = list(draft.captains)
        first = getattr(draft, "first_pick_captain", None)
        priority = getattr(draft, "priority_captain", None)
        if first not in caps or priority not in caps:
            return
        record = dict(version=1, kind="draft", captains=caps, priority_captain=priority,
                      first_pick_captain=first, first_pick_side=SIDES[caps.index(first)],
                      picks=None, roster=None, partial="context_unavailable")
    else:
        positions = lineup(teams)
        for p in record["roster"]:
            p["side"], p["role"] = positions[p["player"]]
        record["picks"] = deepcopy(draft.pick_history)
        if not valid_picks(record):
            logging.warning("Incomplete draft choices. Leaving the pick sequence unknown.")
            record.update(picks=None, partial="unverified_picks")
    record["confirmed_at"] = stamp()
    next(p for p in blue if p["draft_captain"])[KEY] = record


def for_result(players, game_number, history_message_id):
    """Bind evidence to this match only. A rematch has no fresh picks."""
    if any(p.get("test_player") for p in players):
        return
    common = dict(game_number=game_number, history_message_id=history_message_id,
                  reported_at=stamp())
    if any(p.get("series_id") for p in players):
        if all(p.get("series_id") == players[0].get("series_id") for p in players):
            return dict(version=1, kind="rematch", **common)
        return
    evidence = [p[KEY] for p in players if KEY in p]
    if len(evidence) != 1:
        return
    record = deepcopy(evidence[0])
    if not isinstance(record, dict) or record.get("version") != 1 or record.get("kind") != "draft":
        return
    changed = None
    if record.get("roster"):
        try:
            initial = {p["player"]: (p["side"], p["role"]) for p in record["roster"]}
        except (KeyError, TypeError):
            logging.warning("Invalid draft roster. Skipping optional evidence.")
            return
        final = lineup(players)
        if initial.keys() != final.keys():
            return
        changed = initial != final
        if record.get("picks") is not None and not valid_picks(record):
            record.update(picks=None, partial="unverified_picks")
    return dict(record, lineup_changed=changed, **common)
