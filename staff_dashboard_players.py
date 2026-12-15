"""Private player and account workflows, using the same views as the bot commands."""
import asyncio
import discord
import self_management as self_mgmt
import database
import opgg_management as links
import opgg_submissions as submissions
import relationship_discord
from staff_dashboard import accounts
from staff_dashboard_tickets import tickets
from staff_dashboard_views import Page, Denied, private
import staff_dashboard_storage as store
from staff_dashboard_layout import registration


def child(page, name):
    return Page(page.service, page.guild, page.actor, name, parent=page.refresh)


async def players(page, i):
    page.embed.description = "Select a member or search registered players by name or Discord ID."
    page.member(lambda j, uid: player(child(page, "Players"), j, uid))

    async def search(j, query):
        options = await asyncio.to_thread(store.rows, """SELECT discord_id,name FROM players
            WHERE strpos(lower(name),lower(%s))>0 OR discord_id::text=%s ORDER BY name,discord_id LIMIT 25""",
            query, query)
        listing = child(page, "Players")
        listing.embed.description = "First 25 matches" if options else "No matching registrations."
        listing.select("Select registration", {r["discord_id"]: f"{r['name']} · {r['discord_id']}" for r in options},
                       lambda k, v: player(child(page, "Players"), k, int(v)), 0)
        await listing.show(j)

    page.form("Search registrations", [("Name or ID", None)], search, 1)
    page.button("OP.GG management", lambda j: page.service.open(j, page.guild, "OP.GG", parent=page.refresh), 1)
    await page.show(i)


def preferences(p):
    return p["primary_role"], p["secondary_role"], p.get("avoided_role") or "None"


