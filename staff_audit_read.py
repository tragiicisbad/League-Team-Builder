"""Read-only projection. No URLs, message bodies, payloads or native reasons cross this boundary."""

import csv
import io
import re
from datetime import date

import database
import staff_dashboard_storage as store
from staff_audit import CUTOFF, reason_text

PERIODS = {
    "Today": "date_trunc('day',now() at time zone 'UTC') at time zone 'UTC'",
    "Last 24 hours": "now()-interval '24 hours'",
    "Last 7 days": "now()-interval '7 days'",
    "Last 30 days": "now()-interval '30 days'",
    "Full history": CUTOFF,
}
CATEGORIES = (
    "Players",
    "Tickets",
    "Verification",
    "OP.GG",
    "Queue",
    "Matches",
    "Moderation",
    "Voice",
    "History",
    "Season",
    "System",
)
OUTCOMES = ("success", "failed", "pending", "recorded", "unconfirmed", "reversed")
PAGE = 5

# The operation key never leaves SQL. One terminal row per rating sync or manual close.
BASE = rf"""
WITH dedicated AS (
 SELECT * FROM pcl_audit_events WHERE guild=%(guild)s AND created >= {CUTOFF}
), raw AS (
 SELECT event_key k,title t,created_at ts,details::jsonb d
 FROM ticket_activity WHERE guild_id=%(guild)s AND created_at >= {CUTOFF} AND title <> 'System' AND NOT starts_with(event_key,'membership:')
), native AS (
 SELECT *,
 substring(coalesce(d->>'Completed by',d->>'Administrator',d->>'Moderator',d->>'Actor',d->>'Staff',d->>'Reviewer')
          FROM '^<@([0-9]{{1,18}}|[0-8][0-9]{{18}})>$')::bigint who,
 substring(coalesce(d->>'Player',d->>'Target',d->>'Creator') FROM '^<@([0-9]{{1,19}})>') victim,
 coalesce(substring(k FROM '^ticket:([0-9]+):'),substring(d->>'Ticket' FROM '^#?([0-9]+)')) tid,
 CASE WHEN k ~ '^[a-f0-9]{{32}}:(saved|failed|complete|superseded)$' THEN split_part(k,':',1)
      WHEN k ~ '^ticket:[0-9]+:rename-(request|result):' THEN replace(k,'rename-request','rename-result')
      ELSE k END op
 FROM raw
), terminal AS (
 SELECT DISTINCT ON (op) * FROM native
 ORDER BY op,ts DESC,CASE WHEN k ~ ':complete$' THEN 0 WHEN k ~ ':saved$|:rename-request:' THEN 2 ELSE 1 END
), projected AS (
 SELECT ref,created,actor,target::text,category,action,
 CASE WHEN reversed_by IS NOT NULL THEN 'reversed' ELSE outcome END outcome,source,self_action,
 ticket::text,game::text,reason,prior,resulting,original,reversed_by,version IS NOT NULL editable,sync_pending
 FROM dedicated
 UNION ALL
 SELECT left(md5('native:'||n.op),20),ts,who,victim,
 CASE WHEN starts_with(k,'discipline:') THEN 'Moderation'
      WHEN starts_with(k,'queue:') THEN 'Queue'
      WHEN t ~* 'OP.GG|public profile' AND t !~* 'rating|verif' THEN 'OP.GG'
      WHEN starts_with(k,'player-edit:') THEN 'Players'
      WHEN starts_with(k,'return:') OR t ~* 'verif|rating|reassess|registration' AND t !~* 'closure' THEN 'Verification'
      WHEN tid IS NOT NULL THEN 'Tickets' ELSE 'System' END,
 CASE WHEN t='Staff confirmed closure' AND receipt.ok THEN 'Ticket closed'
      WHEN t='Ticket closed' THEN 'Transcript archived'
      WHEN t='Rating sync completed' THEN 'Ratings applied' ELSE t END,
 CASE WHEN t='Staff confirmed closure' THEN CASE WHEN receipt.ok THEN 'success' ELSE 'unconfirmed' END
      WHEN t ~* 'unconfirmed|uncertain|superseded' THEN 'unconfirmed'
      WHEN t ~* 'failure|failed|needs retry|blocked' THEN 'failed'
      WHEN k ~ ':saved$' OR t ~* 'pending|requested' THEN 'pending'
      WHEN t IN ('Returning player declined','Ticket claimed','Ticket unclaimed','Ticket reassigned','Ticket renamed',
                 'Verification completed','Returning player approved','Rank reassessment completed',
                 'Automatic closure completed','Automatic closure cancelled','Automatic closure resumed',
                 'Ticket closed','Ticket deleted','Public OP.GG profile approved','Public OP.GG profile replaced',
                 'Public OP.GG profile removed','OP.GG submission approved','OP.GG submission rejected',
                 'Manual Verification Override','Rating sync completed','Queue review resolved',
                 'Strike forgiven','Cooldown removed','Ticket created') THEN 'success'
      ELSE 'recorded' END,
 'Native',coalesce(d->>'Administrative self-action'='Yes' OR who::text=victim,false),tid,NULL,NULL,
 CASE WHEN d->>'Previous assignment' ~ '^(Unclaimed|<@[0-9]+>)$' THEN jsonb_build_object('assignment',d->>'Previous assignment')
      WHEN d->>'Overall' ~ '^[0-9]+ → [0-9]+$' THEN jsonb_build_object('rating',split_part(d->>'Overall',' → ',1)::int) END,
 CASE WHEN d->>'New assignment' ~ '^(Unclaimed|<@[0-9]+>)$' THEN jsonb_build_object('assignment',d->>'New assignment')
      WHEN d->>'Overall' ~ '^[0-9]+ → [0-9]+$' THEN jsonb_build_object('rating',split_part(d->>'Overall',' → ',2)::int) END,
 NULL,NULL,false,false
 FROM terminal n CROSS JOIN LATERAL (SELECT CASE WHEN n.t='Staff confirmed closure' THEN
   EXISTS(SELECT FROM raw r WHERE r.k='ticket:'||n.tid||':closed') ELSE false END ok) receipt
 WHERE NOT (k ~ ':auto-superseded$' AND EXISTS(SELECT FROM raw x WHERE x.k='ticket:'||n.tid||':staff-close'))
 AND NOT (starts_with(k,'player-edit:') AND EXISTS(SELECT FROM dedicated e WHERE e.request::text=split_part(n.k,':',3)))
 AND NOT (t='Public OP.GG profile approved' AND EXISTS(SELECT FROM native x WHERE x.t='OP.GG submission approved'
   AND x.ts=n.ts AND x.who=n.who AND x.victim=n.victim))
 UNION ALL
 SELECT left(md5('panel:'||ref::text),20),created,actor,
 CASE WHEN module='Players' AND target ~ '^[0-9]+$' THEN target END,
 CASE WHEN module IN ('Queue','Matches','Players','Tickets','Verification','OP.GG','Moderation','Voice')
      THEN module ELSE 'System' END, action,outcome,'Dashboard',module='Players' AND actor::text=target,
 CASE WHEN module='Tickets' AND target ~ '^[0-9]+$' THEN target END,
 CASE WHEN module='Matches' AND target ~ '^[0-9]+$' THEN target END,
 NULL,NULL,NULL,NULL,NULL,false,false
 FROM pcl_staff_actions a WHERE guild=%(guild)s AND created >= {CUTOFF}
 AND NOT EXISTS(SELECT FROM dedicated e WHERE e.request=a.ref)
 AND NOT EXISTS(SELECT FROM raw r WHERE r.d->>'Audit request'=a.ref::text)
 AND NOT EXISTS(SELECT FROM raw r WHERE starts_with(r.k,'player-edit:') AND split_part(r.k,':',3)=a.ref::text)
"""

