"""Season profiles, projections and transaction checks on the canonical title UUID."""

import calendar
import json
from datetime import datetime, timezone
from statistics import mean

from psycopg.types.json import Jsonb

import database
import seasonal_title_storage as titles
from pcl_ratings import ROLES
from rating_review import overall
from wrapped_store import MIN_GAMES, SCORES

POLICIES = {
    "standard": "Round down to hundreds",
    "carry": "Full carryover",
    "baseline": "Verified starting ratings",
    "soft": "Halfway to verified baseline",
}
CEREMONIES = {"manual": "Manual", "auto": "Publish on completion", "off": "Do not publish"}


def setup(c):
    c.execute("""ALTER TABLE title_seasons ADD COLUMN IF NOT EXISTS settings jsonb NOT NULL DEFAULT '{}',
        ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 0;
        CREATE TABLE IF NOT EXISTS season_receipts (
          season uuid PRIMARY KEY REFERENCES title_seasons, successor uuid UNIQUE NOT NULL REFERENCES title_seasons,
          guild bigint NOT NULL, actor bigint NOT NULL, completed timestamptz NOT NULL, detail jsonb NOT NULL);
        CREATE TABLE IF NOT EXISTS season_delivery (
          season uuid REFERENCES season_receipts, step text, status text NOT NULL DEFAULT 'pending',
          message bigint, attempts integer NOT NULL DEFAULT 0, error text, updated timestamptz DEFAULT now(),
          PRIMARY KEY(season,step))""")


def deadline(start):
    start = start.astimezone(timezone.utc)
    year, month = divmod(start.month + 2, 12)
    year += start.year
    return start.replace(
        year=year, month=month + 1, day=min(start.day, calendar.monthrange(year, month + 1)[1])
    )


def countdown(cfg, now=None):
    if not cfg.get("end"):
        return "Season schedule pending"
    end = cfg["end"]
    left = end - (datetime.now(timezone.utc).timestamp() if now is None else now)
    dates = (f"<t:{cfg['start']}:D> → " if cfg.get("start") else "") + f"<t:{end}:D>"
    if left <= 0:
        return dates + "\n🔴 Scheduled end reached • awaiting rollover"
    state = "🟠 Final 24 hours" if left <= 86400 else "🟡 Final week" if left <= 604800 else "🟢 Active"
    return f"{dates}\n{state} • ends <t:{end}:R>"


def valid(cfg):
    return (
        all(type(cfg.get(k)) is int and cfg[k] > 0 for k in ("number", "end", "channel", "next_number"))
        and cfg["next_number"] > cfg["number"]
        and cfg.get("policy") in POLICIES
        and cfg.get("ceremony") in CEREMONIES
        and all(0 < len(cfg.get(k, "").strip()) <= 60 and "\n" not in cfg[k] for k in ("name", "next_name"))
        and (
            not cfg.get("start")
            or cfg["start"] <= datetime.now(timezone.utc).timestamp()
            and cfg["start"] < cfg["end"]
        )
    )


