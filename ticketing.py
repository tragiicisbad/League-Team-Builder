"""Native signup tickets backed by durable PostgreSQL state."""

import pcl_ui
import asyncio
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
import io
import json
import logging
import os
import re
from secrets import token_hex
from typing import NamedTuple

import discord
import self_management as self_mgmt
import psycopg

import return_state
import ticket_completion as completion
import ticket_reminders as reminders
from ticket_completion import TicketError
from database import connect, get_player, membership_guild_id
from membership import is_present, reconcile_member
from pcl_ratings import DIVISIONS, MASTER_TIERS, STANDARD_TIERS, calculate_peak_proposal
from pcl_ratings import PeakProposal, ROLES
from profile_accounts import approved_profile_url
from opgg_profiles import league_of_graphs_url, parse_profile
from ranked_history import simulated_history
from rating_review import changes, checklist, label as rating_label, overall, missing_evidence, requires_review, validate_review
from ticket_activity import restrict_staff_channel, setup_activity
from ticket_intake import (add_review, ensure_intake, intake_display, mark_source, mark_verified, peak_evidence, save_submission,
                           setup_intake, ticket_event)


logger = logging.getLogger(__name__)
NO_MENTIONS = discord.AllowedMentions.none()
PANEL_MARKER = "PCL signup ticket panel"


async def channels_with_marker(guild, marker):
    """Find all matching text channels, including announcements, before creating one."""
    try:
        channels = await guild.fetch_channels()
    except discord.InvalidData:
        # discord.py 2.7.1 rejects the entire list for an unknown type.
        # Use its HTTP client for a fresh inventory, then resolve only matches.
        rows = await guild._state.http.get_all_guild_channels(guild.id)
        channels = [
            await guild.fetch_channel(int(row["id"]))
            for row in rows
            if row["type"] in (discord.ChannelType.text.value, discord.ChannelType.news.value)
            and row.get("topic") == marker
        ]
    return [channel for channel in channels
            if isinstance(channel, discord.TextChannel) and channel.topic == marker]


@dataclass(frozen=True)
class TicketConfig:
    guild_id: int
    panel_id: int
    category_id: int
    archive_id: int
    support_ids: frozenset[int]

    @classmethod
    def from_env(cls):
        if os.getenv("NATIVE_TICKETS_ENABLED", "false").lower() != "true":
            return None
        try:
            guild, panel, category, archive = (
                int(os.environ[f"NATIVE_TICKETS_{key}_ID"])
                for key in ("GUILD", "PANEL_CHANNEL", "CATEGORY", "ARCHIVE_CHANNEL")
            )
            roles = frozenset(int(role) for role in os.environ["NATIVE_TICKETS_SUPPORT_ROLE_IDS"].split(","))
        except (KeyError, ValueError) as exc:
            raise TicketError("Native Tickets requires valid guild, panel, category, archive and support role IDs.") from exc
        if min(guild, panel, category, archive, *roles) <= 0 or panel == archive or guild in roles:
            raise TicketError("Native Tickets requires distinct panel and archive channels and explicit support roles.")
        if membership_guild_id() != guild:
            raise TicketError("The configured ticket and membership guilds must match.")
        return cls(guild, panel, category, archive, roles)


@dataclass(frozen=True)
class Ticket:
    id: int
    guild_id: int
    owner_id: int
    status: str
    channel_id: int | None
    welcome_id: int | None
    claimed_by: int | None
    closed_by: int | None
    created_at: datetime
    close_requested_at: datetime | None
    closed_at: datetime | None
    archive_message_id: int | None

    @property
    def marker(self):
        return f"PCL signup ticket #{self.id}"


class CloseCleanup(NamedTuple):
    channel_id: int
    archive_id: int
    part_ids: str | None
    status: str


class ArchivePart(NamedTuple):
    message_id: int
    attachment_id: int | None
    size: int | None


class ArchiveProofError(TicketError):
    """Only fixed, staff-safe diagnostic text goes in the activity log."""


def archive_references(ticket, archive_id, receipt, job):
    """Never infer a complete transcript from the first upload alone."""
    try:
        ids = json.loads(job.part_ids) if job else None
        if job and (type(ids) is not list or any(type(i) is not int or i <= 0 for i in ids)):
            raise ValueError
        if receipt is None:
            # Older staff jobs kept all message IDs. Departures kept only the first.
            if not job:
                raise ArchiveProofError("No complete archive record for this older ticket.")
            parts = [ArchivePart(i, None, None) for i in ids]
        else:
            channel_id, destination, count, raw = receipt
            rows = json.loads(raw)
            if (channel_id != ticket.channel_id or destination != archive_id
                    or type(rows) is not list or len(rows) != count):
                raise ValueError
            parts = []
            for row in rows:
                if type(row) is not list or len(row) != 3 or any(type(i) is not int or i <= 0 for i in row):
                    raise ValueError
                parts.append(ArchivePart(*row))
            if len({p.attachment_id for p in parts}) != count:
                raise ValueError
            if job and ids != [p.message_id for p in parts]:
                raise ValueError
        if (not parts or parts[0].message_id != ticket.archive_message_id
                or len({p.message_id for p in parts}) != len(parts)):
            raise ValueError
        return parts
    except (TypeError, ValueError, RecursionError) as exc:
        raise ArchiveProofError("The saved archive record is incomplete or does not match this ticket.") from exc


