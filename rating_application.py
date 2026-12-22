"""Persist one approved lane set, then resume Discord work independently of the preview."""

import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import json
import logging
from uuid import uuid4

import return_state
import discord
import self_management as self_mgmt
import psycopg

from database import connect
from membership import reconcile_member
from ticket_completion import schedule
from pcl_ratings import ROLES
from opgg_profiles import parse_profile
from profile_accounts import ProfileLinkError, approve_profile, approved_elsewhere, lock_account_links
from rating_review import changes, missing_evidence, validate_review, validate_verification
from ticket_activity import record_event
from ticket_intake import add_review, ensure_intake, mark_verified, peak_evidence, ticket_event
from ticketing import TicketError, TicketService, TicketStore


def transaction(operation, *args):
    with connect() as conn:
        return operation(conn, *args)


@asynccontextmanager
async def rating_guard(guild_id):
    # Keep the existing cross-process ticket lock across Discord calls.
    # Never release it while its worker is still acquiring it.
    guard = TicketStore().guard(guild_id)
    entering = asyncio.create_task(asyncio.to_thread(guard.__enter__))
    try:
        await asyncio.shield(entering)
    except asyncio.CancelledError:
        await entering
        await asyncio.to_thread(guard.__exit__, None, None, None)
        raise
    try:
        yield
    finally:
        await asyncio.to_thread(guard.__exit__, None, None, None)


def fingerprint(context):
    # Full player versions still invalidate open previews. After the commit, only
    # registration, ratings, verification and evidence matter for role recovery.
    player, *evidence = context
    relevant = {k: v for k, v in player.items() if k != "version"}
    return sha256(json.dumps([relevant, *evidence], sort_keys=True).encode()).hexdigest()



def account_conflict(conn, target, name, tag):
    return approved_elsewhere(conn, target, name, tag) or bool(conn.execute(
        """SELECT 1 FROM riot_accounts WHERE discord_id <> %s
           AND lower(game_name) = %s AND lower(tag_line) = %s LIMIT 1""",
        (target, name.lower(), tag.lower())).fetchone())


def evidence_profile(url):
    profile = parse_profile(url.strip())
    if not profile or not profile.name:
        raise TicketError("Enter an OP.GG League of Legends profile with a Riot ID and tagline.")
    return profile


def snapshot(conn, target, ticket, *, editor):
    """Lock evidence and registration in the same transaction as the conditional write."""
    lock_account_links(conn)
    profiles, reasons, revision = (), (), None
    verified = None
    if ticket:
        row = conn.execute("""SELECT owner_id, channel_id, welcome_id, status FROM native_tickets
            WHERE id = %s AND guild_id = %s AND NOT EXISTS (
                SELECT 1 FROM native_ticket_departures WHERE ticket_id = %s AND status = 'pending')
            FOR UPDATE""", (ticket.id, ticket.guild_id, ticket.id)).fetchone()
        if row != (target, ticket.channel_id, ticket.welcome_id, "open"):
            raise TicketError("Ticket ownership or status changed. Reopen the editor.")
        intake = conn.execute("SELECT verified_by FROM ticket_intake WHERE ticket_id = %s FOR UPDATE",
                              (ticket.id,)).fetchone()
        verified = intake and intake[0]
        profiles, reasons, revision = peak_evidence(ticket, conn)
    staff_rows = conn.execute("""SELECT profile_url, region, game_name, tag_line FROM staff_opgg_evidence
        WHERE player_id=%s AND ticket_scope=%s ORDER BY submitted_at, identity""",
        (target, ticket.id if ticket else 0)).fetchall()
    if not ticket:
        profiles = tuple(staff_rows)
    conflicts = [(name, tag) for _, _, name, tag in profiles
                 if name and account_conflict(conn, target, name, tag)]
    if conflicts:
        reasons += ("Resolve the conflicting account association before approval.",)
    row = conn.execute("""SELECT primary_role, secondary_role, avoided_role, rating,
        top_rating, jungle_rating, mid_rating, adc_rating, support_rating, xmin::text, third_role
        FROM players WHERE discord_id = %s FOR UPDATE""", (target,)).fetchone()
    if not row:
        raise TicketError("The player must complete signup first.")
    approved = conn.execute("SELECT profile_url FROM approved_opgg_profiles WHERE discord_id = %s",
                            (target,)).fetchone()
    approved = parse_profile(approved[0]) if approved else None
    player = dict(primary_role=row[0], secondary_role=row[1], avoided_role=row[2], rating=row[3],
                  role_ratings=dict(zip(ROLES, row[4:9])), version=row[9], third_role=row[10] if len(row)>10 else None, discord_id=target,
                  approved=approved.url if approved and approved.name else None, needs_evidence=bool(ticket and not verified),
                  completed=bool(verified and not editor), verified_by=verified, conflicts=conflicts)
    if ticket:
        cycle = return_state.current(conn, ticket.guild_id, target)
        if cycle and cycle.ticket_id == ticket.id:
            player["return_cycle"] = cycle.cycle
    if staff_rows:
        player["staff_profiles"] = [row[0] for row in staff_rows]
    if approved and approved.name and any(name and (name.lower(), tag.lower(), region) !=
            (approved.name.lower(), approved.tag.lower(), approved.region) for _, region, name, tag in profiles):
        reasons += ("Approved OP.GG and submitted evidence show different accounts.",)
    return player, profiles, reasons, (ticket.id if ticket else None, revision)


