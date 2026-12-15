"""Read-only PCL pair statistics. Every outcome is from the selected player's side."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from itertools import groupby
import json

from database import DISCORD_LEADERBOARD_PLAYER, connect, membership_guild_id
from player_analytics import ALL, CURRENT, lane_name, roster

MIN_GAMES = 10
MODES = {"open", "emerald", "diamond", "captains", "tournament"}


@dataclass(frozen=True, slots=True)
class Game:
    season: tuple[str, str]
    number: int
    played: str
    winner: str
    ids: tuple[int, ...]  # Blue first, then Red.
    roles: tuple[str | None, ...]
    provenance: tuple[str, ...] = ("native",) * 10


def discord_id(value):
    text = str(value)
    if text.isascii() and text.isdecimal() and len(text) <= 19 and 0 < int(text) < 2**63:
        return int(text)


def assigned(team):
    """Accept structured rosters only. No name lookup or preferred-role fallback."""
    if isinstance(team, str):
        try:
            team = json.loads(team)
        except ValueError:
            return
    if isinstance(team, dict):
        team = list(team.values())
    if not isinstance(team, list) or len(team) != 5 or not all(isinstance(p, dict) for p in team):
        return
    if any(value is not None and (not isinstance(value, str) or value not in MODES)
           for p in team for value in (p.get("mode"), p.get("queue_type"), p.get("game_mode"))):
        return
    return [(discord_id(p.get("discord_id")), lane_name(p.get("assigned_role", p.get("role"))),
             p.get("name")) for p in team]


def decode(row):
    number, played, winner, season, archived, ids, roles, mode, blue, red = row
    if not number or number < 1 or winner not in ("blue", "red"):
        return
    if mode is not None and (not isinstance(mode, str) or mode not in MODES):
        return
    if ids is None:
        left, right = assigned(blue), assigned(red)
        if not left or not right:
            return
        ids, roles, _ = zip(*(left + right))
    else:
        if mode not in MODES:
            return
        ids = tuple(map(discord_id, ids))
        roles = tuple(map(lane_name, roles)) if roles and len(roles) == 10 else (None,) * 10
    if len(ids) != 10 or None in ids or any(i in range(900001, 900011) for i in ids) or len(set(ids)) != 10:
        return
    return Game((season, archived), number, played, winner, ids, roles)


def unique_games(rows):
    """Ignore exact replays. Quarantine conflicting copies of a season-local ID."""
    games = {}
    for row in rows:
        key = ((row[3], row[4]), row[0])
        game = decode(row)
        if key in games and games[key] != game:
            games[key] = None
        else:
            games[key] = game
    return [g for g in games.values() if g is not None]


@dataclass
class Record:
    games: int = 0
    wins: int = 0

    def add(self, won):
        self.games += 1
        self.wins += int(won)

    @property
    def losses(self):
        return self.games - self.wins

    @property
    def rate(self):
        return Fraction(self.wins, self.games) if self.games else None


@dataclass
class Summary:
    games: int = 0
    teammates: dict = field(default_factory=dict)
    opponents: dict = field(default_factory=dict)


def summarize(games, uid, season=ALL, role=None):
    result = Summary()
    for game in games:
        if uid not in game.ids or (season != ALL and game.season != season):
            continue
        index = game.ids.index(uid)
        if role and game.roles[index] != role:
            continue
        won = (index < 5) == (game.winner == "blue")
        result.games += 1
        # A direct matchup requires one confirmed assignment on each side.
        lane_known = not role or (game.roles[:5].count(role) == game.roles[5:].count(role) == 1)
        for i, other in enumerate(game.ids):
            if uid == other:
                continue
            teammate = (index < 5) == (i < 5)
            if role and not teammate and (not lane_known or game.roles[i] != role):
                continue
            board = result.teammates if teammate else result.opponents
            if other not in board:
                board[other] = Record()
            board[other].add(won)
    return result


def ranking(board, order):
    if order == "frequent":
        return sorted(board, key=lambda uid: (-board[uid].games, uid))
    if order not in ("high", "low", "even"):
        raise ValueError("Unknown ranking order")

    def key(uid):
        row = board[uid]
        metric = row.rate
        if order == "high":
            metric = -metric
        elif order == "even":
            metric = abs(metric - Fraction(1, 2))
        return metric, -row.games, uid

    return sorted((uid for uid, row in board.items() if row.games >= MIN_GAMES), key=key)


def provisional(board, order):
    def key(uid):
        row = board[uid]
        metric = row.rate if order == "low" else -row.rate if order == "high" else 0
        return -row.games, metric, uid
    return sorted((uid for uid, record in board.items() if 0 < record.games < MIN_GAMES), key=key)


def highlights(board):
    high, low = ranking(board, "high"), ranking(board, "low")
    best = worst = None
    if high:
        if board[high[0]].rate != board[low[0]].rate:
            best, worst = high[0], low[0]
        elif board[high[0]].rate > Fraction(1, 2):
            best = high[0]
        elif board[low[0]].rate < Fraction(1, 2):
            worst = low[0]
    return next(iter(ranking(board, "frequent")), None), best, worst


@dataclass
class Pair:
    record: Record = field(default_factory=Record)
    combinations: dict = field(default_factory=dict)
    recent: tuple[bool, ...] = ()
    first: str | None = None
    last: str | None = None
    current: int = 0  # Signed, positive for selected-player wins.
    longest_wins: int = 0
    longest_losses: int = 0


def pair_stats(games, uid, other, together, season=ALL, role=None):
    if uid == other:
        raise ValueError("Choose two different players.")
    pair = Pair()
    timeline = []
    for game in games:
        if (season != ALL and game.season != season) or uid not in game.ids or other not in game.ids:
            continue
        a, b = game.ids.index(uid), game.ids.index(other)
        if ((a < 5) == (b < 5)) != together or (role and game.roles[a] != role):
            continue
        won = (a < 5) == (game.winner == "blue")
        pair.record.add(won)
        combo = game.roles[a], game.roles[b]
        if all(combo):
            pair.combinations.setdefault(combo, Record()).add(won)
        timeline.append((game, won))
    if not timeline:
        return pair
    try:
        ordered = sorted((datetime.strptime(g.played, "%Y-%m-%d %H:%M"), g.number, g.season, won)
                         for g, won in timeline)
    except (TypeError, ValueError):
        return pair
    # ID order breaks minute ties only within a season.
    if any(x[0] == y[0] and x[2] != y[2] for x, y in zip(ordered, ordered[1:])):
        return pair
    pair.first, pair.last = (str(ordered[i][0].date()) for i in (0, -1))
    pair.recent = tuple(row[-1] for row in reversed(ordered[-10:]))
    for won, run in groupby(row[-1] for row in ordered):
        length = sum(1 for _ in run)
        pair.current = length if won else -length
        pair.longest_wins = max(pair.longest_wins, pair.current)
        pair.longest_losses = max(pair.longest_losses, -pair.current)
    return pair


# Reuse the two authoritative result tables. Keep the indexable ID lookup
# separate from the transitional text scan, which shrinks relative to new data.
SAVED = """
    SELECT id AS number, date_played, lower(winner) AS winner, 'Current season' AS season, '' AS archived,
           relationship_ids, relationship_roles, relationship_mode, blue_team, red_team, id AS source_key, xmin::text AS version FROM matches
    UNION ALL
    SELECT original_match_id, date_played, lower(winner), season_name, archived_at,
           relationship_ids, relationship_roles, relationship_mode, blue_team, red_team, -id, xmin::text FROM season_match_history
