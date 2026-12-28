"""Read-only Match History adapter. Caller must authorize the row before use.

Pass a dict of native matches or season_match_history columns. Every player
reference is a 1-based index into this result's relationship_ids, before UI
sorting. Resolve only with the host's already permitted roster labels. These
indices can identify players within this match and require the same access checks.
"""

import captain_standings
import match_snapshot
from draft_record import SIDES, valid_picks


def _pair(pair, slots, *, final=False):
    if (not isinstance(pair, (list, tuple)) or len(pair) != 2 or pair[0] == pair[1]
            or not all(type(uid) is int and uid in slots for uid in pair)):
        return None
    if final and not slots[pair[0]] <= 5 < slots[pair[1]]:
        return None
    return {side: slots[uid] for side, uid in zip(SIDES, pair)}


def _v1(value):
    if isinstance(value, dict) and type(value.get("version")) is int and value["version"] == 1:
        return value
    return {}


def _positions(roster, slots):
    if (not isinstance(roster, list) or len(roster) != 10
            or not all(isinstance(p, dict) and type(p.get("player")) is int for p in roster)):
        raise ValueError
    initial = {p["player"]: (p.get("side"), p.get("role")) for p in roster}
    if initial.keys() != slots.keys() or not match_snapshot.valid_positions(initial):
        raise ValueError
    return initial


def _lineup(record, snapshot, slots, roles):
    """Match by identity, including role-only changes and swaps later undone."""
    final = {}
    if isinstance(roles, (list, tuple)) and len(roles) == 10:
        final = {uid: (SIDES[i // 5], roles[i]) for i, uid in enumerate(slots)}
        if not match_snapshot.valid_positions(final):
            final = {}
    initial = None
    count = None
    if snapshot:
        if not match_snapshot.verified(snapshot, "captains", final):
            raise ValueError
        initial = _positions(snapshot["roster"], slots)
        count = len(snapshot["swaps"])
    if record.get("roster") is not None:
        drafted = _positions(record["roster"], slots)
        if initial and initial != drafted:
            raise ValueError
        initial = drafted
    if initial and record.get("kind") == "draft":
        if any(initial[c][0] != s for c, s in zip(record["captains"], SIDES)):
            raise ValueError
    changed = initial != final if initial and final else None
    for doc in (record, snapshot):
        flag = doc.get("lineup_changed")
        if flag is None:
            continue
        if type(flag) is not bool or (changed is not None and flag != changed):
            raise ValueError
        changed = flag
    return changed, count


def project(row):
    """Return only whitelisted draft fields. Null means unknown or inapplicable.

    Choices follow commit order. Entries with the same decision belong to
    one action, even when automatic reservations fill a later snake slot.
    Original sides stay as drafted, including when both captains cross sides.
    """
    out = dict(status="unknown", original_captains=None, final_captains=None,
               final_source=None, priority=None, first_pick=None, first_side=None,
               choices=None, lineup_changed=None, swap_count=None)
    mode = row.get("relationship_mode")
    if mode != "captains":
        if mode in ("open", "diamond", "emerald", "mayram"):
            out["status"] = "not_applicable"
        return out
    ids = row.get("relationship_ids")
    if ids is None:
        return out
    if (not isinstance(ids, (list, tuple)) or len(ids) != 10
            or not all(type(u) is int and u > 0 and not 900001 <= u <= 900010 for u in ids)
            or len(set(ids)) != 10):
        return dict(out, status="conflict")
    slots = {uid: i for i, uid in enumerate(ids, 1)}
    record = _v1(row.get("draft_record"))
    snapshot = _v1(row.get("match_snapshot"))
    final = row.get("captain_ids")
    source = "captain_ids"
    post = row.get("result_message_id")
    if final is None and type(post) is int and post > 0:
        final = captain_standings.historical_pair(post, ids, row.get("blue_team"), row.get("red_team"))
        source = "reviewed"
    if final is not None:
        pair = _pair(final, slots, final=True)
        if not pair:
            return dict(out, status="conflict")
        out.update(status="partial", final_captains=pair, final_source=source)

    kind = record.get("kind")
    try:
        changed, count = _lineup(record, snapshot, slots, row.get("relationship_roles"))
    except (TypeError, KeyError, ValueError):
        return dict(out, status="conflict")
    out.update(lineup_changed=changed, swap_count=count)
    if changed or count:
        out["status"] = "changed"
    if kind == "rematch" or snapshot.get("kind") == "rematch":
        if (kind == "draft" or snapshot.get("kind") == "original"
                or record.get("picks") or record.get("captains")):
            return dict(out, status="conflict")
        return dict(out, status="rematch")
    if kind != "draft":
        return out
    caps = record.get("captains")
    original = _pair(caps, slots)
    first, priority = record.get("first_pick_captain"), record.get("priority_captain")
    side = record.get("first_pick_side")
    if (not original or type(first) is not int or first not in caps
            or type(priority) is not int or priority not in caps
            or side != SIDES[caps.index(first)]
            or (final is not None and set(caps) != set(final))):
        return dict(out, status="conflict")
    if changed is False and not _pair(caps, slots, final=True):
        return dict(out, status="conflict")
    if record.get("picks") is not None:
        if not valid_picks(record):
            return dict(out, status="conflict")
        out["choices"] = [dict(decision=p["decision"], slot=p["slot"], side=p["side"],
                               automatic=p["automatic"], player=slots[p["player"]])
                          for p in record["picks"]]
    status = "recorded" if out["choices"] and final is not None else "partial"
    return dict(out, status="changed" if changed or count else status,
                original_captains=original, first_pick=slots[first],
                first_side=side, priority=slots[priority])
