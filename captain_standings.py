"""Display-only captain MMR, rebuilt from surviving rated results in result order."""
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass

from database import calculate_streak_rating_change


@dataclass
class Captain:
    rating: int = 1000
    wins: int = 0
    losses: int = 0
    streak: int = 0

    def stats(self):
        games = self.wins + self.losses
        return dict(rating=self.rating, streak=self.streak, wins=self.wins, losses=self.losses, games=games,
                    rate=round(100 * self.wins / games) if games else None)


# Reviewed pre-tracking draft confirmations. Each digest binds one Match Ready
# post to its exact blue and red roster labels, without publishing player data.
# No inference from draft order, skill, coins, or the current player directory.
CONFIRMED = frozenset({
    "f27200c16deb8e666a8eef03435e6c4cdf44c0248acb706a60c02dafb11af05e",
    "204e155453195a877e86682eed2850f00e0dc7c212b3d01ff5b9c79b03d6f14f",
})


def historical_pair(message, ids, blue, red):
    if not message or not ids or len(ids) != 10 or len(set(ids)) != 10:
        return
    try:
        teams = [json.loads(team) if isinstance(team, str) else team for team in (blue, red)]
        if not all(isinstance(team, list) and len(team) == 5 for team in teams):
            return
        names = [label.split(": ", 1)[1] for team in teams for label in team]
    except (ValueError, IndexError, TypeError, AttributeError):
        return
    matches = [(ids[i], ids[j]) for i in range(5) for j in range(5, 10)
               if hashlib.sha256(f"{message}|{names[i]}|{names[j]}".encode()).hexdigest()
               in CONFIRMED]
    return matches[0] if len(matches) == 1 else None


def current(conn):
    rows = conn.execute("""
        SELECT captain_ids, lower(winner), result_message_id, relationship_ids,
               CASE WHEN captain_ids IS NULL THEN blue_team END,
               CASE WHEN captain_ids IS NULL THEN red_team END
        FROM matches WHERE relationship_mode = 'captains' ORDER BY id
    """, ()).fetchall()

    def verified():
        seen = set()
        for pair, winner, message, ids, blue, red in rows:
            if not ids or len(ids) != 10 or len(set(ids)) != 10 or not all(
                    type(uid) is int and uid > 0 and not 900001 <= uid <= 900010 for uid in ids):
                continue
            if pair is None:
                pair = historical_pair(message, ids, blue, red)
            if (not pair or len(pair) != 2 or pair[0] not in ids[:5] or pair[1] not in ids[5:]
                    or winner not in ("blue", "red") or (message and message in seen)):
                continue
            seen.add(message)
            yield pair, winner
    return replay(verified())


def profile(uid):
    from database import connect
    with connect() as conn:
        from coin_pools import public
        stats = current(conn)[uid].stats()
        coins = public(conn)
        if coins is not None:
            stats["coins"] = coins.get(uid, 0)
        return stats


def replay(results):
    standings = defaultdict(Captain)
    for pair, side in results:
        if (side not in ("blue", "red") or not pair or len(pair) != 2
                or not all(pair) or pair[0] == pair[1]):
            continue
        win, loss = pair if side == "blue" else reversed(pair)
        winner, loser = standings[win], standings[loss]
        winner.rating += calculate_streak_rating_change(winner.streak, True)
        loser.rating += calculate_streak_rating_change(loser.streak, False)
        winner.streak = max(0, winner.streak) + 1
        loser.streak = min(0, loser.streak) - 1
        winner.wins += 1
        loser.losses += 1
    return standings
