"""Staff decisions for an existing registration. Only the launcher is public."""
import pcl_ui
from dataclasses import dataclass
import json

import discord
import psycopg

import return_state as state
import ticket_completion as completion
from database import connect
from opgg_profiles import league_of_graphs_url, parse_profile
from pcl_ratings import ROLES, normalized_preference
from player_analytics import load_player_matches, win_rate
from rating_application import account_conflict, fingerprint, snapshot
from rating_review import label, changes, missing_evidence, overall
from ticket_intake import mark_verified
from ticketing import NO_MENTIONS, TicketError, open_peak_rating

STALE = "This review changed. Reopen Review Return in the current ticket."
ERRORS = (TicketError, discord.HTTPException, psycopg.Error, OSError)


def duration(review):
    if review.away is None:
        return "Unknown · additional review needed"
    seconds = int(review.away.total_seconds())
    return f"{seconds // 86400}d {seconds // 3600 % 24}h {seconds // 60 % 60}m"


def stamp(value):
    value = state.utc(value)
    return f"<t:{int(value.timestamp())}:f>" if value else "Unavailable"


def preferences(player, emoji=lambda _: ""):
    lines = []
    for name in ("Primary", "Secondary", "Avoided"):
        role = player.get(name.lower() + "_role") or "Unavailable"
        lines.append(f"{name} — {emoji(role)} {'Bot' if role == 'ADC' else role}")
    return "\n".join(lines)


def welcome(ticket, player, review, url, verified):
    embed = discord.Embed(title="🔄 Welcome Back to PCL!", color=discord.Color.blue(),
        description="We found your previous PCL registration. Your ratings, statistics and match history "
                    "have been preserved. Staff will review your registration before restoring access.")
    embed.add_field(name="Previous Registration", inline=False, value=(
        f"Overall — {label(player['rating'])}\n{preferences(player)}\n"
        + (f"[OP.GG]({url})" if url else "OP.GG — Not linked")))
    embed.add_field(name="Time Away", value=duration(review), inline=False)
    status = "🟡 Awaiting Staff Approval"
    if review.reassess:
        status += "\nA rank reassessment is required after 90 days away."
    if review.away is None or review.status == "hold" or review.moderation in ("unchecked", "history"):
        status += "\nAdditional staff review is required."
    if review.status == "declined":
        status = "Return declined. Contact staff if you have questions."
    if verified:
        status = "Please ask staff to archive this older ticket, then open a new signup ticket."
    embed.add_field(name="Verification Status", value=status + "\nTell staff if your account or role preferences changed.",
                    inline=False)
    embed.set_footer(text=ticket.marker)
    return embed


@dataclass(frozen=True)
class Case:
    review: state.Review
    context: tuple
    conflict: bool
    pending: bool
    held: bool
    history: tuple
    restricted: bool
    prior_ticket: bool

    @property
    def key(self):
        return fingerprint(self.context)

    @property
    def blockers(self):
        r, player = self.review, self.context[0]
        result = []
        if self.prior_ticket:
            result.append("Archive the old verification ticket and open a new ticket.")
        if r.status not in ("pending", "syncing") or self.held:
            result.append("Resolve the review or ticket hold.")
        if self.restricted:
            result.append("Active restriction")
        if self.conflict:
            result.append("Account conflict")
        if self.pending:
            result.append("Outstanding rating synchronization")
        if r.reviewed_key != self.key or r.moderation not in ("clear", "history", "lifted"):
            result.append("Complete Manual Review for current account, exceptions and moderation history.")
        if r.reassess and r.rank_key != self.key:
            result.append("Reassess rank or confirm current ratings.")
        if (not normalized_preference(player["primary_role"]) or not normalized_preference(player["secondary_role"])
                or any(value is None for value in player["role_ratings"].values())):
            result.append("Incomplete registration or ratings")
        return result


