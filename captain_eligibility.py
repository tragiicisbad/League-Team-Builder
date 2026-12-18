"""Participation requirements for new random draws, independent of ratings."""
from collections import Counter
from datetime import datetime, timedelta

MIN_GAMES = 15
MIN_RECENT = 5
WINDOW = timedelta(days=30)


def classify(totals, games, now):
    # Match timestamps are stored in server time to the minute.
    end = now.replace(second=0, microsecond=0)
    recent = Counter()
    seen = set()
    for game in games:
        if not game or (game.season, game.number) in seen:
            continue
        try:
            played = datetime.strptime(game.played, "%Y-%m-%d %H:%M")
        except (ValueError, TypeError):
            continue
        if end - WINDOW <= played <= end:
            seen.add((game.season, game.number))
            recent.update(set(game.ids))
    veterans = sorted(uid for uid, count in totals.items() if count >= MIN_GAMES)
    return [veterans, [uid for uid in veterans if recent[uid] >= MIN_RECENT]]


def load(roster):
    from database import connect
    from historical_identity_recovery import resolve
    from player_relationships import SAVED, tournament_evidence

    now = datetime.now()
    with connect() as conn:
        # A rollover cannot move matches between our two reads.
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        totals = dict(conn.execute("""
            SELECT discord_id, sum(wins + losses) FROM (
                SELECT discord_id, wins, losses FROM players WHERE discord_id = ANY(%s)
                UNION ALL
                SELECT discord_id, wins, losses FROM season_player_history WHERE discord_id = ANY(%s)
            ) records WHERE wins >= 0 AND losses >= 0 GROUP BY discord_id
        """, (list(roster), list(roster))).fetchall())
        if not any(n >= MIN_GAMES for n in totals.values()):
            return [[], []]
        # Resolve all copies of each recent match, including conflicting archives.
        rows = conn.execute(f"""
            WITH saved AS ({SAVED}), recent AS (
                SELECT DISTINCT number, season, archived FROM saved WHERE date_played >= %s
            )
            SELECT number, date_played, winner, season, archived, relationship_ids,
                   relationship_roles, relationship_mode, blue_team, red_team, source_key,
                   l.fingerprint, l.identities, l.provenance
            FROM saved JOIN recent USING (number, season, archived)
            LEFT JOIN history_links l USING (source_key)
        """, ((now - WINDOW).strftime("%Y-%m-%d %H:%M"),)).fetchall()
        evidence = (tournament_evidence(conn, None)
                    if any(r[5] is None and r[7] is None for r in rows) else {})
    return classify(totals, (r[2] for r in resolve(rows, evidence)), now)


def pool(participation, excluded):
    """Apply the activity waiver only when fewer than two active veterans remain."""
    veterans, active = participation
    available = set(active).difference(excluded)
    if len(available) >= 2:
        return available, False
    return set(veterans).difference(excluded), True


def valid(participation, roster):
    return (isinstance(participation, list) and len(participation) == 2
            and all(isinstance(ids, list) and all(type(uid) is int for uid in ids)
                    and len(ids) == len(set(ids)) for ids in participation)
            and set(participation[1]) <= set(participation[0]) <= set(roster))
