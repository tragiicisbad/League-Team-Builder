"""Derived result records. Called inside one staff correction transaction.

The caller owns the result lock, official winner, rating and wallet writes,
audit receipt and Discord delivery. Never run queue restoration or settlement
again. Only a completed series may change. Never reopen the rematch offer.
"""
from dataclasses import dataclass
from psycopg.types.json import Jsonb

from pcl_ratings import ROLES
from wrapped_store import SCORES


@dataclass(frozen=True)
class Correction:
    guild: int
    match_id: int
    teams_id: int
    old_winner: str
    new_winner: str
    history_id: int | None
    history_channel: int | None
    game_number: int | None
    score: list | None
    community: bool
    observations: tuple
    series_version: int | None
    transaction: str | None

    @property
    def has_series(self):
        return self.series_version is not None

    @property
    def wrapped(self):
        return bool(self.observations)


def _ensure(condition, message):
    if not condition:
        raise ValueError(message)


def _score(games, score, old_winner, new_winner, previous):
    # Blue is A in odd games and B in even games. Verify the old point
    # against the prior series score rather than just flipping the totals.
    _ensure(isinstance(games, list) and games and
            all(type(v) is int and v > 0 for v in games) and
            len(set(games)) == len(games), "Unverified series game numbers.")
    _ensure(all(isinstance(side, list) and len(side) == 2 and
                all(type(v) is int and v >= 0 for v in side)
                for side in (previous, score)) and sum(previous) == len(games) - 1,
            "Invalid series score.")

    def with_result(side):
        points = previous.copy()
        points[((len(games) - 1) % 2) ^ int(side == "red")] += 1
        return points

    _ensure(with_result(old_winner) == score, "The recorded series score disagrees with the match.")
    return with_result(new_winner)


def _series(db, guild, teams, season, mode, ids, roles, old, new, lock):
    row = db.execute("""SELECT status,season,series,data,dirty FROM pcl_series_games
        WHERE guild=%s AND match=%s""" + lock, (guild, teams)).fetchone()
    if not row:
        return {}, None
    status, sid, series_id, data, dirty = row
    _ensure(status == "done" and not dirty and data.get("state") == "done"
            and data.get("reason") and data.get("mid") and data.get("channel")
            and data.get("embed") and type(data.get("version")) is int,
            "Wait for the series and history delivery to finish.")
    _ensure(sid == season and data.get("season") == str(season)
            and data.get("series") == str(series_id) and data.get("match") == teams
            and data.get("mode") == mode and data.get("guild") == guild and data.get("winner") == old,
            "Series and match identity disagree.")
    roster = data.get("teams")
    _ensure(isinstance(roster, list) and len(roster) == 10 and all(
        isinstance(p, list) and p[:2] == [uid, lane] for p, uid, lane in zip(roster, ids, roles)
    ), "Series roster differs from the match.")
    games = data.get("games")
    prior = [0, 0]
    if data.get("parent"):
        parent = db.execute("""SELECT data FROM pcl_series_games
            WHERE guild=%s AND match=%s AND season=%s AND series=%s
              AND status='continued'""" + lock, (guild, data["parent"], season, series_id)).fetchone()
        _ensure(parent and games and parent[0].get("games") == games[:-1]
                and parent[0].get("ready_id") == teams, "Unverified parent series.")
        prior = parent[0].get("score")
    _ensure(not db.execute("""SELECT 1 FROM pcl_series_games
        WHERE guild=%s AND series=%s AND data->>'parent'=%s""",
        (guild, series_id, str(teams))).fetchone(), "A later series game depends on this one.")
    return data, _score(games, data.get("score"), old, new, prior)