def read_case(db, ticket, member):
    r = state.current(db, ticket.guild_id, ticket.owner_id, lock=True)
    if (not r or r.ticket_id != ticket.id or r.status in ("away", "approved", "declined")
            or member.id != ticket.owner_id or member.bot or state.utc(member.joined_at) != state.utc(r.joined)):
        raise TicketError(STALE)
    context = snapshot(db, ticket.owner_id, ticket, editor=True)
    player, _, reasons, _ = context
    approved = parse_profile(player["approved"]) if player["approved"] else None
    conflict = bool(player["conflicts"] or any("different accounts" in reason for reason in reasons)
                    or (approved and account_conflict(db, member.id, approved.name, approved.tag)))
    pending = db.execute("SELECT 1 FROM pending_rating_sync WHERE discord_id=%s", (member.id,)).fetchone()
    held = db.execute("SELECT 1 FROM native_ticket_waits WHERE ticket_id=%s AND state='hold'",
                      (ticket.id,)).fetchone()
    history = db.execute("""SELECT kind FROM pcl_moderation_signals WHERE guild_id=%s AND discord_id=%s
        UNION SELECT moderation FROM pcl_return_reviews WHERE guild_id=%s AND discord_id=%s
        AND moderation IN ('history','restricted','lifted') ORDER BY 1""",
        (ticket.guild_id, member.id, ticket.guild_id, member.id)).fetchall()
    prior_ticket = player["verified_by"] or db.execute(
        "SELECT 1 FROM native_ticket_completion WHERE ticket_id=%s", (ticket.id,)).fetchone()
    return Case(r, context, conflict, bool(pending), bool(held), tuple(row[0] for row in history),
                member.is_timed_out() or r.moderation == "restricted", bool(prior_ticket))


def card(service, case):
    r, (player, profiles, reasons, _) = case.review, case.context
    embed = discord.Embed(title="🔄 Returning Player Detected", color=discord.Color.blue(),
                          description=f"<@{r.discord_id}> · Discord ID {r.discord_id}")
    previous = "Unavailable" if r.previous_verified is None else ("Yes" if r.previous_verified else "No")
    embed.add_field(name="Registration History", inline=False,
                    value=f"Registered: unavailable · Previously verified: {previous}\n"
                          f"Left: {stamp(r.departed)} · Rejoined: {stamp(r.joined)} · Away: {duration(r)}")
    embed.add_field(name="Current Saved Ratings", inline=False,
                    value=f"Overall — {label(player['rating'])}\n" + changes({}, player["role_ratings"]))
    embed.add_field(name="Role Preferences", value=preferences(player, service.role_emoji))
    with connect() as db:
        wins, losses, delta = db.execute("SELECT wins,losses,season_rating_change FROM players WHERE discord_id=%s",
                                         (r.discord_id,)).fetchone()
    records = load_player_matches(r.discord_id)
    last = records[0].match.played if records else "Unavailable"
    stats = "Unavailable" if None in (wins, losses) else (
        f"{wins+losses} games · {wins}W / {losses}L · {win_rate(wins, wins+losses)}")
    embed.add_field(name="Performance", inline=False,
                    value=f"{stats}\nSeason change: {delta if delta is not None else 'Unavailable'} · Last match: {last}")
    url = player["approved"]
    graph = league_of_graphs_url(url) if url else None
    links = f"[OP.GG]({url})" if url else "No approved profile"
    if graph:
        links += f" • [League of Graphs]({graph})"
    embed.add_field(name="Linked Accounts", inline=False, value=f"{links} · {len(profiles)} submitted")
    requirements = [
        "90+ days · reassessment mandatory" if r.reassess else ("Manual absence review" if r.away is None else "Under 90 days"),
        "✅ Rank confirmed" if r.rank_key == case.key else ("🟡 Rank pending" if r.reassess else "Rank optional"),
        "✅ Review recorded" if r.reviewed_key == case.key else "🟡 Account and exception review pending",
        f"Moderation: {r.moderation} · history {', '.join(case.history) or 'check required'}",
        "Explicit NO OP.GG confirmation required" if missing_evidence(case.context) else "Account evidence available",
        *("⛔ " + item for item in case.blockers), *reasons]
    embed.add_field(name="Review Requirements", inline=False,
                    value=("\n".join(requirements) + ("\n🟡 Pending" if case.blockers else "\n✅ Ready"))[:1024])
    return embed


