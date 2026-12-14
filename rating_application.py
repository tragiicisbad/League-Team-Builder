"""Persist one approved lane set, then resume Discord work independently of the preview."""

from hashlib import sha256
import json
import logging
from uuid import uuid4

import discord
import psycopg

from database import connect
from pcl_ratings import ROLES
from opgg_profiles import parse_profile
from profile_accounts import approved_elsewhere, lock_account_links
from rating_review import changes, validate_review
from ticket_activity import record_event
from ticket_intake import ensure_intake, mark_verified, peak_evidence
from ticketing import TicketError, TicketService, TicketStore


def fingerprint(context):
    # Full player versions still invalidate open previews. After the commit, only
    # registration, ratings, verification and evidence matter for role recovery.
    player, *evidence = context
    relevant = {k: v for k, v in player.items() if k != "version"}
    return sha256(json.dumps([relevant, *evidence], sort_keys=True).encode()).hexdigest()


def snapshot(conn, target, ticket, *, editor):
    """Lock evidence and registration in the same transaction as the conditional write."""
    lock_account_links(conn)
    profiles, reasons, revision = (), (), None
    verified = None
    conflicts = []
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
        for _, _, name, tag in profiles:
            if name and (approved_elsewhere(conn, target, name, tag) or conn.execute(
                    """SELECT 1 FROM riot_accounts WHERE discord_id <> %s
                       AND lower(game_name) = %s AND lower(tag_line) = %s LIMIT 1""",
                    (target, name.lower(), tag.lower())).fetchone()):
                conflicts.append((name, tag))
        if conflicts:
            reasons += ("Resolve the conflicting account association before approval.",)
    row = conn.execute("""SELECT primary_role, secondary_role, avoided_role, rating,
        top_rating, jungle_rating, mid_rating, adc_rating, support_rating, xmin::text
        FROM players WHERE discord_id = %s FOR UPDATE""", (target,)).fetchone()
    if not row:
        raise TicketError("The player must complete signup first.")
    approved = conn.execute("SELECT profile_url FROM approved_opgg_profiles WHERE discord_id = %s",
                            (target,)).fetchone()
    approved = parse_profile(approved[0]) if approved else None
    player = dict(primary_role=row[0], secondary_role=row[1], avoided_role=row[2], rating=row[3],
                  role_ratings=dict(zip(ROLES, row[4:9])), version=row[9], discord_id=target,
                  approved=approved.url if approved and approved.name else None, needs_evidence=bool(ticket and not verified),
                  completed=bool(verified and not editor), verified_by=verified, conflicts=conflicts)
    return player, profiles, reasons, (ticket.id if ticket else None, revision)


def save_ratings(conn, context, ticket, actor, guild, source, proposal, ratings, review, verify):
    before = context[0]
    target = before["discord_id"]
    total = validate_review(context, target, proposal, ratings, review)
    key = uuid4().hex
    conn.execute("""UPDATE players SET top_rating=%s, jungle_rating=%s, mid_rating=%s,
        adc_rating=%s, support_rating=%s, rating=%s WHERE discord_id=%s""",
        (*(ratings[r] for r in ROLES), total, target))
    automatic = {lane.role: lane.rating for lane in proposal.lanes}
    details = {"Player": f"<@{target}> ({target})", "Staff": f"<@{actor}>", "Source": source,
               "Ticket": str(ticket.id) if ticket else "None", "Peak": proposal.peak_rank or "Manual",
               "Ratings": changes(before["role_ratings"], ratings),
               "Overall": f"{before['rating']} → {total}",
               "Adjusted": ", ".join(r for r in ROLES if ratings[r] != automatic.get(r)) or "None",
               "Review": review or "Standard", "Verification": "Pending" if verify else "Unchanged"}
    after = (dict(before, role_ratings=ratings, rating=total), *context[1:])
    payload = dict(expected=fingerprint(after), details=details, verify=verify, total=total,
                   ratings=ratings, peak=proposal.peak_rank, source=source)
    conn.execute("""INSERT INTO pending_rating_sync (discord_id, guild_id, operation, payload)
        VALUES (%s,%s,%s,%s)""", (target, guild, key, json.dumps(payload)))
    record_event(conn, key + ":saved", guild, "Ratings saved · Discord sync pending", details)
    return key, payload


