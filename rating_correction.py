"""Reprice the latest regular result without deleting a match or restoring a queue.

The staff correction service owns the outer transaction, result advisory lock,
idempotency, all non-rating ledgers and the final winner change. Call apply before
changing matches.winner. Do not persist the private receipt in public output.
"""
import database
from pcl_ratings import ROLES, rank_for_rating


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _advance(run, won):
    return max(0, run) + 1 if won else min(0, run) - 1


def _overall(scores, prefs):
    return database.calculate_overall_from_selected_roles(dict(
        role_ratings=scores, primary_role=prefs[0], secondary_role=prefs[1], third_role=prefs[2]))


def _players(conn, ids, lock):
    rows = conn.execute("""SELECT discord_id,rating,
        top_rating,jungle_rating,mid_rating,adc_rating,support_rating,
        top_streak,jungle_streak,mid_streak,adc_streak,support_streak,
        wins,losses,streak,season_best_win_streak,season_best_loss_streak,season_rating_change,
        primary_role,secondary_role,third_role
        FROM players WHERE discord_id=ANY(%s::bigint[]) ORDER BY discord_id""" + lock, (list(ids),)).fetchall()
    _check(len(rows) == 10 and {r[0] for r in rows} == set(ids), "Ten registered participants required.")
    states = {}
    for row in rows:
        _check(all(type(v) is int for v in row[:18]) and all(v in (*ROLES, "Fill") for v in row[18:20])
               and row[20] in (*ROLES, "Fill", None) and min(row[12], row[13], row[15], row[16]) >= 0,
               "Missing player ratings, counters or preferences.")
        states[row[0]] = dict(overall=row[1], ratings=dict(zip(ROLES, row[2:7])),
                              lanes=dict(zip(ROLES, row[7:12])), wins=row[12], losses=row[13],
                              streak=row[14], best_win=row[15], best_loss=row[16], season=row[17],
                              prefs=list(row[18:21]))
    return states


def capture(conn, changes):
    """Bind the bot's private inverse deltas to the actual post-settlement rows."""
    states = _players(conn, [c["discord_id"] for c in changes], " FOR UPDATE")
    for change in changes:
        change["_after"] = states[change["discord_id"]]
    return changes


def _roster(ids, lanes):
    _check(ids and lanes and len(ids) == len(lanes) == 10
           and all(type(uid) is int and uid > 0 for uid in ids) and len(set(ids)) == 10
           and set(lanes[:5]) == set(lanes[5:]) == set(ROLES), "Incomplete official roster.")


def _bounds(games, state, missing):
    """Constrain the unknown lane-counter start without assuming a release date.

    A counter of +2 means the two latest assignments in that lane count. A
    third preceding win must predate the switch. Zero means no game in that
    lane has counted since the switch. Bounds are (last excluded, first included].
    """
    low, high = 0, games[-1][0]
    for lane, run in state["lanes"].items():
        played = [(mid, won) for mid, role, won in games if role == lane]
        if not run:
            if played:
                low = max(low, played[-1][0])
            continue
        size = abs(run)
        _check(len(played) + missing[run > 0] >= size and all(w == (run > 0) for _, w in played[-size:]),
               "Recorded lane streaks disagree with official games.")
        if played:
            high = min(high, played[-min(size, len(played))][0])
        if len(played) > size and played[-size - 1][1] == (run > 0):
            low = max(low, played[-size - 1][0])
    return low, high


def _prior(games, state, low, high, complete, missing, boundary, observed):
    """Prove a unique pre-result state from a continuous native suffix."""
    run = earliest = latest = 0
    best = {True: 0, False: 0}
    for mid, lane, won in games[:-1]:
        run = _advance(run, won)
        if complete or mid in observed:
            best[won] = max(best[won], abs(run))
        if lane == games[-1][1]:
            if mid > low:
                earliest = _advance(earliest, won)
            if mid >= high:
                latest = _advance(latest, won)

    # A continuing streak has an exact inverse. For a reversal the entire
    # preceding run must be visible or bounded by exhausted official counters.
    old = games[-1][2]
    current = state["streak"]
    if abs(current) > 1:
        bounded = abs(run) == len(games) - 1 and (not run or (run > 0) == old)
        _check(_advance(run, old) == current or bounded and len(games) < abs(current) <= len(games) + missing[old],
               "Recorded overall streak conflicts with the official suffix.")
        run = current - (1 if old else -1)
    elif abs(run) == len(games) - 1 and missing[not old]:
        raise ValueError("Unknown previous overall streak. Need a saved pre-result receipt.")
    lane_now = state["lanes"][games[-1][1]]
    if abs(lane_now) > 1:
        earliest = lane_now - (1 if old else -1)
    else:
        prior_count = sum(lane == games[-1][1] for _, lane, _ in games[:-1])
        _check(earliest == latest and not (missing[not old] and low < boundary
                                          and abs(earliest) == prior_count),
               "Lane streak at the changeover is ambiguous. Need a saved pre-result receipt.")

    # A partial-season maximum only changed if this game reached it. Require
    # a prior witnessed peak, no earlier such outcomes, or a full season.
    if not complete or any(missing.values()):
        peaks = {True: state["best_win"], False: state["best_loss"]}
        _check(all(best[outcome] <= peaks[outcome] for outcome in peaks), "Recorded peaks conflict with results.")
        if peaks[old] == abs(current):
            fully_witnessed = not missing[old] and (complete or not any(
                w == old and mid not in observed for mid, _, w in games[:-1]))
            _check(fully_witnessed or best[old] == peaks[old],
                   "Incomplete peak history. Need a saved pre-result receipt.")
            peaks[old] = best[old]
        best = peaks
    return run, earliest, best[True], best[False]


