"""Bounded private reporting. No free-form ticket evidence leaves the database."""
import asyncio
import seasonal_title_discord as seasonal
import datetime as dt

import database
import history_recovery_discord as history
import queue_commands as commands
import queue_enforcement as enforcement
from staff_dashboard import fields
from staff_dashboard_views import Page, Denied, private
import staff_dashboard_storage as store


def sub(p, name):
    return Page(p.service, p.guild, p.actor, name, parent=p.refresh)


async def moderation(p, i, uid=None):
    g, actor, check = p.guild, p.actor, p.app.is_admin_member
    cfg = enforcement.policy()
    p.refresh = lambda j: moderation(Page(p.service, g, actor, "Moderation"), j, uid)
    p.member(lambda j, who: moderation(sub(p, "Moderation"), j, who))
    if uid is not None:
        await commands.authorize(g, actor, uid, check)

        def read():
            with database.connect() as db:
                return enforcement.status(db, g.id, uid, commands.now())

        current = await asyncio.to_thread(read)
        p.embed = commands.describe(uid, current, p.app.admission_status)

        async def decision(j, action):
            await commands.authorize(g, actor, uid, check)
            view = commands.Decision(g, actor, check, uid, action, current)
            await private(j, embed=p.embed, view=view)

        for key, enabled, label in (("forgive", current.misses, "Forgive strike"),
                                    ("clear", current.until, "Clear cooldown"),
                                    ("resolve", current.review, "Resolve review")):
            if enabled:
                p.button(label, lambda j, key=key: decision(j, key), 1)
    else:
        rows = await asyncio.to_thread(store.rows, """SELECT count(*) strikes FROM pcl_queue_misses
            WHERE guild_id=%s AND forgiven_by IS NULL AND missed_at>now()-interval '24 hours'""", g.id)
        data = await asyncio.to_thread(store.summary, g.id)
        p.embed.description = (f"{'Enabled' if cfg.enabled else '⚪ Disabled'} · {cfg.hours}h rolling window\n"
            f"Cooldown minutes · {', '.join(map(str,cfg.minutes))} → staff review\n"
            f"Active strikes {rows[0]['strikes']}\n" + fields(data, "Moderation"))

    async def dashboard(j):
        view = commands.Dashboard(g, actor, check)
        await private(j, embed=await asyncio.to_thread(view.render), view=view)

    p.button("Cases & recent events", dashboard, 2)
    await p.show(i)


PERIODS = {"Today": 1, "Last 7 days": 7, "Last 30 days": 30, "Current season": None, "All time": 0}
# Only exact mentions from known actor fields. Ignore Claimant, Creator and automation.
METRICS = """WITH events AS (
 SELECT title,substring(CASE WHEN title IN ('Ticket claimed','Ticket reassigned','Staff confirmed closure',
 'Verification completed') THEN details::jsonb->>'Moderator' ELSE details::jsonb->>'Actor' END
 FROM '^<@([0-9]+)>$') actor,created_at stamp FROM ticket_activity e
 WHERE guild_id=%(gid)s AND (title IN ('Ticket claimed','Ticket reassigned','Returning player approved',
 'Strike forgiven','Cooldown removed','Queue review resolved') OR
 (title='Staff confirmed closure' AND EXISTS(SELECT FROM native_tickets t WHERE t.closed_at IS NOT NULL
 AND event_key='ticket:'||t.id||':staff-close')) OR
 (title='Verification completed' AND NOT EXISTS(SELECT FROM native_ticket_completion c
 WHERE event_key='ticket:'||c.ticket_id||':verified')))
 UNION ALL SELECT 'Verification completed',moderator::text,to_timestamp(verified_at)
 FROM native_ticket_completion WHERE guild_id=%(gid)s AND summary::jsonb->>'returning' IS DISTINCT FROM 'true'
 UNION ALL SELECT 'OP.GG '||status,reviewer_id::text,reviewed_at FROM opgg_player_submissions
 WHERE guild_id=%(gid)s AND status IN ('approved','rejected')
 UNION ALL SELECT 'Dashboard operations',actor::text,created FROM pcl_staff_actions
 WHERE guild=%(gid)s AND outcome='success')
 SELECT title,count(*) n FROM events WHERE actor IS NOT NULL AND stamp >= %(since)s
 AND (%(actor)s::text IS NULL OR actor=%(actor)s) GROUP BY title ORDER BY title"""


