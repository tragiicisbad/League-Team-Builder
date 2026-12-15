"""Exclusive PCL standings. Higher comparison keys always win."""

from dataclasses import dataclass, asdict
from fractions import Fraction


VERSION = 2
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
    streak: int = 0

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
        p = min(tied, key=lambda p: (p.uid != incumbent, p.uid))
        reason = "score" if len(tied) == 1 else "incumbent" if p.uid == incumbent else "ID"
        result[k] = {**asdict(p), "text": statistic(k, p), "decision": reason, "key": list(map(str, best))}
    return result


def calculate(players, incumbents=None, *, complete=True):
    """One row per eligible registration. GP totals are appearances, never inferred match counts."""
    active = [p for p in players if p.games]
    missing = [] if complete else ["unstoppable", "cursed"]
    awards = winners(active, incumbents, missing)
    for key in missing:
        awards[key]["text"] = "Unclaimed · tracking began mid-season"
    return dict(
        awards=awards,
        games=sum(p.games for p in active),
        participants=len(active),
        version=VERSION,
        unavailable=missing,
        eligible=sorted(p.uid for p in players),
        complete=complete,
        issues={},
    )


def qualification(key, player, players, board):
    if not player.games:
        return "Needs 1 GP"
    if key in board["unavailable"]:
        return "Incomplete season coverage"
    score = TITLES[key][2]
    value = score(player)
    if not value:
        return "Needs " + TITLES[key][1].lower()
    holder = board["awards"][key]["uid"]
    ranked = sorted(
        (p for p in players if p.games and score(p)),
        key=lambda p: (score(p), p.uid == holder, -p.uid),
        reverse=True,
    )
    return f"Eligible · #{ranked.index(player) + 1}"
