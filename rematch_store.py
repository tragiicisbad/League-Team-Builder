"""Transactional series ledger. A generation is identified by its teams message."""

import time
from uuid import uuid4

from psycopg.types.json import Jsonb

import database
from pcl_ratings import ROLES
from ticket_activity import record_event

MODES = {"open", "emerald", "diamond", "captains", "mayram"}
PENDING = ("offer", "accepted", "ready", "launch")


def setup(c):
    c.execute("""
        CREATE TABLE IF NOT EXISTS pcl_rematch_settings(
            guild bigint PRIMARY KEY, enabled boolean NOT NULL, maximum int NOT NULL CHECK(maximum>0));
        CREATE TABLE IF NOT EXISTS pcl_retired_checks(
            guild bigint NOT NULL, post bigint NOT NULL, data jsonb NOT NULL, PRIMARY KEY(guild,post));
        CREATE TABLE IF NOT EXISTS pcl_series_games(
            guild bigint NOT NULL, match bigint NOT NULL, season uuid NOT NULL, series uuid NOT NULL,
            status text NOT NULL, data jsonb NOT NULL, dirty boolean NOT NULL DEFAULT true,
            PRIMARY KEY(guild,match));
        CREATE INDEX IF NOT EXISTS pcl_series_due ON pcl_series_games(guild,status,dirty);
        CREATE INDEX IF NOT EXISTS pcl_series_chain ON pcl_series_games(guild,series);
        CREATE UNIQUE INDEX IF NOT EXISTS pcl_series_child ON pcl_series_games(guild, (data->>'ready_id'))
        WHERE data ? 'ready_id';
    """)


def settings(c, g):
    return c.execute(
        "SELECT enabled,maximum FROM pcl_rematch_settings WHERE guild=%s", (g,)
    ).fetchone() or (True, 2)


def roster(blue, red, mode):
    players = blue + red
    if (
        mode not in MODES
        or len(blue) != 5
        or len(red) != 5
        or any(
            type(p.get("discord_id")) is not int
            or p["discord_id"] <= 0
            or any(
                p.get(k)
                for k in ("test_player", "synthetic", "simulated", "test_mode", "bot")
            )
            for p in players
        )
        or len({p["discord_id"] for p in players}) != 10
    ):
        return
    if mode != "mayram" and any(
        {p.get("assigned_role") for p in side} != set(ROLES) for side in (blue, red)
    ):
        return
    if mode == "captains" and any(
        sum(bool(p.get("draft_captain")) for p in side) != 1 for side in (blue, red)
    ):
        return
    return [
        [p["discord_id"], p.get("assigned_role"), bool(p.get("draft_captain"))]
        for p in players
    ]


def season(c):
    return str(
        c.execute("SELECT id FROM title_seasons WHERE finalized IS NULL").fetchone()[0]
    )


def save(c, d, dirty=True):
    d["version"] += 1
    c.execute(
        "UPDATE pcl_series_games SET status=%s,data=%s,dirty=%s WHERE guild=%s AND match=%s",
        (d["state"], Jsonb(d), dirty, d["guild"], d["match"]),
    )


def stop(c, d, reason):
    d.update(state="done", reason=reason)
    save(c, d)


def record(c, g, match, number, mode, blue, red, winner, channel, history, mid):
    """Called once in the same transaction as official settlement."""
    teams = roster(blue, red, mode)
    if not teams or winner not in ("blue", "red") or not match or not channel:
        return
    enabled, maximum = settings(c, g)
    prior = c.execute(
        """SELECT data FROM pcl_series_games WHERE guild=%s AND data->>'ready_id'=%s
                       AND status='playing' FOR UPDATE""",
        (g, str(match)),
    ).fetchone()
    sid = season(c)
    parent = prior[0] if prior else None
    if parent:
        parent["state"] = "continued"
        save(c, parent, False)
        if (
            parent["season"] != sid
            or parent["teams"][5:] + parent["teams"][:5] != teams
            or parent["mode"] != mode
        ):
            stop(c, parent, "Season or roster changed")
            return
    elif not enabled or blue[0].get("series_id"):
        return
    games = (parent["games"] if parent else []) + [number]
    score = list(parent["score"]) if parent else [0, 0]
    score[(len(games) - 1) % 2 ^ int(winner == "red")] += 1
    now = time.time()
    d = {
        "created": now,
        "guild": g,
        "match": match,
        "season": sid,
        "series": parent["series"] if parent else str(uuid4()),
        "games": games,
        "score": score,
        "mode": mode,
        "teams": teams,
        "queue": channel,
        "channel": history,
        "mid": mid,
        "token": uuid4().hex,
        "accepted": [],
        "ready": [],
        "deadline": now + 60,
        "version": 0,
        "state": "offer",
        "winner": winner,
        "parent": parent["match"] if parent else None,
    }
    if not enabled or len(games) > maximum:
        d.update(
            state="done", reason="Series limit" if enabled else "Rematches disabled"
        )
    c.execute(
        """INSERT INTO pcl_series_games(guild,match,season,series,status,data)
              VALUES(%s,%s,%s,%s,%s,%s)""",
        (g, match, sid, d["series"], d["state"], Jsonb(d)),
    )