def metrics(gid, actor, since):
    with store.connection() as db:
        data = db.execute(METRICS, dict(gid=gid, actor=str(actor) if actor else None, since=since)).fetchall()
        current = db.execute("""SELECT count(*) pending FROM native_tickets WHERE guild_id=%s
            AND status='open' AND claimed_by IS NOT NULL AND (%s::bigint IS NULL OR claimed_by=%s)""",
            (gid, actor, actor)).fetchone()
        return data, current["pending"]


async def activity(p, i, period="Last 7 days", actor=None):
    member = await p.guard(i)
    cfg = await asyncio.to_thread(store.config, p.guild.id)
    if not member.guild_permissions.administrator and (actor or not cfg["preferences"].get("activity", True)):
        raise Denied("Only administrators may inspect private staff totals.")
    today, _ = store.bounds(cfg["preferences"].get("offset", 0))
    days = PERIODS[period]
    p.embed.description = f"**{period}** · " + (f"<@{actor}>" if actor else "Team")
    if days is None:
        p.embed.description += "\n⚪ No authoritative season start for staff events."
    else:
        since = today - dt.timedelta(days=days-1) if days else dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
        data, pending = await asyncio.to_thread(metrics, p.guild.id, actor, since)
        p.embed.description += f"\nCurrently assigned · {pending}\n" + "\n".join(
            f"{row['title']} · **{row['n']}**" for row in data)
        if not actor:
            rows = await asyncio.to_thread(store.rows, """SELECT avg(extract(epoch FROM closed_at-created_at))/60 minutes
                FROM native_tickets WHERE guild_id=%s AND closed_at>=%s""", p.guild.id, since)
            if rows[0]["minutes"] is not None:
                p.embed.description += f"\nAll closures · mean {rows[0]['minutes']:.1f} min"
    p.embed.set_footer(text="Partial recorded activity only • No reliable first-response metric or performance score")
    def change(j, when=period, who=actor):
        return activity(Page(p.service, p.guild, p.actor, "Activity"), j, when, who)
    p.refresh = change
    p.select("Period", {k: k for k in PERIODS}, lambda j, k: change(j, k), 0)
    if member.guild_permissions.administrator:
        p.member(lambda j, uid: change(j, period, uid), 1, "Inspect moderator")
        p.button("Team", lambda j: change(j, period, None), 2)
        p.button("Action log", lambda j: audit(sub(p, "Action log"), j), 2)
    await p.show(i)


# Native services own decisions made in their delegated views. Project metadata
# only. Free-form reasons, profile URLs, evidence and event keys stay private.
NATIVE_LOG = """SELECT * FROM (
 SELECT guild_id guild,created_at created, left(md5(event_key),16) ref,title action,
    substring(coalesce(details::jsonb->>'Player',details::jsonb->>'Creator') FROM '^<@([0-9]+)>') target,
    substring(coalesce(details::jsonb->>'Moderator',details::jsonb->>'Actor',details::jsonb->>'Staff',
        details::jsonb->>'Reviewer') FROM '^<@([0-9]+)>$')::bigint actor,
    CASE WHEN title LIKE '%%OP.GG%%' THEN 'OP.GG'
         WHEN title IN ('Strike forgiven','Queue review resolved','Cooldown removed') THEN 'Moderation'
         WHEN title LIKE 'Ticket%%' OR title='Staff confirmed closure' THEN 'Tickets'
         ELSE 'Verification' END module,
    'recorded' outcome, 'Native service' previous, 'See private feature log' resulting
 FROM ticket_activity WHERE title IN ('Ticket claimed','Ticket unclaimed','Ticket reassigned','Ticket renamed',
    'Staff confirmed closure','Verification completed','Returning player approved','Returning player declined',
    'Queue review resolved','Strike forgiven','Cooldown removed','Automatic closure cancelled',
    'Automatic closure resumed','Public OP.GG profile approved','Public OP.GG profile replaced',
    'Public OP.GG profile removed','OP.GG submission approved','OP.GG submission rejected',
    'Manual Verification Override','Ratings saved · Discord sync pending','Manual ratings saved without OP.GG')
 ) native WHERE actor IS NOT NULL AND guild=%s"""