def _coverage(conn, guild):
    """Only use independent, same-season, same-lineup receipts as coverage bounds."""
    witnessed, lanes = set(), set()
    if guild is None:
        return witnessed, lanes
    rows = conn.execute("""SELECT m.id,m.winner,m.relationship_ids,m.relationship_roles,s.data
        FROM matches m JOIN pcl_series_games s ON s.match=m.result_message_id
        JOIN title_seasons t ON t.id=s.season
        WHERE s.guild=%s AND t.finalized IS NULL AND s.status IN ('continued','done')""", (guild,))
    for mid, side, team, roles, data in rows:
        lineup = data.get("teams") or []
        if (team and roles and len(team) == len(roles) == len(lineup) == 10
                and data.get("winner") == side and all(isinstance(p,list) and p[:2] == [uid, role]
                       for p,uid,role in zip(lineup,team,roles))):
            witnessed.add(mid)
    # Positive post-match windows were introduced after independent lane streaks.
    # Direct duel invitations use other identities and are never counted.
    if conn.execute("SELECT to_regclass('duel_windows') IS NOT NULL").fetchone()[0]:
        import json
        for mid, team, roster in conn.execute("""SELECT m.id,m.relationship_ids,w.roster
                FROM matches m JOIN duel_windows w ON w.source=m.result_message_id
                WHERE w.guild=%s AND w.source>0""", (guild,)):
            if team and len(team)==10 and json.loads(roster) == team:
                lanes.add(mid)
    return witnessed, lanes


def _history(conn, ids, states, guild=None):
    rows = conn.execute("""SELECT id,winner,relationship_ids,relationship_roles,match_snapshot IS NOT NULL,
        result_message_id IS NOT NULL FROM matches ORDER BY id""").fetchall()
    flags = conn.execute("SELECT streaks_complete FROM title_seasons WHERE finalized IS NULL").fetchall()
    _check(rows and len(flags) == 1 and type(flags[0][0]) is bool, "Active season evidence unavailable.")
    games = {uid: [] for uid in ids}
    low, high, boundary = 0, rows[-1][0], 0
    observed, lane_records = _coverage(conn, guild)
    prefix = 0
    for index, (mid, winner, team, roles, tracked, official) in enumerate(rows, 1):
        # The snapshot feature shipped after the lane-counter upgrade.
        if tracked or mid in lane_records:
            high = min(high, mid)
        try:
            _roster(team, roles)
            _check(winner in ("blue", "red"), "Unrecognized historical outcome.")
        except ValueError:
            # A display name or provisional relationship link is not an
            # official identity. Only the continuous suffix after it is usable.
            games = {uid: [] for uid in ids}
            boundary, prefix = mid, index
            continue
        if official and (tracked or mid in lane_records):
            observed.add(mid)
        for i, uid in enumerate(team):
            if uid in games:
                games[uid].append((mid, roles[i], (i < 5) == (winner == "blue")))
    missing = {}
    for uid, log in games.items():
        state = states[uid]
        wins = sum(won for _, _, won in log)
        missing[uid] = {True: state["wins"] - wins, False: state["losses"] - len(log) + wins}
        _check(log and min(missing[uid].values()) >= 0 and sum(missing[uid].values()) <= prefix,
               "Official ID history does not cover player wins and losses. Need a saved pre-result receipt.")
        a, b = _bounds(log, state, missing[uid])
        low, high = max(low, a), min(high, b)
    _check(low < high, "No common lane-counter changeover fits the official games.")
    return {uid: _prior(games[uid], states[uid], low, high, flags[0][0], missing[uid], boundary, observed)
            for uid in ids}


