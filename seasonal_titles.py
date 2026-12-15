"""Exclusive PCL standings. Higher comparison keys always win."""

from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime
from fractions import Fraction

from database import calculate_streak_rating_change

VERSION = 1
TITLES = {
    "champion": (
        "👑 The Champion",
        "Highest overall MMR",
        lambda p: (p.rating, p.w, p.rate, p.games) if p.rating is not None else None,
    ),
    "conqueror": ("🏆 The Conqueror", "Most wins", lambda p: (p.w, p.rate, p.rating) if p.w else None),
    "prodigy": (
        "📈 The Prodigy",
        "Highest win rate • 20+ games",
        lambda p: (p.rate, p.games, p.w, p.rating) if p.games >= 20 else None,
    ),
    "grinder": ("🎮 The Grinder", "Most games", lambda p: (p.games, p.w, p.rating)),
    "liability": (
        "📉 The Liability",
        "Lowest win rate • 20+ games",
        lambda p: (-p.rate, p.games, p.l) if p.games >= 20 else None,
    ),
    "inter": ("💀 The Inter", "Most losses", lambda p: (p.l, -p.rate, p.games) if p.l else None),
    "climber": (
        "🚀 The Climber",
        "Largest positive earned change",
        lambda p: (p.delta, p.rate, p.w) if (p.delta or 0) > 0 else None,
    ),
    "freefall": (
        "🪦 The Freefall",
        "Largest negative earned change",
        lambda p: (-p.delta, p.l, -p.rate) if (p.delta or 0) < 0 else None,
    ),
    "unstoppable": (
        "🔥 The Unstoppable",
        "Longest winning streak",
        lambda p: (p.best, p.w, p.rate) if p.best else None,
    ),
    "cursed": (
        "🥶 The Cursed",
        "Longest losing streak",
        lambda p: (p.worst, p.l, -p.rate) if p.worst else None,
    ),
}


@dataclass
class Standing:
    uid: int
    rating: int | None
    w: int = 0
    l: int = 0
    delta: int | None = None
    best: int = 0
    worst: int = 0
    attained: dict = field(default_factory=dict)

    @property
    def games(self):
        return self.w + self.l

    @property
    def rate(self):
        return Fraction(self.w, self.games)


def statistic(k, p):
    return dict(
        champion=f"{p.rating:,} MMR" if p.rating is not None else "",
        conqueror=f"{p.w} wins",
        grinder=f"{p.games} games",
        inter=f"{p.l} losses",
        climber=f"{p.delta or 0:+} MMR",
        freefall=f"{p.delta or 0:+} MMR",
        unstoppable=f"{p.best} consecutive wins",
        cursed=f"{p.worst} consecutive losses",
    ).get(k, f"{100 * float(p.rate):.1f}% WR · {p.w}W / {p.l}L")


def winners(players, incumbents=None, missing=()):
    result = {}
    active = [p for p in players if p.games]
    for k, (_, _, score) in TITLES.items():
        if k in missing:
            result[k] = {"uid": None, "text": "Historical data unavailable"}
            continue
        qualified = [(value, p) for p in active if (value := score(p))]
        if not qualified:
            result[k] = {"uid": None, "text": "Unclaimed"}
            continue
        best = max(v for v, p in qualified)
        tied = [p for v, p in qualified if v == best]
        incumbent = (incumbents or {}).get(k, {}).get("uid")
        timed = all(p.attained.get(k) for p in tied)
        p = min(tied, key=lambda p: (p.uid != incumbent, p.attained[k] if timed else "", p.uid))
        reason = (
            "score"
            if len(tied) == 1
            else "incumbent"
            if p.uid == incumbent
            else "attainment then ID"
            if timed
            else "ID"
        )
        result[k] = {**asdict(p), "text": statistic(k, p), "decision": reason, "key": list(map(str, best))}
    return result


def calculate(rows, records, incumbents=None, *, historical=False):
    """Rows are eligible registration snapshots. Records are the shared recovery projection, in local ID order."""
    players = {}
    expected = {}
    issues = Counter()
    for uid, rating, w, l, delta in rows:
        if uid in players:
            issues["duplicate registration"] += 1
        players[uid] = Standing(uid, rating, delta=delta)
        expected[uid] = (w, l)
    runs = Counter()
    earned = Counter()
    observed = [0, 0]
    previous = None
    total = 0
    for raw, game, status in records:
        if status == "unsupported":
            continue
        if not game or any(900001 <= uid <= 900010 for uid in game.ids):
            issues[status if not game else "test"] += 1
            runs.clear()
            observed = [0, 0]
            continue
        total += 1
        try:
            stamp = datetime.fromisoformat(game.played)
            if previous and stamp < previous:
                raise ValueError()
            previous = stamp
        except (ValueError, TypeError):
            issues["ordering"] += 1
            runs.clear()
            observed = [0, 0]
        for index, uid in enumerate(game.ids):
            if uid not in players:
                continue
            p = players[uid]
            won = (index < 5) == (game.winner == "blue")
            p.w += won
            p.l += not won
            earned[uid] += calculate_streak_rating_change(runs[uid], won)
            if earned[uid] == p.delta and p.delta:
                p.attained.setdefault("climber" if p.delta > 0 else "freefall", game.played)
            runs[uid] = max(0, runs[uid]) + 1 if won else min(0, runs[uid]) - 1
            observed[0] = max(observed[0], runs[uid])
            observed[1] = max(observed[1], -runs[uid])
            if runs[uid] > p.best:
                p.best = runs[uid]
                p.attained["unstoppable"] = game.played
            if -runs[uid] > p.worst:
                p.worst = -runs[uid]
                p.attained["cursed"] = game.played
            p.attained["conqueror" if won else "inter"] = game.played
            p.attained["grinder"] = game.played
            # After the full rate tiebreak, tied players have the same W/L record.
            if p.games >= 20:
                p.attained.setdefault(str(p.rate), game.played)
    missing = set()
    gaps = sum(n for k, n in issues.items() if k not in ("ordering", "test"))
    for uid, p in players.items():
        if (p.w, p.l) != expected[uid]:
            issues["counter mismatch"] += 1
            p.delta = None
        elif p.games and earned[uid] != p.delta:
            # Never substitute a replay for a missing or inconsistent official counter.
            issues["earned change mismatch"] += 1
            p.delta = None
        if p.games and p.delta is None:
            missing.update(("climber", "freefall"))
        if p.games and p.rating is None:
            missing.update(("champion", "conqueror", "prodigy", "grinder"))
        if gaps or issues["ordering"]:
            p.attained.clear()
        elif p.games >= 20:
            p.attained["prodigy"] = p.attained["liability"] = p.attained[str(p.rate)]
        p.attained = {k: v for k, v in p.attained.items() if k in TITLES}
    if issues["ordering"] or gaps or issues["counter mismatch"]:
        missing.update(("unstoppable", "cursed"))
    if gaps or issues["ordering"]:
        missing.update(("climber", "freefall"))
    if historical and (gaps or issues["counter mismatch"] or not players or not total):
        missing.update(TITLES)
    return dict(
        awards=winners(players.values(), incumbents, missing),
        games=total,
        participants=sum(p.games > 0 for p in players.values()),
        issues=dict(issues),
        version=VERSION,
        unavailable=sorted(missing),
        eligible=sorted(players),
        observed=observed,
    )