async def audit(p, i, target=None, actor=None, module=None, outcome=None, dates=None, offset=0, native=False):
    p.admin = True
    await p.guard(i)
    args = [p.guild.id]
    sql = NATIVE_LOG if native else "SELECT * FROM pcl_staff_actions WHERE guild=%s"
    for key, value in (("target", str(target) if target else None), ("actor", actor),
                       ("module", module), ("outcome", outcome)):
        if value:
            sql += f" AND {key}=%s"
            args.append(value)
    if dates:
        sql += " AND created>=%s AND created<%s"
        args.extend(dates)
    rows = await asyncio.to_thread(store.rows, sql+" ORDER BY created DESC,ref DESC LIMIT 6 OFFSET %s", *args, offset)
    p.embed.description = ("Native service events · UTC · selected actor records, all entry points" if native else
                           "Dashboard requests · UTC · pending means completion unconfirmed")
    for row in rows[:5]:
        p.embed.add_field(name=f"{row['module']} · {row['action']} · {row['outcome']}",
            value=f"<@{row['actor']}> → {row['target']} · <t:{int(row['created'].timestamp())}:f>\n"
            f"{row['previous']} → {row['resulting'] or '—'}\nRef {row['ref']}", inline=False)

    def update(j, **kwargs):
        opts = dict(target=target, actor=actor, module=module, outcome=outcome, dates=dates, native=native)
        return audit(Page(p.service, p.guild, p.actor, "Action log"), j, **(opts | kwargs))

    async def filters(j, name, state, start, end):
        if state and (native or state not in ("success", "failed", "pending")):
            raise Denied("Leave outcome empty for native events. Dashboard outcomes are success, failed or pending.")
        try:
            interval = tuple(dt.datetime.strptime(v, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)
                             for v in (start, end)) if start or end else None
        except ValueError:
            raise Denied("Provide both UTC dates as YYYY-MM-DD.") from None
        await update(j, module=name, outcome=state, dates=interval)
    p.refresh = lambda j: update(j, offset=offset)
    p.member(lambda j, uid: update(j, actor=uid), 0, "Moderator")
    p.member(lambda j, uid: update(j, target=uid), 1, "Player target")
    p.form("Filters", [(x+"?", None) for x in ("Exact module", "Outcome", "From UTC", "Until UTC exclusive")], filters, 2)
    p.button("Dashboard" if native else "Native events", lambda j: update(j, native=not native, outcome=None), 2)
    if offset:
        p.button("Previous", lambda j: update(j, offset=offset-5), 2)
    if len(rows)>5:
        p.button("Next", lambda j: update(j, offset=offset+5), 2)
    await p.show(i)


async def recovery(p, i):
    if not await history.authorized(p.guild, p.actor):
        raise Denied("Historical administrator access required.")
    p.embed.description = getattr(p.service, "coverage", "⚪ No audit in this process.")
    p.embed.description += "\nAudit opens Quick Review, recommendations, ambiguous, unmatched and reviewed identities."

    async def run(j, target):
        if not await history.authorized(p.guild, p.actor):
            raise Denied("Historical administrator access required.")
        member = await p.guard(j)
        message = await member.send("Preparing historical review…")
        await private(j, "Continue in your direct messages.")
        session = history.Session(p.guild, p.actor, message, j.channel)
        await session.refresh(target, "")
        counts = session.audit.counts
        p.service.coverage = (f"Audit <t:{int(dt.datetime.now().timestamp())}:R> · "
                              f"{counts['eligible']}/{counts['rows']} eligible matches")
    for target, label in (("audit", "Run audit"), ("history", "History & undo"), ("apply", "Preview recovery")):
        p.button(label, lambda j, key=target: run(j, key), 0)
    await p.show(i)