def project(scores, primary, secondary, policy, baseline, third=None):
    if policy == "carry":
        return list(scores)
    if policy == "standard":
        lanes = [v // 100 * 100 for v in scores[1:]]
    elif policy in ("baseline", "soft"):
        if baseline is None:
            return None
        lanes = [
            baseline[r] if policy == "baseline" else round((baseline[r] + v) / 2)
            for r, v in zip(ROLES, scores[1:])
        ]
    else:
        raise ValueError("Unknown policy")
    rating = overall(dict(primary_role=primary, secondary_role=secondary, third_role=third), dict(zip(ROLES, lanes)))
    return [rating, *lanes]


def aggregate(rows):
    pairs = [(r["before"][0], r["after"][0]) for r in rows if r["after"]]
    diff = [y - x for x, y in pairs]
    if not pairs:
        return f"{len(rows)} registered • projections unavailable"
    return (
        f"{len(rows)} registered • {len(rows) - len(diff)} unavailable\n"
        f"↑ {sum(d > 0 for d in diff)} • ↓ {sum(d < 0 for d in diff)} • {diff.count(0)} unchanged\n"
        f"Mean (projectable) {mean([x for x, y in pairs] or [0]):,.1f} → "
        f"{mean([y for x, y in pairs] or [0]):,.1f} • extremes {max([0, *diff]):+} / {min([0, *diff]):+}"
    )


def exists(db, table):
    return db.execute("SELECT to_regclass(%s) IS NOT NULL", (table,)).fetchone()[0]


def baselines(db, gid):
    # Immutable completion payload, never the mutable ticket proposal or a return reassessment.
    result = {}
    if exists(db, "native_ticket_completion"):
        for uid, raw in db.execute(
            """SELECT DISTINCT ON(owner_id) owner_id,summary
            FROM native_ticket_completion WHERE guild_id=%s ORDER BY owner_id,verified_at,ticket_id""",
            (gid,),
        ):
            try:
                data = json.loads(raw)
                lanes = data["role_ratings"]
                if not data.get("returning") and all(
                    type(lanes[r]) is int and 0 <= lanes[r] <= 2147483647 for r in ROLES
                ):
                    result[uid] = lanes
            except (KeyError, ValueError, TypeError):
                continue
    return result


def projections(db, gid, policy):
    base = baselines(db, gid)
    rows = []
    for uid, scores, primary, secondary, wins, losses, third in db.execute(f"""
        SELECT discord_id,{SCORES},primary_role,secondary_role,wins,losses,third_role FROM players ORDER BY discord_id"""):
        try:
            after = project(scores, primary, secondary, policy, base.get(uid), third)
        except (KeyError, TypeError):
            after = None
        rows.append(
            dict(
                uid=uid,
                before=scores,
                after=after,
                roles=[primary, secondary, third] if third else [primary, secondary],
                missing=uid not in base,
                wins=wins,
                losses=losses,
            )
        )
    return rows


def configure(gid, sid, rev, cfg, actor):
    if not valid(cfg):
        raise titles.Changed("Check dates, names, season numbers and destination.")
    with database.connect() as db:
        titles.exclusive(db)
        origin = db.execute(
            "SELECT detail->'beginning' FROM season_receipts WHERE successor=%s", (sid,)
        ).fetchone()
        if origin and any(origin[0].get(k) != cfg.get(k) for k in ("start", "end")):
            raise titles.Changed("Activated season dates are fixed. Retain the recorded start and deadline.")
        if cfg["policy"] in ("baseline", "soft") and any(
            r["missing"] for r in projections(db, gid, cfg["policy"])
        ):
            raise titles.Changed("Missing verification baselines. Choose Standard or Carry.")
        if not db.execute(
            """UPDATE title_seasons SET settings=%s,name=%s,revision=revision+1
            WHERE id=%s AND revision=%s AND finalized IS NULL""",
            (Jsonb(cfg), cfg["name"], sid, rev),
        ).rowcount:
            raise titles.Changed("Settings changed. Reopen setup.")
        db.execute(
            "INSERT INTO title_events(season,actor,action,detail) VALUES (%s,%s,'settings',%s)",
            (sid, actor, Jsonb(cfg)),
        )


def queue_issues(q):
    issues = []
    competitive = q.get("queue_type") != "mayram"
    if competitive and (q.get("message_id") or q.get("players") or q.get("waitlist")):
        issues.append("Competitive queue • finish or close signup")
    if competitive and q.get("ready"):
        issues.append("Ready check • wait for resolution")
    if any(game.get("queue_type") != "mayram" and (game.get("blue") or game.get("red") or game.get("locked"))
           for game in (q, q.get("other_game") or {})):
        issues.append("Competitive match • complete result or resolve in Matches")
    return issues


def blockers(db, gid, locked):
    problems = []
    if (
        not locked
        and db.execute("""SELECT 1 FROM pg_locks WHERE locktype='advisory'
        AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
        AND (classid::bigint<<32)+objid::bigint=737015204303 AND granted""").fetchone()
    ):
        problems.append("Result or transition lock held • refresh after completion")
    for table in (
        "pending_rating_sync",
        "bot_queue_state",
        "voice_games",
        "riot_games",
        "native_ticket_completion",
    ):
        if not exists(db, table):
            continue
        if locked:
            db.execute(f"LOCK TABLE {table} IN SHARE MODE NOWAIT")
        if table == "bot_queue_state":
            row = db.execute("SELECT payload FROM bot_queue_state WHERE id=1").fetchone()
            if row:
                problems.extend(queue_issues(json.loads(row[0])))
        if table == "voice_games":
            n = db.execute(
                """SELECT count(*) FROM voice_games WHERE guild_id=%s
                AND data->>'phase'<>'completed'""",
                (gid,),
            ).fetchone()[0]
            if n:
                problems.append(f"{n} open voice lobbies • check Voice Management")
        if (
            table == "riot_games"
            and db.execute("""SELECT 1 FROM riot_games
                WHERE status IN ('pending','processing','needs_review') LIMIT 1""").fetchone()
        ):
            problems.append("Tournament result pending • resolve in Matches")
    return problems


def snapshot(db, gid, members, *, locked=False, trial=None):
    problems = blockers(db, gid, locked)
    board = titles.current(db, gid, members)[0]
    sid = board["id"]
    cfg, revision = db.execute("SELECT settings,revision FROM title_seasons WHERE id=%s", (sid,)).fetchone()
    if not valid(cfg) or board["name"] != cfg.get("name"):
        problems.append("Complete season identity, dates and destination in Setup")
    if not board["games"] or board["issues"]:
        problems.append("Check eligible participation and official counters")
    policy = trial or cfg.get("policy", "standard")
    rows = projections(db, gid, policy)
    missing = sum(not r["after"] for r in rows)
    if missing:
        problems.append(f"{missing} incomplete projections • review ratings or switch policy")
    count, signature, gaps = db.execute("""SELECT count(*),md5(string_agg(md5(m::text),'' ORDER BY id)),
        count(*) FILTER(WHERE relationship_ids IS NULL AND NOT EXISTS
          (SELECT FROM history_links WHERE live_id=m.id AND batch IS NOT NULL)) FROM matches m""").fetchone()
    if db.execute("SELECT count(*) FROM title_seasons WHERE finalized IS NULL").fetchone()[0] != 1:
        problems.append("Active season conflict • restore the unique season constraint")
    missing_columns = db.execute("""
        SELECT col FROM unnest(ARRAY['season_rating_change','coins']) AS cols(col)
        WHERE NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid='season_player_history'::regclass
            AND attname=col AND attnum>0 AND NOT attisdropped)""").fetchall()
    if missing_columns:
        problems.append("Run archive migration before rollover • missing " +
                        ", ".join(row[0] for row in missing_columns))
    for table in (
        "season_player_history",
        "season_match_history",
        "wrapped_places",
        "wrapped_cycles",
        "wrapped_observations",
        "seasonal_awards",
        "season_receipts",
        "season_delivery",
        "title_events",
    ):
        if not db.execute("SELECT has_table_privilege(current_user,%s,'INSERT')", (table,)).fetchone()[0]:
            problems.append(f"Restore archive write permission on {table}")
    if db.execute("SELECT 1 FROM season_receipts WHERE season=%s", (sid,)).fetchone():
        problems.append("Existing receipt • inspect active season identity")
    token = titles.digest(
        [
            gid,
            sorted(members),
            cfg,
            revision,
            policy,
            rows,
            signature,
            titles.rollover_token(board["name"], board),
        ]
    )
    if any(r["wins"] is None or r["losses"] is None or min(r["wins"], r["losses"]) < 0 for r in rows):
        problems.append("Invalid official counters • review registered player data")
    wrapped = sum(
        r["wins"] is not None
        and r["losses"] is not None
        and r["wins"] >= 0
        and r["losses"] >= 0
        and r["wins"] + r["losses"] >= MIN_GAMES
        and not 900001 <= r["uid"] <= 900010
        for r in rows
    )
    tracking, starts, observed = db.execute(
        """SELECT EXISTS(SELECT FROM wrapped_cycles WHERE season=%s),
        count(*) FILTER(WHERE kind='start'),count(DISTINCT player) FILTER(WHERE kind='game')
        FROM wrapped_observations WHERE season=%s""",
        (sid, sid),
    ).fetchone()
    dest = db.execute("SELECT channel FROM wrapped_destination WHERE guild=%s", (gid,)).fetchone()
    pending = db.execute("SELECT count(*) FROM pending_rating_sync WHERE guild_id=%s", (gid,)).fetchone()[0]
    if pending:
        problems.append(f"{pending} unfinished rating writes • finish rating sync before reset")
    failed = db.execute(
        """SELECT count(*) FROM season_delivery d JOIN season_receipts r ON r.season=d.season
                         WHERE r.guild=%s AND d.status='failed'""",
        (gid,),
    ).fetchone()[0]
    return dict(
        pending_ratings=pending,
        failed=failed,
        board=board,
        cfg=cfg,
        revision=revision,
        policy=policy,
        rows=rows,
        token=token,
        blocks=problems,
        matches=count,
        gaps=gaps,
        wrapped=wrapped,
        tracking=tracking,
        starts=starts,
        observed=observed,
        destination=dest and dest[0],
        claimed=sum(bool(a["uid"]) for a in board["awards"].values()),
    )


def preview(gid, members, trial=None):
    with database.connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        db.execute("SET LOCAL lock_timeout='2s'")
        return snapshot(db, gid, members, trial=trial)


def activate(db, plan, result, gid, actor):
    cfg, board = plan["cfg"], plan["board"]
    sid = board["id"]
    now = db.execute("SELECT clock_timestamp()").fetchone()[0]
    number = cfg["next_number"]
    nxt = dict(
        name=cfg["next_name"],
        number=number,
        next_number=number + 1,
        next_name=f"Season {number + 1}",
        policy="standard",
        ceremony="manual",
        start=int(now.timestamp()),
        end=int(deadline(now).timestamp()),
        channel=cfg["channel"],
    )
    successor = db.execute(
        """UPDATE title_seasons SET name=%s,settings=%s WHERE finalized IS NULL
        RETURNING id""",
        (nxt["name"], Jsonb(nxt)),
    ).fetchone()[0]
    db.execute("UPDATE title_seasons SET finalized=%s WHERE id=%s", (now, sid))
    detail = dict(
        ending=cfg,
        beginning=nxt,
        players=result["archived_players"],
        matches=result["archived_matches"],
        titles=plan["claimed"],
        holders=len({v["uid"] for v in board["awards"].values() if v["uid"]}),
        wrapped=plan["wrapped"],
        participants=board["participants"],
        fingerprint=plan["token"],
    )
    db.execute(
        "INSERT INTO season_receipts VALUES (%s,%s,%s,%s,%s,%s)",
        (sid, successor, gid, actor, now, Jsonb(detail)),
    )
    # Optional interface agreed with the concurrent staff audit implementation.
    try:
        import staff_audit
    except ModuleNotFoundError as exc:
        if exc.name != "staff_audit":
            raise
    else:
        if hook := getattr(staff_audit, "season_event", None):
            hook(db, gid, actor, sid, "season rollover", "completed")
    steps = ["end", "start", "standings", "winrates", "ranks", "dashboard", "verify"]
    if cfg["ceremony"] == "auto":
        steps.append("ceremony")
    db.cursor().executemany(
        "INSERT INTO season_delivery(season,step) VALUES (%s,%s)", [(sid, s) for s in steps]
    )
    return sid


def transition_status(gid, sid):
    """Check the exact ending UUID after the original connection has closed."""
    with database.connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout='3s'")
        if not db.execute("SELECT pg_try_advisory_xact_lock(737015204303)").fetchone()[0]:
            return "unknown"
        row = db.execute("""
            SELECT t.finalized IS NULL, r.successor IS NOT NULL, r.guild
            FROM title_seasons t LEFT JOIN season_receipts r ON r.season=t.id
            WHERE t.id=%s""", (sid,)).fetchone()
        if row == (False, True, gid):
            return "committed"
        if row == (True, False, None):
            return "active"
        return "unknown"


def archive(gid, index=0):
    import wrapped_store

    with database.connect() as db:
        history = wrapped_store.seasons(db, gid)
        if not history:
            return None
        season = history[min(index, len(history) - 1)]
        board = next((b for b in titles.catalog(db) if b["id"] == season.sid), None)
        receipt = db.execute(
            """SELECT actor,completed,detail,successor FROM season_receipts
            WHERE season=%s AND guild=%s""",
            (season.sid, gid),
        ).fetchone()
        steps = db.execute(
            """SELECT step,status,error,message FROM season_delivery
                            WHERE season=%s ORDER BY step""",
            (season.sid,),
        ).fetchall()
        podium = db.execute(
            """SELECT w.overall,w.player,h.rating FROM wrapped_places w
            JOIN season_player_history h ON h.discord_id=w.player
            WHERE w.season=%s AND h.season_name=%s AND h.archived_at=%s
            ORDER BY w.overall,w.player""",
            (season.sid, season.name, season.stamp),
        ).fetchall()
        games = db.execute(
            """SELECT count(*) FROM season_match_history WHERE season_name=%s
                            AND archived_at=%s""",
            (season.name, season.stamp),
        ).fetchone()[0]
        status = db.execute(
            "SELECT channel,message,settings FROM title_seasons WHERE id=%s", (season.sid,)
        ).fetchone()
        return season, len(history), board, receipt, steps, podium, games, status


def attention_count(gid):
    with database.connect() as db:
        return db.execute(
            """SELECT (SELECT count(*) FROM title_seasons WHERE finalized IS NULL
            AND (settings->>'end')::bigint<=extract(epoch FROM now())) +
            (SELECT count(*) FROM season_delivery d JOIN season_receipts r ON r.season=d.season
            WHERE r.guild=%s AND d.status='failed')""",
            (gid,),
        ).fetchone()[0]


def public():
    with database.connect() as db:
        return db.execute("SELECT name,settings FROM title_seasons WHERE finalized IS NULL").fetchone()