async def player(page, i, uid):
    a, guild = page.app, page.guild
    page.refresh = lambda j: player(Page(page.service, guild, page.actor, "Players"), j, uid)
    p = await asyncio.to_thread(a.get_player, uid)
    try:
        member = await guild.fetch_member(uid)
    except discord.NotFound:
        member = None
    verified = bool(member and discord.utils.get(member.roles, name=a.VERIFIED_ROLE_NAME))
    page.embed.description = (f"<@{uid}> · {uid}\nRegistration {'complete' if p else 'missing'} · "
        f"{'Present' if member else 'Absent'} · Verified role {'yes' if verified else 'no'}")
    page.button("Verification", lambda j: tickets(child(page, "Verification"), j, "All", owner=uid), 0)
    if hasattr(page.service, "penalties"):
        page.button("Restrictions", lambda j: page.service.penalties(child(page, "Moderation"), j, uid), 0)
    if hasattr(page.service, "audit"):
        page.button("View activity", lambda j: page.service.audit(child(page, "Action log"), j, target=uid), 0)
    if not p:
        return await page.show(i)

    wins, losses = p["wins"], p["losses"]
    wr = f"{wins/(wins+losses):.1%}" if wins+losses else "—"
    previous = preferences(p)
    page.embed.add_field(name=f"{a.rank_for_rating(p['rating'])} · {p['rating']}", inline=False,
        value=" · ".join(f"{role} {rating}" for role, rating in p["role_ratings"].items()) +
        f"\nPrimary / secondary / avoid · {' / '.join(previous)}\n{wins}W {losses}L · {wr} · "
        f"Season Δ {p.get('season_rating_change') or 0:+}")
    url = await asyncio.to_thread(a.approved_profile_url, uid)
    riot = await asyncio.to_thread(a.riot.account, uid)
    from queue_commands import now
    from queue_enforcement import policy, status

    def restriction(gid, uid):
        with database.connect() as db:
            return status(db, gid, uid, now())
    state = await asyncio.to_thread(restriction, guild.id, uid)
    page.embed.add_field(name="Accounts & queue", inline=False,
        value=(f"[OP.GG]({url})" if url else "OP.GG not linked") +
        f" · Riot {'linked' if riot else 'not linked'}\n" +
        ("Absent" if not member else a.admission_status(uid) or (state.restriction if policy().enabled else None) or "No recorded restriction"))
    if not member:
        return await page.show(i)

    async def profile(j, tab):
        view = await a.build_player_analytics(await guild.fetch_member(uid), a.get_player(uid), page.actor)
        view.switch(tab)
        embed = await view.relationships() if tab == relationship_discord.TAB else view.render()
        view.message = await private(j, embed=embed, view=view)

    for tab in ("Overview", "Match History", relationship_discord.TAB):
        page.button(tab, lambda j, tab=tab: profile(j, tab), 1)

    async def compare(j, who):
        if who == uid:
            raise Denied("Choose a different player.")
        first = await guild.fetch_member(uid)
        other = await guild.fetch_member(who)
        picker = child(page, "Comparison")
        picker.embed.description = f"<@{uid}> and <@{who}>"

        async def render(k, together):
            view = relationship_discord.PlayerView(page.actor, first, other=other, together=together)
            view.message = await private(k, embed=await view.relationships(), view=view if view.children else None)

        picker.button("Together", lambda k: render(k, True), 0)
        picker.button("Opponents", lambda k: render(k, False), 0)
        await picker.show(j)

    async def choose(j):
        picker = child(page, "Comparison")
        picker.member(compare, 0, "Compare with another player")
        await picker.show(j)
    page.button("Compare", choose, 1)

    async def edit(j):
        class Editor(a.EditRatingsView):
            async def set_role_rating(self, click, role, rating):
                await page.guard(click)
                before = a.get_player(uid)["role_ratings"][role]
                await asyncio.to_thread(store.reserve, click.id, guild.id, page.actor, "Players",
                                        f"Set {role} rating", uid, before, None)
                try:
                    await page.guard(click)
                    await super().set_role_rating(click, role, rating)
                    saved = a.get_player(uid)["role_ratings"][role]
                except Exception:
                    await asyncio.to_thread(store.finish, click.id, "failed", "Review current rating")
                    raise
                await asyncio.to_thread(store.finish, click.id, "success" if saved == rating else "failed", saved)

        view = Editor(member)

        async def validate(k):
            await page.guard(k)
            return True

        view.interaction_check = validate
        await private(j, embed=a.build_edit_ratings_embed(member, a.get_player(uid)), view=view)

    async def change(j, first, second, avoid, reason=""):
        allowed = {role.lower(): role for role in a.ROLES}
        values = [allowed.get(x.lower()) for x in (first, second, avoid)]
        if avoid.lower() == "none":
            values[2] = "None"
        if not all(values) or len(set(values)) < 3:
            raise Denied("Use three distinct lane names, or None for the avoided role.")

        async def apply(k):
            fresh = await guild.fetch_member(uid)
            actor = await page.guard(k)
            if not self_mgmt.allowed(guild, actor, uid, a.is_admin_member):
                raise Denied("Self-management requires an administrator.")
            if preferences(a.get_player(uid)) != previous or a.awaiting_return(uid, fresh):
                raise Denied("Preferences changed or a return review is required.")
            updated = a.apply_player_edit(guild, actor, uid, k.id, "Role preferences updated",
                                          a.update_player_role_preferences_manual, *values, recalculate=True, reason=reason)
            if not updated:
                raise Denied("Registration unavailable.")
            overall = updated["rating"]
            rank_synced = await a.sync_member_rank_role(fresh, overall)
            synced = await a.sync_member_primary_queue_role(fresh, values[0])
            a.refresh_player_in_queues(uid)
            await a.update_queue_message()
            return " / ".join(values) + (" · Role sync needs review" if not synced or not rank_synced else "")
        await page.confirm(j, "roles", f"<@{uid}> · {' / '.join(previous)} → {' / '.join(values)}",
                           apply, uid, previous)

    if uid != page.actor or self_mgmt.grant(guild, await page.guard(i)):
        page.button("Ratings & peak rank", edit, 2)
        if hasattr(page.service, "audit"):
            page.button("Rating history", lambda j: page.service.audit(child(page, "Audit Center"), j,
                                                                       target=uid, rating_history=True), 2)
        page.form("Role preferences", list(zip(("Primary", "Secondary", "Avoid"), previous)) + [("Reason?", None)], change, 2)
        tracker = links.MissingTracker(guild, page.actor, a.is_admin_member, a.VERIFIED_ROLE_NAME)
        page.button("Assign / replace OP.GG", lambda j: j.response.send_modal(links.ProfileEntry(tracker, uid)),
                    3, immediate=True)
        if url:
            async def remove(j):
                with database.connect() as db:
                    previous_url = links.stored_public_profile(db, uid)
                view = links.ConfirmProfileChange(guild, page.actor, a.is_admin_member, uid, previous_url, None)
                view.message = await private(j, embed=view.embed(), view=view)
            page.button("Remove OP.GG", remove, 3)
    await page.show(i)