# Tables installed by optional features can be absent during upgrades.
SOURCES = {
    "voice_actions": (
        "interaction_id",
        "created_at",
        "actor_id",
        "Voice",
        "action",
        "guild_id=%(guild)s",
    ),
    "history_events": ("id", "happened", "actor", "History", "action", "%(home)s"),
    "title_events": ("seq", "happened", "actor", "Season", "action", "%(home)s"),
    "wrapped_release": (
        "season",
        "updated",
        "actor",
        "Season",
        "CASE WHEN active THEN 'Wrapped publication' ELSE 'Wrapped withdrawal' END",
        "guild=%(guild)s AND revision>0 AND NOT EXISTS (SELECT FROM dedicated e WHERE e.season=wrapped_release.season AND source='Wrapped')",
    ),
}


def query(db, guild, filters):
    sql = BASE
    params = {"guild": guild, "home": database.membership_guild_id() == guild}
    for table, (key, stamp, actor, category, action, scope) in SOURCES.items():
        if db.execute("SELECT to_regclass(%s) present", (table,)).fetchone()["present"]:
            game = "game_id::text" if table == "voice_actions" else "NULL"
            target = (
                "substring(detail->>'target' FROM '^[0-9]{1,19}$')"
                if table == "history_events"
                else "NULL::text"
            )
            if table == "title_events":
                scope += " AND NOT (action='finalize' AND EXISTS(SELECT FROM dedicated e WHERE e.season=title_events.season AND source='Season Management'))"
            sql += f""" UNION ALL SELECT left(md5('{table}:'||{key}::text),20),{stamp},{actor},{target},
              '{category}',{action},'recorded','{table}',coalesce({target}={actor}::text,false),NULL,{game},NULL,NULL,NULL,NULL,NULL,false,false
              FROM {table} WHERE {scope} AND {stamp} >= {CUTOFF}"""
    sql += """), classified AS (SELECT *, CASE WHEN actor IS NOT NULL THEN 'Staff'
        WHEN action = 'Player registered' OR action = 'Ticket created' THEN 'Player'
        WHEN source='PCL' OR category IN ('Moderation','Queue')
          OR action ~* 'automatic|transcript|cleanup|inactivity|ticket deleted|recovery' THEN 'Automated'
        ELSE 'Unattributed' END origin FROM projected)
        SELECT * FROM classified WHERE created >= """ + PERIODS[
        filters.get("period", "Last 7 days")
    ]
    for key in (
        "target",
        "actor",
        "category",
        "outcome",
        "ref",
        "ticket",
        "game",
        "self_action",
    ):
        if filters.get(key) is not None:
            sql += f" AND {key}=%({key})s"
            params[key] = (
                filters[key] if key in ("actor", "self_action") else str(filters[key])
            )
    if filters.get("kind"):
        sql += " AND strpos(lower(action), lower(%(kind)s))>0"
        params["kind"] = filters["kind"]
    if filters.get("automated"):
        sql += " AND origin='Automated'"
    if filters.get("rating_history"):
        sql += " AND (action ~* 'rating|rank|reassess' OR resulting ? 'rating')"
    if filters.get("sync"):
        sql += " AND sync_pending"
    if filters.get("issues"):
        sql += " AND (outcome IN ('failed','unconfirmed','pending') OR sync_pending)"
    for key, op in (("start", ">="), ("end", "<")):
        if filters.get(key):
            sql += f" AND created {op} (%({key})s::date::timestamp AT TIME ZONE 'UTC')"
            params[key] = date.fromisoformat(filters[key])
    return sql, params