def update(db, case, actor, action, *, reason="", decision="", roles=None, override="", admin=False):
    r = case.review
    status, moderation = r.status, r.moderation
    checked, rank = r.reviewed_key, r.rank_key
    if action in ("decline", "manual") and not reason.strip():
        raise TicketError("Enter a private rationale.")
    if case.prior_ticket and action != "decline":
        raise TicketError("Archive the previous ticket first and open a fresh return ticket.")
    if action == "manual":
        if decision not in ("clear", "history", "restricted", "hold", "request", "lifted"):
            raise TicketError("Enter clear, history, restricted, hold, request or lifted.")
        if decision in ("hold", "request"):
            status, checked = "hold", None
            title = "Updated information requested" if decision == "request" else "Return on hold"
        else:
            if moderation == "restricted" and decision != "restricted":
                if decision != "lifted" or not admin:
                    raise TicketError("Only an administrator can record that an external restriction ended.")
            elif decision == "lifted":
                raise TicketError("There is no recorded restriction to clear.")
            if decision == "clear" and (case.history or case.restricted):
                raise TicketError("History requires a deliberate review. Check any active restrictions.")
            if decision != "restricted":
                if case.restricted and moderation != "restricted":
                    raise TicketError("An active timeout prevents clearance.")
                if missing_evidence(case.context) and override != "NO OP.GG":
                    raise TicketError("Explicitly confirm verification without OP.GG or obtain evidence.")
                if case.conflict:
                    raise TicketError("Resolve account ownership first.")
            moderation = decision
            status = "hold" if decision == "restricted" else "pending"
            checked = case.key if status == "pending" else None
            title = "Moderation review completed"
            reason = f"{decision} · {override} · {reason}"
    elif action == "rank":
        if case.pending:
            raise TicketError("Finish the pending rating sync first.")
        rank, title = case.key, "Rank reassessment completed"
        reason = "Confirmed current ratings"
    elif action == "roles":
        primary, secondary, avoid = roles
        if (primary not in (*ROLES, "Fill") or secondary not in (*ROLES, "Fill")
                or avoid not in (*ROLES, "None") or len(set(roles)) != 3):
            raise TicketError("Choose distinct valid roles. Avoid can be None.")
        if tuple(roles) == tuple(case.context[0][key] for key in ("primary_role", "secondary_role", "avoided_role")):
            raise TicketError("These preferences are already saved.")
        player = dict(case.context[0], primary_role=primary, secondary_role=secondary)
        db.execute("""UPDATE players SET primary_role=%s,secondary_role=%s,avoided_role=%s,rating=%s
            WHERE discord_id=%s""", (*roles, overall(player, player["role_ratings"]), r.discord_id))
        checked = rank = None
        title, reason = "Return preferences updated", " / ".join(roles)
    elif action == "decline":
        status, title = "declined", "Returning player declined"
    elif action == "approve":
        if case.blockers:
            raise TicketError("\n".join(case.blockers))
        status, title = "syncing", "Return synchronization requested"
    else:
        raise TicketError(STALE)
    if not db.execute("""UPDATE pcl_return_reviews SET status=%s,moderation=%s,reviewed_key=%s,
        rank_key=%s,reviewer=%s,version=version+1,updated_at=CURRENT_TIMESTAMP,sync_attempts=sync_attempts+%s
        WHERE cycle=%s AND version=%s AND current_cycle""",
        (status, moderation, checked, rank, actor, int(action == "approve"), r.cycle, r.version)).rowcount:
        raise TicketError(STALE)
    if moderation == "history" and action == "manual":
        db.execute("""INSERT INTO pcl_moderation_signals(guild_id,discord_id,kind)
            VALUES (%s,%s,'staff history') ON CONFLICT DO NOTHING""", (r.guild_id, r.discord_id))
    saved = state.current(db, r.guild_id, r.discord_id)
    changes = {"Previous": f"{r.status} · {r.moderation}", "Updated": f"{status} · {moderation}"}
    if action == "roles":
        changes["Previous roles"] = " / ".join(str(case.context[0][key]) for key in
                                             ("primary_role", "secondary_role", "avoided_role"))
        changes["New roles"] = " / ".join(roles)
        changes["Overall"] = f"{player['rating']} → {overall(player, player['role_ratings'])}"
    state.log(db, saved, title, actor, reason, changes=changes)
    if (action == "manual" and decision == "clear" and r.away is not None and not r.reassess
            and not missing_evidence(case.context) and not case.context[2] and not case.history
            and not case.held and not case.pending and not case.prior_ticket):
        state.log(db, saved, "Streamlined approval eligible", actor)
    return saved