class TicketStore:
    columns = ("id, guild_id, owner_id, status, channel_id, welcome_id, claimed_by, closed_by, "
               "created_at, close_requested_at, closed_at, archive_message_id")

    def setup(self):
        with connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS native_ticket_panels (
                    guild_id BIGINT NOT NULL, kind TEXT NOT NULL, message_id BIGINT NOT NULL,
                    PRIMARY KEY (guild_id, kind)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS native_tickets (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                    guild_id BIGINT NOT NULL, owner_id BIGINT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'signup',
                    status TEXT NOT NULL DEFAULT 'creating'
                        CHECK (status IN ('creating', 'open', 'closing', 'closed', 'missing')),
                    channel_id BIGINT UNIQUE, welcome_id BIGINT UNIQUE,
                    claimed_by BIGINT, closed_by BIGINT, archive_message_id BIGINT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    close_requested_at TIMESTAMPTZ, closed_at TIMESTAMPTZ
                )
            """)
            conn.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS native_tickets_one_active
                ON native_tickets (guild_id, owner_id, kind)
                WHERE status IN ('creating', 'open', 'closing')
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS native_ticket_transcript_parts (
                    ticket_id BIGINT REFERENCES native_tickets(id), part INTEGER,
                    contents BYTEA NOT NULL, PRIMARY KEY (ticket_id, part)
                )
            """)
            conn.execute("""CREATE TABLE IF NOT EXISTS native_ticket_archive_receipts (
                ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id),
                channel_id BIGINT NOT NULL, archive_id BIGINT NOT NULL,
                part_count INTEGER NOT NULL CHECK (part_count > 0), parts TEXT NOT NULL
            )""")
            setup_activity(conn)
            setup_intake(conn)
            return_state.setup(conn)
            completion.setup(conn)
            reminders.setup(conn)
            conn.execute("""CREATE TABLE IF NOT EXISTS native_ticket_management (
                ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id),
                last_action BIGINT NOT NULL, moderator BIGINT NOT NULL,
                channel_id BIGINT NOT NULL, old_name TEXT, requested_name TEXT
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS native_ticket_departures (
                ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id), status TEXT NOT NULL,
                requested_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, deleted_at TIMESTAMPTZ
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS native_ticket_channel_tokens (
                ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id), token TEXT NOT NULL UNIQUE
            )""")

            # Only new staff confirmations opt into deletion. Never backfill closed tickets.
            conn.execute("""CREATE TABLE IF NOT EXISTS native_ticket_close_cleanup (
                ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id),
                channel_id BIGINT NOT NULL, archive_id BIGINT NOT NULL, part_ids TEXT,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'deleting', 'deleted', 'missing')),
                finished_at TIMESTAMPTZ
            )""")

            conn.execute("""CREATE TABLE IF NOT EXISTS native_ticket_self_closures (
                ticket_id BIGINT PRIMARY KEY REFERENCES native_ticket_close_cleanup(ticket_id),
                guild_id BIGINT NOT NULL, actor_id BIGINT NOT NULL,
                channel_id BIGINT NOT NULL, archive_id BIGINT NOT NULL,
                confirmed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""")

    @contextmanager
    def guard(self, guild_id):
        # The independent transaction keeps the lock across Discord calls but
        # lets each progress checkpoint commit before the next external action.
        with connect() as conn:
            if not conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (-guild_id,)).fetchone()[0]:
                raise TicketError("A ticket operation is in progress. Please try again shortly.")
            yield

    def panel(self, guild_id):
        with connect() as conn:
            row = conn.execute("SELECT message_id FROM native_ticket_panels WHERE guild_id = %s AND kind = 'signup'",
                               (guild_id,)).fetchone()
            return row[0] if row else None

    def save_panel(self, guild_id, message_id):
        with connect() as conn:
            conn.execute("""INSERT INTO native_ticket_panels VALUES (%s, 'signup', %s)
                            ON CONFLICT (guild_id, kind) DO UPDATE SET message_id = EXCLUDED.message_id""",
                         (guild_id, message_id))

    def disable_panel(self, guild_id):
        with connect() as conn:
            conn.execute("DELETE FROM native_ticket_panels WHERE guild_id = %s AND kind = 'signup'", (guild_id,))

    def transcript_parts(self, ticket):
        with connect() as conn:
            return conn.execute("SELECT part, contents FROM native_ticket_transcript_parts WHERE ticket_id = %s ORDER BY part",
                                (ticket.id,)).fetchall()

    def snapshot_transcript(self, ticket, parts):
        with connect() as conn, conn.cursor() as cursor:
            cursor.executemany("INSERT INTO native_ticket_transcript_parts VALUES (%s, %s, %s)",
                               [(ticket.id, number, data) for number, data in parts])

    def begin_close(self, ticket, actor_id, archive_id, *, automatic=None, reason=None, inactive=None, proof=None):
        if actor_id == ticket.owner_id and not self_mgmt.authorized(proof, ticket.guild_id, actor_id):
            raise TicketError("Administrator self-closure authorization required.")
        with connect() as conn:
            if not automatic and not inactive:
                review = return_state.current(conn, ticket.guild_id, ticket.owner_id, lock=True)
                if review and review.status in ("pending", "syncing"):
                    raise TicketError("Return review unfinished. Use Approve or Deny on the ticket first. "
                                      "Use Review Return for a deliberate hold. Closing does not approve a return.")
            if inactive:
                reminders.commit_due(conn, ticket, inactive)
            else:
                reminders.stop(conn, ticket, "Closure committed")
            if automatic:
                completion.commit_due(conn, ticket, automatic)
            elif not inactive:
                completion.supersede(conn, ticket, "Staff confirmed closure", actor_id)
                ticket_event(conn, ticket, "staff-close", "Staff confirmed closure",
                             {"Moderator": f"<@{actor_id}>", "Reason": reason or "No reason provided",
                              "Previous": "Open", "Updated": "Closing"})
            row = conn.execute(f"""UPDATE native_tickets SET status='closing', closed_by=%s,
                close_requested_at=CURRENT_TIMESTAMP WHERE id=%s AND guild_id=%s AND channel_id=%s
                AND welcome_id=%s AND owner_id=%s AND status='open' RETURNING {self.columns}""",
                (actor_id, ticket.id, ticket.guild_id, ticket.channel_id, ticket.welcome_id, ticket.owner_id)).fetchone()
            if not row:
                raise TicketError("This close confirmation is no longer active.")
            conn.execute("""INSERT INTO native_ticket_close_cleanup (ticket_id, channel_id, archive_id)
                VALUES (%s, %s, %s)""", (ticket.id, ticket.channel_id, archive_id))
            if actor_id == ticket.owner_id:
                conn.execute("""INSERT INTO native_ticket_self_closures
                    (ticket_id,guild_id,actor_id,channel_id,archive_id) VALUES (%s,%s,%s,%s,%s)""",
                    (ticket.id, ticket.guild_id, actor_id, ticket.channel_id, archive_id))
            return Ticket(*row)

    def committed_self_close(self, ticket, archive_id):
        with connect() as conn:
            return bool(conn.execute("""SELECT 1 FROM native_ticket_self_closures
                WHERE ticket_id=%s AND guild_id=%s AND actor_id=%s AND channel_id=%s AND archive_id=%s""",
                (ticket.id, ticket.guild_id, ticket.owner_id, ticket.channel_id, archive_id)).fetchone())

    def close_job(self, ticket):
        with connect() as conn:
            row = conn.execute("""SELECT channel_id, archive_id, part_ids, status
                FROM native_ticket_close_cleanup WHERE ticket_id=%s""", (ticket.id,)).fetchone()
            return CloseCleanup(*row) if row else None

    def pending_deletions(self, guild_id):
        return self.find("""guild_id=%s AND status='closed' AND EXISTS (
            SELECT 1 FROM native_ticket_close_cleanup c WHERE c.ticket_id=native_tickets.id
            AND c.status IN ('pending','deleting'))""", guild_id)

    def set_close_cleanup(self, ticket, status):
        with connect() as conn:
            updated = conn.execute("""UPDATE native_ticket_close_cleanup SET status=%s,
                finished_at=CASE WHEN %s='deleting' THEN NULL ELSE CURRENT_TIMESTAMP END
                WHERE ticket_id=%s AND channel_id=%s AND status IN ('pending','deleting')
                AND EXISTS (SELECT 1 FROM native_tickets t WHERE t.id=native_ticket_close_cleanup.ticket_id AND t.guild_id=%s
                    AND t.channel_id=%s AND t.closed_by=%s AND t.status=%s)""",
                (status, status, ticket.id, ticket.channel_id, ticket.guild_id,
                 ticket.channel_id, ticket.closed_by, ticket.status))
            if updated.rowcount != 1:
                raise TicketError("Ticket cleanup changed. Deletion stopped.")
            automatic = conn.execute("""UPDATE native_ticket_completion SET state=%s
                WHERE ticket_id=%s AND state='closing' AND %s IN ('deleted','missing')""",
                (status, ticket.id, status)).rowcount
            inactive = conn.execute("""UPDATE native_ticket_waits SET state=%s
                WHERE ticket_id=%s AND state='closing' AND %s IN ('deleted','missing')""",
                (status, ticket.id, status)).rowcount
            if status == "deleted":
                if inactive:
                    ticket_event(conn, ticket, "inactive-closed", "Inactive ticket closed",
                                 {"Actor": "System", "Reason": "No response after two reminders"})
                if automatic:
                    ticket_event(conn, ticket, "auto-complete", "Automatic closure completed",
                                 {"Actor": "System", "Reason": "Verification complete"})
                ticket_event(conn, ticket, "deleted", "Ticket deleted",
                             {"Closed by": f"<@{ticket.closed_by}>",
                              "Reason": "Inactive ticket archived" if inactive else
                              "Verified signup archived" if automatic else "Staff confirmed closure and transcript archived"})
            elif status == "missing":
                if ticket.status != "closed":
                    conn.execute("UPDATE native_tickets SET status='missing' WHERE id=%s", (ticket.id,))
                ticket_event(conn, ticket, "close-missing", "Ticket channel already missing",
                             {"Closed by": f"<@{ticket.closed_by}>",
                              "Transcript": "Archived" if ticket.archive_message_id else "Unavailable"}, notify=True)

    def archive_receipt(self, ticket):
        with connect() as conn:
            return conn.execute("""SELECT channel_id, archive_id, part_count, parts
                FROM native_ticket_archive_receipts WHERE ticket_id=%s""", (ticket.id,)).fetchone()

    def record_archive(self, ticket, archive_id, parts):
        part_ids = [p.message_id for p in parts]
        with connect() as conn:
            row = conn.execute(f"""UPDATE native_tickets SET archive_message_id = %s
                WHERE id = %s AND guild_id = %s AND channel_id = %s AND status='closing'
                AND archive_message_id IS NULL RETURNING {self.columns}""",
                (part_ids[0], ticket.id, ticket.guild_id, ticket.channel_id)).fetchone()
            if not row:
                raise TicketError("The ticket changed during archival. Channel retained.")
            # Keep only attachment metadata after releasing the temporary transcript text.
            conn.execute("""INSERT INTO native_ticket_archive_receipts
                (ticket_id,channel_id,archive_id,part_count,parts) VALUES (%s,%s,%s,%s,%s)""",
                (ticket.id, ticket.channel_id, archive_id, len(parts), json.dumps(parts)))
            conn.execute("UPDATE native_ticket_close_cleanup SET part_ids=%s WHERE ticket_id=%s",
                         (json.dumps(part_ids), ticket.id))
            conn.execute("DELETE FROM native_ticket_transcript_parts WHERE ticket_id = %s", (ticket.id,))
            return Ticket(*row)

    def find(self, where, *params):
        # All predicates are internal SQL constants, with parameterized values.
        with connect() as conn:
            rows = conn.execute(f"SELECT {self.columns} FROM native_tickets WHERE kind = 'signup' AND ({where})",
                                params).fetchall()
            return [Ticket(*row) for row in rows]

    def active(self, guild_id, owner_id=None):
        predicate = "guild_id = %s AND status IN ('creating', 'open', 'closing')"
        return (self.find(predicate, guild_id) if owner_id is None
                else self.find(predicate + " AND owner_id = %s", guild_id, owner_id))

    def reserve(self, guild_id, owner_id):
        with connect() as conn:
            row = conn.execute(f"INSERT INTO native_tickets (guild_id, owner_id) VALUES (%s, %s) RETURNING {self.columns}",
                               (guild_id, owner_id)).fetchone()
            ticket = Ticket(*row)
            conn.execute("INSERT INTO native_ticket_channel_tokens VALUES (%s, %s)", (ticket.id, token_hex(16)))
            return ticket

    def channel_token(self, ticket, *, create=False):
        with connect() as conn:
            if create:
                conn.execute("INSERT INTO native_ticket_channel_tokens VALUES (%s, %s) ON CONFLICT (ticket_id) DO NOTHING",
                             (ticket.id, token_hex(16)))
            row = conn.execute("SELECT token FROM native_ticket_channel_tokens WHERE ticket_id = %s", (ticket.id,)).fetchone()
            return row[0] if row else None

    def update(self, ticket, assignments, *params, event=None):
        with connect() as conn:
            row = conn.execute(f"UPDATE native_tickets SET {assignments} WHERE id = %s RETURNING {self.columns}",
                               (*params, ticket.id)).fetchone()
            updated = Ticket(*row)
            if event:
                ticket_event(conn, updated, *event)
            return updated

    def management_version(self, ticket):
        with connect() as conn:
            row = conn.execute("SELECT last_action FROM native_ticket_management WHERE ticket_id=%s",
                               (ticket.id,)).fetchone()
            return row[0] if row else 0

    def manage(self, ticket, actor, action_id, *, assignee=None, rename=None):
        # Serialize retries across restarts. A pending rename must be reconciled
        # against Discord before another action can replace its checkpoint.
        with connect() as conn:
            changed = conn.execute("""INSERT INTO native_ticket_management
                (ticket_id,last_action,moderator,channel_id,old_name,requested_name)
                VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(ticket_id) DO UPDATE SET
                last_action=excluded.last_action, moderator=excluded.moderator,
                old_name=excluded.old_name, requested_name=excluded.requested_name
                WHERE native_ticket_management.last_action<excluded.last_action
                AND native_ticket_management.channel_id=excluded.channel_id
                AND native_ticket_management.requested_name IS NULL""",
                (ticket.id, action_id, actor, ticket.channel_id, *(rename or (None, None))))
            if not changed.rowcount:
                raise TicketError("The ticket changed or a rename is pending. Reopen staff controls.")
            details = {"Moderator": f"<@{actor}>"}
            if rename:
                details.update({"Previous name": rename[0], "Requested name": rename[1]})
                ticket_event(conn, ticket, f"rename-request:{action_id}", "Ticket rename requested", details)
                return ticket
            row = conn.execute(f"""UPDATE native_tickets SET claimed_by=%s
                WHERE id=%s AND guild_id=%s AND channel_id=%s AND welcome_id=%s AND status='open'
                AND claimed_by IS NOT DISTINCT FROM %s RETURNING {self.columns}""",
                (assignee, ticket.id, ticket.guild_id, ticket.channel_id, ticket.welcome_id, ticket.claimed_by)).fetchone()
            if not row:
                raise TicketError("The assignment changed. Reopen staff controls.")
            updated = Ticket(*row)
            reminders.stop(conn, ticket, "Assignment changed")
            details["Previous assignment"] = f"<@{ticket.claimed_by}>" if ticket.claimed_by else "Unclaimed"
            details["New assignment"] = f"<@{assignee}>" if assignee else "Unclaimed"
            title = "Ticket unclaimed" if not assignee else "Ticket reassigned" if ticket.claimed_by else "Ticket claimed"
            ticket_event(conn, updated, f"assignment:{action_id}", title, details)
            return updated

    def reconcile_rename(self, ticket, channel):
        with connect() as conn:
            pending = conn.execute("""SELECT last_action,moderator,old_name,requested_name
                FROM native_ticket_management WHERE ticket_id=%s AND channel_id=%s
                AND requested_name IS NOT NULL FOR UPDATE""", (ticket.id, channel.id)).fetchone()
            if not pending:
                return
            action, actor, previous, requested = pending
            success = channel.name == requested
            ticket_event(conn, ticket, f"rename-result:{action}",
                         "Ticket renamed" if success else "Ticket rename unconfirmed",
                         {"Moderator": f"<@{actor}>", "Previous name": previous,
                          "Requested name": requested, "Current name": channel.name}, notify=not success)
            conn.execute("UPDATE native_ticket_management SET requested_name=NULL WHERE ticket_id=%s", (ticket.id,))
            return success

    def log(self, ticket, key, title, details, *, notify=False):
        with connect() as conn:
            ticket_event(conn, ticket, key, title, details, notify=notify)

    def departure_state(self, ticket):
        with connect() as conn:
            row = conn.execute("SELECT status FROM native_ticket_departures WHERE ticket_id = %s", (ticket.id,)).fetchone()
            return row[0] if row else None

    def set_departure(self, ticket, state, *, verified_parts=None):
        with connect() as conn:
            conn.execute("""INSERT INTO native_ticket_departures (ticket_id, status, deleted_at)
                VALUES (%s, %s, CASE WHEN %s = 'deleted' THEN CURRENT_TIMESTAMP END)
                ON CONFLICT (ticket_id) DO UPDATE SET status = EXCLUDED.status, deleted_at = EXCLUDED.deleted_at""",
                         (ticket.id, state, state))
            if state == "pending":
                reminders.stop(conn, ticket, "Member departure")
                completion.supersede(conn, ticket, "Member departure")
                ticket_event(conn, ticket, "departure", "Member departure cleanup queued", {"Action": "Automatic"})
            elif state == "deleted":
                details = {"Reason": "Member left the server. Transcript archived."}
                if verified_parts:
                    details["Archive check"] = f"Verified {verified_parts} of {verified_parts} transcript files before deletion."
                ticket_event(conn, ticket, "deleted", "Ticket deleted", details)


def ticket_overwrites(guild, owner, support_roles):
    overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False)}
    access = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    for target in (owner, guild.me, *support_roles):
        overwrites[target] = access
    return overwrites


def welcome_embed(ticket, signed_up, profiles=(), reasons=(), verified=False, result=None, *,
                  staff_profile=False, override=False, approved=False, closure=None, ready=False):
    valid = [profile for profile in profiles if profile[0] and profile[2]]
    links = [profile for profile in profiles if profile[0]]
    peak, ratings = result or (None, None)
    collecting = ticket.status == "open" and not verified
    needs_profile = not (valid or approved)
    title = "PCL | Player Registration"
    intro = f"<@{ticket.owner_id}>"
    if verified:
        title = "✅ Verification Complete"
        if closure and closure.state == "scheduled":
            intro += f" · Automatic closure <t:{int(closure.deadline)}:R>"
        elif closure and closure.state == "cancelled":
            intro += " · Automatic closure cancelled"
    elif collecting:
        if not signed_up and needs_profile:
            intro = f"Welcome {intro}! Complete both steps below to get verified."
        elif signed_up and not needs_profile:
            intro += " · " + ("Staff verification pending" if ready else "Staff review needed in **Set Peak Rank**")
    embed = discord.Embed(title=title, color=pcl_ui.TEAL, description=intro)
    if collecting:
        if not signed_up:
            embed.add_field(name="Register Your Roles", value="Select your preferred roles.", inline=False)
        if needs_profile:
            embed.add_field(name="Link Your Account", inline=False,
                            value="Submit one OP.GG profile for your highest Solo/Duo peak in the past 12 months.")
        embed.add_field(name="\u200b", inline=False, value="⚠️ Misrepresenting your rank may result in moderation action.")
    if override and verified:
        opgg = "✅ Account review complete"
    elif valid:
        opgg = "✅ OP.GG received" + (" — Staff submitted" if staff_profile else "")
    else:
        opgg = "✅ OP.GG evidence — Staff approved" if approved else "⬜ OP.GG received"
    embed.add_field(name="Verification Progress", inline=False, value=(
        f"{'✅' if signed_up else '⬜'} Signup completed\n{opgg}\n"
        + checklist(peak, ratings, verified, override=override)
    ))
    if ratings:
        embed.add_field(name="Assigned Role Ratings", value=changes({}, ratings), inline=False)
    if links:
        first_links = profile_links((valid or links)[:1], compact=True)
        embed.add_field(name="Submitted profile", inline=False,
                        value=first_links if len(first_links) <= 1024 else "Use View Profiles for the submitted account.")
    if len(links) > 1:
        embed.add_field(name="More profiles", value="Use **View Profiles** to see every submission.", inline=False)
    if reasons and not ratings:
        title = "⚠️ Multiple Accounts Detected" if "Multiple distinct accounts" in reasons else "⚠️ Manual Verification Required"
        embed.add_field(name=title, inline=False, value=("Staff review is required. For multiple accounts, staff use the highest "
                        "qualifying Solo/Duo peak across the submissions. Submission alone does not establish smurfing."))
    embed.add_field(name="Assigned staff", value=f"<@{ticket.claimed_by}>" if ticket.claimed_by else "Unclaimed")
    if ticket.status in ("closing", "closed"):
        actor = f"<@{ticket.closed_by}>" if ticket.closed_by else "Member departure"
        embed.add_field(name="Status", value=f"{'Closed' if ticket.status == 'closed' else 'Archival pending'} • {actor}")
    embed.set_footer(text=ticket.marker)
    return embed


