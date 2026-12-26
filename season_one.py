"""Season 1 standings shared by the website and private Discord browser."""
from collections import defaultdict
import re
from typing import NamedTuple

from database import SEASONAL_PLAYER
from historical_identity_recovery import resolve
from pcl_ratings import ROLES
from player_relationships import Record, tournament_evidence

_COLUMNS = {"Overall": "rating", **{role: f"{role.lower()}_rating" for role in ROLES}}


class Row(NamedTuple):
    uid: int
    name: str
    rating: int
    wins: int
    losses: int
    token: str | None
    delta: int | None
    primary: str | None
    secondary: str | None


def archive(conn, scope):
    # A rollover receipt survives custom season names. Legacy archives may
    # lack a receipt, so accept only an unambiguous Season 1 label there.
    archives = conn.execute("""
        SELECT h.season_name, h.archived_at, r.detail, r.guild,
               count(*), count(DISTINCT h.discord_id)
        FROM season_player_history h
        LEFT JOIN title_seasons t ON t.name=h.season_name AND t.archived=h.archived_at
        LEFT JOIN season_receipts r ON r.season=t.id
        WHERE h.archived_at<>'' AND (t.id IS NULL OR t.finalized IS NOT NULL)
        GROUP BY h.season_name, h.archived_at, r.detail, r.guild
    """).fetchall()
    candidates = []
    for name, stamp, detail, guild, total, unique in archives:
        if guild is not None and guild != scope[0]:
            continue
        number = (detail or {}).get("ending", {}).get("number")
        if number == 1 or (number is None and re.fullmatch(
                r"(?:pcl[ -]+)?s(?:eason)? *0?1", name.strip(), re.I)):
            candidates.append((name, stamp, total == unique))
    if len(candidates) != 1 or not candidates[0][2]:
        return None
    name, stamp, _ = candidates[0]
    return name, stamp


def games(conn, archive):
    name, stamp = archive
    matches = conn.execute("""
        SELECT m.original_match_id, m.date_played, lower(m.winner), m.season_name,
               m.archived_at, m.relationship_ids, m.relationship_roles, m.relationship_mode,
               m.blue_team, m.red_team, -m.id, l.fingerprint, l.identities, l.provenance
        FROM season_match_history m LEFT JOIN history_links l ON l.archive_id=m.id
        WHERE m.season_name=%s AND m.archived_at=%s
    """, (name, stamp)).fetchall()
    evidence = (tournament_evidence(conn, None)
                if any(m[5] is None and m[7] is None for m in matches) else {})
    for _, _, game, _, _ in resolve(matches, evidence):
        if game and not any(900001 <= uid <= 900010 for uid in game.ids):
            yield game


def read(conn, scope, role) -> list[Row] | None:
    """Start a read-only snapshot on a fresh connection. None means no reliable archive."""
    if role not in _COLUMNS:
        raise ValueError("Unsupported Season 1 board")
    column = _COLUMNS[role]
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    selected = archive(conn, scope)
    if selected is None:
        return None
    players = conn.execute(f"""
        SELECT p.discord_id, p.name, h.{column}, h.wins, h.losses,
               CASE WHEN p.public_history THEN p.pcl_profile_key END,
               h.season_rating_change, h.primary_role, h.secondary_role
        FROM season_player_history h JOIN players p ON p.discord_id=h.discord_id
        WHERE h.season_name=%s AND h.archived_at=%s AND {SEASONAL_PLAYER}
          AND h.{column} IS NOT NULL AND h.wins>=0 AND h.losses>=0
    """, (*selected, *scope)).fetchall()
    rows = (Row(*player) for player in players)
    if role == "Overall":
        return [row for row in rows if row.wins + row.losses > 0]

    records = defaultdict(Record)
    for game in games(conn, selected):
        for index, (uid, lane) in enumerate(zip(game.ids, game.roles)):
            if lane == role:
                records[uid].add((index < 5) == (game.winner == "blue"))
    # The stored point change spans all lanes. Only expose it for Overall.
    return [row._replace(wins=rec.wins, losses=rec.losses, delta=None)
            for row in rows if (rec := records.get(row.uid))]
