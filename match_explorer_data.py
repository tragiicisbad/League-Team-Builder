"""Read-only, season-scoped Discord match history, with fresh eligibility on every action."""

from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
import unicodedata

from database import DISCORD_LEADERBOARD_PLAYER, connect, membership_guild_id
from historical_identity_recovery import resolve
from player_analytics import ALL, CURRENT
from player_relationships import tournament_evidence

Season = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Player:
    name: str
    role: str | None
    discord_id: int | None


@dataclass(frozen=True, slots=True)
class Match:
    match_id: int
    played: str | None
    winner: str
    season: Season
    blue: tuple[Player, ...]
    red: tuple[Player, ...]
    blue_rating: int | None
    red_rating: int | None
    base_change: int | None

    @property
    def key(self):
        # Match IDs may repeat after a rollover, even under a reused season name.
        return self.season, self.match_id


@dataclass(frozen=True, slots=True)
class Report:
    archives: tuple[Season, ...]
    matches: tuple[Match, ...]
    player_available: bool


def _name(value):
    # Keep plain text. The Discord renderer escapes markdown once.
    text = " ".join((value or "").split()).translate(str.maketrans("@<>", "＠‹›"))
    return "".join(c for c in text if not unicodedata.category(c).startswith("C"))[:64].strip() or "Player"


def _played(value):
    # Validate the displayed calendar day and minute without inventing a time zone.
    if not isinstance(value, str):
        return None
    try:
        if len(value) == 10 and date.fromisoformat(value).isoformat() == value:
            return value
        if len(value) == 16 and datetime.fromisoformat(value).isoformat(" ", timespec="minutes") == value:
            return value
    except ValueError:
        pass
    return None


def _rows(db, season, uid, evidence, start, end):
    # Resolve every copy of a candidate key. A conflicting archive copy or a second
    # use of a tournament snapshot must not disappear behind a player/season filter.
    where, params = [], []
    if season != ALL:
        where.append("season = %s AND archived = %s")
        params.extend(season)
    if uid is not None:
        where.append("(relationship_ids IS NULL OR relationship_ids @> ARRAY[%s]::bigint[])")
        params.append(uid)
    if start:
        where.append("date_played >= %s")
        params.append(start.isoformat())
    if end:
        where.append("left(date_played, 10) <= %s")
        params.append(end.isoformat())
    if where:
        scope = " AND ".join(where)
        # Include legacy tournament candidates across seasons for the ambiguity check.
        scope = f"""WHERE (season, archived, number) IN (
            SELECT season, archived, number FROM saved
            WHERE ({scope}) OR (relationship_ids IS NULL AND number = ANY(%s::int[])))"""
        params.append(list(evidence))
    else:
        scope = ""
    # First 14 columns follow the shared historical resolver, including physical
    # source key and source fingerprint. Staged review decisions are never read.
    return db.execute(f"""
        WITH saved AS NOT MATERIALIZED (
            SELECT id AS number, date_played, lower(winner) AS result,
                   'Current season' AS season, '' AS archived, relationship_ids,
                   relationship_roles, relationship_mode, blue_team, red_team,
                   id AS source_key, blue_rating, red_rating, rating_change FROM matches
            UNION ALL
            SELECT original_match_id, date_played, lower(winner), season_name,
                   archived_at, relationship_ids, relationship_roles, relationship_mode,
                   blue_team, red_team, -id, blue_rating, red_rating, rating_change
            FROM season_match_history
        )
        SELECT number, date_played, result, season, archived, relationship_ids,
               relationship_roles, relationship_mode, blue_team, red_team, s.source_key,
               l.fingerprint, l.identities, l.provenance, blue_rating, red_rating, rating_change
        FROM saved s LEFT JOIN history_links l ON s.source_key=l.source_key AND l.batch IS NOT NULL
        {scope}""", params)


def _project(rows, evidence, names, season, uid, start, end):
    ratings, conflicts = {}, set()

    def sources():
        for row in rows:
            key = row[3:5], row[0]
            if ratings.setdefault(key, row[14:17]) != row[14:17]:
                conflicts.add(key)
            yield row[:14]

    # Share immutable roster entries only within this read. Later reads recheck
    # membership and refresh names, including after a departure or revocation.
    @lru_cache(maxsize=2048)
    def participant(pid, role):
        return Player(names[pid], role, pid) if pid in names else Player("Unavailable", role, None)

    matches = []
    for _, _, game, _, status in resolve(sources(), evidence):
        if not game or (season != ALL and game.season != season) or (uid is not None and uid not in game.ids):
            continue
        key = game.season, game.number
        if key in conflicts or any(pid in range(900001, 900011) for pid in game.ids):
            continue
        if status == "recovered" and any(kind not in ("native", "verified", "confirmed") for kind in game.provenance):
            continue
        played = _played(game.played)
        if start or end:
            day = date.fromisoformat(played[:10]) if played else None
            if not day or (start and day < start) or (end and day > end):
                continue
        players = tuple(participant(pid, role) for pid, role in zip(game.ids, game.roles, strict=True))
        # The persisted rating_change is the team base, never an individual delta.
        matches.append(Match(game.number, played, game.winner, game.season, players[:5], players[5:], *ratings[key]))
    return tuple(sorted(matches, key=lambda m: (
        m.played or "", m.season == CURRENT, m.season[1], m.season[0], m.match_id), reverse=True))


def load(guild_id, *, season=CURRENT, player_id=None, start=None, end=None, member_ids=None):
    """Return newest first. Date bounds include both endpoints, in the recorded calendar."""
    # Same PCL fallback as bot.match_guild_id when no guild is configured.
    if guild_id != (membership_guild_id() or 1515283503657259108):
        raise ValueError("Open match history in the PCL server.")
    if start and end and start > end:
        raise ValueError("The end date must be on or after the start date.")
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        archives = tuple(db.execute("""SELECT DISTINCT season_name, archived_at FROM season_match_history
            WHERE lower(winner) IN ('blue','red') ORDER BY archived_at DESC, season_name"""))
        names = {pid: _name(name) for pid, name in db.execute(f"""
            SELECT p.discord_id, p.name FROM players p
            WHERE {DISCORD_LEADERBOARD_PLAYER} AND p.discord_id NOT BETWEEN 900001 AND 900010""", (guild_id,))
            if member_ids is None or pid in member_ids}
        if player_id is not None and player_id not in names:
            return Report(archives, (), False)
        if season not in (CURRENT, ALL) and season not in archives:
            return Report(archives, (), True)
        evidence = tournament_evidence(db, player_id)
        rows = _rows(db, season, player_id, evidence, start, end)
        return Report(archives, _project(rows, evidence, names, season, player_id, start, end), True)
