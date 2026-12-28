"""Private, match-scoped evidence. Recording never selects a lineup or changes a result."""

from copy import deepcopy
from datetime import datetime
import logging
import re

from draft_record import SIDES, KEY as DRAFT, stamp
from pcl_ratings import ROLES
from three_roles import allowed, preferences, registered

KEY = "_match_snapshot"
MODES = ("captains", "open", "emerald", "diamond")
SOURCES = ("participant_vote", "staff", "riot_verified")
RANK = re.compile(
    r"(?:Iron|Bronze|Silver|Gold|Platinum|Emerald|Diamond) (?:I|II|III|IV)|"
    r"(?:Master|Grandmaster|Challenger) [0-9,]{1,6} LP|Unranked"
)


def integer(x):
    return x if type(x) is int else None


def assignment(prefs, role):
    if not prefs or len(prefs) != 3 or any(r not in (*ROLES, "Fill") for r in prefs):
        return None
    if role in prefs:
        return ("Primary", "Secondary", "Third")[prefs.index(role)]
    return "Fill" if "Fill" in prefs else "Off-role"


def valid_positions(mapping):
    return len(mapping) == 10 and set(mapping.values()) == {(s, r) for s in SIDES for r in ROLES}


def positions(players):
    if len(players) != 10:
        return {}
    result = {}
    for i, p in enumerate(players):
        uid = integer(p.get("discord_id"))
        if not uid or uid < 0 or uid in result or p.get("test_player") or 900001 <= uid <= 900010:
            return {}
        result[uid] = SIDES[i // 5], p.get("assigned_role")
    return result if valid_positions(result) else {}


def margins(roster, slots):
    """Blue minus Red, using the frozen rating in the role assigned at this stage."""
    by_slot = {slots[p["player"]]: p["role_ratings"].get(slots[p["player"]][1]) for p in roster}
    totals = {}
    for side in SIDES:
        values = [by_slot[side, role] for role in ROLES]
        totals[side] = sum(values) if all(type(v) is int for v in values) else None

    def diff(b, r):
        return b - r if type(b) is int and type(r) is int else None

    gaps = {role: diff(by_slot["blue", role], by_slot["red", role]) for role in ROLES}
    return dict(**totals, team=diff(totals["blue"], totals["red"]), roles=gaps)


def tournament_mode(mode, players):
    """The vote branch commits the mode change only after tournament setup succeeds."""
    if (
        mode == "captains"
        and len(players) == 10
        and all(p.get("queue_opened_as_captains") is True and not p.get("draft_captain") for p in players)
    ):
        return "open"
    return mode


def lock(blue, red, mode, *, parent=None, exception_cap=None, signup_mode=None):
    """Attach to one match-only copy, never a signup. No later profile lookup."""
    players = blue + red
    slots = positions(players)
    if (
        mode not in MODES
        or not slots
        or any(bool(p.get("series_id")) != (parent is not None) for p in players)
    ):
        return
    roster = []
    for p in players:
        uid = p["discord_id"]
        side, lane = slots[uid]
        ratings = p.get("role_ratings") or {}
        prefs = [r if r in (*ROLES, "Fill") else None for r in preferences(p)]
        roster.append(
            dict(
                player=uid,
                side=side,
                role=lane,
                preferences=prefs,
                eligible=list(allowed(p)) if registered(p) else None,
                emergency=bool(p.get("emergency_fill")),
                rating=integer(p.get("rating")),
                role_ratings={r: integer(ratings.get(r)) for r in ROLES},
                lane_cap=integer(p.get("lane_cap")),
                solo_rank=None,
            )
        )
    kind = "rematch" if parent is not None else "original"
    cap = integer(exception_cap)
    if mode == "captains" or parent is not None or cap is None or cap <= 500:
        cap = None
    if parent is not None or signup_mode not in MODES:
        signup_mode = None
    blue[0][KEY] = dict(
        version=1,
        mode=mode,
        kind=kind,
        locked_at=stamp(),
        substitution_cap=cap,
        signup_mode=signup_mode,
        previous_post=integer(parent),
        wait_seconds=integer(blue[0].get("community_wait")),
        roster=roster,
        locked_gaps=margins(roster, slots),
        swaps=[],
    )


def one(players):
    docs = [p[KEY] for p in players if KEY in p]
    return docs[0] if len(docs) == 1 and isinstance(docs[0], dict) else None


def panel(players, labels):
    doc = one(players)
    if not doc or not isinstance(labels, dict):
        return
    for p in doc["roster"]:
        label = labels.get(p["player"])
        if not isinstance(label, str):
            continue
        text = label.removeprefix(" — ")
        if text.startswith("[") and "](" in text:
            text = text[1:].partition("](")[0]
        if RANK.fullmatch(text):
            p["solo_rank"] = text


def for_tournament(team):
    return [{k: v for k, v in p.items() if k not in (DRAFT, KEY)} for p in team]


def note_swap(players, first, second, bypass):
    doc = one(players)
    if doc and isinstance(doc.get("swaps"), list):
        doc["swaps"].append(dict(players=[first, second], at=stamp(), bypass=bool(bypass)))


def classify(ctx, teams_id, winner):
    import result_votes

    if getattr(ctx, "_verified_tournament", False) is True:
        return "riot_verified"
    if result_votes.confirmed(teams_id, winner):
        return "participant_vote"
    if integer(getattr(getattr(ctx, "author", None), "id", None)):
        return "staff"
    return None


def verified(doc, mode, final):
    """Replay accepted exchanges, including role-only and reversed changes."""
    try:
        if (
            integer(doc.get("version")) != 1
            or doc.get("mode") != mode
            or mode not in MODES
            or doc.get("kind") not in ("original", "rematch")
            or not valid_positions(final)
            or not isinstance(doc.get("swaps"), list)
            or len(doc["roster"]) != 10
            or not datetime.fromisoformat(doc["locked_at"]).tzinfo
        ):
            return False
        roster = doc["roster"]
        slots = {p["player"]: (p["side"], p["role"]) for p in roster}
        if (
            set(slots) != set(final)
            or not valid_positions(slots)
            or any(type(uid) is not int or uid <= 0 or 900001 <= uid <= 900010 for uid in slots)
            or any(
                not isinstance(p.get("role_ratings"), dict)
                or any(v is not None and type(v) is not int for v in p["role_ratings"].values())
                for p in roster
            )
            or margins(roster, slots) != doc.get("locked_gaps")
        ):
            return False
        for event in doc["swaps"]:
            a, b = event["players"]
            if (
                a == b
                or a not in slots
                or b not in slots
                or type(event["bypass"]) is not bool
                or not datetime.fromisoformat(event["at"]).tzinfo
            ):
                return False
            slots[a], slots[b] = slots[b], slots[a]
        return final == slots
    except (TypeError, ValueError, KeyError, IndexError, AttributeError, OverflowError):
        return False


def performance(data, slots):
    """Whitelist minimal facts only after verification. Numeric zero is an observation."""
    if (
        not isinstance(data, dict)
        or data.get("source") != "riot_match_v5"
        or integer(data.get("version")) != 1
        or not isinstance(data.get("players"), list)
        or len(data["players"]) != 10
    ):
        return
    status = data.get("timeline")
    if status not in ("disabled", "unavailable", "invalid", "partial", "observed", "too_short"):
        return

    def count(x):
        return x if type(x) is int and 0 <= x < 2**31 else None

    duration = count(data.get("duration_seconds")) or None
    seen, rows = set(), []
    for raw in data["players"]:
        if not isinstance(raw, dict):
            return
        uid = integer(raw.get("player"))
        if uid not in slots or uid in seen or slots[uid][0] != raw.get("side"):
            return
        seen.add(uid)
        position = raw.get("position")
        p = dict(player=uid, side=slots[uid][0], position=position if position in ROLES else None)
        for key in ("champion_id", "kills", "deaths", "assists", "gold", "cs", "damage"):
            p[key] = count(raw.get(key))
        for minute in (10, 15):
            key = f"at_{minute}"
            p[key] = None
            frame = raw.get(key)
            if isinstance(frame, dict) and status in ("observed", "partial", "too_short"):
                ms = count(frame.get("timestamp_ms"))
                if (
                    ms
                    and abs(ms - 60000 * minute) <= 15000
                    and (duration is None or (duration >= 60 * minute and ms < (duration + 1) * 1000))
                ):
                    p[key] = dict(timestamp_ms=ms, **{k: count(frame.get(k)) for k in ("gold", "xp", "cs")})
        rows.append(p)
    for side in SIDES:
        team = [p for p in rows if p["side"] == side]
        if {p["position"] for p in team} != set(ROLES):
            for p in team:
                p["position"] = None
    return dict(version=1, source="riot_match_v5", duration_seconds=duration, timeline=status, players=rows)


def settle(players, mode, game_number, teams_id, history_id, source, measurements):
    final = positions(players)
    doc = one(players)
    if not doc or not final or mode not in MODES:
        return
    if not verified(doc, mode, final) or any(
        bool(p.get("series_id")) != (doc["kind"] == "rematch") for p in players
    ):
        logging.warning("Unverified team lock or swap trail. Omitting optional snapshot.")
        return
    result = deepcopy(doc)
    changed = any(final[p["player"]] != (p["side"], p["role"]) for p in result["roster"])
    result.update(
        reported_at=stamp(),
        game_number=integer(game_number),
        teams_message_id=integer(teams_id),
        history_message_id=integer(history_id),
        source=source if source in SOURCES else None,
        lineup_changed=changed,
        final_gaps=margins(result["roster"], final),
        performance=performance(measurements, final) if source == "riot_verified" else None,
    )
    return result