"""


def tournament_evidence(conn, uid, *, live_only=False):
    """Use only completed local-ID snapshots. Never select credentials or linked accounts."""
    if not conn.execute("SELECT to_regclass('riot_games') IS NOT NULL").fetchone()[0]:
        return {}
    # Project only historical roster fields. A season reset can reuse local IDs.
    def side(key):
        return f"""(SELECT jsonb_agg(jsonb_build_object(
            'discord_id', p->'discord_id', 'name', p->'name', 'assigned_role', p->'assigned_role') ORDER BY pos)
            FROM jsonb_array_elements(CASE WHEN jsonb_typeof(snapshot->'{key}')='array'
                THEN snapshot->'{key}' ELSE '[]'::jsonb END) WITH ORDINALITY AS t(p,pos))"""

    # Never narrow the ambiguity check to snapshots containing this one player.
    scope = "AND local_match_id IN (SELECT id FROM matches)" if live_only else ""
    rows = conn.execute(f"""WITH relevant AS (
        SELECT DISTINCT local_match_id FROM riot_games WHERE status='completed' {scope}
        AND (%s::boolean OR snapshot->'blue' @> %s::jsonb OR snapshot->'red' @> %s::jsonb
             OR local_match_id IN (
                 SELECT coalesce(l.live_id,h.original_match_id) FROM history_links l
                 LEFT JOIN season_match_history h ON l.archive_id=h.id
                 WHERE l.identities @> ARRAY[%s]::bigint[]))
    )
        SELECT local_match_id, lower(winner), created_at AT TIME ZONE 'UTC',
        {side('blue')}, {side('red')} FROM riot_games
        WHERE status='completed' AND local_match_id IN (SELECT local_match_id FROM relevant)""",
                        (uid is None,) + (json.dumps([{"discord_id": uid}]),) * 2 + (uid,))
    evidence = defaultdict(list)
    for number, winner, created, blue, red in rows:
        left, right = assigned(blue), assigned(red)
        if not left or not right:
            continue
        team = left + right
        if not all(role and isinstance(name, str) and name.strip() for _, role, name in team):
            continue
        if len({name.casefold() for _, _, name in team}) != 10:
            continue
        evidence[number].append((winner, created, team))
    return evidence


def corroborate(row, candidates, *, flag_conflicts=False):
    number, played, winner, season, archived, _, _, mode, blue, red = row
    if mode is not None:
        return
    left, right = roster(blue), roster(red)
    if len(left) != 5 or len(right) != 5:
        return
    try:
        end = datetime.strptime(played, "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return
    matches = [(created, team) for result, created, team in candidates if result == winner
               and -60 < (end - created).total_seconds() <= 3 * 3600
               and [(p.role, p.name) for p in left + right] == [(role, name) for _, role, name in team]]
    if flag_conflicts and len(matches) > 1:
        return False
    if len(matches) == 1:
        created, team = matches[0]
        ids, roles, _ = zip(*team)
        return (number, created, ids), (number, played, winner, season, archived, ids, roles, "tournament", None, None)


def read_games(conn, uid):
    evidence = tournament_evidence(conn, uid)
    # Read every copy of a selected key, including conflicting copies which
    # no longer contain this player. A match number alone is not globally unique.
    rows = conn.execute(f"""WITH saved AS NOT MATERIALIZED ({SAVED}), wanted AS (
            SELECT number, season, archived FROM saved WHERE relationship_ids @> ARRAY[%s]::bigint[]
            UNION
            SELECT number, season, archived FROM saved WHERE relationship_ids IS NULL AND (
                number = ANY(%s::int[]) OR strpos(blue_team, %s) > 0 OR strpos(red_team, %s) > 0)
            UNION
            SELECT coalesce(l.live_id,h.original_match_id), coalesce(h.season_name,'Current season'),
                   coalesce(h.archived_at,'') FROM history_links l
            LEFT JOIN season_match_history h ON l.archive_id=h.id
            WHERE l.identities @> ARRAY[%s]::bigint[]
        )
        SELECT number, date_played, winner, season, archived, relationship_ids,
               relationship_roles, relationship_mode,
               blue_team, red_team, source_key, l.fingerprint, l.identities, l.provenance
        FROM saved JOIN wanted USING (number, season, archived)
        LEFT JOIN history_links l USING (source_key)""", (uid, list(evidence), str(uid), str(uid), uid))
    from historical_identity_recovery import resolve
    return [game for _, _, game, _, _ in resolve(rows, evidence) if game and uid in game.ids]


@dataclass
class Report:
    registered: set[int]
    archives: list
    summary: Summary
    pair: Pair | None
    has_games: bool = False
    has_records: bool = False


def load_report(uid, season=ALL, role=None, other=None, together=True, *, guild_id=None):
    """Fresh snapshot for each action. No pair cache or per-player queries."""
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        games = read_games(conn, uid)
        recorded = bool(games) or conn.execute("""SELECT EXISTS (
            SELECT 1 FROM players WHERE discord_id=%s AND wins+losses>0
            UNION ALL SELECT 1 FROM season_player_history WHERE discord_id=%s AND wins+losses>0
        )""", (uid, uid)).fetchone()[0]
        ids = {uid} | {item for game in games for item in game.ids}
        if other is not None:
            ids.add(other)
        registered = {row[0] for row in conn.execute(
            f"""SELECT p.discord_id FROM players p WHERE p.discord_id = ANY(%s::bigint[])
                AND {DISCORD_LEADERBOARD_PLAYER}""", (list(ids), membership_guild_id() or guild_id))}
    archives = sorted({g.season for g in games if g.season != CURRENT}, key=lambda s: (s[1], s[0]), reverse=True)
    summary = summarize(games, uid, season, role)
    pair = pair_stats(games, uid, other, together, season, role) if other is not None else None
    return Report(registered, archives, summary, pair, bool(games), recorded)