def fetch(guild, filters, offset=0, limit=PAGE, *, group=False):
    with store.connection() as db:
        sql, params = query(db, guild, filters)
        if group:
            return db.execute(
                f"""SELECT category,action,actor,outcome,self_action,original IS NOT NULL undo,
                count(*) n, count(*) FILTER(WHERE sync_pending) outstanding
                FROM ({sql}) e GROUP BY 1,2,3,4,5,6 ORDER BY actor,category,action,outcome,self_action,undo""",
                params,
            ).fetchall()
        rows = db.execute(
            f"""SELECT *, count(*) OVER() total FROM ({sql}) e ORDER BY created DESC,ref DESC
            LIMIT %(limit)s OFFSET %(offset)s""",
            dict(params, limit=min(501, limit), offset=offset),
        ).fetchall()
        for row in rows:
            row["action"] = reason_text(row["action"]) or "Administrative action"
            row["reason"] = reason_text(row["reason"])
        return rows


def diagnostics(guild):
    with store.connection() as db:
        sql, params = query(db, guild, {"period": "Full history"})
        return db.execute(
            f"""SELECT min(created) oldest,
            (SELECT cleaned FROM pcl_audit_retention) cleaned,(SELECT removed FROM pcl_audit_retention) removed,
            (SELECT failure FROM pcl_audit_retention) failure FROM ({sql}) e""",
            params,
        ).fetchone()


def export(guild, filters):
    rows = fetch(guild, filters, limit=501)
    if len(rows) > 500:
        raise ValueError("Narrow the result to 500 events or fewer.")
    stream = io.StringIO()
    writer = csv.writer(stream)
    fields = (
        "ref",
        "created",
        "origin",
        "actor",
        "target",
        "category",
        "action",
        "outcome",
        "self_action",
        "ticket",
        "game",
        "original",
    )
    writer.writerow(fields)
    for row in rows:
        cells = [str(row[k] if row[k] is not None else "") for k in fields]
        writer.writerow(
            ["'" + v if re.match(r"^\s*[=+@-]", v) or v.isdigit() else v for v in cells]
        )
    return io.BytesIO(stream.getvalue().encode("utf-8-sig"))