class RatingApplication:
    error_message = staticmethod(TicketService.error_message)

    def __init__(self, guild_id, target, tickets, staff_check, sync_rank, assign, refresh, *, editor=False):
        self.guild_id = guild_id
        self.target = target
        self.tickets = tickets if tickets and tickets.config.guild_id == guild_id else None
        self.staff_check = staff_check
        self.sync_rank = sync_rank
        self.assign = assign
        self.refresh = refresh
        self.editor = editor
        self.source = "!edit" if editor else "Native ticket"

    def active(self):
        if self.tickets:
            active = self.tickets.store.active(self.guild_id, self.target)
            return active[0] if active else None

    async def authorize(self, interaction, ticket):
        guild = interaction.guild
        if not guild or guild.id != self.guild_id or interaction.user.id == self.target:
            raise TicketError("Only another authorized staff member can perform this action.")
        if not self.editor:
            if not self.tickets or not ticket or interaction.channel_id != ticket.channel_id:
                raise TicketError("Open this action from the current ticket.")
            await self.tickets.channel(guild, ticket.channel_id, discord.TextChannel)
        if ticket and (ticket.owner_id != self.target or ticket.guild_id != self.guild_id or ticket.status != "open"):
            raise TicketError("This ticket is no longer open for the selected player.")
        if self.active() != ticket:
            raise TicketError("The ticket changed. Reopen Set Peak Rank.")
        member = await guild.fetch_member(self.target)
        actor = await guild.fetch_member(interaction.user.id)
        if (actor.id != interaction.user.id or member.id != self.target
                or member.bot or not self.staff_check(actor)):
            raise TicketError("Check staff permissions and the target member.")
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
        with connect() as conn:
            context = self.read(conn, ticket)
        if context[0]["completed"] and not context[0].get("retry"):
            raise TicketError("This ticket is already verified.")
        return context

    async def verify_only(self, interaction):
        """Keep the standalone editor action, including recovery when the role exists."""
        actor = interaction.user.id
        with TicketStore().guard(self.guild_id):
            ticket = self.active()
            member = await self.authorize(interaction, ticket)
            with connect() as conn:
                context = self.read(conn, ticket)
                player, profiles, reasons, _ = context
                if player.get("pending"):
                    raise TicketError("Finish the pending sync in Set Peak Rank first.")
                if ticket and not player["verified_by"]:
                    reviewed = conn.execute("""SELECT review_key FROM ticket_ratings
                        WHERE ticket_id=%s""", (ticket.id,)).fetchone()
                    # Associations can change independently of the intake revision.
                    needs_review = reviewed is not None or reasons or len(profiles) > 1
                    if not any(row[2] for row in profiles) or (needs_review and reviewed != (fingerprint(context),)):
                        raise TicketError("Complete evidence and manual review in Set Peak Rank first.")
            assigned = await self.assign(member, actor)
            # Reconcile an unrecorded ticket after a partial failure, but don't
            # emit another completion when the role and ticket already agree.
            if not assigned and (not ticket or player["verified_by"]):
                return
            with connect() as conn:
                if self.read(conn, ticket) != context:
                    raise TicketError("Role assigned but data changed. Recheck the ticket before confirming.")
                if ticket:
                    mark_verified(conn, ticket, actor)
                key = f"ticket:{ticket.id}:verified" if ticket else uuid4().hex
                record_event(conn, key, self.guild_id, "Verification completed",
                             {"Player": f"<@{self.target}> ({self.target})", "Staff": f"<@{actor}>",
                              "Source": "!edit", "Ticket": str(ticket.id) if ticket else "None"})
        if ticket:
            await self.tickets.signup_saved(self.target)

    async def apply(self, interaction, ticket, expected, proposal, ratings, review, verify):
        actor = interaction.user.id
        with TicketStore().guard(self.guild_id):
            member = await self.authorize(interaction, ticket)
            with connect() as conn:
                context = self.read(conn, ticket)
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
                                     {"Player": f"<@{self.target}>", "Staff": f"<@{actor}>"})
                        conn.execute("DELETE FROM pending_rating_sync WHERE operation=%s", (player["pending"],))
                        for field in ("pending", "retry", "pending_verify"):
                            player.pop(field)
                    key, payload = save_ratings(conn, context, ticket, actor, self.guild_id, self.source,
                                                proposal, ratings, review, verify)
            try:
                if not await self.sync_rank(member, payload["total"]):
                    raise TicketError("Check the rank role, Manage Roles and bot hierarchy.")
                member = await self.authorize(interaction, ticket)
                if verify:
                    with connect() as conn:
                        self.check_saved(conn, ticket, payload)
                    await self.assign(member, actor)
                with connect() as conn:
                    self.finish(conn, ticket, actor, key, payload)
            except (discord.HTTPException, TicketError, psycopg.Error) as exc:
                logging.warning("Rating sync pending (%s)", type(exc).__name__)
                try:
                    with connect() as conn:
                        record_event(conn, key + ":failed", self.guild_id, "Rating sync needs retry",
                                     {"Player": f"<@{self.target}>", "Staff": f"<@{actor}>",
                                      "Source": self.source, "Ticket": payload["details"]["Ticket"],
                                      "Failure": type(exc).__name__, "Verification": "Unconfirmed" if verify else "Unchanged"})
                except psycopg.Error:
                    logging.warning("Failure log unavailable. Saved sync checkpoint retained.")
                raise TicketError("Ratings saved. Discord sync or confirmation is pending. Check membership, "
                                  "roles and permissions, then reopen Set Peak Rank to retry.") from exc
        try:
            if ticket:
                await self.tickets.signup_saved(self.target)
            await self.refresh(member)
        except (discord.HTTPException, psycopg.Error) as exc:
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
            conn.execute("""INSERT INTO ticket_ratings (ticket_id, peak, ratings, revision, review_key)
                SELECT ticket_id, %s, %s, revision, %s FROM ticket_intake WHERE ticket_id=%s
                ON CONFLICT (ticket_id) DO UPDATE SET peak=excluded.peak,
                ratings=excluded.ratings, revision=excluded.revision, review_key=excluded.review_key""",
                (payload["peak"], json.dumps(payload["ratings"]), payload["expected"], ticket.id))
            if payload["verify"]:
                mark_verified(conn, ticket, actor)
        details = payload["details"]
        details["Completed by"] = f"<@{actor}>"
        if payload["verify"]:
            details["Verification"] = "Verified"
        record_event(conn, key + ":complete", self.guild_id,
                     "Verification completed" if payload["verify"] else "Rating sync completed", details)
        conn.execute("DELETE FROM pending_rating_sync WHERE operation=%s", (key,))
