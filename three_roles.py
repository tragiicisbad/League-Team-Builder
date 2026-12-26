"""Shared role guarantees for admission, matchmaking and captain drafts."""
from functools import lru_cache
from itertools import combinations, product

from pcl_ratings import ROLES

KEYS = ("primary_role", "secondary_role", "third_role")
BONUS = 20


def preferences(player):
    return tuple(player.get(k) for k in KEYS)


def registered(player):
    choices = preferences(player)
    return len(set(choices)) == 3 and all(r in (*ROLES, "Fill") for r in choices)


def allowed(player, volunteer=True):
    choices = preferences(player)
    if not registered(player):
        return ()
    if volunteer and player.get("emergency_fill") and "emergency_role" in player:
        role = player["emergency_role"]
        return (role,) if role in ROLES and role not in choices else ()
    if "Fill" in choices or (volunteer and player.get("emergency_fill")):
        return tuple(ROLES)
    return choices


def bonus(player):
    return BONUS if (player.get("emergency_fill") and registered(player)
                     and player["assigned_role"] not in allowed(player, False)) else 0


def possible(roster, teams=((), ()), locked=None):
    """Perfect matching into ten distinct (side, lane) slots, including flex picks."""
    if len(roster) != 10 or len(set(teams[0]) | set(teams[1])) != sum(map(len, teams)):
        return False
    sides = {uid: t for t, team in enumerate(teams) for uid in team}
    if not sides.keys() <= roster.keys():
        return False
    fixed = {}
    for t, lanes in enumerate(locked or ()):
        for lane, uid in lanes.items():
            if uid in fixed or sides.get(uid) != t or lane not in allowed(roster[uid]):
                return False
            fixed[uid] = (t, lane)
    edges = {u: [fixed[u]] if u in fixed else
             list(product((sides[u],) if u in sides else (0, 1), allowed(p)))
             for u, p in roster.items()}
    owners = {}

    def insert(u, seen):
        for slot in edges[u]:
            if slot in seen:
                continue
            seen.add(slot)
            if slot not in owners or insert(owners[slot], seen):
                owners[slot] = u
                return True
        return False

    return all(insert(u, set()) for u in sorted(edges, key=lambda x: len(edges[x])))


def slots(order, teams):
    used = [len(team) - 1 for team in teams]
    left = []
    for n, side in enumerate(order):
        if used[side]:
            used[side] -= 1
        else:
            left.append(n)
    return left


def draft_options(roster, teams, order):
    """Count each undrafted player once per allowed role. Validate team splits separately."""
    left = slots(order, teams)
    lanes = {r: [] for r in ROLES}
    if not left:
        return lanes, {}
    side = order[left[0]]
    opponent = 1 - side
    free = [u for u in roster if all(u not in t for t in teams)]
    for uid in free:
        for role in allowed(roster[uid]):
            lanes[role].append(uid)

    # Every choice represents a set of complete, legal roster splits. Intersecting
    # those splits also finds mandatory picks caused by overlapping preferences.
    splits = []
    for group in combinations(free, 5 - len(teams[side])):
        own = set(group)
        trial = [list(team) for team in teams]
        trial[side].extend(group)
        trial[opponent].extend(u for u in free if u not in own)
        if possible(roster, trial):
            splits.append(own)

    moves = {}
    for uid in free:
        options = [group for group in splits if uid in group]
        if options:
            moves[uid] = forced_picks(order, left, side, uid, free, options)
    return lanes, moves


def forced_picks(order, left, side, uid, free, options):
    """Reserve a player's next slot only when all legal splits agree on their side."""
    pending = left[1:]
    picks = [(left[0], side, uid)]
    for other in free:
        if other == uid:
            continue
        if all(other in group for group in options):
            dest = side
        elif all(other not in group for group in options):
            dest = 1 - side
        else:
            continue
        n = next(n for n in pending if order[n] == dest)
        pending.remove(n)
        picks.append((n, dest, other))
    return sorted(picks)


def pair_edges(players, cap):
    result = []
    for role in ROLES:
        eligible = [i for i, p in enumerate(players) if role in allowed(p)]
        pairs = []
        for i, j in combinations(eligible, 2):
            gap = players[i]["role_ratings"][role] - players[j]["role_ratings"][role]
            if abs(gap) <= cap:
                pairs.append(((1 << i) | (1 << j), i, j, gap))
        result.append((role, pairs))
    return sorted(result, key=lambda x: len(x[1]))


def earliest(pool, captains=False):
    """Lexicographically earliest feasible ten. Earlier queue positions use higher bits."""
    entries = list(pool.items())
    if len(entries) < 10:
        return ()
    players = [p for _, p in reversed(entries)]
    edges = pair_edges(players, float("inf") if captains else 500)
    if any(not pairs for _, pairs in edges):
        return ()
    n = len(players)
    best = 0

    @lru_cache(None)
    def visit(k, mask):
        nonlocal best
        if k == 5:
            best = max(best, mask)
            return
        bound = mask
        for _ in range(10 - 2*k):
            bound |= 1 << (((1 << n) - 1 - bound).bit_length()-1)
        if bound <= best:
            return
        for bits, *_ in reversed(edges[k][1]):
            if not bits & mask:
                visit(k+1, mask | bits)
                if best == bound:
                    break

    visit(0, 0)
    return tuple(u for i, (u, _) in enumerate(entries) if best & (1 << (n-i-1)))