async def statistics(p, i):
    a, gid = p.app, p.guild.id
    cfg = await asyncio.to_thread(store.config, gid)
    offset = cfg["preferences"].get("offset", 0)
    data = await asyncio.to_thread(store.summary, gid, offset, seasonal.scope(p.guild))
    p.embed.description = f"Current season · UTC{offset:+} · Monday start\n" + fields(data, "Season", "Games")
    counts = await asyncio.to_thread(store.rows, """SELECT count(DISTINCT uid) players,count(uid) samples,
        mode() WITHIN GROUP(ORDER BY role) frequent FROM matches,
        unnest(relationship_ids,relationship_roles) u(uid,role)""")
    row = counts[0]
    p.embed.add_field(name="Structured appearances only",
        value=f"{row['players']} distinct · {row['samples']} slots · Most played {row['frequent'] or '—'}")
    p.embed.add_field(name="Historical coverage", value=getattr(p.service, "coverage", "Run a private audit"))
    returns = await asyncio.to_thread(store.rows, """SELECT count(*) total FROM pcl_return_reviews
        WHERE guild_id=%s AND status='approved'""", gid)
    p.embed.add_field(name="All recorded return cycles", value=f"{returns[0]['total']} approved")
    p.embed.set_footer(text="Registration dates unavailable • Season resets remain in dedicated commands")

    async def board(j, name, n=0):
        detail = sub(p, name)
        detail.refresh = lambda k: board(k, name, n)
        if name != "Results" and seasonal.scope(p.guild) is None:
            detail.embed.description = "Standings paused until Verified membership is available."
            return await detail.show(j)
        if name == "Win rate":
            detail.embed = await asyncio.to_thread(a.build_winrate_embed, n+1)
            more = bool(await asyncio.to_thread(a.get_winrate_page, 1, (n+1)*a.WINRATE_PLAYERS_PER_PAGE))
        elif name == "Leaderboard":
            rows = await asyncio.to_thread(a.get_leaderboard_page, 11, n*10)
            detail.embed.description = "\n".join(f"{idx}. {r[0]} · {r[1]} · {r[2]}" for idx, r in
                                                  enumerate(rows[:10], n*10+1)) or "No qualifying players."
            more = len(rows)>10
        elif name == "Results":
            rows = await asyncio.to_thread(store.rows, """SELECT id,date_played,winner,season FROM (
                SELECT id,date_played,winner,'Current' season FROM matches UNION ALL
                SELECT original_match_id,date_played,winner,season_name FROM season_match_history) m
                ORDER BY date_played DESC,id DESC LIMIT 11 OFFSET %s""", n*10)
            detail.embed.description = "\n".join(f"{r['season']} #{r['id']} · {r['date_played']} · {r['winner']}"
                                                   for r in rows[:10]) or "No results."
            more = len(rows)>10
        else:
            detail.embed = seasonal.board_embed((await seasonal.boards(p.guild, False))[0])
            more = False
        if n:
            detail.button("Previous", lambda k: board(k, name, n-1))
        if more:
            detail.button("Next", lambda k: board(k, name, n+1))
        await detail.show(j)

    async def refresh(j):
        await a.season_standings_board.update()
        return "Standings refresh requested"

    for name in ("Leaderboard", "Win rate", "Results", "Standings"):
        p.button(name, lambda j, name=name: board(j, name), 0)
    if a.season_standings_board:
        p.button("Refresh standings", lambda j: p.confirm(j, "refresh", "Republish #standings?", refresh, gid), 1)
    if "Season Management" in p.service.routes:
        p.section("**Season Management**\nSchedule, ratings and rollover", "Open",
                  lambda j: p.service.open(j, p.guild, "Season Management"))
    if "PCL Wrapped" in p.service.routes and (await p.guard(i)).guild_permissions.administrator:
        p.section("**PCL Wrapped**\nManual season releases", "PCL Wrapped",
                  lambda j: p.service.open(j, p.guild, "PCL Wrapped"))
    p.button("History recovery", lambda j: recovery(sub(p, "History"), j), 1)
    p.button("OP.GG coverage", lambda j: p.service.open(j, p.guild, "OP.GG"), 1)
    p.button("Compare players", lambda j: p.service.open(j, p.guild, "Players"), 1)
    await p.show(i)


def install(service):
    service.audit, service.penalties = audit, moderation
    service.routes.update({"History": recovery, "Activity": activity, "Action log": audit,
        "Moderation": moderation, "Queue penalties": moderation, "Statistics": statistics})