async def opgg(page, i):
    a, g, uid = page.app, page.guild, page.actor
    svc = a.opgg_submission_service
    actor = await svc.actor(g, uid)
    try:
        state = await accounts(a, g)
        pending_count = sum(review and not linked for linked, review in state.values())
        page.embed.description = registration(state) + f"\nVerified members awaiting review · {pending_count}"
    except Denied as exc:
        page.embed.description = str(exc)
    panels = await asyncio.to_thread(store.rows, """SELECT enabled,channel_id,message_id,last_sync,
        sync_error IS NOT NULL failed FROM opgg_submission_panels WHERE guild_id=%s""", g.id)
    totals = await asyncio.to_thread(store.rows, """SELECT status,count(*) n FROM opgg_player_submissions
        WHERE guild_id=%s AND status IN ('pending','rejected') GROUP BY status""", g.id)
    counts = {r["status"]: r["n"] for r in totals}
    page.embed.add_field(name="Submissions", value=f"Pending {counts.get('pending',0)} · Rejected {counts.get('rejected',0)}")
    if panels:
        cfg = panels[0]
        page.embed.add_field(name="Intake enabled" if cfg["enabled"] else "Intake disabled",
            value=f"Last sync {cfg['last_sync'] or 'unknown'} · Error {cfg['failed']}")
        dest = g.get_channel(cfg["channel_id"])
        if dest and dest.permissions_for(actor).view_channel and cfg["message_id"]:
            page.add_item(discord.ui.Button(label="Panel", row=1,
                url=f"https://discord.com/channels/{g.id}/{dest.id}/{cfg['message_id']}"))
    else:
        page.embed.add_field(name="Panel", value="Not configured")

    async def pending(j):
        view = submissions.PendingView(svc, g, uid)
        await private(j, embed=await view.render(), view=view)

    async def missing(j):
        view = links.MissingTracker(g, uid, a.is_admin_member, a.VERIFIED_ROLE_NAME)
        await view.load()
        view.message = await private(j, embed=view.render(), view=view)

    async def bulk(j):
        view = links.BatchLauncher(g, uid, a.is_admin_member)
        view.message = await private(j, "Review proposed account changes before applying.", view=view)

    async def action(j, name):
        async def apply(k):
            await svc.actor(g, uid, administrator=name != "Sync roles")
            await svc.config(g)
            if name == "Disable":
                async with svc.lock(g.id), submissions.discord_operation(g.id, "role sync"):
                    await asyncio.to_thread(submissions.execute,
                        "UPDATE opgg_submission_panels SET enabled=FALSE WHERE guild_id=%s", (g.id,))
                svc.changed(g.id)
                return "Intake disabled. Existing reviews remain available."
            if name == "Refresh panel":
                await asyncio.to_thread(submissions.execute, """UPDATE opgg_player_submissions SET render_pending=TRUE
                    WHERE guild_id=%s AND status='pending'""", (g.id,))
            result = await svc.sync(g)
            svc.changed(g.id)
            return submissions.sync_summary(result)
        await page.confirm(j, name, f"{name} for {g.name}?", apply, g.id)

    page.member(lambda j, who: player(child(page, "Players"), j, who))
    page.button("Pending reviews", pending, 1)
    page.button("Missing", missing, 1)
    page.button("Bulk import", bulk, 1)
    if panels:
        page.button("Sync roles", lambda j: action(j, "Sync roles"), 1)
    if actor.guild_permissions.administrator:
        async def diagnose(j):
            await svc.actor(g, uid, administrator=True)
            await private(j, embed=await svc.report(g, "diagnose"))

        async def setup(j):
            await svc.actor(g, uid, administrator=True)
            await private(j, "Create missing resources, enable the panel and reconcile role access?",
                          view=submissions.ConfirmSetup(svc, g, uid))
        page.button("Configure", setup, 2)
        page.button("Diagnostics", diagnose, 2)
        if panels:
            page.button("Refresh panel", lambda j: action(j, "Refresh panel"), 2)
            page.button("Disable submissions", lambda j: action(j, "Disable"), 2)
    await page.show(i)


def install(service):
    service.routes.update({"Players": players, "Find player": players, "OP.GG": opgg, "Review OP.GG": opgg})