def rollback(c, g, match):
    row = c.execute(
        "DELETE FROM pcl_series_games WHERE guild=%s AND match=%s RETURNING data",
        (g, match),
    ).fetchone()
    if row and row[0]["parent"]:
        d = get(c, g, row[0]["parent"], True)
        d["state"] = "playing"
        save(c, d, False)
    if row and row[0].get("ready_id"):
        d = row[0]
        d["state"] = "done"
        c.execute(
            "INSERT INTO pcl_retired_checks VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (g, d["ready_id"], Jsonb(d)),
        )


def retired(c, g):
    return [
        r[0]
        for r in c.execute(
            "SELECT data FROM pcl_retired_checks WHERE guild=%s LIMIT 10", (g,)
        )
    ]


def cleaned(c, g, post):
    c.execute("DELETE FROM pcl_retired_checks WHERE guild=%s AND post=%s", (g, post))


def get(c, g, match, lock=False):
    row = c.execute(
        "SELECT data FROM pcl_series_games WHERE guild=%s AND match=%s"
        + (" FOR UPDATE" if lock else ""),
        (g, match),
    ).fetchone()
    return row and row[0]


def pending(c, g):
    return [
        r[0]
        for r in c.execute(
            """SELECT data FROM pcl_series_games WHERE guild=%s
           AND status IN ('offer','accepted','ready','launch') ORDER BY match""",
            (g,),
        )
    ]


def due(c, g):
    return list(
        c.execute(
            """SELECT data,dirty FROM pcl_series_games WHERE guild=%s AND
        (dirty OR status IN ('offer','accepted','ready','launch','playing')) ORDER BY match""",
            (g,),
        )
    )


def expired(c, d):
    existing = get(c, d["guild"], d["match"], True)
    if (
        not existing
        or existing["token"] != d["token"]
        or existing["version"] != d["version"]
    ):
        return True
    if d["state"] not in PENDING:
        return False
    if time.time() >= d["deadline"] or d["season"] != season(c):
        stop(c, d, "Ready check expired" if d["state"] == "ready" else "Expired")
        return True
    return False


def click(c, g, mid, uid, yes, token=None):
    ready = token is None
    column = "ready_id" if ready else "mid"
    row = c.execute(
        f"""SELECT data FROM pcl_series_games WHERE guild=%s AND data->>'{column}'=%s
              AND status=%s FOR UPDATE""",
        (g, str(mid), "ready" if ready else "offer"),
    ).fetchone()
    d = row and row[0]
    if not d or (not ready and token != d["token"]) or expired(c, d):
        return "This check has ended."
    if uid not in [p[0] for p in d["teams"]]:
        return "Only the original players can respond."
    if not yes:
        stop(c, d, "Ready check declined" if ready else "Declined")
        return "Rematch cancelled. No penalty."
    votes = d["ready" if ready else "accepted"]
    if uid in votes:
        return "Already confirmed."
    votes.append(uid)
    if len(votes) == 10:
        d.update(state="launch" if ready else "accepted", deadline=time.time() + 60)
    save(c, d)
    return "Ready confirmed." if ready else "Rematch confirmed."


def overlaps(d, joins):
    return any(joins.get(p[0], -1) >= d.get("created", 0) for p in d["teams"])


def conflict(c, g, joins):
    """Consume even brief signup commitments, never applying them to later games."""
    for d in pending(c, g):
        if overlaps(d, joins):
            current = get(c, g, d["match"], True)
            if (
                current
                and current["token"] == d["token"]
                and current["state"] in PENDING
            ):
                stop(c, current, "Player joined another queue")


def configure(c, g, actor, request, enabled, maximum, expected):
    if not 1 <= maximum <= 99:
        raise ValueError("Choose 1–99 consecutive rematches.")
    c.execute("SELECT pg_advisory_xact_lock(737015204303)")
    if settings(c, g) != expected:
        raise ValueError("Settings changed. Refresh.")
    c.execute(
        """INSERT INTO pcl_rematch_settings VALUES(%s,%s,%s)
              ON CONFLICT(guild) DO UPDATE SET enabled=excluded.enabled,maximum=excluded.maximum""",
        (g, enabled, maximum),
    )
    for item in pending(c, g):
        d = get(c, g, item["match"], True)
        if d and d["state"] in PENDING and (not enabled or len(d["games"]) > maximum):
            stop(c, d, "Settings changed")
    record_event(
        c,
        f"rematch:{request}",
        g,
        "Rematch settings",
        {"Staff": f"<@{actor}>", "Enabled": enabled, "Maximum": maximum},
    )


def cancel(c, g, actor, request, match, token):
    d = get(c, g, match, True)
    if not d or d["token"] != token or d["state"] not in PENDING:
        raise ValueError("Offer no longer active.")
    stop(c, d, "Staff cancelled")
    record_event(
        c,
        f"rematch:{request}",
        g,
        "Rematch cancelled",
        {"Staff": f"<@{actor}>", "Game": d["games"][-1]},
    )


def transition(c, g):
    for d in pending(c, g):
        row = get(c, g, d["match"], True)
        if row and row["state"] in PENDING:
            stop(c, row, "Season ended")


def transaction(fn, *args):
    with database.connect() as c:
        return fn(c, *args)