def profile_links(profiles, *, compact=False):
    rows = []
    for url, region, name, tag in profiles:
        label = discord.utils.escape_markdown(f"{name}#{tag}" if name else "Unresolved profile")
        graphs = league_of_graphs_url(url)
        links = f"[{label} ({region.upper()}) · View OP.GG]({url})"
        if compact:
            links = f"{label} ({region.upper()}) · [OP.GG]({url})"
        if graphs:
            links += f" · [{'League of Graphs' if compact else 'View League of Graphs'}]({graphs})"
        rows.append(links)
    return "\n".join(rows)


def add_account_links(view, url):
    profile = parse_profile(url) if url else None
    if profile is None:
        return
    view.add_item(discord.ui.Button(label="View OP.GG", url=profile.url))
    graphs = league_of_graphs_url(profile.url)
    if graphs:
        view.add_item(discord.ui.Button(label="View League of Graphs", url=graphs))


def profile_link_chunks(profiles):
    chunk = ""
    for line in profile_links(profiles).splitlines():
        if chunk and len(chunk) + len(line) >= 1600:
            yield chunk
            chunk = ""
        chunk += f"{line}\n"
    if chunk:
        yield chunk


class PanelView(pcl_ui.View):
    def __init__(self, service):
        super().__init__(timeout=None)
        self.service = service

    @discord.ui.button(label="Create Signup Ticket", emoji="🎫", style=discord.ButtonStyle.primary,
                       custom_id="pcl:tickets:signup:create")
    async def create(self, interaction, button):
        await self.service.run_action(interaction, self.service.create)


class ReturnLauncher(pcl_ui.View):
    def __init__(self, service):
        super().__init__(timeout=None)
        self.service = service

    @discord.ui.button(label="Review Return", custom_id="pcl:tickets:return", style=discord.ButtonStyle.primary)
    async def review(self, interaction, button):
        from returning import open_review
        await open_review(self.service, interaction)

    @discord.ui.button(label="Approve", custom_id="pcl:tickets:return:approve", row=1,
                       style=discord.ButtonStyle.success)
    async def approve(self, interaction, button):
        from returning import decide
        await decide(self.service, interaction, "approve")

    @discord.ui.button(label="Deny", custom_id="pcl:tickets:return:deny", row=1,
                       style=discord.ButtonStyle.danger)
    async def deny(self, interaction, button):
        from returning import decide
        await decide(self.service, interaction, "decline")


class LegacyReturnLauncher(pcl_ui.View):
    """Old review-only buttons must never start granting access on a stale pin."""
    def __init__(self, service):
        super().__init__(timeout=None)
        self.service = service

    @discord.ui.button(label="Verify", custom_id="pcl:tickets:return:verify")
    async def verify(self, interaction, button):
        from returning import open_review
        await open_review(self.service, interaction)

    @discord.ui.button(label="Approve Roles", custom_id="pcl:tickets:return:roles")
    async def roles(self, interaction, button):
        from returning import open_review
        await open_review(self.service, interaction)


class OwnerProfileModal(discord.ui.Modal, title="Link Your Account"):
    url = discord.ui.TextInput(label="Highest Solo/Duo peak in the past 12 months",
                               placeholder="https://op.gg/lol/summoners/na/Player-NA1", max_length=500)

    def __init__(self, service, ticket):
        super().__init__(timeout=300)
        self.service = service
        self.ticket = ticket

    async def on_submit(self, interaction):
        await self.service.run_action(interaction, self.service.submit_owner_profile, self.ticket, self.url.value)


