"""Pure Open Queue diagnosis. Run off the event loop for one blocked signup version."""
from dataclasses import dataclass, field
from functools import lru_cache
from types import MappingProxyType
from typing import Mapping

import three_roles as rules
from pcl_ratings import ROLES


@dataclass(frozen=True)
class Offer:
    role: str
    gap: int
    ready: bool
    rating: int


@dataclass(frozen=True)
class Diagnosis:
    # All offers are alternatives (ready), or one set that must accept together.
    offers: Mapping[int, Offer] = field(default_factory=lambda: MappingProxyType({}))
    cap: int | None = None
    plan: tuple | None = None
    missing: tuple = ()


def _valid(uid, p):
    return (isinstance(p, dict) and uid == p.get("discord_id") and type(p.get("rating")) is int
            and isinstance(p.get("role_ratings"), dict)
            and all(type(p["role_ratings"].get(r)) is int for r in ROLES)
            and (p.get("emergency_fill") or "emergency_role" not in p)
            and all(isinstance(r, str) for r in rules.preferences(p))
            and bool(rules.allowed(p)))


def _project(pool, assignments):
    """Lock every offered role and run the same admission and pairing as a real signup."""
    trial = dict(pool)
    for uid, role in assignments.items():
        trial[uid] = dict(pool[uid], emergency_fill=True, emergency_role=role)
    selected = rules.earliest(trial)
    if not assignments.keys() <= set(selected):
        return {}
    plan = rules.balance([trial[u] for u in selected])
    if not plan:
        return {}
    result = {}
    for role, a, b in zip(ROLES, *plan[:2]):
        gap = abs(a["role_ratings"][role] - b["role_ratings"][role])
        for p in (a, b):
            uid = p["discord_id"]
            if uid in assignments and assignments[uid] == role and rules.bonus(p):
                result[uid] = Offer(role, gap, len(assignments) == 1, p["role_ratings"][role])
    return result if result.keys() == assignments.keys() else {}


def _joint(players):
    """Find one minimum-consent assignment across the ten seats, keeping prior locks."""
    edges = rules.pair_edges([dict(p, emergency_fill=True) for p in players], 500)
    current = [rules.allowed(p) for p in players]

    @lru_cache(None)
    def visit(k, mask):
        if k == len(edges):
            return 0, 0, ()
        role, pairs = edges[k]
        best = None
        for bits, i, j, gap in pairs:
            if mask & bits:
                continue
            rest = visit(k + 1, mask | bits)
            if rest is None:
                continue
            changes = tuple((n, role) for n in (i, j) if role not in current[n])
            # Lane traversal order can change after a lock. Break ties in seat
            # order so equivalent plans don't swap other people's offers.
            candidate = (rest[0] + len(changes), rest[1] + abs(gap), tuple(sorted(rest[2] + changes)))
            if best is None or candidate < best:
                best = candidate
        return best

    result = visit(0, 0)
    return {players[n]["discord_id"]: role for n, role in result[2]} if result else {}


def _offers(roster, pool):
    offers = {}
    candidates = [uid for uid, p in roster.items() if len(rules.allowed(p)) == 3]
    if not candidates:
        return {}
    for uid in candidates:
        # Prefer the same FIFO ten and off-role as the existing private preview.
        trial = dict(pool)
        trial[uid] = dict(pool[uid], emergency_fill=True)
        selected = rules.earliest(trial)
        if uid not in selected:
            continue
        plan = rules.balance([trial[u] for u in selected])
        if plan:
            p = next(p for p in plan[0] + plan[1] if p["discord_id"] == uid)
            if rules.bonus(p):
                offers.update(_project(pool, {uid: p["assigned_role"]}))
    if offers:
        return offers
    # Separate per-player suggestions can describe mutually exclusive plans.
    # Bind one feasible group instead, then recalculate after each real consent.
    group = _joint(list(roster.values()))
    return _project(pool, group) if group else {}


def _snapshot(plan):
    def side(players):
        return tuple(MappingProxyType(dict(p, role_ratings=MappingProxyType(dict(p["role_ratings"]))))
                     for p in players)
    return side(plan[0]), side(plan[1]), *plan[2:]


def diagnose(roster, waiting):
    """Only the current ten can receive a gap exception. Fill still honors the waitlist."""
    if len(roster) != 10 or roster.keys() & waiting.keys():
        return Diagnosis()
    pool = {**roster, **waiting}
    if not all(_valid(uid, p) for uid, p in pool.items()) or rules.earliest(pool):
        return Diagnosis()
    players = list(roster.values())
    missing = tuple(r for r in ROLES if sum(r in rules.allowed(p) for p in players) < 2)
    offers = MappingProxyType(_offers(roster, pool))
    cap = None if missing else rules.minimum_lane_cap(players)
    if cap is not None and cap > 500:
        plan = rules.balance(players, substitution_cap=cap)
        if plan:
            return Diagnosis(offers, cap, _snapshot(plan), missing)
    return Diagnosis(offers, missing=missing)
