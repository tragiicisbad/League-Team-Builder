"""Guild-scoped suggestion state. Only short, synchronous transactions here."""

from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

import database

# A recovered worker must never notify for submissions from a previous process.
SESSION = uuid4().hex
PENDING = "PENDING_REVIEW"
PUBLISH = "POLL_PUBLISHING"
ACTIVE = "COMMUNITY_VOTING"
FINAL = "AWAITING_FINAL_DECISION"
DECISIONS = {"accept": "APPROVED", "defer": "DEFERRED", "reject": "REJECTED"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS suggestion_settings (
 guild bigint PRIMARY KEY, config jsonb NOT NULL, revision integer NOT NULL DEFAULT 1,
 seq integer NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS suggestions (
 guild bigint REFERENCES suggestion_settings, num integer NOT NULL,
 author bigint, display text, title text, details text, created timestamptz DEFAULT now(),
 status text NOT NULL, delivery jsonb NOT NULL DEFAULT '{}',
 deadline timestamptz, closed timestamptz, yes integer, no integer,
 total integer GENERATED ALWAYS AS (yes+no) STORED,
 percent numeric GENERATED ALWAYS AS (100.0*yes/nullif(yes+no,0)) STORED,
 outcome text, due timestamptz DEFAULT now(), revision bigint DEFAULT 0,
 failures integer DEFAULT 0, error text, PRIMARY KEY(guild,num));
ALTER TABLE suggestions
 ADD COLUMN IF NOT EXISTS acknowledged_by bigint,
 ADD COLUMN IF NOT EXISTS acknowledged_at timestamptz,
 ADD COLUMN IF NOT EXISTS review_version bigint NOT NULL DEFAULT 0;
CREATE UNIQUE INDEX IF NOT EXISTS suggestions_review ON suggestions(guild,(delivery->>'review'));
CREATE UNIQUE INDEX IF NOT EXISTS suggestions_poll ON suggestions(guild,(delivery->>'poll'));
CREATE INDEX IF NOT EXISTS suggestions_due ON suggestions(due);
CREATE INDEX IF NOT EXISTS suggestions_author ON suggestions(guild,author,created);
CREATE TABLE IF NOT EXISTS suggestion_votes (
 guild bigint, num integer, actor bigint, community boolean, affirmative boolean NOT NULL,
 PRIMARY KEY(guild,num,actor,community), FOREIGN KEY(guild,num) REFERENCES suggestions);
CREATE TABLE IF NOT EXISTS suggestion_subscriptions (
 guild bigint PRIMARY KEY REFERENCES suggestion_settings, role_id bigint, post_id bigint,
 channel_id bigint, launched boolean NOT NULL DEFAULT false);
CREATE TABLE IF NOT EXISTS suggestion_announcements (
 guild bigint, num integer, PRIMARY KEY(guild,num), FOREIGN KEY(guild,num) REFERENCES suggestions);
CREATE TABLE IF NOT EXISTS suggestion_events (
 guild bigint, num integer, actor bigint, action text NOT NULL, note text,
 request bigint UNIQUE, at timestamptz DEFAULT clock_timestamp(),
 FOREIGN KEY(guild,num) REFERENCES suggestions);
CREATE INDEX IF NOT EXISTS suggestion_history ON suggestion_events(guild,num,at);
"""


class Invalid(Exception):
    """Safe to display privately."""


@contextmanager
def tx():
    with database.connect() as c:
        c.row_factory = dict_row
        yield c


def init():
    with tx() as c:
        c.execute(SCHEMA)


def settings(g):
    with tx() as c:
        row = c.execute(
            "SELECT * FROM suggestion_settings WHERE guild=%s", (g,)
        ).fetchone()
        return (
            dict(row["config"], revision=row["revision"])
            if row
            else {"revision": 0, "enabled": False, "cooldown": 0}
        )


def event(c, g, n, actor, action, note=None, request=None):
    c.execute(
        "INSERT INTO suggestion_events(guild,num,actor,action,note,request) VALUES (%s,%s,%s,%s,%s,%s)",
        (g, n, actor, action, note, request),
    )


def configure(g, actor, config, request):
    data = config.copy()
    revision = data.pop("revision")
    with tx() as c:
        if not revision:
            row = c.execute(
                "INSERT INTO suggestion_settings(guild,config) VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING guild",
                (g, Jsonb(data)),
            )
        else:
            row = c.execute(
                "UPDATE suggestion_settings SET config=%s,revision=revision+1 WHERE guild=%s AND revision=%s RETURNING guild",
                (Jsonb(data), g, revision),
            )
        if not row.fetchone():
            raise Invalid("Settings changed. Reopen setup.")
        # Row zero owns the single permanent panel, including interrupted sends.
        c.execute(
            """INSERT INTO suggestions(guild,num,status) VALUES (%s,0,'PANEL')
            ON CONFLICT(guild,num) DO UPDATE SET due=now(), revision=suggestions.revision+1""",
            (g,),
        )
        c.execute(
            "UPDATE suggestions SET due=now(),revision=revision+1 WHERE guild=%s AND error IS NOT NULL",
            (g,),
        )
        event(c, g, 0, actor, "configure", str(data), request)


def submit(g, actor, name, title, details, revision, mid, request):
    title, details = title.strip(), details.strip()
    if not 1 <= len(title) <= 80 or not 1 <= len(details) <= 700:
        raise Invalid("Enter a title (1–80 characters) and details (1–700 characters).")
    with tx() as c:
        row = c.execute(
            "SELECT * FROM suggestion_settings WHERE guild=%s FOR UPDATE", (g,)
        ).fetchone()
        if not row or row["revision"] != revision or not row["config"]["enabled"]:
            raise Invalid("Submissions paused or configuration changed.")
        old = c.execute(
            "SELECT num FROM suggestion_events WHERE request=%s AND guild=%s AND actor=%s",
            (request, g, actor),
        ).fetchone()
        if old:
            return old["num"]
        panel = c.execute(
            "SELECT delivery FROM suggestions WHERE guild=%s AND num=0", (g,)
        ).fetchone()["delivery"]
        if (
            not mid
            or panel.get("review") != mid
            or panel.get("review_channel") != row["config"]["panel"]
        ):
            raise Invalid("Use the current suggestions panel.")
        wait = row["config"]["cooldown"]
        if (
            wait
            and c.execute(
                "SELECT 1 FROM suggestions WHERE guild=%s AND author=%s AND created>clock_timestamp()-%s",
                (g, actor, timedelta(seconds=wait)),
            ).fetchone()
        ):
            raise Invalid(f"Allow {wait} seconds between submissions.")
        n = c.execute(
            "UPDATE suggestion_settings SET seq=seq+1 WHERE guild=%s RETURNING seq",
            (g,),
        ).fetchone()["seq"]
        c.execute(
            "INSERT INTO suggestions(guild,num,author,display,title,details,status,delivery) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                g,
                n,
                actor,
                name,
                title,
                details,
                PENDING,
                Jsonb({"notify": [SESSION, revision]}),
            ),
        )
        event(c, g, n, actor, "submit", request=request)
        return n


def take_notification(g, n, revision):
    """Consume once before any Discord call, even when the first attempt fails."""
    with tx() as c:
        return bool(
            c.execute(
                """UPDATE suggestions SET delivery=delivery-'notify'
               WHERE guild=%s AND num=%s AND status=%s AND failures=0
               AND delivery=%s AND revision=0 RETURNING num""",
                (g, n, PENDING, Jsonb({"notify": [SESSION, revision]})),
            ).fetchone()
        )


def refresh_board(c, g):
    c.execute(
        "UPDATE suggestions SET due=now(), revision=revision+1 WHERE guild=%s AND num=0",
        (g,),
    )


def queue_board(g):
    with tx() as c:
        refresh_board(c, g)


def proposals(g, *, publishing=False):
    with tx() as c:
        return c.execute(
            """
            SELECT s.num,s.title,s.deadline, votes.yes, votes.no FROM suggestions s
            CROSS JOIN LATERAL (
              SELECT count(*) FILTER (WHERE affirmative) AS yes,
                     count(*) FILTER (WHERE NOT affirmative) AS no
              FROM suggestion_votes v WHERE v.guild=s.guild AND v.num=s.num AND v.community
            ) votes WHERE s.guild=%s AND
            ((status=%s AND delivery->>'mode'='panel' AND deadline>clock_timestamp())
             OR (%s AND status=%s AND delivery->>'mode' IS NULL))
            ORDER BY deadline NULLS LAST,num""",
            (g, ACTIVE, publishing, PUBLISH),
        ).fetchall()


def activate(g, revision, numbers):
    # Start the clock only for proposals included in the successful Discord edit.
    with tx() as c:
        if not c.execute(
            "SELECT 1 FROM suggestion_settings WHERE guild=%s AND revision=%s FOR SHARE",
            (g, revision),
        ).fetchone():
            raise Invalid("Voting destination changed. Refresh the panel.")
        for item in c.execute(
            """
            UPDATE suggestions SET status=%s,deadline=now()+interval '24 hours',
                delivery=jsonb_set(delivery,'{mode}','"panel"'),due=now(),revision=revision+1
            WHERE guild=%s AND num=ANY(%s) AND status=%s AND delivery->>'mode' IS NULL
            RETURNING num""",
            (ACTIVE, g, numbers, PUBLISH),
        ):
            event(c, g, item["num"], None, "published on Proposed Changes")
            c.execute("""INSERT INTO suggestion_announcements(guild,num)
                SELECT guild,%s FROM suggestion_subscriptions WHERE guild=%s AND launched
                ON CONFLICT DO NOTHING""", (item["num"], g))
        refresh_board(c, g)


def act(g, n, actor, action, revision, request, note="", mid=None):
    with tx() as c:
        if not c.execute(
            "SELECT 1 FROM suggestion_settings WHERE guild=%s AND revision=%s FOR SHARE",
            (g, revision),
        ).fetchone():
            raise Invalid("Reopen the updated settings.")
        row = c.execute(
            "SELECT * FROM suggestions WHERE guild=%s AND num=%s FOR UPDATE",
            (g, n),
        ).fetchone()
        community = action in ("yes", "no")
        if row and community and row["delivery"].get("mode") == "panel":
            board = c.execute(
                "SELECT delivery FROM suggestions WHERE guild=%s AND num=0", (g,)
            ).fetchone()
            if not mid or board["delivery"].get("board") != mid:
                raise Invalid("Use the current Proposed Changes panel.")
        elif not row or (
            mid is not None
            and mid != row["delivery"].get("poll" if community else "review")
        ):
            raise Invalid("Use the current suggestion message.")
        if c.execute(
            "SELECT 1 FROM suggestion_events WHERE request=%s", (request,)
        ).fetchone():
            return
        status = row["status"]
        note = note.strip()
        if action == "retry" or (action == "note" and note):
            pass
        elif status == PENDING and action == "veto" and note:
            status = "STAFF_REJECTED"
        elif (status == PENDING and action in ("approve", "deny")) or (
            community
            and status == ACTIVE
            and row["delivery"]["mode"] in ("buttons", "panel")
            and row["deadline"]
            > c.execute("SELECT clock_timestamp() AS ts").fetchone()["ts"]
        ):
            c.execute(
                """INSERT INTO suggestion_votes VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT(guild,num,actor,community) DO UPDATE SET affirmative=excluded.affirmative""",
                (g, n, actor, community, action in ("approve", "yes")),
            )
            if (
                not community
                and c.execute(
                    "SELECT count(*) AS n FROM suggestion_votes WHERE guild=%s AND num=%s AND NOT community AND affirmative",
                    (g, n),
                ).fetchone()["n"]
                >= 3
            ):
                status = PUBLISH
                refresh_board(c, g)
        elif (
            status in (FINAL, "DEFERRED")
            and action in DECISIONS
            and status != DECISIONS[action]
        ):
            status = DECISIONS[action]
        elif status == "APPROVED" and action == "implement":
            status = "IMPLEMENTED"
        else:
            raise Invalid(
                "Decision already made, voting closed or required reason missing."
            )
        event(c, g, n, actor, action, note, request)
        if community and row["delivery"].get("mode") == "panel":
            refresh_board(c, g)
        if not community:
            c.execute(
                "UPDATE suggestions SET status=%s,due=now(),revision=revision+1 WHERE guild=%s AND num=%s",
                (status, g, n),
            )


def result(yes, no):
    return FINAL if yes > no else "COMMUNITY_REJECTED" if no > yes else "INCONCLUSIVE"


def close(g, n, counts=None):
    with tx() as c:
        row = c.execute(
            "SELECT * FROM suggestions WHERE guild=%s AND num=%s AND status=%s AND deadline<=now() FOR UPDATE",
            (g, n, ACTIVE),
        ).fetchone()
        if not row:
            return
        if row["delivery"]["mode"] in ("buttons", "panel"):
            vote = c.execute(
                """SELECT count(*) FILTER(WHERE affirmative) AS yes,count(*) FILTER(WHERE NOT affirmative) AS no
                FROM suggestion_votes WHERE guild=%s AND num=%s AND community""",
                (g, n),
            ).fetchone()
            counts = vote["yes"], vote["no"]
        if counts is None:
            raise Invalid("Waiting for finalized Discord poll results.")
        status = result(*counts)
        c.execute(
            """UPDATE suggestions SET status=%s,yes=%s,no=%s,closed=deadline,outcome=%s,revision=revision+1,due=now()
            WHERE guild=%s AND num=%s""",
            (status, *counts, "PASSED" if status == FINAL else status, g, n),
        )
        if row["delivery"]["mode"] == "panel":
            refresh_board(c, g)
        event(c, g, n, None, "poll closed", status)


# Only passed polls still awaiting a decision generate a dismissible alert.
# Delivery and missing-result alerts are independent of this flag.
COMPLETE = """(closed IS NOT NULL AND outcome IS NOT DISTINCT FROM 'PASSED'
    AND yes IS NOT NULL AND no IS NOT NULL AND yes>no AND no>=0)"""
ELIGIBLE = f"""(num>0 AND status='{FINAL}' AND {COMPLETE} AND error IS NULL
    AND failures=0 AND acknowledged_at IS NULL)"""


def review_targets(c, g, lock=False):
    rows = c.execute(
        f"""SELECT num,revision,review_version FROM suggestions
            WHERE guild=%s AND {ELIGIBLE} ORDER BY num""" + (" FOR UPDATE" if lock else ""),
        (g,),
    )
    return tuple((r["num"], r["revision"], r["review_version"]) for r in rows)


def preview_reviews(g):
    with tx() as c:
        return review_targets(c, g)


def change_review(g, actor, action, config_revision, request, expected):
    stale = "Reviews changed. Reopen Community Suggestions and try again."
    with tx() as c:
        if not expected or not c.execute(
            "SELECT 1 FROM suggestion_settings WHERE guild=%s AND revision=%s FOR SHARE",
            (g, config_revision),
        ).fetchone():
            raise Invalid(stale)
        restore = action == "restore_review"
        if action == "dismiss_all":
            # Check identities and versions, not just the count on the confirmation.
            if review_targets(c, g, lock=True) != expected:
                raise Invalid(stale)
        elif len(expected) != 1 or action not in ("dismiss", "restore_review"):
            raise Invalid(stale)
        condition = "status='AWAITING_FINAL_DECISION' AND acknowledged_at IS NOT NULL" if restore else ELIGIBLE
        for index, (num, revision, version) in enumerate(expected):
            # Independent revision avoids restarting delivery and rejects old buttons
            # even after a full dismiss / restore cycle.
            updated = c.execute(
                f"""UPDATE suggestions SET acknowledged_by=%s,
                    acknowledged_at=CASE WHEN %s THEN NULL ELSE clock_timestamp() END,
                    review_version=review_version+1
                    WHERE guild=%s AND num=%s AND revision=%s AND review_version=%s
                    AND {condition} RETURNING num""",
                (None if restore else actor, restore, g, num, revision, version),
            ).fetchone()
            if not updated:
                raise Invalid(stale)
            event(c, g, num, actor, "Review restored" if restore else "Review acknowledged",
                  request=request if not index else None)


def read(g, n=None, mid=None):
    with tx() as c:
        row = c.execute(
            f"""SELECT *,{ELIGIBLE} AS can_dismiss FROM suggestions WHERE guild=%s AND (num=%s OR
            (num>0 AND (delivery->>'review'=%s OR delivery->>'poll'=%s)))""",
            (g, n, str(mid), str(mid)),
        ).fetchone()
        if not row:
            raise Invalid("Message retired or still synchronizing.")
        votes = c.execute(
            "SELECT * FROM suggestion_votes WHERE guild=%s AND num=%s AND NOT community ORDER BY actor",
            (g, row["num"]),
        ).fetchall()
        row["approvals"] = [v["actor"] for v in votes if v["affirmative"]]
        row["denials"] = len(votes) - len(row["approvals"])
        if row["status"] == ACTIVE and row["delivery"].get("mode") in (
            "buttons",
            "panel",
        ):
            counts = c.execute(
                """SELECT count(*) FILTER (WHERE affirmative) AS yes,
                          count(*) FILTER (WHERE NOT affirmative) AS no
                   FROM suggestion_votes WHERE guild=%s AND num=%s AND community""",
                (g, row["num"]),
            ).fetchone()
            row["live"] = counts
            row["delivery"]["participation"] = counts["yes"] + counts["no"]
        return row


def browse(g, status="", search="", page=0, n=None):
    with tx() as c:
        if n is not None:
            return c.execute(
                "SELECT * FROM suggestion_events WHERE guild=%s AND num=%s ORDER BY at DESC LIMIT 7 OFFSET %s",
                (g, n, page * 6),
            ).fetchall()
        return c.execute(
            f"""SELECT num,title,status,error,closed,outcome,yes,no,acknowledged_at FROM suggestions WHERE guild=%s AND num>0
            AND (%s='' OR status=%s OR (%s='results' AND closed IS NOT NULL) OR (%s='errors' AND error IS NOT NULL)
                 OR (%s='acknowledged' AND acknowledged_at IS NOT NULL)
                 OR (%s='review' AND status='{FINAL}' AND (acknowledged_at IS NULL OR NOT {COMPLETE})))
            AND (strpos(lower(display),lower(%s))>0 OR author::text=%s OR num::text=%s)
            ORDER BY CASE WHEN %s='results' THEN closed END DESC,num DESC LIMIT 7 OFFSET %s""",
            (
                g,
                status,
                status,
                status,
                status,
                status,
                status,
                search,
                search,
                search.upper().removeprefix("PCL-").lstrip("0"),
                status,
                page * 6,
            ),
        ).fetchall()


def summary(g):
    with tx() as c:
        data = {PENDING: 0, ACTIVE: 0, FINAL: 0, "review": 0, "acknowledged": 0, "eligible": 0}
        for r in c.execute(
            f"""SELECT status,count(*) AS n,count(error) AS bad,
                count(acknowledged_at) AS acknowledged,
                count(*) FILTER (WHERE {ELIGIBLE}) AS eligible,
                count(*) FILTER (WHERE status='{FINAL}' AND
                    (acknowledged_at IS NULL OR NOT {COMPLETE})) AS review
                FROM suggestions WHERE guild=%s GROUP BY status""",
            (g,),
        ):
            data[r["status"]] = r["n"]
            for key in ("review", "acknowledged", "eligible"):
                data[key] += r[key]
            data["failures"] = data.get("failures", 0) + r["bad"]
        return data


def due(g):
    with tx() as c:
        return [
            r["num"]
            for r in c.execute(
                "SELECT num FROM suggestions WHERE guild=%s AND due<=now() ORDER BY due LIMIT 25",
                (g,),
            )
        ]


def checkpoint(g, n, delivery, action, deadline=None):
    with tx() as c:
        c.execute(
            """UPDATE suggestions SET delivery=%s,deadline=coalesce(%s,deadline),
            status=CASE WHEN %s AND status=%s THEN %s ELSE status END WHERE guild=%s AND num=%s""",
            (Jsonb(delivery), deadline, bool(deadline), PUBLISH, ACTIVE, g, n),
        )
        event(c, g, n, None, action)


def finish(g, n, revision, delay, error):
    with tx() as c:
        c.execute(
            """UPDATE suggestions SET due=now()+%s,error=%s,failures=CASE WHEN %s THEN failures+1 ELSE 0 END
            WHERE guild=%s AND num=%s AND revision=%s""",
            (
                timedelta(seconds=delay) if delay else None,
                error,
                bool(error),
                g,
                n,
                revision,
            ),
        )
        if error:
            event(c, g, n, None, "delivery failure", error)


def lease(g, n):
    # Dedicated autocommit session. A crashed worker releases its lock on disconnect.
    c = database.connect()
    try:
        c.autocommit = True
        if c.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,0))",
            (f"suggestions:{g}:{n}",),
        ).fetchone()[0]:
            return c
    except Exception:
        c.close()
        raise
    c.close()


def subscription(g):
    with tx() as c:
        return c.execute("SELECT * FROM suggestion_subscriptions WHERE guild=%s", (g,)).fetchone()


def bind_alerts(g, role, channel, post):
    with tx() as c:
        c.execute("""INSERT INTO suggestion_subscriptions(guild,role_id,channel_id,post_id)
            VALUES (%s,%s,%s,%s) ON CONFLICT(guild) DO UPDATE SET
            role_id=excluded.role_id,channel_id=excluded.channel_id,post_id=excluded.post_id""",
            (g, role, channel, post))


def claim_alert(g, post, launch):
    # Commit before sending. An ambiguous HTTP timeout must never ping a role twice.
    with tx() as c:
        if launch:
            return bool(c.execute("""UPDATE suggestion_subscriptions SET launched=true
                WHERE guild=%s AND post_id=%s AND NOT launched RETURNING guild""",
                (g, post)).fetchone())
        return [r["num"] for r in c.execute("""WITH batch AS (
            DELETE FROM suggestion_announcements WHERE guild=%s RETURNING guild,num)
            SELECT s.num FROM batch JOIN suggestions s USING(guild,num)
            WHERE s.status=%s AND s.deadline>now() ORDER BY s.num""", (g, ACTIVE))]
