"""Save only published Captains Draft states, never in-flight edits or private menus."""

import copy
import time

FIELDS = ("captains", "teams", "eligibility_order", "invalid_ratings", "rating_lookup_failed",
          "started", "priority_captain", "first_pick_captain", "turn", "assignments",
          "confirmed", "order", "revision")


def checkpoint(draft, panel, test):
    data = {key: copy.deepcopy(getattr(draft, key)) for key in FIELDS}
    # Optional keys keep v1 checkpoints readable in both directions.
    data["pick_history"] = copy.deepcopy(getattr(draft, "pick_history", None))
    data["draft_context"] = copy.deepcopy(getattr(draft, "draft_context", None))
    data.update(version=1, guild=draft.channel.guild.id, channel=draft.channel.id,
                panel=panel, message=draft.message.id, test=test, roster=list(draft.roster),
                excused=sorted(draft.excused), expires=time.time() + 900)
    if getattr(draft, "participation", None) is not None:
        data["participation"] = copy.deepcopy(draft.participation)
    if getattr(draft, "fallback_pair", False):
        data["fallback_pair"] = True
    if getattr(draft, "auction", None):
        data["auction"] = copy.deepcopy(draft.auction)
    return data


def restore(draft, data, panel, test, roles):
    """Reject stale lineups and invalid state before registering any callbacks."""
    try:
        if not (data["version"] == 1 and data["guild"] == draft.channel.guild.id
                and data["channel"] == draft.channel.id and data["panel"] == panel
                and data["test"] is test and data["roster"] == list(draft.roster)
                and len(draft.roster) == 10 and type(data["message"]) is int
                and data["message"] > 0 and time.time() < data["expires"] <= time.time() + 900):
            return False
        caps, teams = data["captains"], data["teams"]
        turn, order = data["turn"], data["order"]
        priority, first = data["priority_captain"], data["first_pick_captain"]
        assignments, confirmed = data["assignments"], data["confirmed"]
        if (len(teams) != 2 or len(assignments) != 2 or len(confirmed) != 2
                or any(type(c) is not bool for c in confirmed) or all(confirmed)
                or type(turn) is not int or not 0 <= turn <= 8
                or type(data["revision"]) is not int or type(data["started"]) is not bool):
            return False
        excused = set(data["excused"])
        fallback = data.get("fallback_pair", False)
        if type(fallback) is not bool:
            return False
        participation = data.get("participation")
        excluded = set()
        if "participation" in data:
            from captain_eligibility import pool, valid
            if test or not valid(participation, draft.roster):
                return False
            allowed, _ = pool(participation, excused)
            excluded = set(draft.roster) - allowed
            if not fallback and "auction" not in data and excluded.intersection(caps):
                return False
        if fallback:
            from captain_auction import draw_options
            ranked = data["eligibility_order"]
            if ("auction" in data or data["invalid_ratings"] or data["rating_lookup_failed"]
                    or (not test and participation is None) or not caps or len(ranked) < 2
                    or (set(caps) != set(ranked[:2]) if data["started"] else caps != ranked[:2])
                    or any(draft.roster[a]["rating"] > draft.roster[b]["rating"]
                           for a, b in zip(ranked, ranked[1:]))
                    or draw_options(draft.roster, ranked, participation, excused) != ([(ranked[0], ranked[1])], True)):
                return False
        if caps:
            if (len(caps) != 2 or len(set(caps)) != 2 or excused.intersection(caps)
                    or not excused.issubset(draft.roster)
                    or sorted(data["eligibility_order"]) != sorted(draft.roster)
                    or any(not t or t[0] != caps[i] for i, t in enumerate(teams))):
                return False
        elif teams != [[], []]:
            return False
        elif not (data["invalid_ratings"] or data["rating_lookup_failed"]):
            from captain_auction import eligible_pairs
            ranked = data["eligibility_order"]
            if (excused or sorted(ranked) != sorted(draft.roster)
                    or eligible_pairs(draft.roster, ranked, excluded)):
                return False
        picked = teams[0] + teams[1]
        if len(set(picked)) != len(picked) or not set(picked).issubset(draft.roster):
            return False
        if priority is not None and priority not in caps:
            return False
        if data["started"]:
            if priority is None or first not in caps:
                return False
            a = caps.index(first)
            b = 1 - a
            if order != [a, b, b, a, a, b, b, a]:
                return False
        elif order or turn or (first is not None and first != priority):
            return False
        guaranteed = any("third_role" in p for p in draft.roster.values())
        if guaranteed:
            import three_roles
            left = three_roles.slots(order, teams)
            if turn != (left[0] if left else len(order)) or not three_roles.possible(draft.roster, teams, assignments):
                return False
        for side, team in enumerate(teams):
            if not guaranteed and len(team) != int(bool(caps)) + order[:turn].count(side):
                return False
            lanes = assignments[side]
            if (not isinstance(lanes, dict) or not set(lanes).issubset(roles)
                    or not set(lanes.values()).issubset(team) or len(set(lanes.values())) != len(lanes)
                    or (turn != 8 and lanes) or (confirmed[side] and len(lanes) != 5)):
                return False
        fields = {k: copy.deepcopy(data[k]) for k in FIELDS}
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return False
    draft.__dict__.update(fields)
    # Never invent earlier choices from roster order when resuming an old draft.
    import draft_record
    draft_record.resume(draft, data)
    draft.fallback_pair = fallback
    draft.participation = participation
    draft.excused = excused
    if "auction" in data:
        import captain_auction
        if test or not caps or not captain_auction.restore(draft, data["auction"]):
            return False
    draft.saved = data
    draft.timeout = max(1, data["expires"] - time.time())
    return True