def _observations(db, season, match_id, ids, roles, winner, lock):
    if not db.execute("SELECT 1 FROM wrapped_cycles WHERE season=%s", (season,)).fetchone():
        return ()
    players = {uid: (scores, earned) for uid, scores, earned in db.execute(
        f"""SELECT discord_id,{SCORES},season_rating_change FROM players
            WHERE discord_id=ANY(%s::bigint[]) ORDER BY discord_id""" + lock, (ids,))}
    observations = db.execute("""SELECT o.seq,o.player,o.lane,o.won,o.earned,o.scores,o.previous,
          EXISTS (SELECT 1 FROM wrapped_observations later
                  WHERE later.season=o.season AND later.player=o.player AND later.seq>o.seq)
        FROM wrapped_observations o WHERE season=%s AND match_id=%s AND kind='game'
        ORDER BY o.player""" + lock, (season, match_id)).fetchall()
    _ensure(len(observations) == 10 and set(players) == {o[1] for o in observations} == set(ids),
            "Incomplete Wrapped observations for this match.")
    result = []
    for seq, uid, lane, won, earned, scores, previous, later in observations:
        i = ids.index(uid)
        current, net = players[uid]
        _ensure(not later and scores == current and lane == roles[i] and
                won is ((i < 5) == (winner == "blue")) and type(earned) is int and
                type(net) is int and previous and len(scores) == len(previous) == 6 and
                all(type(v) is int for v in scores + previous),
                "Wrapped evidence changed or conflicts with this result.")
        slot = ROLES.index(lane) + 1
        _ensure(scores[slot] - previous[slot] == earned and (earned > 0) == won and earned,
                "Wrapped lane movement conflicts with this result.")
        result.append((seq, uid, slot, previous, net - earned, not won))
    return tuple(result)


def prepare(db, guild, match_id, teams_id, new_winner, *, preview=False):
    """Validate the latest regular result. Call BEFORE changing players or winner."""
    _ensure(all(type(v) is int and v > 0 for v in (guild, match_id, teams_id))
            and new_winner in ("blue", "red"), "Invalid result correction request.")
    lock = "" if preview else " FOR UPDATE"
    if not preview:
        _ensure(not db.autocommit, "An outer correction transaction is required.")
        db.execute("SELECT pg_advisory_xact_lock(737015204303)")
    season = db.execute("SELECT id FROM title_seasons WHERE finalized IS NULL" + lock).fetchone()
    _ensure(season, "No active season.")
    sid = season[0]
    row = db.execute("""SELECT winner,relationship_mode,relationship_ids,relationship_roles,match_snapshot
        FROM matches WHERE id=%s AND result_message_id=%s AND id=(SELECT max(id) FROM matches)"""
        + lock, (match_id, teams_id)).fetchone()
    _ensure(row, "The target is no longer the latest result.")
    old, mode, ids, roles, snapshot = row
    _ensure(old in ("red", "blue") and old != new_winner and mode in ("open", "captains", "emerald", "diamond")
            and ids and len(ids) == len(set(ids)) == 10 and roles and len(roles) == 10
            and set(roles[:5]) == set(roles[5:]) == set(ROLES), "Unsupported match or unchanged result.")
    snapshot = snapshot or {}
    _ensure(snapshot.get("source") != "riot_verified" and snapshot.get("performance") is None,
            "Riot-linked results require separate review.")
    if db.execute("SELECT to_regclass('riot_games') IS NOT NULL").fetchone()[0]:
        _ensure(not db.execute("SELECT 1 FROM riot_games WHERE local_match_id=%s" + lock,
                               (match_id,)).fetchone(), "Riot-linked results require separate review.")
    series, score = _series(db, guild, teams_id, sid, mode, ids, roles, old, new_winner, lock)
    number = snapshot.get("game_number")
    _ensure(snapshot.get("teams_message_id") in (None, teams_id)
            and (not series or number in (None, series["games"][-1])),
            "The match and series game numbers disagree.")
    cfg = db.execute("SELECT active FROM community_config WHERE guild=%s" + lock, (guild,)).fetchone()
    event = db.execute("""SELECT season,fact FROM community_events
        WHERE guild=%s AND kind='game' AND ref=%s""" + lock, (guild, str(match_id))).fetchone()
    if event or (cfg and cfg[0]):
        _ensure(cfg and cfg[0] == sid and event and event[0] == sid and event[1].get("ids") == ids
                and event[1].get("mode") == mode and event[1].get("winner") == old,
                "Missing or inconsistent community result.")
    observations = _observations(db, sid, match_id, ids, roles, old, lock)
    xid = None
    if not preview:
        xid = db.execute("SELECT pg_current_xact_id()::text").fetchone()[0]
        if observations:
            db.execute("SET LOCAL pcl.wrapped_result='yes'")
    return Correction(guild, match_id, teams_id, old, new_winner,
                      series.get("mid") or snapshot.get("history_message_id"), series.get("channel"),
                      series["games"][-1] if series else number, score, bool(event),
                      observations, series.get("version"), xid)