class TicketView(pcl_ui.View):
    def __init__(self, service):
        super().__init__(timeout=None)
        self.service = service
        self.field_actions = {"Register Your Roles": self.signup.custom_id,
                              "Link Your Account": self.staff_opgg.custom_id}

    def registration(self, *, signed_up, submitted, approved, rated, verified, collecting, ready):
        # Configure a fresh render only. Persistent dispatch stays independent of any one ticket.
        self.verify.disabled = not ready
        if verified:
            self.verify.label = "Verified"
        self.peak.disabled = verified
        if not collecting or (signed_up and rated):
            self.remove_item(self.signup)
        elif signed_up:
            self.signup.label = "Edit Roles"
            self.field_actions["Verification Progress"] = self.signup.custom_id
        if not collecting or (submitted and rated) or (approved and not submitted):
            self.remove_item(self.staff_opgg)
        elif submitted:
            self.staff_opgg.label = "Update OP.GG"
            self.field_actions["Submitted profile"] = self.staff_opgg.custom_id
        return self

    @discord.ui.button(label="Sign Up", emoji="📝", style=discord.ButtonStyle.primary,
                       custom_id="pcl:tickets:signup:register", row=2)
    async def signup(self, interaction, button):
        try:
            ticket = self.service.current(interaction)
            if not self.service.signup_is_open(interaction, ticket):
                raise TicketError("Only the owner of an open, unverified ticket can sign up here.")
        except (TicketError, psycopg.Error) as exc:
            await interaction.response.send_message(self.service.error_message(exc), ephemeral=True)
            return
        # The persistent ticket control finds its owner from storage on every click.
        await self.service.signup_button(
            ticket.owner_id, can_continue=lambda: self.service.signup_is_open(interaction)
        ).callback(interaction)

    @discord.ui.button(label="Claim", emoji="🙌", style=discord.ButtonStyle.secondary,
                       custom_id="pcl:tickets:signup:claim", row=0)
    async def claim(self, interaction, button):
        await self.service.run_action(interaction, self.service.claim)

    @discord.ui.button(label="Close", emoji="🔒", style=discord.ButtonStyle.danger,
                       custom_id="pcl:tickets:signup:close", row=0)
    async def close(self, interaction, button):
        await self.service.run_action(interaction, self.service.confirm_close)

    @discord.ui.button(label="Manage Ticket", custom_id="pcl:tickets:signup:manage", row=1)
    async def manage(self, interaction, button):
        await self.service.run_action(interaction, self.service.open_management)

    @discord.ui.button(label="View Profiles", style=discord.ButtonStyle.secondary,
                       custom_id="pcl:tickets:signup:profiles", row=0)
    async def profiles(self, interaction, button):
        await self.service.run_action(interaction, self.service.view_profiles)

    @discord.ui.button(label="Set Peak Rank", emoji="📊", style=discord.ButtonStyle.secondary,
                       custom_id="pcl:tickets:signup:peak", row=0)
    async def peak(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            ticket = self.service.current(interaction)
            service = self.service.rating_factory(ticket) if self.service.rating_factory else self.service
            context = await service.peak_context(interaction, ticket)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            await interaction.followup.send(self.service.error_message(exc), ephemeral=True)
            return
        await open_peak_rating(interaction, service, ticket, context)

    @discord.ui.button(label="Verify", emoji="✅", style=discord.ButtonStyle.success,
                       custom_id="pcl:tickets:signup:verify", row=1)
    async def verify(self, interaction, button):
        await self.service.run_action(interaction, self.service.verify_ticket)

    @discord.ui.button(label="Submit OP.GG", emoji="🔗", style=discord.ButtonStyle.secondary,
                       custom_id="pcl:tickets:signup:staff-opgg", row=2)
    async def staff_opgg(self, interaction, button):
        try:
            ticket = self.service.current(interaction)
            if ticket.owner_id == interaction.user.id:
                if not self.service.signup_is_open(interaction, ticket):
                    raise TicketError("This ticket is no longer accepting submissions.")
                await interaction.response.send_modal(OwnerProfileModal(self.service, ticket))
                return
            if not self.service.rating_factory:
                raise TicketError("Staff evidence is unavailable.")
            service = self.service.rating_factory(ticket)
            context = await service.peak_context(interaction, ticket)
            view = PeakRatingView(service, ticket, interaction.user.id, context)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            await interaction.response.send_message(self.service.error_message(exc), ephemeral=True)
            return
        await interaction.response.send_modal(StaffOPGGModal(view, direct=True))


async def open_peak_rating(interaction, service, ticket, context, *, test=False):
    view = PeakRatingView(service, ticket, interaction.user.id, context, test=test)
    await interaction.followup.send(ephemeral=True, **pcl_ui.card(embed=view.embed(),
        view=view,
        allowed_mentions=NO_MENTIONS))


class PeakLPModal(discord.ui.Modal, title="Master+ peak LP"):
    lp = discord.ui.TextInput(label="Peak LP", placeholder="Enter whole LP, for example 201", max_length=7)

    def __init__(self, view, control):
        super().__init__(timeout=120)
        self.view = view
        self.control = control

    async def on_submit(self, interaction):
        value = self.lp.value.strip()
        if not value.isascii() or not value.isdecimal():
            await interaction.response.send_message("Enter a nonnegative whole-number peak LP value.", ephemeral=True)
            return
        await self.view.calculate(interaction, self.control, lp=int(value))


class AdjustRatings(discord.ui.Modal, title="Adjust proposed PCL ratings"):
    def __init__(self, view, button):
        super().__init__(timeout=180)
        self.view, self.button = view, button
        for role in ROLES:
            self.add_item(discord.ui.TextInput(label=role, max_length=4,
                default=str(view.ratings.get(role, "")),
                placeholder=f"{view.proposal.minimum_rating}–4800"))

    async def on_submit(self, interaction):
        async with self.view.lock:
            view = self.view
            if not await view.validate(interaction, self.button):
                return
            values = [item.value.strip() for item in self.children]
            if not all(v.isascii() and v.isdecimal() and view.proposal.minimum_rating <= int(v) <= 4800
                       for v in values):
                await interaction.response.send_message("Check all five rating limits.", ephemeral=True)
                return
            view.ratings = dict(zip(ROLES, map(int, values)))
            view.review = None
            view.refresh_controls()
            await interaction.response.edit_message(**pcl_ui.card(embed=view.embed(),
                view=view,
                edit=True))


class ReviewException(discord.ui.Modal, title="Confirm manual review"):
    note = discord.ui.TextInput(label="How did you resolve every exception?", min_length=8,
                                 max_length=300, placeholder="Staff log only. Omit private player details.")

    def __init__(self, view, button):
        super().__init__(timeout=180)
        self.view, self.button = view, button

    async def on_submit(self, interaction):
        async with self.view.lock:
            if not await self.view.validate(interaction, self.button):
                return
            if len(self.note.value.strip()) < 8:
                await interaction.response.send_message("Explain your review decision.", ephemeral=True)
                return
            self.view.review = self.note.value.strip()
            self.view.refresh_controls()
            await interaction.response.edit_message(**pcl_ui.card(embed=self.view.embed(),
                view=self.view,
                edit=True))


class StaffOPGGModal(discord.ui.Modal):
    def __init__(self, preview, control=None, *, direct=False, approve=False):
        super().__init__(title="Approve public OP.GG profile" if approve else "Submit Player OP.GG", timeout=120)
        self.preview = preview
        self.control = control
        self.direct = direct
        self.approve = approve
        self.expected = preview.context
        target = "TestPlayer" if preview.test else str(preview.target)
        self.url = discord.ui.TextInput(label=f"OP.GG Profile URL for {target}", max_length=500,
                                       placeholder="https://op.gg/lol/summoners/na/Example-NA1")
        self.add_item(self.url)

    async def on_submit(self, interaction):
        view = self.preview
        async with view.lock:
            if (interaction.user.id != view.actor_id or view.is_finished() or view.context != self.expected
                    or not self.direct and self.control not in view.children):
                await interaction.response.send_message("Reopen the current staff preview.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=self.direct, thinking=self.direct)
            try:
                action = view.service.approve_opgg if self.approve else view.service.submit_opgg
                context = await action(interaction, view.ticket, self.expected, self.url.value)
            except (TicketError, discord.HTTPException, psycopg.Error) as exc:
                await interaction.followup.send(view.service.error_message(exc), ephemeral=True)
                return
            if context != view.context:
                if view.history and (context[1] != view.context[1]
                                     or (context[0] or {}).get("history_fixture") !=
                                     (view.context[0] or {}).get("history_fixture")):
                    view.history = view.proposal = view.tier = None
                    view.ratings = {}
                view.context = context
                view.review = None
            view.refresh_controls()
            notice = "Public profile approved." if self.approve else "Private evidence recorded. Review the current accounts before approving ratings."
            if self.direct:
                await interaction.followup.send(ephemeral=True, **pcl_ui.card(content=notice,
                    embed=view.embed(),
                    view=view,
                    allowed_mentions=NO_MENTIONS))
            else:
                await interaction.edit_original_response(**pcl_ui.card(content=notice,
                    embed=view.embed(),
                    view=view,
                    allowed_mentions=NO_MENTIONS,
                    edit=True))


class VerificationOverride(pcl_ui.View):
    def __init__(self, preview, control):
        super().__init__(timeout=120)
        self.preview = preview
        self.control = control
        self.snapshot = (preview.context, preview.proposal, dict(preview.ratings), preview.review)

    @discord.ui.button(label="Confirm Apply & Verify", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        view = self.preview
        await view.dispatch_apply(interaction, self.control, confirmation=self)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        async with self.preview.lock:
            if self.is_finished() or interaction.user.id != self.preview.actor_id:
                await interaction.response.send_message("This override is no longer active for you.", ephemeral=True)
                return
            self.stop()
            await interaction.response.edit_message(**pcl_ui.card(content='Manual verification canceled.',
                edit=True))


class PeakRatingView(pcl_ui.View):
    def __init__(self, service, ticket, actor_id, context, *, test=False):
        super().__init__(timeout=300)
        self.service = service
        self.ticket = ticket
        self.actor_id = actor_id
        self.context = context
        self.target = ticket.owner_id if ticket else service.target
        self.ratings = {}
        self.review = None
        self.test = test
        self.tier = None
        self.proposal = None
        self.lock = asyncio.Lock()
        fixture = (context[0] or {}).get("history_fixture")
        self.history = simulated_history(fixture) if test and fixture else None
        if (self.history and self.history.status == "Historical peak confirmed" and context[0]
                and not context[2] and len(context[1]) == 1 and context[1][0][2]):
            peak = self.history.peak
            self.tier = peak.tier
            self.proposal = calculate_peak_proposal(self.target, context[0], peak.tier,
                                                    division=peak.division, lp=peak.lp)
            self.ratings = {lane.role: lane.rating for lane in self.proposal.lanes}
        self.refresh_controls()

    async def validate(self, interaction, control, *, deferred=False):
        try:
            if interaction.user.id != self.actor_id or self.is_finished() or control not in self.children:
                raise TicketError("This peak selection is no longer active for you.")
            if await self.service.peak_context(interaction, self.ticket) != self.context:
                self.stop()
                raise TicketError("Signup preferences or ticket evidence changed. Open Set Peak Rank again.")
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            send = interaction.followup.send if deferred else interaction.response.send_message
            await send(self.service.error_message(exc), ephemeral=True)
            return False
        return True

    def action(self, label, callback, *, style=discord.ButtonStyle.secondary, disabled=False):
        button = discord.ui.Button(label=label, style=style, disabled=disabled)

        async def clicked(interaction):
            if callback == self.apply:
                await self.dispatch_apply(interaction, button)
                return
            async with self.lock:
                if disabled or self.is_finished() or button not in self.children or interaction.user.id != self.actor_id:
                    await interaction.response.send_message("Reopen the current staff preview.", ephemeral=True)
                    return
                await callback(interaction, button)

        button.callback = clicked
        self.add_item(button)

    async def manual(self, interaction, button):
        if await self.validate(interaction, button):
            self.proposal = PeakProposal(self.target, "", 0, None, None, None, 0, (),
                                         ("No qualifying Solo/Duo peak. Enter all five ratings and document review.",))
            self.ratings = {}
            self.review = None
            self.refresh_controls()
            await interaction.response.edit_message(**pcl_ui.card(embed=self.embed(),
                view=self,
                edit=True))

    async def adjust(self, interaction, button):
        if await self.validate(interaction, button):
            await interaction.response.send_modal(AdjustRatings(self, button))

    async def review_exception(self, interaction, button):
        if await self.validate(interaction, button):
            await interaction.response.send_modal(ReviewException(self, button))

    async def submit_opgg(self, interaction, button):
        if await self.validate(interaction, button):
            await interaction.response.send_modal(StaffOPGGModal(self, button))

    async def approve_opgg(self, interaction, button):
        if await self.validate(interaction, button):
            await interaction.response.send_modal(StaffOPGGModal(self, button, approve=True))

    async def dispatch_apply(self, interaction, button, *, confirmation=None):
        # A component update ACK belongs to this click, even when another
        # interaction holds the preview lock or a save is already running.
        def stale():
            return (interaction.user.id != self.actor_id or self.is_finished()
                    or button.disabled or button not in self.children
                    or (confirmation is not None and (confirmation.is_finished()
                        or confirmation.snapshot != (self.context, self.proposal, self.ratings, self.review))))

        if stale():
            await interaction.response.send_message("Reopen the current staff preview.", ephemeral=True)
            return
        started = asyncio.get_running_loop().time()
        ref = getattr(interaction, "id", None)
        phase = "ack"
        logger.info("peak_apply ref=%s phase=dispatch action=%s", ref, button.label)
        try:
            await interaction.response.defer()
            logger.info("peak_apply ref=%s phase=ack elapsed_ms=%d", ref,
                        (asyncio.get_running_loop().time() - started) * 1000)
            phase = "dispatch"
            if stale() or self.lock.locked():
                await interaction.followup.send(
                    "This preview changed or is processing another action. Check its status before retrying.",
                    ephemeral=True)
                return
            async with self.lock:
                phase = "apply"
                if confirmation is None:
                    await self.apply(interaction, button)
                elif await self.validate(interaction, button, deferred=True):
                    confirmation.stop()
                    await self.commit(interaction, True, override=True)
        except Exception as exc:
            logger.error("peak_apply ref=%s phase=%s error=%s", ref, phase, type(exc).__name__)
            try:
                await interaction.followup.send(
                    "The action could not be confirmed. Reopen Set Peak Rank and check saved ratings "
                    "or Retry Discord Sync before applying again.", ephemeral=True)
            except (discord.HTTPException, OSError) as failure:
                logger.warning("peak_apply ref=%s phase=feedback error=%s", ref, type(failure).__name__)
        finally:
            logger.info("peak_apply ref=%s action=%s phase=%s elapsed_ms=%d", ref, button.label, phase,
                        (asyncio.get_running_loop().time() - started) * 1000)

    async def apply(self, interaction, button):
        verify = (self.context[0].get("pending_verify") if self.proposal is None
                  else button.label == "Apply & Verify")
        if verify and self.proposal is not None and missing_evidence(self.context):
            if not await self.validate(interaction, button, deferred=True):
                return
            player = "TestPlayer" if self.test else f"<@{self.target}>"
            embed = discord.Embed(title="Manual Verification Override", color=discord.Color.orange(),
                description="No submitted or approved OP.GG is available. Confirm eligibility and apply all five ratings, then assign Verified.")
            embed.add_field(name="Player", value=player)
            embed.add_field(name="Selected Peak", value=self.proposal.peak_rank or "Manual ratings; no qualifying peak")
            embed.add_field(name="Proposed Overall", value=rating_label(overall(self.context[0], self.ratings)))
            await interaction.followup.send(ephemeral=True, **pcl_ui.card(embed=embed,
                view=VerificationOverride(self, button),
                allowed_mentions=NO_MENTIONS))
            return
        await self.commit(interaction, verify)

    async def commit(self, interaction, verify, *, override=False):
        try:
            message = await self.service.apply(interaction, self.ticket, self.context, self.proposal,
                                               self.ratings, self.review, verify, **({"override": True} if override else {}))
        except (TicketError, ValueError, discord.HTTPException, psycopg.Error) as exc:
            logger.warning("peak_apply ref=%s phase=save verify=%s error=%s",
                           getattr(interaction, "id", None), verify, type(exc).__name__)
            message = ("Check the five ratings and resolve any outstanding reviews."
                       if isinstance(exc, ValueError) else self.service.error_message(exc))
            await interaction.followup.send(message + " Reopen Set Peak Rank to check current status.", ephemeral=True)
            return
        self.stop()
        try:
            await interaction.edit_original_response(**pcl_ui.card(content=message, edit=True))
        except (discord.HTTPException, OSError) as exc:
            logger.warning("peak_apply ref=%s phase=receipt error=%s",
                           getattr(interaction, "id", None), type(exc).__name__)
            await interaction.followup.send(message, ephemeral=True, allowed_mentions=NO_MENTIONS)

    def refresh_controls(self):
        self.clear_items()
        player = self.context[0] or {}
        if player.get("retry"):
            self.action("Retry Discord Sync", self.apply, style=discord.ButtonStyle.success)
        elif self.proposal is None:
            tier_select = discord.ui.Select(placeholder="Select tier", options=[
                discord.SelectOption(label=tier, default=tier == self.tier) for tier in (*STANDARD_TIERS, *MASTER_TIERS)
            ])

            async def choose_tier(interaction):
                async with self.lock:
                    if not await self.validate(interaction, tier_select):
                        return
                    self.tier = tier_select.values[0]
                    self.refresh_controls()
                    await interaction.response.edit_message(**pcl_ui.card(embed=self.embed(),
                        view=self,
                        edit=True))

            tier_select.callback = choose_tier
            self.add_item(tier_select)
            if self.tier in STANDARD_TIERS:
                division = discord.ui.Select(placeholder="Select division", options=[
                    discord.SelectOption(label=value) for value in DIVISIONS
                ])

                async def choose_division(interaction):
                    await self.calculate(interaction, division, division=division.values[0])

                division.callback = choose_division
                self.add_item(division)
            elif self.tier in MASTER_TIERS:
                lp_button = discord.ui.Button(label="Enter Peak LP", style=discord.ButtonStyle.primary)

                async def open_lp(interaction):
                    async with self.lock:
                        if await self.validate(interaction, lp_button):
                            await interaction.response.send_modal(PeakLPModal(self, lp_button))

                lp_button.callback = open_lp
                self.add_item(lp_button)
            if player and hasattr(self.service, "apply"):
                self.action("No Qualifying Peak", self.manual)
        else:
            change = discord.ui.Button(label="Change Peak", style=discord.ButtonStyle.secondary)

            async def change_peak(interaction):
                async with self.lock:
                    if not await self.validate(interaction, change):
                        return
                    self.tier = self.proposal = self.review = None
                    self.ratings = {}
                    self.refresh_controls()
                    await interaction.response.edit_message(**pcl_ui.card(embed=self.embed(),
                        view=self,
                        edit=True))

            change.callback = change_peak
            self.add_item(change)
            if player and hasattr(self.service, "apply"):
                self.action("Adjust Ratings", self.adjust)
                if requires_review(self.context, self.proposal) and not self.review:
                    self.action("Resolve Review", self.review_exception, disabled=not self.ratings)
                try:
                    validate_review(self.context, self.target, self.proposal, self.ratings, self.review)
                except ValueError:
                    disabled = True
                else:
                    disabled = False
                self.action("Apply Ratings", self.apply, disabled=disabled, style=discord.ButtonStyle.primary)
                if not player.get("return_cycle"):
                    self.action("Apply & Verify", self.apply, disabled=disabled, style=discord.ButtonStyle.success)
        if player and not player.get("retry") and hasattr(self.service, "submit_opgg"):
            self.action("Submit OP.GG", self.submit_opgg)
            if self.context[1] and hasattr(self.service, "approve_opgg"):
                self.action("Approve Public OP.GG", self.approve_opgg)
        profiles = self.context[1]
        add_account_links(self, profiles[0][0] if profiles else player.get("approved"))
        if len(profiles) > 1:
            self.action("View All Accounts", self.all_accounts)
        cancel = discord.ui.Button(label="Cancel", style=discord.ButtonStyle.secondary)

        async def cancel_selection(interaction):
            async with self.lock:
                if interaction.user.id != self.actor_id or self.is_finished() or cancel not in self.children:
                    await interaction.response.send_message("This peak selection is no longer active for you.", ephemeral=True)
                    return
                self.stop()
                await interaction.response.edit_message(**pcl_ui.card(content='Peak calculation canceled.',
                    edit=True))

        cancel.callback = cancel_selection
        self.add_item(cancel)

    async def all_accounts(self, interaction, button):
        if not await self.validate(interaction, button):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        for chunk in profile_link_chunks(self.context[1]):
            await interaction.followup.send(chunk, ephemeral=True, allowed_mentions=NO_MENTIONS, suppress_embeds=True)

    async def calculate(self, interaction, control, **peak):
        async with self.lock:
            if not await self.validate(interaction, control):
                return
            player, _, _, _ = self.context
            try:
                self.proposal = calculate_peak_proposal(self.target, player, self.tier, **peak)
                self.ratings = {lane.role: lane.rating for lane in self.proposal.lanes}
                self.review = None
            except ValueError as exc:
                await interaction.response.send_message(str(exc), ephemeral=True)
                return
            self.refresh_controls()
            await interaction.response.edit_message(**pcl_ui.card(embed=self.embed(),
                view=self,
                edit=True))

    def embed(self):
        player, profiles, reasons, _ = self.context
        embed = discord.Embed(title="Peak Rank Rating Preview" if self.proposal else "Select Peak Rank",
                              description=f"Player: <@{self.target}>\nUse their highest qualifying Solo/Duo peak from the previous 12 months.",
                              color=discord.Color.blue())
        if self.test:
            embed.title = "TEST MODE — " + embed.title
            embed.description = "Player: TestPlayer (fictional). Enter a peak to exercise the live calculator."
        if self.history:
            history = self.history
            parts = [f"Simulated evidence · {history.status}", f"Window: {history.start} to {history.end} (UTC)"]
            if history.current:
                parts.append(f"Current Solo/Duo: {history.current.label}")
            if history.peak:
                parts.append(f"Highest observed: {history.peak.label} on {history.peak.day} · {history.source}")
            if history.status != "Historical peak confirmed":
                parts.append("Staff must confirm the qualifying peak manually.")
            embed.add_field(name="Ranked History", value="\n".join(parts), inline=False)
        elif profiles or (player or {}).get("approved"):
            embed.add_field(name="Ranked History", value="Review the linked accounts and confirm the rolling Solo/Duo peak manually.",
                            inline=False)
        label = lambda role: "Bot (ADC)" if role == "ADC" else role or "Not recorded"
        if profiles:
            evidence = profile_links(profiles[:1])
            if len(evidence) > 780:
                evidence = "Use the account buttons or View Profiles for the submitted URL."
            if len(profiles) > 1:
                evidence += "\nReview every submitted account and use the highest qualifying peak."
            staff_urls = (player or {}).get("staff_profiles", ())
            methods = sorted({"Staff Submitted" if row[0] in staff_urls else "Player Submitted" for row in profiles})
            embed.add_field(name="Submitted OP.GG", value=evidence + "\nSubmission Method: " + " / ".join(methods),
                            inline=False)
        if player is not None:
            embed.add_field(name="Queue Preferences", inline=False, value="\n".join(
                f"{title} — {label(player.get(key))}" for title, key in
                (("Primary", "primary_role"), ("Secondary", "secondary_role"), ("Third", "third_role"))
            ))
        player = player or {}
        if "approved" in player:
            embed.add_field(name="Approved OP.GG", value=(f"[View OP.GG]({player['approved']})\nSubmission Method: Staff Approved"
                               if player["approved"] else "Not linked"), inline=False)
        previous = player.get("role_ratings", {})
        if self.proposal:
            embed.add_field(name="Solo/Duo Peak", value=self.proposal.peak_rank or "Manual • no qualifying peak", inline=False)
            if self.proposal.review_reasons:
                embed.add_field(name="Manual Rating Review", inline=False, value="\n".join(self.proposal.review_reasons))
        if self.ratings:
            embed.add_field(name="Proposed Role Ratings", inline=False, value=changes(previous, self.ratings))
            try:
                total = overall(player, self.ratings)
                old = rating_label(player["rating"]) + " → " if "rating" in player else ""
                embed.add_field(name="Overall PCL", value=old + rating_label(total), inline=False)
            except KeyError:
                embed.add_field(name="Registration incomplete", value="Correct queue roles before applying.")
        elif previous:
            embed.add_field(name="Current Role Ratings", value=changes({}, previous), inline=False)
        if reasons:
            embed.add_field(name="Ticket Review", inline=False, value="\n".join(reasons)[:1024])
        if self.review:
            embed.add_field(name="Staff resolution", value=self.review, inline=False)
        if player.get("retry"):
            action = "rank roles and Verified" if player["pending_verify"] else "rank roles only"
            embed.description = f"Ratings saved for <@{self.target}>. Retry {action} without rewriting ratings."
        elif player.get("pending"):
            embed.add_field(name="Previous sync interrupted", value="Data changed. Review again to replace the pending action.")
        if not player:
            embed.add_field(name="Registration required", value="Complete Sign Up before assigning ratings.")
        if missing_evidence(self.context) and not player.get("retry"):
            embed.add_field(name="OP.GG Profile Missing",
                            value="Staff may submit the profile or manually confirm eligibility when verifying.")
        if not player.get("retry"):
            embed.set_footer(text="Apply replaces all five ratings. Confirm ownership and the highest qualifying peak across all accounts. For Flex-only or unranked history, use No Qualifying Peak.")
        return embed


class ManageTicket(pcl_ui.View):
    """Short-lived, private menu opened by the persistent checklist control."""

    def __init__(self, service, ticket, version, name):
        super().__init__(timeout=120)
        self.service, self.ticket, self.version, self.name = service, ticket, version, name

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="Reassign Ticket", min_values=1, max_values=1)
    async def reassign(self, interaction, select):
        await self.service.run_action(interaction, self.service.manage_ticket, self, "assign", select.values[0].id)

    @discord.ui.button(label="Unclaim Ticket")
    async def unclaim(self, interaction, button):
        await self.service.run_action(interaction, self.service.manage_ticket, self, "unclaim")

    @discord.ui.button(label="Rename Ticket")
    async def rename(self, interaction, button):
        if interaction.user.id != self.ticket.claimed_by or self.is_finished():
            await interaction.response.send_message("Reopen staff controls.", ephemeral=True)
            return
        await interaction.response.send_modal(RenameTicket(self))


    @discord.ui.button(label="Await Player", style=discord.ButtonStyle.primary, row=2)
    async def wait_player(self, interaction, button):
        await self.service.run_action(interaction, self.service.manage_ticket, self, "player")

    @discord.ui.button(label="Await Staff", row=2)
    async def wait_staff(self, interaction, button):
        await self.service.run_action(interaction, self.service.manage_ticket, self, "staff")

    @discord.ui.button(label="Hold", row=2)
    async def hold(self, interaction, button):
        await self.service.run_action(interaction, self.service.manage_ticket, self, "hold")


class RenameTicket(discord.ui.Modal, title="Rename Ticket"):
    name_field = discord.ui.TextInput(label="Channel name (visible to the player)", max_length=100,
                                      placeholder="signup-ticket-review")

    def __init__(self, menu):
        super().__init__(timeout=120)
        self.menu = menu

    async def on_submit(self, interaction):
        service = self.menu.service
        await service.run_action(interaction, service.manage_ticket, self.menu, "rename", self.name_field.value)


class ClosureReason(discord.ui.Modal, title="Private closure reason"):
    note = discord.ui.TextInput(label="Staff activity log only", style=discord.TextStyle.paragraph, max_length=500)

    def __init__(self, confirmation):
        super().__init__(timeout=120)
        self.confirmation = confirmation

    async def on_submit(self, interaction):
        view = self.confirmation
        if interaction.user.id != view.actor_id or view.is_finished() or not self.note.value.strip():
            await interaction.response.send_message("Reopen the close confirmation and enter a reason.", ephemeral=True)
            return
        view.reason = self.note.value.strip()
        await interaction.response.edit_message(**pcl_ui.card(content='Private reason added. Confirm closure and deletion after private archival?',
            view=view,
            edit=True))


class CloseConfirmation(pcl_ui.View):
    def __init__(self, service, ticket, actor_id):
        super().__init__(timeout=120)
        self.service = service
        self.ticket = ticket
        self.actor_id = actor_id
        self.reason = None

    @discord.ui.button(label="Confirm Close", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        if interaction.user.id != self.actor_id:
            await interaction.response.send_message("This confirmation belongs to another member.", ephemeral=True)
            return
        if self.is_finished():
            await interaction.response.send_message("This confirmation has expired.", ephemeral=True)
            return
        self.stop()
        await self.service.run_action(interaction, self.service.close, self.ticket, self.reason)

    @discord.ui.button(label="Closure Reason", style=discord.ButtonStyle.secondary)
    async def add_reason(self, interaction, button):
        if interaction.user.id != self.actor_id or self.is_finished():
            await interaction.response.send_message("This confirmation is unavailable.", ephemeral=True)
            return
        await interaction.response.send_modal(ClosureReason(self))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        if interaction.user.id != self.actor_id:
            await interaction.response.send_message("This confirmation belongs to another member.", ephemeral=True)
            return
        if self.is_finished():
            await interaction.response.send_message("This confirmation has expired.", ephemeral=True)
            return
        self.stop()
        await interaction.response.edit_message(**pcl_ui.card(content='Ticket left open.',
            edit=True))


class TicketService:
    def __init__(self, bot, config, signup_button, store=None):
        self.bot = bot
        self.config = config
        self.signup_button = signup_button
        self.store = store if store is not None else TicketStore()
        self.panel_view = PanelView(self)
        self.ticket_view = TicketView(self)
        self.sandbox = None
        self.rating_factory = None

    def start(self):
        self.store.setup()
        self.bot.add_view(self.panel_view)
        self.bot.add_view(self.ticket_view)
        self.bot.add_view(ReturnLauncher(self))
        self.bot.add_view(LegacyReturnLauncher(self))
        self.bot.add_view(completion.CompletionView(self))
        self.completion_task = asyncio.create_task(completion.recover(self))
        self.recovery_task = asyncio.create_task(self.recover())

    def guild_for(self, interaction):
        if interaction.guild_id != self.config.guild_id or interaction.guild is None:
            raise TicketError("Native tickets are unavailable here.")
        return interaction.guild

    def support_roles(self, guild):
        roles = [guild.get_role(role_id) for role_id in sorted(self.config.support_ids)]
        if any(role is None or role.is_default() for role in roles):
            raise TicketError("A configured ticket support role is missing. Ask an administrator to check setup.")
        return roles

    def is_staff(self, member):
        return member.guild_permissions.administrator or any(role.id in self.config.support_ids for role in member.roles)

    @staticmethod
    def error_message(exc):
        if isinstance(exc, TicketError):
            return str(exc)
        logger.warning("Native ticket operation failed (%s)", type(exc).__name__)
        return "The ticket operation could not finish. Please retry or ask staff to check the bot's permissions and archive setup."

    async def run_action(self, interaction, action, *args):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            content, view = await action(interaction, *args)
        except (TicketError, discord.HTTPException, psycopg.Error, OSError) as exc:
            content, view = self.error_message(exc), None
        try:
            if view is not None:
                await interaction.followup.send(ephemeral=True, **pcl_ui.card(content=content, view=view))
            else:
                await interaction.followup.send(content, ephemeral=True, allowed_mentions=NO_MENTIONS, suppress_embeds=True)
        except discord.NotFound:
            # The successful close may have removed this interaction's channel.
            if action != self.close:
                raise

    def current(self, interaction):
        guild = self.guild_for(interaction)
        matches = self.store.find("guild_id = %s AND channel_id = %s AND welcome_id = %s",
                                  guild.id, interaction.channel_id, interaction.message.id)
        if not matches or matches[0].status not in ("open", "closing"):
            raise TicketError("This ticket control is no longer active.")
        if self.store.departure_state(matches[0]) == "pending":
            raise TicketError("This ticket is pending departure cleanup.")
        return matches[0]

    def signup_is_open(self, interaction, ticket=None):
        try:
            ticket = ticket or self.current(interaction)
            if ticket.status != "open" or ticket.owner_id != interaction.user.id:
                return False
            with connect() as conn:
                verified = conn.execute("""SELECT 1 FROM ticket_intake
                    WHERE ticket_id = %s AND verified_by IS NOT NULL""", (ticket.id,)).fetchone()
            return not verified
        except (TicketError, psycopg.Error):
            return False

    async def peak_context(self, interaction, ticket):
        guild = self.guild_for(interaction)
        actor = await guild.fetch_member(interaction.user.id)
        if actor.id != interaction.user.id or not self_mgmt.allowed(guild, actor, ticket.owner_id, self.is_staff):
            raise TicketError("Only support staff can manage other tickets. Self-management requires an administrator.")
        if interaction.channel_id != ticket.channel_id:
            raise TicketError("Open Set Peak Rank inside the player's ticket.")
        await self.channel(guild, ticket.channel_id, discord.TextChannel)
        matches = self.store.find("id = %s AND guild_id = %s AND channel_id = %s AND welcome_id = %s AND status = 'open'",
                                  ticket.id, guild.id, ticket.channel_id, ticket.welcome_id)
        if not matches or self.store.departure_state(matches[0]) == "pending":
            raise TicketError("The open ticket is no longer available for peak selection.")
        player = get_player(ticket.owner_id)
        preferences = (None if player is None else
                       {key: player.get(key) for key in ("primary_role", "secondary_role", "third_role")})
        profiles, reasons, revision = peak_evidence(ticket)
        return preferences, profiles, reasons, revision

    async def channel(self, guild, channel_id, channel_type):
        channel = await guild.fetch_channel(channel_id)
        if not isinstance(channel, channel_type):
            raise TicketError("A configured ticket channel has the wrong channel type.")
        return channel

    async def archive_channel(self, guild):
        archive = await self.channel(guild, self.config.archive_id, discord.TextChannel)
        if archive.id != self.config.archive_id or archive.guild.id != self.config.guild_id:
            raise TicketError("The configured archive could not be verified.")
        try:
            restrict_staff_channel(archive, guild, self.config.support_ids, attachments=True)
        except ValueError as exc:
            raise TicketError(str(exc)) from exc
        return archive

    async def find_message(self, channel, message_id, marker, *, after=None):
        if message_id:
            try:
                message = await channel.fetch_message(message_id)
            except discord.NotFound as exc:
                if exc.code != 10008:
                    raise
            else:
                if message.author.id != self.bot.user.id or not pcl_ui.marked(message, marker):
                    raise TicketError("The managed ticket message changed. Check its original post.")
                return message
        async for message in channel.history(limit=None, after=after):
            if message.author.id == self.bot.user.id and pcl_ui.marked(message, marker):
                return message
        return None

    def signup_layout(self):
        return pcl_ui.layout(discord.Embed(title="PCL | Player Registration", colour=pcl_ui.TEAL),
            self.panel_view, marker=PANEL_MARKER, actions={
                "pcl:tickets:signup:create": "**Play custom games**\nOpen a private ticket to register or return for verification."})

    async def restore_panel(self, guild):
        with self.store.guard(guild.id):
            mid = self.store.panel(guild.id)
            if not mid:
                return
            channel = await self.channel(guild, self.config.panel_id, discord.TextChannel)
            message = await self.find_message(channel, mid, PANEL_MARKER)
            if message and message.id == mid:
                view = self.signup_layout()
                if not pcl_ui.current(message, view):
                    await message.edit(content=None, embed=None, view=view, allowed_mentions=NO_MENTIONS)

    async def manage_panel(self, ctx, action):
        if ctx.guild is None or ctx.guild.id != self.config.guild_id:
            raise TicketError("Native tickets are unavailable here.")
        guild = ctx.guild
        actor = await guild.fetch_member(ctx.author.id)
        if not actor.guild_permissions.administrator:
            raise TicketError("Only an administrator can manage the native ticket panel.")
        with self.store.guard(guild.id):
            channel = await self.channel(guild, self.config.panel_id, discord.TextChannel)
            message_id = self.store.panel(guild.id)
            if action == "disable":
                self.store.disable_panel(guild.id)
                message = await self.find_message(channel, message_id, PANEL_MARKER)
                if message:
                    await message.edit(**pcl_ui.card(content="Registration paused.", marker=PANEL_MARKER, edit=True))
                return "Native intake is disabled. Existing tickets remain available."
            await self.archive_channel(guild)
            await self.channel(guild, self.config.category_id, discord.CategoryChannel)
            self.support_roles(guild)
            message = await self.find_message(channel, message_id, PANEL_MARKER)
            view = self.signup_layout()
            if message:
                await message.edit(content=None, embed=None, view=view, allowed_mentions=NO_MENTIONS)
            else:
                message = await channel.send(view=view, allowed_mentions=NO_MENTIONS)
            self.store.save_panel(guild.id, message.id)
            return f"Signup ticket panel ready: {message.jump_url}"

    async def create(self, interaction, *, returning=False):
        guild = self.guild_for(interaction)
        with self.store.guard(guild.id):
            reconcile_member(guild.id, interaction.user)
            if returning:
                with connect() as conn:
                    if not return_state.blocked(conn, guild.id, interaction.user.id):
                        raise TicketError("Reopen Sign Up to check your registration.")
            elif interaction.channel_id != self.config.panel_id or interaction.message.id != self.store.panel(guild.id):
                raise TicketError("Use the current signup ticket panel.")
            existing = self.store.active(guild.id, interaction.user.id)
            if existing:
                if self.store.departure_state(existing[0]) == "pending":
                    if not await is_present(guild, interaction.user.id):
                        raise TicketError("Your previous ticket is pending departure cleanup.")
                    self.store.set_departure(existing[0], "cancelled")
                ticket = await self.restore(guild, existing[0])
                if ticket.status in ("open", "closing"):
                    return f"You already have a signup ticket: <#{ticket.channel_id}>.", None
                if ticket.status == "closed":
                    return "Your previous ticket was archived. Click Create Signup Ticket again if you need a new one.", None
            if returning and not self.store.panel(guild.id):
                raise TicketError("Signup intake is paused. Contact staff.")
            ticket = self.store.reserve(guild.id, interaction.user.id)
            ticket = await self.restore(guild, ticket)
            if ticket.status != "open":
                raise TicketError("The ticket could not be opened. Please try again.")
            if any(role.name == "Verified" for role in interaction.user.roles):
                with connect() as conn:
                    add_review(conn, ticket, "Player already has the Verified role")
                await self.restore(guild, ticket)
            return f"Your signup ticket is ready: <#{ticket.channel_id}>.", None

    async def restore(self, guild, ticket):
        if ticket.status in ("closing", "closed") and self.store.close_job(ticket):
            return await self.finish_staff_close(guild, ticket)
        if ticket.channel_id:
            try:
                channel = await self.channel(guild, ticket.channel_id, discord.TextChannel)
            except discord.NotFound:
                return self.store.update(ticket, "status = 'missing'")
        else:
            # Recover a channel created immediately before a crash or database failure.
            channel = await self.find_managed_channel(guild, ticket)
            if channel is None:
                try:
                    owner = await guild.fetch_member(ticket.owner_id)
                except discord.NotFound:
                    return self.store.update(ticket, "status = 'missing'")
                category = await self.channel(guild, self.config.category_id, discord.CategoryChannel)
                roles = self.support_roles(guild)
                name = re.sub(r"[^a-z0-9_-]+", "-", owner.name.lower()).strip("-") or str(owner.id)
                token = self.store.channel_token(ticket, create=True)
                channel = await guild.create_text_channel(
                    f"signup-ticket-{name}"[:100], category=category, topic=f"{ticket.marker} • {token}",
                    overwrites=ticket_overwrites(guild, owner, roles), reason=ticket.marker,
                )
            ticket = self.store.update(ticket, "channel_id = %s", channel.id)
        if ticket.status == "closing":
            return await self.archive(guild, channel, ticket)
        return await self.refresh(guild, channel, ticket)

    async def find_managed_channel(self, guild, ticket):
        token = self.store.channel_token(ticket)
        marker = f"{ticket.marker} • {token}" if token else ticket.marker
        matches = await channels_with_marker(guild, marker)
        if len(matches) > 1 or (matches and token is None):
            raise TicketError("An unconfirmed ticket channel needs staff review before it can be recovered.")
        return matches[0] if matches else None

    async def refresh(self, guild, channel, ticket, *, render_closed=False):
        if ticket.status in ("open", "closing"):
            self.store.reconcile_rename(ticket, channel)
        message = await self.find_message(channel, ticket.welcome_id, ticket.marker, after=ticket.created_at)
        rendered = replace(ticket, status="closed" if render_closed else ("open" if ticket.status == "creating" else ticket.status))
        player = get_player(ticket.owner_id)
        profiles, reasons, verified = intake_display(ticket, player)
        if player and verified and rendered.status == "open":
            with connect() as conn:
                cycle = return_state.current(conn, ticket.guild_id, ticket.owner_id)
            if cycle and cycle.status == "approved" and cycle.ticket_id == ticket.id:
                from returning import reconcile_approved
                await reconcile_approved(guild, ticket, player, cycle)
        with connect() as conn:
            row = conn.execute("""SELECT r.peak, r.ratings, r.manual_override FROM ticket_ratings r
                JOIN ticket_intake i ON i.ticket_id=r.ticket_id
                WHERE r.ticket_id=%s AND (r.revision=i.revision OR i.verified_by IS NOT NULL)""",
                (ticket.id,)).fetchone()
            staff_profile = bool(profiles) and conn.execute(
                "SELECT 1 FROM staff_opgg_evidence WHERE player_id=%s AND ticket_scope=%s LIMIT 1",
                (ticket.owner_id, ticket.id)).fetchone() is not None
            public_url = approved_profile_url(ticket.owner_id, conn)
            approved = not any(profile[2] for profile in profiles) and bool(public_url)
            review = return_state.bind(conn, ticket) if rendered.status == "open" and player else None
            if review:
                from returning import retirement_evidence
                evidence = retirement_evidence(conn, ticket)
                reminders.stop(conn, ticket, "Returning player review")
                completion.supersede(conn, ticket, "New return cycle")
                # A still-open ticket may carry verification from the previous membership.
                if conn.execute("""UPDATE ticket_intake SET verified_by=NULL
                        WHERE ticket_id=%s AND verified_by IS NOT NULL""", (ticket.id,)).rowcount:
                    return_state.log(conn, review, "Prior ticket verification superseded")
                verified = False
                previous = completion.load(conn, ticket)
            closure = completion.load(conn, ticket) if verified and rendered.status == "open" else None
        result = (row[0], json.loads(row[1])) if row else None
        collecting = rendered.status == "open" and not verified
        ready = False
        if collecting and row and player and self.rating_factory and not review:
            try:
                with connect() as conn:
                    ready = self.rating_factory(ticket).ready_to_verify(conn, ticket)
            except TicketError:
                # Stale reviews and pending syncs must go back through Set Peak Rank.
                ready = False
        embed = welcome_embed(rendered, player is not None, profiles, reasons, verified, result,
                              staff_profile=staff_profile, override=bool(row and row[2]),
                              approved=approved, closure=closure, ready=ready)
        view = None
        if rendered.status != "closed":
            view = TicketView(self).registration(
                signed_up=player is not None, submitted=any(p[0] and p[2] for p in profiles),
                approved=approved, rated=bool(row), verified=verified, collecting=collecting, ready=ready)
        if review:
            from returning import welcome
            if previous and previous.state == "superseded" and previous.message_id:
                prior = await self.find_message(channel, previous.message_id, completion.marker(ticket))
                if prior:
                    pending = pcl_ui.card(content="Prior confirmation superseded. Staff review pending.",
                                          marker=completion.marker(ticket), edit=True)
                    if not pcl_ui.current(prior, pending["view"]):
                        await prior.edit(**pending)
            embed = welcome(ticket, player, review, public_url, verified, evidence=evidence)
            view = TicketView(self)
            view.remove_item(view.signup)
            view.remove_item(view.verify)
            for button in list(ReturnLauncher(self).children):
                button.disabled = review.status == "declined"
                view.add_item(button)
            view.peak.label = "Edit Ratings"
            view.peak.disabled = verified or review.status == "declined"
        if message is None:
            roles = self.support_roles(guild) if ticket.status == "creating" else []
            text = " ".join([f"<@{ticket.owner_id}>", *(role.mention for role in roles)]) if roles else None
            mentions = discord.AllowedMentions(everyone=False, users=[discord.Object(ticket.owner_id)], roles=roles, replied_user=False)
            message = await channel.send(**pcl_ui.card(embed, view, text, marker=ticket.marker, allowed_mentions=mentions))
        else:
            payload = pcl_ui.card(embed, view, marker=ticket.marker, edit=True)
            if not pcl_ui.current(message, payload["view"]):
                await message.edit(**payload)
        if not message.pinned:
            await message.pin(reason=ticket.marker)
        if ticket.status == "creating" or ticket.welcome_id != message.id:
            status = "open" if ticket.status == "creating" else ticket.status
            event = ("created", "Ticket created", {"Channel name": channel.name,
                       "Action": "Player opened a signup ticket"}) if ticket.status == "creating" else None
            ticket = self.store.update(ticket, "welcome_id = %s, status = %s", message.id, status, event=event)
        return ticket

    async def dashboard_ticket(self, interaction, expected):
        """Revalidate a server-side selection under the normal guild guard."""
        guild = self.guild_for(interaction)
        actor = await guild.fetch_member(interaction.user.id)
        if actor.id != interaction.user.id or not self_mgmt.allowed(guild, actor, expected.owner_id, self.is_staff):
            raise TicketError("Only support staff can manage other tickets. Self-management requires an administrator.")
        matches = self.store.find("id=%s AND guild_id=%s AND channel_id=%s",
                                  expected.id, guild.id, expected.channel_id)
        if (matches != [expected] or expected.status != "open"
                or self.store.departure_state(expected) in ("pending", "deleting")):
            raise TicketError("This ticket changed. Refresh the dashboard.")
        channel = await self.managed_ticket_channel(guild, expected)
        perms = channel.permissions_for(actor) if channel else None
        if not perms or not perms.view_channel or not perms.read_message_history:
            raise TicketError("Ticket access required.")
        return expected

    async def claim(self, interaction, *, selected=None):
        guild = self.guild_for(interaction)
        with self.store.guard(guild.id):
            actor = await guild.fetch_member(interaction.user.id)
            ticket = await self.dashboard_ticket(interaction, selected) if selected else self.current(interaction)
            if actor.id != interaction.user.id or not self_mgmt.allowed(guild, actor, ticket.owner_id, self.is_staff):
                raise TicketError("Only configured support staff can claim tickets. Self-management requires an administrator.")
            if ticket.status != "open":
                raise TicketError("This ticket is closing.")
            if ticket.claimed_by is not None and ticket.claimed_by != actor.id:
                raise TicketError(f"This ticket is already claimed by <@{ticket.claimed_by}>.")
            if ticket.claimed_by is None:
                ticket = self.store.manage(ticket, actor.id, interaction.id, assignee=actor.id)
            await self.restore(guild, ticket)
            return "Ticket claimed.", None

    async def management_channel(self, guild, actor_id, ticket):
        actor = await guild.fetch_member(actor_id)
        if (actor.id != actor_id or not self_mgmt.allowed(
                guild, actor, ticket.owner_id, self.is_staff) or ticket.status != "open"):
            raise TicketError("Only support staff can manage other tickets. Self-management requires an administrator.")
        if ticket.claimed_by != actor_id:
            raise TicketError("Only the current claimant can manage this ticket. Claim an unassigned ticket first.")
        if self.store.departure_state(ticket) in ("pending", "deleting"):
            raise TicketError("This ticket is pending departure cleanup.")
        channel = await self.managed_ticket_channel(guild, ticket)
        if not channel:
            raise TicketError("The original ticket channel is missing.")
        return channel

    async def open_management(self, interaction):
        guild = self.guild_for(interaction)
        with self.store.guard(guild.id):
            ticket = self.current(interaction)
            channel = await self.management_channel(guild, interaction.user.id, ticket)
            self.store.reconcile_rename(ticket, channel)
            view = ManageTicket(self, ticket, self.store.management_version(ticket), channel.name)
            with connect() as conn:
                row = conn.execute("SELECT state FROM native_ticket_waits WHERE ticket_id=%s", (ticket.id,)).fetchone()
            status = {"player": "Waiting for player", "hold": "On hold"}.get(row[0] if row else None, "Waiting for staff")
            return (f"**{status}** · Post a request before selecting Await Player. "
                    "Await Staff and Hold stop player reminders.", view)

    async def manage_ticket(self, interaction, menu, action, value=None, *, selected=None):
        guild = self.guild_for(interaction)
        actor = interaction.user.id
        original = menu.ticket
        with self.store.guard(guild.id):
            channel_id = (await self.dashboard_ticket(interaction, selected)).channel_id if selected else interaction.channel_id
            matches = self.store.find("id=%s AND guild_id=%s AND channel_id=%s",
                                      original.id, guild.id, channel_id)
            if (menu.is_finished() or matches != [original] or original.channel_id != channel_id
                    or self.store.management_version(original) != menu.version):
                raise TicketError("These controls are out of date. Reopen Manage Ticket.")
            channel = await self.management_channel(guild, actor, original)
            if action in ("player", "staff", "hold"):
                result = await reminders.set_wait(self, original, channel, interaction, action)
                menu.stop()
                return result
            if action == "rename":
                name = value.strip().lower()
                if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,99}", name):
                    raise TicketError("Start with a letter or digit. Use only letters, digits, hyphens and underscores.")
                if channel.name != menu.name or name == channel.name:
                    raise TicketError("Check the current channel name and reopen Manage Ticket.")
                self.store.manage(original, actor, interaction.id, rename=(channel.name, name))
                menu.stop()
                await channel.edit(name=name, reason=f"{original.marker}: renamed by staff {actor}")
                refreshed = await self.managed_ticket_channel(guild, original)
                if not refreshed or not self.store.reconcile_rename(original, refreshed):
                    raise TicketError("Rename could not be confirmed. Check the ticket before retrying.")
                return "Ticket renamed.", None
            if action == "assign":
                target = await guild.fetch_member(value)
                if (target.id != value or target.id in (actor, original.owner_id)
                        or target.bot or not self.is_staff(target)):
                    raise TicketError("Choose another authorized staff member who is not the owner.")
            elif action != "unclaim":
                raise TicketError("Unknown ticket action.")
            updated = self.store.manage(original, actor, interaction.id, assignee=value if action == "assign" else None)
            menu.stop()
            await self.refresh(guild, channel, updated)
            return ("Ticket reassigned." if action == "assign" else "Ticket unclaimed."), None

    async def authorize_close(self, guild, actor_id, ticket):
        actor = await guild.fetch_member(actor_id)
        if (guild.id != ticket.guild_id or actor.id != actor_id
                or not self_mgmt.allowed(guild, actor, ticket.owner_id, self.is_staff)):
            raise TicketError("Only support staff can close tickets. Self-closure requires an administrator.")
        if ticket.status != "open":
            raise TicketError("This ticket is no longer open.")

        return self_mgmt.grant(guild, actor) if actor_id == ticket.owner_id else None

    async def confirm_close(self, interaction):
        ticket = self.current(interaction)
        await self.authorize_close(interaction.guild, interaction.user.id, ticket)
        return ("Close this ticket and delete its channel after saving the private transcript?",
                CloseConfirmation(self, ticket, interaction.user.id))

    async def close(self, interaction, original, reason=None, *, selected=None):
        guild = self.guild_for(interaction)
        with self.store.guard(guild.id):
            channel_id = (await self.dashboard_ticket(interaction, selected)).channel_id if selected else interaction.channel_id
            matches = self.store.find("id = %s AND guild_id = %s AND channel_id = %s",
                                      original.id, guild.id, channel_id)
            if not matches or matches[0].welcome_id != original.welcome_id or matches[0].owner_id != original.owner_id:
                raise TicketError("This close confirmation is out of date.")
            ticket = matches[0]
            proof = await self.authorize_close(guild, interaction.user.id, ticket)
            if self.store.departure_state(ticket) in ("pending", "deleting"):
                raise TicketError("This ticket is pending departure cleanup.")
            if await self.managed_ticket_channel(guild, ticket) is None:
                raise TicketError("The original ticket channel is missing.")
            if proof:
                proof = await self.authorize_close(guild, interaction.user.id, ticket)
            ticket = self.store.begin_close(ticket, interaction.user.id, self.config.archive_id, reason=reason, proof=proof)
            ticket = await self.finish_staff_close(guild, ticket)
            if self.store.close_job(ticket).status == "missing":
                return "The ticket channel is already missing. Staff can review the ticket record.", None
            return "Ticket closed, transcript saved and channel deleted.", None

    async def managed_ticket_channel(self, guild, ticket):
        """Never infer a deletion target from the channel name, category or topic alone."""
        protected = {self.config.panel_id, self.config.archive_id, self.config.category_id}
        activity = os.getenv("TICKET_ACTIVITY_CHANNEL_ID", "")
        if activity.isdecimal():
            protected.add(int(activity))
        if (guild.id != self.config.guild_id or guild.id != ticket.guild_id
                or not ticket.channel_id or ticket.channel_id in protected):
            raise TicketError("This channel is not a managed ticket destination.")
        try:
            channel = await self.channel(guild, ticket.channel_id, discord.TextChannel)
        except discord.NotFound as exc:
            if exc.code == 10003:  # Unknown Channel, never a missing archive message or access failure
                return None
            raise
        token = self.store.channel_token(ticket)
        marker = f"{ticket.marker} • {token}" if token else ticket.marker
        if channel.id != ticket.channel_id or channel.guild.id != guild.id or channel.topic != marker:
            raise TicketError("Ticket channel identity changed. Staff must review before deletion.")
        if not token:
            # Legacy tickets have predictable topics. Require the original bot welcome too.
            if not ticket.welcome_id:
                raise TicketError("This legacy ticket has no proof of channel ownership.")
            welcome = await channel.fetch_message(ticket.welcome_id)
            if welcome.author.id != self.bot.user.id or not pcl_ui.marked(welcome, ticket.marker):
                raise TicketError("The original ticket welcome could not be verified.")
        return channel

    async def finish_staff_close(self, guild, ticket):
        """Resume a committed close, including a crash after Discord deleted the channel."""
        current = self.store.find("guild_id=%s AND id=%s", guild.id, ticket.id)
        if not current:
            raise TicketError("Ticket record missing.")
        ticket = current[0]
        job = self.store.close_job(ticket)
        if (not job or job.channel_id != ticket.channel_id or job.archive_id != self.config.archive_id
                or not ticket.closed_by or ticket.guild_id != guild.id
                or (ticket.closed_by == ticket.owner_id and not self.store.committed_self_close(ticket, job.archive_id))):
            raise TicketError("The confirmed channel or archive changed. Staff review is required.")
        if job.status in ("deleted", "missing"):
            return ticket
        if ticket.status not in ("closing", "closed"):
            raise TicketError("This ticket is not closing.")
        try:
            channel = await self.managed_ticket_channel(guild, ticket)
            if channel is None:
                # A crash can occur between a successful DELETE and its database checkpoint.
                self.store.set_close_cleanup(ticket, "deleted" if job.status == "deleting" else "missing")
                return self.store.find("id=%s", ticket.id)[0]
            if ticket.status == "closing":
                ticket = await self.archive(guild, channel, ticket)
                job = self.store.close_job(ticket)
            await self.verify_archive(guild, ticket, job)
            channel = await self.managed_ticket_channel(guild, ticket)
            if channel is None:
                self.store.set_close_cleanup(ticket, "missing")
                return ticket
            self.store.set_close_cleanup(ticket, "deleting")
            await channel.delete(reason=f"{ticket.marker}: closed by {ticket.closed_by}; transcript archived")
            self.store.set_close_cleanup(ticket, "deleted")
            return ticket
        except (TicketError, discord.HTTPException, psycopg.Error, ValueError) as exc:
            stage = "Deletion" if ticket.archive_message_id else "Archival"
            self.store.log(ticket, f"close-cleanup-failure:{stage}", "Ticket cleanup failure",
                           {"Closed by": f"<@{ticket.closed_by}>", "Status": "Pending retry or staff review",
                            "Stage": stage, "Error": type(exc).__name__}, notify=True)
            raise TicketError("Closure recorded. Archival or deletion is pending. Check permissions and ticket markers. "
                              "The bot will retry automatically.") from exc

    def transcript_part(self, message, ticket, number, *, expected_size=None):
        if (message.author.id != self.bot.user.id
                or message.content != f"{ticket.marker} • transcript part {number}"
                or len(message.attachments) != 1):
            raise TicketError("Unverified transcript message. Channel retained.")
        file = message.attachments[0]
        if (file.filename != f"signup-ticket-{ticket.id}-{number}.txt" or file.size <= 0
                or (expected_size is not None and file.size != expected_size)):
            raise TicketError("Unverified transcript attachment. Channel retained.")
        return ArchivePart(message.id, file.id, file.size)

    async def verify_archive(self, guild, ticket, job=None):
        parts = archive_references(ticket, self.config.archive_id, self.store.archive_receipt(ticket), job)
        archive = await self.archive_channel(guild)
        for number, expected in enumerate(parts, 1):
            label = f"Transcript part {number} of {len(parts)}"
            try:
                message = await archive.fetch_message(expected.message_id)
                actual = self.transcript_part(message, ticket, number, expected_size=expected.size)
            except discord.HTTPException as exc:
                raise ArchiveProofError(f"{label} could not be read in the private archive.") from exc
            except TicketError as exc:
                raise ArchiveProofError(f"{label} failed the message or attachment check.") from exc
            if (actual.message_id != expected.message_id
                    or (expected.attachment_id is not None and actual.attachment_id != expected.attachment_id)):
                raise ArchiveProofError(f"{label} has a different message or attachment ID.")
        return len(parts)

    async def archive(self, guild, channel, ticket):
        # Preserve the channel and prevent further posting by ordinary participants.
        overwrites = channel.overwrites
        for target, overwrite in overwrites.items():
            if target.id != guild.me.id:
                overwrite.send_messages = False
                overwrite.add_reactions = False
                overwrite.create_public_threads = False
                overwrite.create_private_threads = False
                overwrite.send_messages_in_threads = False
        if overwrites != channel.overwrites:
            await channel.edit(overwrites=overwrites, reason=f"Closing {ticket.marker}")
        if not ticket.archive_message_id:
            try:
                ticket = await self.refresh(guild, channel, ticket)
                archive = await self.archive_channel(guild)
                parts = await self.save_transcript(channel, archive, ticket)
                ticket = self.store.record_archive(ticket, archive.id, parts)
            except (TicketError, discord.HTTPException, psycopg.Error):
                self.store.log(ticket, "archive-failure", "Transcript archival failure",
                               {"Status": "Pending retry; ticket channel retained"}, notify=True)
                raise
        ticket = await self.refresh(guild, channel, ticket, render_closed=True)
        details = {"Closed by": f"<@{ticket.closed_by}>" if ticket.closed_by else "Automatic • Member departure"}
        if hasattr(ticket.created_at, "timestamp"):
            minutes = max(0, int((discord.utils.utcnow() - ticket.created_at).total_seconds() / 60))
            details["Duration"] = f"{minutes} min"
        return self.store.update(ticket, "status = 'closed', closed_at = CURRENT_TIMESTAMP",
                                 event=("closed", "Ticket closed", details))

    async def save_transcript(self, channel, archive, ticket):
        permissions = channel.permissions_for(channel.guild.me)
        if not permissions.view_channel or not permissions.read_message_history:
            raise TicketError("Cannot read the full ticket history. Channel retained.")
        snapshot = self.store.transcript_parts(ticket)
        if not snapshot:
            snapshot = await self.capture_transcript(channel, ticket)
            self.store.snapshot_transcript(ticket, snapshot)
        uploaded = {}
        prefix = f"{ticket.marker} • transcript part "
        # A failed upload acknowledgement can leave a complete part on Discord.
        async for message in archive.history(limit=None, after=ticket.close_requested_at):
            if message.author.id == self.bot.user.id and message.content.startswith(prefix):
                uploaded[message.content] = message

        parts = []
        for number, data in snapshot:
            if number != len(parts) + 1:
                raise TicketError("Incomplete transcript snapshot. Channel retained.")
            marker = f"{prefix}{number}"
            if marker not in uploaded:
                message = await archive.send(marker, allowed_mentions=NO_MENTIONS, file=discord.File(
                    io.BytesIO(data), filename=f"signup-ticket-{ticket.id}-{number}.txt"
                ))
                uploaded[marker] = message
            parts.append(self.transcript_part(uploaded[marker], ticket, number, expected_size=len(data)))
        return parts

    async def capture_transcript(self, channel, ticket):
        parts = []
        data = bytearray(f"{ticket.marker}\nOwner: {ticket.owner_id}\nClosed by: {ticket.closed_by}\n\n".encode())
        async for message in channel.history(limit=None, oldest_first=True, before=ticket.close_requested_at):
            content = message.content or ""
            if message.author.id == self.bot.user.id:
                content += "\n" + pcl_ui.text(message)
                for embed in message.embeds:
                    content += "\n" + "\n".join(filter(None, [embed.title, embed.description,
                                                                *(f"{field.name}: {field.value}" for field in embed.fields)]))
            line = f"[{message.created_at.isoformat()}] {message.author} ({message.author.id})\n{content}\n\n".encode()
            if len(data) + len(line) > 1_000_000:
                parts.append((len(parts) + 1, bytes(data)))
                data = bytearray()
            data.extend(line)
        parts.append((len(parts) + 1, bytes(data)))
        return parts

    async def signup_saved(self, owner_id):
        guild = self.bot.get_guild(self.config.guild_id)
        if guild is None:
            return
        try:
            with self.store.guard(guild.id):
                for ticket in self.store.active(guild.id, owner_id):
                    if ticket.status == "open":
                        with connect() as conn:
                            reminders.stop(conn, ticket, "Signup or evidence changed")
                        await self.restore(guild, ticket)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            self.error_message(exc)  # Periodic recovery refreshes the checklist on failure.

    async def view_profiles(self, interaction):
        ticket = self.current(interaction)
        actor = await interaction.guild.fetch_member(interaction.user.id)
        if actor.id != ticket.owner_id and not self.is_staff(actor):
            raise TicketError("Only the owner or configured support staff can view these profiles.")
        rows, reasons, _ = intake_display(ticket, get_player(ticket.owner_id))
        links = [row for row in rows if row[0]]
        if not links:
            return "No supported OP.GG profiles have been recorded.", None
        chunks = list(profile_link_chunks(links))
        for chunk in chunks[:-1]:
            await interaction.followup.send(chunk, ephemeral=True, allowed_mentions=NO_MENTIONS, suppress_embeds=True)
        summary = "Review reasons: " + "; ".join(reasons) if reasons else "URLs received; ownership and historical peak are unconfirmed."
        return f"{chunks[-1]}\n{summary[:350]}", None

    def open_ticket_for_channel(self, guild_id, channel_id):
        if guild_id != self.config.guild_id:
            return None
        tickets = self.store.find("guild_id = %s AND channel_id = %s AND status = 'open'", guild_id, channel_id)
        return tickets[0] if tickets else None

    async def verify_ticket(self, interaction):
        ticket = self.current(interaction)
        await self.authorize_close(self.guild_for(interaction), interaction.user.id, ticket)
        if not self.rating_factory:
            raise TicketError("Verification is unavailable. Check native ticket setup.")
        await self.rating_factory(ticket).verify_only(interaction, expected_ticket=ticket)
        return "Verification complete.", None

    async def submit_owner_profile(self, interaction, expected, value):
        profile = parse_profile(value.strip())
        if not profile or not profile.name:
            raise TicketError("Enter one OP.GG League profile URL with your Riot ID and tagline.")
        if not interaction.message or interaction.message.id != expected.welcome_id:
            raise TicketError("Reopen the current registration card to submit a profile.")
        with self.store.guard(expected.guild_id):
            ticket = self.current(interaction)
            if ticket.id != expected.id or not self.signup_is_open(interaction, ticket):
                raise TicketError("Only the owner of this open, unverified ticket can submit a profile.")
            with connect() as conn:
                review = return_state.current(conn, ticket.guild_id, ticket.owner_id)
                if review and review.status != "approved":
                    from returning import retirement_evidence
                    if (review.ticket_id != ticket.id or review.status not in ("pending", "hold")
                            or retirement_evidence(conn, ticket) is None):
                        raise TicketError("Use Review Return for this ticket.")
            changed = save_submission(ticket, interaction, modal_url=profile.url,
                                      existing_verified=any(r.name == "Verified" for r in interaction.user.roles))
            if not changed and review and review.status != "approved":
                # The same identity may already exist on a still-open ticket from before
                # retirement. A fresh owner modal can reconfirm it without deleting history.
                with connect() as conn:
                    if retirement_evidence(conn, ticket) is False:
                        changed = conn.execute("""UPDATE ticket_profiles SET message_id=%s, submitted_at=%s
                            WHERE ticket_id=%s AND identity=%s AND profile_url=%s AND submitted_at < %s""",
                            (interaction.id, interaction.created_at, ticket.id, profile.identity,
                             profile.url, interaction.created_at)).rowcount
                        if changed:
                            conn.execute("UPDATE ticket_intake SET revision=revision+1 WHERE ticket_id=%s", (ticket.id,))
                            ticket_event(conn, ticket, f"reconfirm:{interaction.id}", "Owner reconfirmed OP.GG")
        if changed:
            await self.signup_saved(ticket.owner_id)
        return ("OP.GG received." if changed else "This profile is already recorded."), None

    async def submit_message(self, message, *, edited=False):
        if message.guild is None or message.author.bot:
            return
        if not (getattr(message.channel, "topic", None) or "").startswith("PCL signup ticket #"):
            return
        ticket = self.open_ticket_for_channel(message.guild.id, message.channel.id)
        if ticket is None:
            return
        with connect() as conn:
            job = reminders.waiting(conn, ticket)
            if job and (edited or message.id > job.prompt):
                reminders.stop(conn, ticket, "Player replied" if message.author.id == ticket.owner_id else "Conversation resumed")
        if message.author.id != ticket.owner_id:
            return
        if save_submission(ticket, message, edited=edited,
                           existing_verified=any(role.name == "Verified" for role in getattr(message.author, "roles", ()))):
            await self.signup_saved(ticket.owner_id)

    async def submission_deleted(self, guild_id, channel_id, message_ids):
        ticket = self.open_ticket_for_channel(guild_id, channel_id)
        if ticket is None:
            return
        changed = False
        with connect() as conn:
            for message_id in message_ids:
                changed |= mark_source(conn, ticket, message_id, deleted=True)
        if changed:
            await self.signup_saved(ticket.owner_id)

    async def scan_submissions(self, guild, ticket, *, complete=False):
        if not ticket.channel_id or ticket.status != "open":
            return
        channel = await self.channel(guild, ticket.channel_id, discord.TextChannel)
        with connect() as conn:
            ensure_intake(conn, ticket.id)
            cursor = conn.execute("SELECT scan_cursor FROM ticket_intake WHERE ticket_id = %s", (ticket.id,)).fetchone()[0]
        after = discord.Object(cursor) if cursor else ticket.created_at
        async for message in channel.history(limit=None if complete else 40, oldest_first=True, after=after):
            if message.author.id == ticket.owner_id and not message.author.bot:
                save_submission(ticket, message, existing_verified=any(
                    role.name == "Verified" for role in getattr(message.author, "roles", ())
                ))
            cursor = message.id
        if cursor:
            with connect() as conn:
                conn.execute("UPDATE ticket_intake SET scan_cursor = %s WHERE ticket_id = %s", (cursor, ticket.id))
        # Also revisit known sources in small batches to catch offline edits/deletions.
        with connect() as conn:
            sources = conn.execute("""SELECT message_id, edited FROM ticket_profile_sources
                WHERE ticket_id = %s AND NOT deleted ORDER BY checked_at NULLS FIRST, message_id"""
                                   + ("" if complete else " LIMIT 3"), (ticket.id,)).fetchall()
        for message_id, edited in sources:
            try:
                message = await channel.fetch_message(message_id)
            except discord.NotFound as exc:
                if exc.code != 10008:  # Unknown Message, not missing access or channel.
                    raise
                with connect() as conn:
                    mark_source(conn, ticket, message_id, deleted=True)
            else:
                if message.author.id == ticket.owner_id and message.edited_at is not None:
                    save_submission(ticket, message, edited=not edited)
            with connect() as conn:
                conn.execute("UPDATE ticket_profile_sources SET checked_at = CURRENT_TIMESTAMP WHERE ticket_id = %s AND message_id = %s",
                             (ticket.id, message_id))

    async def verification_completed(self, guild_id, owner_id, actor_id):
        if guild_id != self.config.guild_id:
            return
        try:
            for ticket in self.store.active(guild_id, owner_id):
                if ticket.status == "open" and self.store.departure_state(ticket) != "pending":
                    with connect() as conn:
                        mark_verified(conn, ticket, actor_id)
                        ticket_event(conn, ticket, "verified", "Verification completed", {"Moderator": f"<@{actor_id}>"})
            await self.signup_saved(owner_id)
        except psycopg.Error as exc:
            self.error_message(exc)

    def departure_tickets(self, guild_id, owner_id):
        return self.store.find("guild_id = %s AND owner_id = %s AND status <> 'missing' AND "
                               "NOT EXISTS (SELECT 1 FROM native_ticket_close_cleanup c WHERE c.ticket_id=native_tickets.id) AND "
                               "NOT EXISTS (SELECT 1 FROM native_ticket_departures d WHERE d.ticket_id = native_tickets.id "
                               "AND d.status IN ('deleted', 'missing'))", guild_id, owner_id)

    def departure_owners(self, guild_id):
        with connect() as conn:
            return [row[0] for row in conn.execute("""SELECT DISTINCT owner_id FROM native_tickets t
                WHERE t.guild_id = %s AND t.kind = 'signup' AND t.status <> 'missing'
                AND NOT EXISTS (SELECT 1 FROM native_ticket_close_cleanup c WHERE c.ticket_id=t.id)
                AND NOT EXISTS (
                    SELECT 1 FROM native_ticket_departures d WHERE d.ticket_id = t.id AND d.status IN ('deleted', 'missing')
                )""", (guild_id,)).fetchall()]

    async def handle_membership(self, guild, tickets, present):
        for ticket in tickets:
            try:
                with self.store.guard(guild.id):
                    current = self.departure_tickets(guild.id, ticket.owner_id)
                    ticket = next((item for item in current if item.id == ticket.id), None)
                    if ticket is None:
                        continue
                    if present:
                        if self.store.departure_state(ticket) in ("pending", "deleting"):
                            self.store.set_departure(ticket, "cancelled")
                    else:
                        if self.store.departure_state(ticket) != "deleting":
                            self.store.set_departure(ticket, "pending")
                        await self.cleanup_departure(guild, ticket)
            except (TicketError, discord.HTTPException, psycopg.Error) as exc:
                self.error_message(exc)

    async def cleanup_departure(self, guild, ticket):
        try:
            if await is_present(guild, ticket.owner_id):
                self.store.set_departure(ticket, "cancelled")
                return
            if ticket.channel_id:
                channel = await self.managed_ticket_channel(guild, ticket)
            else:
                channel = await self.find_managed_channel(guild, ticket)
                if channel:
                    ticket = self.store.update(ticket, "channel_id = %s", channel.id)
                    channel = await self.managed_ticket_channel(guild, ticket)
            if channel is None:
                requested = self.store.departure_state(ticket) == "deleting"
                self.store.set_departure(ticket, "deleted" if requested else "missing")
                if ticket.status != "closed":
                    self.store.update(ticket, "status = 'missing'")
                self.store.log(ticket, "departure-missing", "Departure cleanup completed",
                               {"Channel": "Already missing", "Transcript": "Previously archived" if ticket.archive_message_id else "Unavailable"})
                return
            if ticket.status in ("creating", "open"):
                ticket = self.store.update(ticket, "status = 'closing', closed_by = NULL, close_requested_at = CURRENT_TIMESTAMP")
            if ticket.status == "closing":
                ticket = await self.archive(guild, channel, ticket)
            verified_parts = await self.verify_archive(guild, ticket)
            channel = await self.managed_ticket_channel(guild, ticket)
            if channel is None:
                self.store.set_departure(ticket, "missing")
                return
            # Recheck after potentially slow archival, immediately before deletion.
            if await is_present(guild, ticket.owner_id):
                self.store.set_departure(ticket, "cancelled")
                return
            self.store.set_departure(ticket, "deleting")
            await channel.delete(reason=f"{ticket.marker}: member departed; transcript archived")
            self.store.set_departure(ticket, "deleted", verified_parts=verified_parts)
        except ArchiveProofError as exc:
            # A previous deletion failure has its own event. Report lost proof once even after a restart.
            self.store.log(ticket, "departure-archive-check", "Ticket cleanup failure",
                           {"Status": "Channel retained after member departure",
                            "Archive check": str(exc),
                            "Next step": "Check the original files and staff access. Keep the channel until "
                                         "every part is verified. Do not replace files or delete it manually."},
                           notify=True)
            raise
        except (TicketError, discord.HTTPException, psycopg.Error):
            self.store.log(ticket, "departure-failure", "Ticket cleanup failure",
                           {"Status": "Pending retry or staff intervention; no unarchived channel intentionally deleted"}, notify=True)
            raise

    async def recover(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            guild = self.bot.get_guild(self.config.guild_id)
            if guild is not None and self.bot.is_ready():
                try:
                    await self.restore_panel(guild)
                except (TicketError, discord.HTTPException, psycopg.Error, ValueError) as exc:
                    self.error_message(exc)
                try:
                    with connect() as conn:
                        interrupted = conn.execute("""SELECT discord_id FROM pcl_return_reviews
                            WHERE guild_id=%s AND current_cycle AND undo_verified""", (guild.id,)).fetchall()
                    for uid, in interrupted:
                        try:
                            with self.store.guard(guild.id):
                                await return_state.recover_role(guild, uid)
                        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
                            self.error_message(exc)
                    for closed in self.store.pending_deletions(guild.id):
                        try:
                            with self.store.guard(guild.id):
                                await self.finish_staff_close(guild, closed)
                        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
                            self.error_message(exc)
                    for candidate in self.store.active(guild.id):
                        try:
                            with self.store.guard(guild.id):
                                current = self.store.active(guild.id, candidate.owner_id)
                                if current and current[0].id == candidate.id:
                                    ticket = current[0]
                                    if self.store.departure_state(ticket) != "pending":
                                        ticket = await self.restore(guild, ticket)
                                        await self.scan_submissions(guild, ticket)
                                        try:
                                            await reminders.process(self, guild, ticket)
                                        except (TicketError, discord.HTTPException, OSError, psycopg.Error) as exc:
                                            with connect() as conn:
                                                job = reminders.waiting(conn, ticket)
                                                if job:
                                                    if isinstance(exc, (TicketError, discord.Forbidden, discord.NotFound)):
                                                        reminders.stop(conn, ticket, "Staff review required before restarting")
                                                    ticket_event(conn, ticket, f"wait-blocked:{job.cycle}:{job.stage}",
                                                                 "Ticket reminders blocked", {"Actor": "System",
                                                                 "Check": self.error_message(exc)}, notify=True)
                        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
                            self.error_message(exc)
                except psycopg.Error as exc:
                    self.error_message(exc)
            await asyncio.sleep(120)