def complete_verified(conn, ticket, actor):
    # Reconcile role-only actions as before, but only a new verification
    # with a matching staff-reviewed save may enter automatic cleanup.
    before = snapshot(conn, ticket.owner_id, ticket, editor=True)
    mark_verified(conn, ticket, actor)
    if before[0]["verified_by"]:
        return
    row = conn.execute("""SELECT review_key FROM ticket_ratings WHERE ticket_id=%s
        AND revision=%s""", (ticket.id, before[3][1])).fetchone()
    if row != (fingerprint(before),) or before[0]["conflicts"]:
        ticket_event(conn, ticket, "auto-unconfirmed", "Automatic closure blocked",
                     {"Check": "Confirm the current ratings and account review."}, notify=True)
        return
    after = snapshot(conn, ticket.owner_id, ticket, editor=True)
    schedule(conn, ticket, actor, after[0], fingerprint(after))


def save_ratings(conn, context, ticket, actor, guild, source, proposal, ratings, review, verify, *, override=False):
    before = context[0]
    target = before["discord_id"]
    total = validate_review(context, target, proposal, ratings, review)
    missing = missing_evidence(context)
    if verify:
        validate_verification(context, override)
    key = uuid4().hex
    conn.execute("""UPDATE players SET top_rating=%s, jungle_rating=%s, mid_rating=%s,
        adc_rating=%s, support_rating=%s, rating=%s WHERE discord_id=%s""",
        (*(ratings[r] for r in ROLES), total, target))
    automatic = {lane.role: lane.rating for lane in proposal.lanes}
    details = {**self_mgmt.audit(actor, target), "Player": f"<@{target}> ({target})", "Staff": f"<@{actor}>", "Source": source,
               "Ticket": str(ticket.id) if ticket else "None", "Peak": proposal.peak_rank or "Manual",
               "Ratings": changes(before["role_ratings"], ratings),
               "Overall": f"{before['rating']} → {total}",
               "Adjusted": ", ".join(r for r in ROLES if ratings[r] != automatic.get(r)) or "None",
               "Review": review or "Standard", "OP.GG Evidence": "Missing" if missing else "Available",
               "Verification": "Pending" if verify else "Unchanged"}
    after = (dict(before, role_ratings=ratings, rating=total), *context[1:])
    payload = dict(expected=fingerprint(after), details=details, verify=verify, total=total,
                   ratings=ratings, peak=proposal.peak_rank, source=source, override=bool(verify and missing))
    conn.execute("""INSERT INTO pending_rating_sync (discord_id, guild_id, operation, payload)
        VALUES (%s,%s,%s,%s)""", (target, guild, key, json.dumps(payload)))
    record_event(conn, key + ":saved", guild, "Manual ratings saved without OP.GG" if missing and not verify else "Ratings saved · Discord sync pending", details)
    return key, payload