def _verified_card(embed, teams_id, winner):
    if not isinstance(embed, dict):
        return False
    description = embed.get("description")
    fields = embed.get("fields")
    footer = embed.get("footer")
    if not (isinstance(description, str) and description.startswith(f"Match #{teams_id} • ")
            and isinstance(footer, dict) and footer.get("text")
            and isinstance(fields, list) and len(fields) >= 2):
        return False
    for field, icon, side in zip(fields[:2], ("🔵", "🔴"), ("blue", "red")):
        heading = f"{icon} {side.title()} Team" + (" · Victory" if winner == side else "")
        if not isinstance(field, dict) or field.get("name") != heading or not field.get("value"):
            return False
    return True


def apply(db, state, *, embed=None):
    """Apply prior validation AFTER player and winner writes, in the same transaction."""
    _ensure(state.transaction and db.execute("SELECT pg_current_xact_id()::text").fetchone()[0] == state.transaction,
            "Correction must be prepared inside this transaction.")
    _ensure(db.execute("""SELECT winner FROM matches WHERE id=%s AND result_message_id=%s""",
            (state.match_id, state.teams_id)).fetchone() == (state.new_winner,), "Official winner not corrected.")
    if state.has_series:
        _ensure(_verified_card(embed, state.teams_id, state.new_winner),
                "Missing corrected result card, wrong match or incorrect winner.")
        change = db.execute("""UPDATE pcl_series_games SET data=data || %s,dirty=true
            WHERE guild=%s AND match=%s AND status='done' AND NOT dirty
                AND data->>'version'=%s AND data->>'winner'=%s""",
            (Jsonb(dict(winner=state.new_winner, score=state.score, embed=embed, version=state.series_version+1)),
             state.guild, state.teams_id, str(state.series_version), state.old_winner))
        _ensure(change.rowcount == 1, "Series changed during correction.")
    if state.community:
        # The same people played at the same time. Preserve participation,
        # milestone counts, timestamps and event order. Invalidate cached facts.
        change = db.execute("""UPDATE community_events SET fact=fact || %s
            WHERE guild=%s AND kind='game' AND ref=%s AND fact->>'winner'=%s""",
            (Jsonb({"winner": state.new_winner}), state.guild, str(state.match_id), state.old_winner))
        _ensure(change.rowcount == 1, "Community result changed during correction.")
        db.execute("""UPDATE community_config SET generation=generation+1,corrections=corrections+1,
            due=now() WHERE guild=%s""", (state.guild,))
    if state.wrapped:
        db.execute("SET LOCAL pcl.wrapped_result='no'")
        for seq, uid, slot, previous, net, won in state.observations:
            scores, total = db.execute(f"""SELECT {SCORES},season_rating_change
                FROM players WHERE discord_id=%s""", (uid,)).fetchone()
            earned = total - net
            _ensure(earned and (earned > 0) == won and scores[slot] - previous[slot] == earned,
                    "Corrected rating and Wrapped evidence disagree.")
            changed = db.execute("""UPDATE wrapped_observations SET scores=%s,earned=%s,won=%s
                WHERE seq=%s AND player=%s AND match_id=%s AND kind='game' AND won<>%s""",
                (scores, earned, won, seq, uid, state.match_id, won))
            _ensure(changed.rowcount == 1, "Wrapped evidence changed during correction.")