def fill_offer(roster, waiting, uid):
    """Return (off-role, ready with this consent) without modifying either queue."""
    if uid not in roster or len(allowed(roster[uid])) != 3:
        return None
    trial = {**roster, **waiting}
    trial[uid] = dict(roster[uid], emergency_fill=True)
    selected = earliest(trial)
    if selected:
        if uid in selected:
            plan = balance([trial[u] for u in selected])
            if plan:
                for p in plan[0] + plan[1]:
                    if p["discord_id"] == uid and bonus(p):
                        return p["assigned_role"], True
        return None

    # Several consents may be needed. For the ten seated players, minimize
    # extra volunteers, prefer this user among ties, then minimize lane gaps.
    if len(roster) != 10:
        return None
    players = list(roster.values())
    target = list(roster).index(uid)
    current = [allowed(p) for p in players]
    edges = pair_edges([dict(p, emergency_fill=True) for p in players], 500)

    @lru_cache(None)
    def complete(k, mask):
        if k == len(edges):
            return 0, 0, 0, ""
        role, pairs = edges[k]
        best = None
        for bits, i, j, gap in pairs:
            if mask & bits:
                continue
            rest = complete(k + 1, mask | bits)
            if rest is None:
                continue
            extra = [n for n in (i, j) if role not in current[n]]
            offer = role if target in extra else rest[3]
            score = (rest[0] + len(extra), -bool(offer), rest[2] + abs(gap), offer)
            if best is None or score < best:
                best = score
        return best

    result = complete(0, 0)
    return (result[3], False) if result and result[3] else None


def minimum_lane_cap(players):
    """Smallest possible worst gap across all role-legal assignments of these ten."""
    edges = pair_edges(players, float("inf"))

    @lru_cache(None)
    def visit(k, mask):
        if k == len(edges):
            return 0
        return min((max(abs(gap), visit(k + 1, mask | bits))
                    for bits, _, _, gap in edges[k][1] if not mask & bits),
                   default=float("inf"))

    cap = visit(0, 0)
    return None if cap == float("inf") else cap


def balance(players, *, substitution_cap=None):
    if len(players) != 10 or len({p["discord_id"] for p in players}) != 10:
        return None
    leaders = set(sorted(range(10), key=lambda i: -players[i]["rating"])[:2])
    # Only a reviewed substitution can supply an exception. Keep the normal
    # limit on match records so swaps and over-cap reporting stay unchanged.
    for cap in ((substitution_cap,) if substitution_cap is not None else (400, 500)):
        edges = pair_edges(players, cap)
        best = None
        chosen = None
        costs = {}
        for r, pairs in edges:
            for bits, i, j, gap in pairs:
                cost = abs(gap) * 2
                emergency = 0
                for a in (i, j):
                    p = players[a]
                    prefs = preferences(p)
                    if r not in allowed(p, False):
                        emergency += 1
                    elif r in prefs and prefs[0] != "Fill":
                        # Strong players take a smaller penalty for moving off main.
                        cost += (0, 125, 850)[prefs.index(r)] * (0.75 if a in leaders else 1)
                    elif prefs[0] != "Fill":
                        cost += 125 if prefs[1] == "Fill" else 850
                costs[r, bits] = (emergency, cost)
            pairs.sort(key=lambda x: costs[r, x[0]])

        def search(k, mask, spent, cost, path):
            nonlocal best, chosen
            if best == (0, 0, False, 0) or best and (spent, cost) > best[:2]:
                return
            if k == 5:
                for flips in product((0, 1), repeat=4):
                    blue = set()
                    delta = 0
                    for (_, i, j, gap), flip in zip(path, (0, *flips)):
                        blue.add(j if flip else i)
                        delta += -gap if flip else gap
                    split = len(blue & leaders) == 1
                    mirror = any({i, j} == leaders for _, i, j, _ in path)
                    key = (spent, cost + abs(delta)*3 + (0 if split else 120),
                           not mirror, abs(delta))
                    if best is None or key < best:
                        best, chosen = key, (path, blue)
                return
            r, pairs = edges[k]
            for pair in pairs:
                bits = pair[0]
                if not mask & bits:
                    extra, penalty = costs[r, bits]
                    search(k+1, mask | bits, spent+extra, cost+penalty, path+[pair])

        search(0, 0, 0, 0, [])
        if chosen:
            path, blue = chosen
            teams = [{}, {}]
            for (r, _), (_, i, j, _) in zip(edges, path):
                for a in (i, j):
                    teams[int(a not in blue)][r] = dict(players[a], assigned_role=r, lane_cap=min(cap, 500))
            return (*[[team[r] for r in ROLES] for team in teams], best[-1],
                    sum(abs(edge[3]) for edge in path), best[1])
    return None