def _preview(uid, lane, old_win, state, prior, change, frozen):
    before, lane_before, best_win, best_loss = prior
    _check(all(type(v) is int for v in prior) and min(best_win, best_loss) >= 0,
           "Incomplete prior streak evidence.")
    old_run = _advance(before, old_win)
    old_delta = database.calculate_streak_rating_change(lane_before, old_win)
    _check(state["streak"] == old_run and state["lanes"][lane] == _advance(lane_before, old_win)
           and state["best_win"] == max(best_win, old_run) and state["best_loss"] == max(best_loss, -old_run)
           and state["wins" if old_win else "losses"] >= 1,
           "Result counters have changed or disagree with prior evidence.")
    if change is not None:
        _check(change.get("assigned_role") == lane and change.get("role_rating_delta") == -old_delta
               and change.get("wins_delta") == -int(old_win) and change.get("losses_delta") == -int(not old_win),
               "Inverse deltas do not match the game.")
    scores = state["ratings"].copy()
    prior_rating = scores[lane] - old_delta
    if change is not None and "_after" in change:
        _check(change["_after"] == state, "A player's rating, streak, record or preferences have changed.")
    else:
        # An interrupted run on the opposite side cannot be inferred from a
        # 30-point change. Require the entire player history or the bot receipt.
        _check(frozen and frozen.get("preferences") == state["prefs"]
               and frozen.get("role_ratings") == {**scores, lane: prior_rating},
               "Current ratings or preferences disagree with the locked team snapshot.")
    _check(_overall(scores, state["prefs"]) == state["overall"], "Overall rating has changed.")
    won = not old_win
    run = _advance(before, won)
    delta = database.calculate_streak_rating_change(lane_before, won)
    scores[lane] = prior_rating + delta
    return dict(discord_id=uid, assigned_role=lane, won=won, previous_rating=prior_rating,
                role_rating=scores[lane], delta=delta, old_delta=old_delta, overall=_overall(scores, state["prefs"]),
                previous_rank=rank_for_rating(prior_rating), rank=rank_for_rating(scores[lane]),
                wins=state["wins"] + (1 if won else -1), losses=state["losses"] + (-1 if won else 1),
                streak=run, lane_streak=_advance(lane_before, won),
                best_win=max(best_win, run), best_loss=max(best_loss, -run),
                season=state["season"] - old_delta + delta,
                evidence="receipt" if change is not None else "reconciled_history")


def _load(conn, match_id, new_winner, changes, lock, guild):
    _check(type(match_id) is int and match_id > 0 and new_winner in ("blue", "red"), "Invalid match or winner.")
    match = conn.execute("""SELECT winner,relationship_ids,relationship_roles,match_snapshot
        FROM matches WHERE id=%s AND id=(SELECT max(id) FROM matches)""" + lock, (match_id,)).fetchone()
    _check(match and match[0] in ("blue", "red") and match[0] != new_winner, "Latest result or winner changed.")
    old, ids, lanes, snapshot = match
    _roster(ids, lanes)
    states = _players(conn, ids, lock)
    frozen = {p["player"]: p for p in (snapshot or {}).get("roster", [])}
    receipts = {}
    if changes is None:
        prior = _history(conn, ids, states, guild)
    else:
        _check(isinstance(changes, (list, tuple)) and len(changes) == 10 and all(isinstance(c, dict) for c in changes)
               and {c.get("discord_id") for c in changes} == set(ids), "Incomplete private settlement receipt.")
        receipts = {c["discord_id"]: c for c in changes}
        prior = {uid: tuple(c.get(k) for k in ("previous_streak", "previous_role_streak",
                                                    "previous_best_win", "previous_best_loss"))
                 for uid, c in receipts.items()}
    return [_preview(uid, lanes[i], (i < 5) == (old == "blue"), states[uid], prior[uid],
                     receipts.get(uid), frozen.get(uid)) for i, uid in enumerate(ids)]


def plan(conn, match_id, new_winner, changes=None, *, guild=None):
    """Read-only staff preview. Do not expose participant data in public errors."""
    return _load(conn, match_id, new_winner, changes, "", guild)


def apply(conn, match_id, new_winner, changes=None, *, guild=None):
    """Recheck locked rows. Caller commits or rolls back all ledgers together."""
    _check(not conn.autocommit, "An outer correction transaction is required.")
    result = _load(conn, match_id, new_winner, changes, " FOR UPDATE", guild)
    for row in result:
        lane = row["assigned_role"].lower()
        updated = conn.execute(f"""UPDATE players SET {lane}_rating=%s,{lane}_streak=%s,
            rating=%s,wins=%s,losses=%s,streak=%s,season_best_win_streak=%s,
            season_best_loss_streak=%s,season_rating_change=%s WHERE discord_id=%s""",
            tuple(row[k] for k in ("role_rating", "lane_streak", "overall", "wins", "losses", "streak",
                                   "best_win", "best_loss", "season", "discord_id")))
        _check(updated.rowcount == 1, "A correction participant is missing.")
    return result