class RatingApplication:
    error_message = staticmethod(TicketService.error_message)

    def __init__(self, guild_id, target, tickets, staff_check, sync_rank, assign, refresh, *, editor=False, approve_check=None):
        self.guild_id = guild_id
        self.target = target
        self.tickets = tickets if tickets and tickets.config.guild_id == guild_id else None
        self.staff_check = staff_check
        self.sync_rank = sync_rank
        self.assign = assign
        self.refresh = refresh
        self.editor = editor
        self.approve_check = approve_check or staff_check
        self.source = "!edit" if editor else "Native ticket"

    def active(self):
        if self.tickets:
            active = self.tickets.store.active(self.guild_id, self.target)
            return active[0] if active else None

    async def authorize(self, interaction, ticket):
        guild = interaction.guild
        if not guild or guild.id != self.guild_id:
            raise TicketError("Open this action in the correct server.")
        if not self.editor:
            if not self.tickets or not ticket or interaction.channel_id != ticket.channel_id:
                raise TicketError("Open this action from the current ticket.")
            await self.tickets.channel(guild, ticket.channel_id, discord.TextChannel)
        if ticket and (ticket.owner_id != self.target or ticket.guild_id != self.guild_id or ticket.status != "open"):
            raise TicketError("This ticket is no longer open for the selected player.")
        if await asyncio.to_thread(self.active) != ticket:
            raise TicketError("The ticket changed. Reopen Set Peak Rank.")
        member = await guild.fetch_member(self.target)
        actor = await guild.fetch_member(interaction.user.id)
        if (actor.id != interaction.user.id or member.id != self.target
                or member.bot or not self_mgmt.allowed(guild, actor, self.target, self.staff_check)):
            raise TicketError("Check staff permissions and the target member.")
        await asyncio.to_thread(reconcile_member, guild.id, member)
        return member

    def read(self, conn, ticket):
        context = snapshot(conn, self.target, ticket, editor=self.editor)
        pending = conn.execute("""SELECT operation, payload, guild_id FROM pending_rating_sync
            WHERE discord_id = %s FOR UPDATE""", (self.target,)).fetchone()
        if pending:
            key, raw, guild = pending
            payload = json.loads(raw)
            if guild != self.guild_id:
                raise TicketError("A role sync is pending in another server.")
            matches = payload["expected"] == fingerprint(context)
            context[0]["pending"] = key
            context[0]["retry"] = matches
            context[0]["pending_verify"] = payload["verify"]
        return context

    async def peak_context(self, interaction, ticket):
        await self.authorize(interaction, ticket)
        context = await asyncio.to_thread(transaction, self.read, ticket)
        if context[0]["completed"] and not context[0].get("retry"):
            raise TicketError("This ticket is already verified.")
        return context

    async def submit_opgg(self, interaction, ticket, expected, url):
        profile = evidence_profile(url)
        actor = interaction.user.id
        with TicketStore().guard(self.guild_id):
            await self.authorize(interaction, ticket)
            with connect() as conn:
                current = self.read(conn, ticket)
                if current != expected or current[0].get("completed"):
                    raise TicketError("The player or ticket changed. Open a fresh preview.")
                if account_conflict(conn, self.target, profile.name, profile.tag):
                    raise TicketError("This Riot ID is already associated with another player.")
                if ticket:
                    inserted = conn.execute("""INSERT INTO ticket_profiles
                        (ticket_id, identity, original_url, profile_url, region, game_name, tag_line, message_id, submitted_at)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,CURRENT_TIMESTAMP) ON CONFLICT DO NOTHING""",
                        (ticket.id, profile.identity, profile.original, profile.url, profile.region, profile.name,
                         profile.tag, interaction.id)).rowcount
                    if not inserted and actor != self.target:
                        # Staff can explicitly reconfirm a pre-cutoff duplicate in the current return.
                        inserted = conn.execute("""UPDATE ticket_profiles SET message_id=%s,
                            submitted_at=CURRENT_TIMESTAMP WHERE ticket_id=%s AND identity=%s AND profile_url=%s
                            AND EXISTS (SELECT 1 FROM opgg_retired_members m JOIN pcl_return_reviews r
                                ON r.guild_id=m.guild_id AND r.discord_id=m.discord_id
                                WHERE m.guild_id=%s AND m.discord_id=%s AND NOT m.completed
                                AND r.current_cycle AND r.ticket_id=%s AND r.status IN ('pending','syncing','hold')
                                AND ticket_profiles.submitted_at < m.created_at)""",
                            (interaction.id, ticket.id, profile.identity, profile.url,
                             self.guild_id, self.target, ticket.id)).rowcount
                        if inserted:
                            ticket_event(conn, ticket, f"reconfirm-staff:{interaction.id}",
                                         "Staff reconfirmed return OP.GG", {"Staff": f"<@{actor}>"})
                    if inserted:
                        ensure_intake(conn, ticket.id)
                        conn.execute("UPDATE ticket_intake SET revision=revision+1 WHERE ticket_id=%s", (ticket.id,))
                        if any(row[2] for row in current[1]):
                            add_review(conn, ticket, "Multiple distinct accounts")
                else:
                    inserted = True
                if inserted:
                    added = conn.execute("""INSERT INTO staff_opgg_evidence
                        (player_id,ticket_scope,identity,original_url,profile_url,region,game_name,tag_line,submitted_by)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                        (self.target, ticket.id if ticket else 0, profile.identity, profile.original,
                         profile.url, profile.region, profile.name, profile.tag, actor)).rowcount
                    if added:
                        details = {**self_mgmt.audit(actor, self.target), "Player": f"<@{self.target}>", "Staff": f"<@{actor}>",
                                   "Source": self.source, "Profile": profile.url}
                        if ticket:
                            ticket_event(conn, ticket, f"staff-profile:{profile.identity}", "OP.GG submitted by staff", details)
                        else:
                            record_event(conn, f"staff-profile:{self.target}:{profile.identity}", self.guild_id,
                                         "OP.GG submitted by staff", details)
            if ticket:
                try:
                    await self.tickets.refresh(interaction.guild, await self.tickets.channel(
                        interaction.guild, ticket.channel_id, discord.TextChannel), ticket)
                except (discord.HTTPException, psycopg.Error, TicketError) as exc:
                    logging.warning("OP.GG checklist refresh pending (%s)", type(exc).__name__)
            with connect() as conn:
                return self.read(conn, ticket)

    async def approve_opgg(self, interaction, ticket, expected, url):
        profile = evidence_profile(url)
        with TicketStore().guard(self.guild_id):
            await self.authorize(interaction, ticket)
            actor = await interaction.guild.fetch_member(interaction.user.id)
            if actor.id != interaction.user.id or not self_mgmt.allowed(interaction.guild, actor, self.target, self.approve_check):
                raise TicketError("Only staff with public profile approval access can publish this profile.")
            with connect() as conn:
                if self.read(conn, ticket) != expected:
                    raise TicketError("The player or ticket changed. Open a fresh preview.")
                if not any(row[0] == profile.url for row in expected[1]):
                    raise TicketError("Submit this profile as evidence before approving it for public use.")
                try:
                    approve_profile(self.target, interaction.user.id, profile.url, expected[0]["approved"],
                                    guild_id=self.guild_id, conn=conn, proof=self_mgmt.grant(interaction.guild, actor),
                                    ticket_id=ticket.id if ticket else None)
                except ProfileLinkError as exc:
                    raise TicketError(str(exc)) from exc
            with connect() as conn:
                return self.read(conn, ticket)

    def ready_to_verify(self, conn, ticket, context=None):
        """The card may finish a reviewed save, never initiate or bypass a review."""
        context = context or self.read(conn, ticket)
        player = context[0]
        if (player["verified_by"] or player.get("pending") or player["conflicts"]
                or missing_evidence(context) or return_state.blocked(conn, self.guild_id, self.target)):
            return False
        row = conn.execute("""SELECT review_key, ratings FROM ticket_ratings
            WHERE ticket_id=%s AND revision=%s""", (ticket.id, context[3][1])).fetchone()
        return bool(row and row[0] == fingerprint(context) and json.loads(row[1]) == player["role_ratings"])

    async def verify_only(self, interaction, *, expected_ticket=None):
        """Keep the standalone editor action, including recovery when the role exists."""
        actor = interaction.user.id
        with TicketStore().guard(self.guild_id):
            ticket = self.active()
            if expected_ticket is not None:
                if self.editor or ticket != expected_ticket or ticket.claimed_by not in (None, actor):
                    raise TicketError("Check the current ticket and its assigned staff member.")
            member = await self.authorize(interaction, ticket)
            with connect() as conn:
                context = self.read(conn, ticket)
                if expected_ticket is not None and not self.ready_to_verify(conn, ticket, context):
                    raise TicketError("Verification unavailable. Check the current review in Set Peak Rank.")
                player, profiles, reasons, _ = context
                if player.get("pending"):
                    raise TicketError("Finish the pending sync in Set Peak Rank first.")
                if ticket and not player["verified_by"]:
                    reviewed = conn.execute("""SELECT review_key FROM ticket_ratings
                        WHERE ticket_id=%s""", (ticket.id,)).fetchone()
                    # Associations can change independently of the intake revision.
                    needs_review = reviewed is not None or reasons or len(profiles) > 1
                    if missing_evidence(context):
                        raise TicketError("Use Set Peak Rank to confirm manual verification without OP.GG.")
                    if needs_review and reviewed != (fingerprint(context),):
                        raise TicketError("Complete account and manual review in Set Peak Rank first.")
                if return_state.blocked(conn, self.guild_id, self.target):
                    raise TicketError("Use Review Return in the active signup ticket.")
            assigned = await self.assign(member, actor)
            # Reconcile an unrecorded ticket after a partial failure, but don't
            # emit another completion when the role and ticket already agree.
            if not assigned and (not ticket or player["verified_by"]):
                return
            with connect() as conn:
                if self.read(conn, ticket) != context:
                    raise TicketError("Role assigned but data changed. Recheck the ticket before confirming.")
                if ticket:
                    complete_verified(conn, ticket, actor)
                key = f"ticket:{ticket.id}:verified" if ticket else uuid4().hex
                record_event(conn, key, self.guild_id, "Verification completed",
                             {**self_mgmt.audit(actor, self.target), "Player": f"<@{self.target}> ({self.target})", "Staff": f"<@{actor}>",
                              "Source": self.source, "Ticket": str(ticket.id) if ticket else "None"})
        if ticket:
            await self.tickets.signup_saved(self.target)

    def prepare(self, conn, ticket, actor, expected, proposal, ratings, review, verify, override):
        context = self.read(conn, ticket)
        cycle = return_state.current(conn, self.guild_id, self.target, lock=True)
        if cycle and cycle.status != "approved" and (
                not ticket or cycle.ticket_id != ticket.id or cycle.status in ("away", "declined")):
            raise TicketError("Open the current return ticket first.")
        if verify and cycle and cycle.status != "approved":
            raise TicketError("Use Apply Ratings alone, then Review Return to verify.")
        if context != expected:
            raise TicketError("Registration, evidence or ratings changed. Reopen Set Peak Rank.")
        player = context[0]
        if player.get("retry"):
            key = player["pending"]
            payload = json.loads(conn.execute(
                "SELECT payload FROM pending_rating_sync WHERE operation=%s", (key,)).fetchone()[0])
            if verify != payload["verify"] or proposal is not None:
                raise TicketError("Retry the pending role sync first.")
        else:
            if player.get("pending"):
                record_event(conn, player["pending"] + ":superseded", self.guild_id,
                             "Pending rating sync superseded after data change",
                             {**self_mgmt.audit(actor, self.target), "Player": f"<@{self.target}>", "Staff": f"<@{actor}>"})
                conn.execute("DELETE FROM pending_rating_sync WHERE operation=%s", (player["pending"],))
                for field in ("pending", "retry", "pending_verify"):
                    player.pop(field)
            key, payload = save_ratings(conn, context, ticket, actor, self.guild_id, self.source,
                                        proposal, ratings, review, verify, override=override)
        return key, payload

    async def apply(self, interaction, ticket, expected, proposal, ratings, review, verify, *, override=False):
        actor = interaction.user.id
        async with rating_guard(self.guild_id):
            member = await self.authorize(interaction, ticket)
            key, payload = await asyncio.to_thread(
                transaction, self.prepare, ticket, actor, expected, proposal, ratings, review, verify, override)
            stage = "Rank role synchronization"
            try:
                if not await self.sync_rank(member, payload["total"]):
                    raise TicketError("Check the rank role, Manage Roles and bot hierarchy.")
                stage = "Membership and ticket revalidation"
                member = await self.authorize(interaction, ticket)
                if verify:
                    stage = "Rating and evidence revalidation"
                    await asyncio.to_thread(transaction, self.check_saved, ticket, payload)
                    stage = "Verified role assignment"
                    await self.assign(member, actor)
                stage = "Database confirmation"
                await asyncio.to_thread(transaction, self.finish, ticket, actor, key, payload)
            except (discord.HTTPException, TicketError, psycopg.Error, OSError) as exc:
                logging.warning("Rating sync pending (%s)", type(exc).__name__)
                try:
                    await asyncio.to_thread(transaction, record_event, key + ":failed", self.guild_id,
                                     "Rating sync needs retry",
                                     {**self_mgmt.audit(actor, self.target), "Player": f"<@{self.target}>", "Staff": f"<@{actor}>",
                                      "Source": self.source, "Ticket": payload["details"]["Ticket"],
                                      "Failure": type(exc).__name__, "Stage": stage, "Verification": "Unconfirmed" if verify else "Unchanged"})
                except psycopg.Error:
                    logging.warning("Failure log unavailable. Saved sync checkpoint retained.")
                raise TicketError("Ratings saved. Discord sync or confirmation is pending. Check membership, "
                                  "roles and permissions, then reopen Set Peak Rank to retry.") from exc
        try:
            if ticket:
                await self.tickets.signup_saved(self.target)
            await self.refresh(member)
        except Exception as exc:
            logging.warning("Refresh pending after completed rating sync (%s)", type(exc).__name__)
        return "Ratings saved and Verified confirmed." if verify else "Ratings saved. Verification unchanged."

    def check_saved(self, conn, ticket, payload):
        current = snapshot(conn, self.target, ticket, editor=self.editor)
        if fingerprint(current) != payload["expected"]:
            raise TicketError("Rating or evidence changes require a new review.")

    def finish(self, conn, ticket, actor, key, payload):
        self.check_saved(conn, ticket, payload)
        if ticket:
            ensure_intake(conn, ticket.id)
            conn.execute("""INSERT INTO ticket_ratings (ticket_id, peak, ratings, revision, review_key, manual_override)
                SELECT ticket_id, %s, %s, revision, %s, %s FROM ticket_intake WHERE ticket_id=%s
                ON CONFLICT (ticket_id) DO UPDATE SET peak=excluded.peak,
                ratings=excluded.ratings, revision=excluded.revision, review_key=excluded.review_key,
                manual_override=ticket_ratings.manual_override OR excluded.manual_override""",
                (payload["peak"], json.dumps(payload["ratings"]), payload["expected"], payload.get("override", False), ticket.id))
            if payload["verify"]:
                complete_verified(conn, ticket, actor)
        details = payload["details"]
        details.update(self_mgmt.audit(actor, self.target))
        details["Completed by"] = f"<@{actor}>"
        if payload["verify"]:
            details["Verification"] = "Verified"
        record_event(conn, key + ":complete", self.guild_id,
                     ("Manual Verification Override" if payload.get("override") else "Verification completed")
                     if payload["verify"] else "Rating sync completed", details)
        conn.execute("DELETE FROM pending_rating_sync WHERE operation=%s", (key,))