def finish(db, ticket, member, actor, checkpoint, expected):
    case = read_case(db, ticket, member)
    if (case.review != checkpoint or case.context != expected or case.blockers
            or not discord.utils.get(member.roles, name="Verified")):
        raise TicketError("Verification could not be confirmed. Reopen Review Return to retry.")
    player = case.context[0]
    db.execute("""INSERT INTO ticket_ratings(ticket_id,ratings,revision,review_key,manual_override)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT(ticket_id) DO UPDATE SET ratings=excluded.ratings,
        revision=excluded.revision,review_key=excluded.review_key,manual_override=excluded.manual_override""",
        (ticket.id, json.dumps(player["role_ratings"]), case.context[3][1], case.key,
         missing_evidence(case.context)))
    mark_verified(db, ticket, actor)
    after = snapshot(db, member.id, ticket, editor=True)
    completion.schedule(db, ticket, actor, after[0], fingerprint(after), returning=True)
    db.execute("""UPDATE pcl_return_reviews SET status='approved',undo_verified=FALSE,version=version+1,
                  updated_at=CURRENT_TIMESTAMP WHERE cycle=%s""", (checkpoint.cycle,))
    saved = state.current(db, ticket.guild_id, member.id)
    state.log(db, saved, "Returning player approved", actor)
    if checkpoint.sync_attempts > 1:
        state.log(db, saved, "Verification successfully recovered", actor)


async def authorize(service, interaction, ticket):
    guild = service.guild_for(interaction)
    await service.authorize_close(guild, interaction.user.id, ticket)
    if interaction.channel_id != ticket.channel_id or ticket.guild_id != guild.id:
        raise TicketError(STALE)
    channel = await service.managed_ticket_channel(guild, ticket)
    if channel is None:
        raise TicketError(STALE)
    completion.check_private(service, channel, ticket)
    welcome_message = await channel.fetch_message(ticket.welcome_id)
    if (welcome_message.author.id != service.bot.user.id
            or not pcl_ui.marked(welcome_message, ticket.marker)):
        raise TicketError(STALE)
    return channel, await guild.fetch_member(ticket.owner_id)


async def act(service, interaction, ticket, expected, action, *, feedback="", **values):
    guild, actor = interaction.guild, interaction.user.id
    with service.store.guard(ticket.guild_id):
        channel, member = await authorize(service, interaction, ticket)
        if expected.review.undo_verified:
            await state.recover_role(guild, ticket.owner_id)
            raise TicketError(STALE)
        if action == "approve":
            await service.scan_submissions(guild, ticket, complete=True)
            channel, member = await authorize(service, interaction, ticket)
        admin = (await guild.fetch_member(actor)).guild_permissions.administrator
        with connect() as db:
            case = read_case(db, ticket, member)
            if case != expected:
                raise TicketError(STALE)
            checkpoint = update(db, case, actor, action, admin=admin, **values)
            if action == "approve" and not discord.utils.get(member.roles, name="Verified"):
                db.execute("UPDATE pcl_return_reviews SET undo_verified=TRUE WHERE cycle=%s", (checkpoint.cycle,))
                checkpoint = state.current(db, ticket.guild_id, member.id)
        if action == "approve":
            try:
                await service.return_sync(member, actor, case.context[0])
                _, fresh = await authorize(service, interaction, ticket)
                with connect() as db:
                    finish(db, ticket, fresh, actor, checkpoint, case.context)
            except ERRORS as exc:
                with connect() as db:
                    state.log(db, checkpoint, "Verification synchronization failed", actor, type(exc).__name__)
                await state.recover_role(guild, ticket.owner_id)
                raise TicketError("Access is pending. Check roles and current evidence, then retry Approve Return.") from exc
        if feedback:
            await channel.send(discord.utils.escape_markdown(feedback), allowed_mentions=NO_MENTIONS)
    await service.signup_saved(ticket.owner_id)
    if action == "approve":
        await service.return_refresh(guild)
        return "Approved. Confirmation and five-minute closure queued."
    return "Recorded. Reopen Review Return for current requirements."


