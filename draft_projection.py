"""Pre-draft format comparison using a snapshot of the ten ready players."""
from dataclasses import dataclass
from itertools import combinations, permutations
from statistics import median

import three_roles as rules
from pcl_ratings import ROLES

# Proposed pilot threshold in total assigned-role MMR, independent of lane caps.
LARGE_GAP = 500


@dataclass(frozen=True)
class Offer:
    gap: float
    high: int
    splits: int
    blue: list
    red: list
    open_gap: int


def _totals(team, eligible, preferred, scores):
    """All attainable role totals at maximum first/second preference coverage."""
    best = -1
    totals = set()
    for order in permutations(team):
        if any(r not in eligible[u] for u, r in zip(order, ROLES)):
            continue
        count = sum(r in preferred[u] for u, r in zip(order, ROLES))
        if count < best:
            continue
        if count > best:
            best = count
            totals.clear()
        totals.add(sum(scores[u][r] for u, r in zip(order, ROLES)))
    return totals


def _gaps(roster, captains):
    """One conservative gap per feasible 5v5 split, independent of pick order.

    Either captain can pick first. A legal split stays reachable by choosing
    players from that split, since automatic picks are common to every matching
    completion. Count each split once even if it allows many assignments.
    """
    eligible = {u: rules.allowed(p) for u, p in roster.items()}
    preferred = {u: rules.preferences(p)[:2] for u, p in roster.items()}
    scores = {u: p.get("role_ratings") for u, p in roster.items()}
    for u, roles in eligible.items():
        if not roles or not isinstance(scores[u], dict):
            return
        if any(not _rating(scores[u].get(r)) for r in roles):
            return

    remaining = [u for u in roster if u not in captains]
    for group in combinations(remaining, 4):
        left = _totals((captains[0], *group), eligible, preferred, scores)
        if left:
            other = (captains[1], *(u for u in remaining if u not in group))
            right = _totals(other, eligible, preferred, scores)
            if right:
                yield min(abs(x - y) for x in left for y in right)


def _rating(n):
    return type(n) is int and 0 <= n < 2**31


def propose(roster, captains):
    """Return an optional comparison, never change a team or the queue format."""
    if len(roster) != 10 or len(captains) != 2 or len(set(captains)) != 2:
        return None
    if any(u not in roster for u in captains):
        return None
    if any(p.get("discord_id") != u or not _rating(p.get("rating")) for u, p in roster.items()):
        return None

    gaps = list(_gaps(roster, captains))
    high = sum(gap >= LARGE_GAP for gap in gaps)
    # Strict majority. A high median alone can be misleading on an even split.
    if 2 * high <= len(gaps):
        return None
    projected = median(gaps)
    plan = rules.balance(list(roster.values()))
    if plan is None:
        return None
    blue, red, open_gap = plan[:3]
    if open_gap >= LARGE_GAP or 2 * open_gap > projected:
        return None
    return Offer(projected, high, len(gaps), blue, red, open_gap)
