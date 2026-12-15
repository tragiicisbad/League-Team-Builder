"""Ticket account evidence and manual-review state."""

import json
import os

from database import connect
from opgg_profiles import profiles_from_message
from profile_accounts import approved_elsewhere
from ticket_activity import record_event
import self_management as self_mgmt


def setup_intake(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS ticket_ratings (
        ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id),
        peak TEXT, ratings TEXT NOT NULL, revision INTEGER NOT NULL, review_key TEXT, manual_override BOOLEAN NOT NULL DEFAULT FALSE
    )""")
    # Upgrade pre-release pilot schemas. Older reviews must be reconfirmed.
    columns = conn.execute("SELECT * FROM ticket_ratings LIMIT 0").description
    if "review_key" not in {column[0] for column in columns}:
        conn.execute("ALTER TABLE ticket_ratings ADD COLUMN IF NOT EXISTS review_key TEXT")
    if "manual_override" not in {column[0] for column in columns}:
        conn.execute("ALTER TABLE ticket_ratings ADD COLUMN IF NOT EXISTS manual_override BOOLEAN NOT NULL DEFAULT FALSE")
    conn.execute("""CREATE TABLE IF NOT EXISTS ticket_intake (
        ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id),
        revision INTEGER NOT NULL DEFAULT 0, scan_cursor BIGINT,
        preferences TEXT, verified_by BIGINT
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ticket_profiles (
        ticket_id BIGINT REFERENCES native_tickets(id), identity TEXT,
        original_url TEXT NOT NULL, profile_url TEXT, region TEXT, game_name TEXT, tag_line TEXT,
        message_id BIGINT NOT NULL, submitted_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (ticket_id, identity)
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ticket_profile_sources (
        ticket_id BIGINT REFERENCES native_tickets(id), message_id BIGINT,
        edited BOOLEAN NOT NULL DEFAULT FALSE, deleted BOOLEAN NOT NULL DEFAULT FALSE,
        checked_at TIMESTAMPTZ,
        PRIMARY KEY (ticket_id, message_id)
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ticket_review_reasons (
        ticket_id BIGINT REFERENCES native_tickets(id), reason TEXT,
        PRIMARY KEY (ticket_id, reason)
    )""")


def ensure_intake(conn, ticket_id):
    conn.execute("INSERT INTO ticket_intake (ticket_id) VALUES (%s) ON CONFLICT DO NOTHING", (ticket_id,))


def mark_verified(conn, ticket, actor):
    ensure_intake(conn, ticket.id)
    conn.execute("UPDATE ticket_intake SET verified_by=%s WHERE ticket_id=%s AND verified_by IS NULL",
                 (actor, ticket.id))


def ticket_event(conn, ticket, key, title, details=None, *, notify=False):
    fields = {"Ticket": f"#{ticket.id} • <#{ticket.channel_id}>" if ticket.channel_id else f"#{ticket.id}",
              "Creator": f"<@{ticket.owner_id}> (`{ticket.owner_id}`)",
              "Created": f"<t:{int(ticket.created_at.timestamp())}:R>" if hasattr(ticket.created_at, "timestamp") else str(ticket.created_at)}
    if ticket.claimed_by:
        fields["Claimed by"] = f"<@{ticket.claimed_by}>"
    if ticket.archive_message_id:
        archive = os.getenv("NATIVE_TICKETS_ARCHIVE_CHANNEL_ID", "")
        fields["Transcript"] = (f"[Staff archive](https://discord.com/channels/{ticket.guild_id}/{archive}/{ticket.archive_message_id})"
                                if archive.isdecimal() else str(ticket.archive_message_id))
    fields.update(details or {})
    if fields.get("Moderator") == f"<@{ticket.owner_id}>":
        fields.update(self_mgmt.audit(ticket.owner_id, ticket.owner_id))
    record_event(conn, f"ticket:{ticket.id}:{key}", ticket.guild_id, title, fields, notify=notify)


def add_review(conn, ticket, reason):
    existed = conn.execute("SELECT 1 FROM ticket_review_reasons WHERE ticket_id = %s LIMIT 1", (ticket.id,)).fetchone()
    changed = conn.execute("INSERT INTO ticket_review_reasons VALUES (%s, %s) ON CONFLICT DO NOTHING",
                           (ticket.id, reason)).rowcount
    if changed:
        if reason == "Multiple distinct accounts":
            ticket_event(conn, ticket, "multiple", "Multiple distinct accounts detected", {"Action": "Review all submitted profiles"})
        ticket_event(conn, ticket, f"review:{reason}", "Manual review required", {"Reason": reason}, notify=not existed)
    return bool(changed)


def save_submission(ticket, message, *, edited=False, existing_verified=False, modal_url=None):
    profiles, invalid = profiles_from_message(modal_url or message.content)
    with connect() as conn:
        current = conn.execute("SELECT status FROM native_tickets WHERE id = %s FOR UPDATE", (ticket.id,)).fetchone()
        departure = conn.execute("SELECT status FROM native_ticket_departures WHERE ticket_id = %s", (ticket.id,)).fetchone()
        if not current or current[0] != "open" or departure == ("pending",):
            return False
        if edited:
            changed = mark_source(conn, ticket, message.id, deleted=False)
        else:
            changed = False
        if not profiles and not invalid:
            return changed
        ensure_intake(conn, ticket.id)
        # Modal evidence uses the interaction snowflake and timestamp. Only chat
        # messages can subsequently be edited or deleted by the submitter.
        if not modal_url:
            conn.execute("INSERT INTO ticket_profile_sources (ticket_id, message_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                         (ticket.id, message.id))
        for profile in profiles:
            inserted = conn.execute("""INSERT INTO ticket_profiles VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING""", (ticket.id, profile.identity, profile.original, profile.url, profile.region,
                                             profile.name, profile.tag, message.id, message.created_at)).rowcount
            if not inserted:
                continue
            changed = True
            ticket_event(conn, ticket, f"profile:{profile.identity}", "OP.GG submission received", {"Profile": profile.url})
            if profile.name is None:
                add_review(conn, ticket, "Account identity could not be read from the link")
            elif approved_elsewhere(conn, ticket.owner_id, profile.name, profile.tag) or conn.execute("""SELECT 1 FROM riot_accounts WHERE discord_id <> %s
                    AND lower(game_name) = %s AND lower(tag_line) = %s LIMIT 1""",
                              (ticket.owner_id, profile.name.lower(), profile.tag.lower())).fetchone():
                add_review(conn, ticket, "Submitted Riot ID matches an existing account association")
        for url in invalid:
            inserted = conn.execute("""INSERT INTO ticket_profiles (ticket_id, identity, original_url, message_id, submitted_at)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                                    (ticket.id, f"invalid:{url}", url, message.id, message.created_at)).rowcount
            changed |= bool(inserted)
        if conn.execute("SELECT count(*) FROM ticket_profiles WHERE ticket_id = %s AND game_name IS NOT NULL",
                        (ticket.id,)).fetchone()[0] > 1:
            changed |= add_review(conn, ticket, "Multiple distinct accounts")
        # A history scan sees today's roles, even on pre-verification messages.
        # Replaying already reviewed evidence must not create a new exception.
        if existing_verified and (changed or not conn.execute(
                "SELECT verified_by FROM ticket_intake WHERE ticket_id=%s", (ticket.id,)).fetchone()[0]):
            changed |= add_review(conn, ticket, "Player already has the Verified role")
        if changed:
            conn.execute("UPDATE ticket_intake SET revision = revision + 1 WHERE ticket_id = %s", (ticket.id,))
        return changed


def mark_source(conn, ticket, message_id, *, deleted):
    column = "deleted" if deleted else "edited"
    updated = conn.execute(f"UPDATE ticket_profile_sources SET {column} = TRUE WHERE ticket_id = %s AND message_id = %s AND NOT {column}",
                           (ticket.id, message_id)).rowcount
    if not updated:
        return False
    if conn.execute("SELECT 1 FROM ticket_profiles WHERE ticket_id = %s AND message_id = %s AND profile_url IS NOT NULL LIMIT 1",
                    (ticket.id, message_id)).fetchone():
        add_review(conn, ticket, "Profile submission message was edited or deleted")
        conn.execute("UPDATE ticket_intake SET revision = revision + 1 WHERE ticket_id = %s", (ticket.id,))
    return True


def intake_display(ticket, player):
    with connect() as conn:
        ensure_intake(conn, ticket.id)
        preferences = json.dumps([player.get(role) for role in ("primary_role", "secondary_role", "avoided_role")]) if player else None
        conn.execute("""UPDATE ticket_intake SET preferences = %s, revision = revision + 1
                        WHERE ticket_id = %s AND preferences IS DISTINCT FROM %s""",
                     (preferences, ticket.id, preferences))
        profiles = conn.execute("""SELECT profile_url, region, game_name, tag_line FROM ticket_profiles
                                  WHERE ticket_id = %s ORDER BY submitted_at, identity""", (ticket.id,)).fetchall()
        reasons = conn.execute("SELECT reason FROM ticket_review_reasons WHERE ticket_id = %s ORDER BY reason",
                               (ticket.id,)).fetchall()
        verified = conn.execute("SELECT verified_by FROM ticket_intake WHERE ticket_id = %s", (ticket.id,)).fetchone()[0]
        return profiles, [reason[0] for reason in reasons], bool(verified)


def peak_evidence(ticket, conn=None):
    """Read calculator evidence without creating or changing onboarding state."""
    if conn is None:
        with connect() as db:
            return peak_evidence(ticket, db)
    revision = conn.execute("SELECT revision FROM ticket_intake WHERE ticket_id = %s", (ticket.id,)).fetchone()
    profiles = conn.execute("""SELECT profile_url, region, game_name, tag_line FROM ticket_profiles
        WHERE ticket_id = %s AND profile_url IS NOT NULL ORDER BY submitted_at, identity""", (ticket.id,)).fetchall()
    reasons = conn.execute("SELECT reason FROM ticket_review_reasons WHERE ticket_id = %s ORDER BY reason",
                           (ticket.id,)).fetchall()
    return tuple(profiles), tuple(reason[0] for reason in reasons), revision[0] if revision else 0