async def open_review(service, interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        ticket = service.current(interaction)
        _, member = await authorize(service, interaction, ticket)
        with service.store.guard(ticket.guild_id):
            await state.recover_role(interaction.guild, ticket.owner_id)
            await service.scan_submissions(interaction.guild, ticket, complete=True)
            with connect() as db:
                case = read_case(db, ticket, member)
        await interaction.followup.send(ephemeral=True, **pcl_ui.card(embed=card(service, case),
            allowed_mentions=NO_MENTIONS,
            view=Controls(service, ticket, case, interaction.user.id)))
    except ERRORS as exc:
        await interaction.followup.send(service.error_message(exc), ephemeral=True)


class Controls(pcl_ui.View):
    def __init__(self, service, ticket, case, actor):
        super().__init__(timeout=600)
        self.service, self.ticket, self.case, self.actor = service, ticket, case, actor
        self.approve.disabled = bool(case.blockers)

    async def run(self, interaction, action, **values):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if interaction.user.id != self.actor:
                raise TicketError(STALE)
            result = await act(self.service, interaction, self.ticket, self.case, action, **values)
        except ERRORS as exc:
            result = self.service.error_message(exc)
        await interaction.followup.send(result, ephemeral=True, allowed_mentions=NO_MENTIONS)

    @discord.ui.button(label="Approve Return", style=discord.ButtonStyle.success)
    async def approve(self, interaction, button):
        await self.run(interaction, "approve")

    @discord.ui.button(label="Manual Review", style=discord.ButtonStyle.primary)
    async def manual(self, interaction, button):
        await interaction.response.send_modal(Manual(self))

    @discord.ui.button(label="Update Information")
    async def edit(self, interaction, button):
        await interaction.response.send_modal(Preferences(self))

    @discord.ui.button(label="Reassess Rank")
    async def reassess(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            _, member = await authorize(self.service, interaction, self.ticket)
            with connect() as db:
                if read_case(db, self.ticket, member) != self.case:
                    raise TicketError(STALE)
            app = self.service.rating_factory(self.ticket)
            await open_peak_rating(interaction, app, self.ticket, await app.peak_context(interaction, self.ticket))
        except ERRORS as exc:
            await interaction.followup.send(self.service.error_message(exc), ephemeral=True)

    @discord.ui.button(label="Confirm Current Ratings")
    async def keep(self, interaction, button):
        await self.run(interaction, "rank")

    @discord.ui.button(label="Decline Return", style=discord.ButtonStyle.danger)
    async def decline(self, interaction, button):
        await interaction.response.send_modal(Decline(self))


class Decision(discord.ui.Modal):
    def __init__(self, controls):
        super().__init__(timeout=300)
        self.controls = controls


class Manual(Decision, title="Check history, accounts and exceptions"):
    result = discord.ui.TextInput(label="Clear, history, restricted, hold, request",
                                  placeholder="Admins may record lifted after external clearance")
    reason = discord.ui.TextInput(label="Private rationale and checks performed", style=discord.TextStyle.paragraph,
                                  max_length=700, min_length=5)
    override = discord.ui.TextInput(label="Without evidence type NO OP.GG", required=False, max_length=8)
    feedback = discord.ui.TextInput(label="Optional message visible to player", required=False, max_length=500)

    async def on_submit(self, interaction):
        await self.controls.run(interaction, "manual", decision=self.result.value.lower().strip(),
                                reason=self.reason.value, override=self.override.value.strip(), feedback=self.feedback.value)


class Decline(Decision, title="Confirm decline"):
    confirm = discord.ui.TextInput(label="Type DECLINE to confirm")
    reason = discord.ui.TextInput(label="Private reason", max_length=700)
    feedback = discord.ui.TextInput(label="Optional message visible to player", required=False, max_length=500)

    async def on_submit(self, interaction):
        if self.confirm.value.strip() != "DECLINE":
            await interaction.response.send_message("Decline cancelled.", ephemeral=True)
            return
        await self.controls.run(interaction, "decline", reason=self.reason.value, feedback=self.feedback.value)


class Preferences(Decision, title="Roles • Reassess Rank for account changes"):
    primary = discord.ui.TextInput(label="Primary")
    secondary = discord.ui.TextInput(label="Secondary")
    avoided = discord.ui.TextInput(label="Avoided or None")

    def __init__(self, controls):
        super().__init__(controls)
        for field, key in zip(self.children, ("primary_role", "secondary_role", "avoided_role")):
            field.default = controls.case.context[0][key] or "None"

    async def on_submit(self, interaction):
        roles = [normalized_preference(field.value) for field in self.children]
        if self.avoided.value.strip().lower() == "none":
            roles[2] = "None"
        await self.controls.run(interaction, "roles", roles=roles)
