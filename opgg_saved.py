"""Staff-reviewed publication for the verified missing-account tracker."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import logging
from uuid import uuid4

import psycopg

from database import ACTIVE_LEADERBOARD_PLAYER, connect
from opgg_profiles import parse_profile
from profile_accounts import (ProfileLinkError, approve_profile, lock_account_links,
                              public_profile_owner_conflict)
import self_management
from ticket_activity import record_event


@dataclass(frozen=True)
class SavedLink:
    reason: str
    url: str | None = None
    submission_id: int | None = None
    ticket_review: tuple[int, int, int] | None = None


def saved_links(conn, ids, guild_id, staff_id, proof, *, publishing=False):
    """Return only display-safe reasons and URLs cleared for public linking."""
    ids = list(ids)
    if not ids:
        return {}
    result = dict.fromkeys(ids, SavedLink("Registration or membership changed"))
    active = conn.execute(f"""SELECT p.discord_id, a.discord_id FROM players p
        LEFT JOIN approved_opgg_profiles a ON p.discord_id = a.discord_id
        WHERE p.discord_id = ANY(%s) AND {ACTIVE_LEADERBOARD_PLAYER}""", (ids, guild_id)).fetchall()
    submissions = defaultdict(list)
    owners = defaultdict(set)
    evidence = defaultdict(set)
    approved_tickets = {}
    review = set()
    tickets, panel = conn.execute("""SELECT to_regclass('ticket_profiles') IS NOT NULL,
        to_regclass('opgg_player_submissions') IS NOT NULL""").fetchone()
    if tickets:
        if publishing:
            # Ticket intake locks its parent row before accepting additional evidence.
            conn.execute("""SELECT id FROM native_tickets WHERE guild_id=%s AND owner_id = ANY(%s)
                AND status='open' ORDER BY id FOR UPDATE""", (guild_id, ids))
        # Verification alone can be a role-only action. Match the staff save
        # to the evidence revision and exclude manual no-account overrides.
        rows = conn.execute("""
            WITH evidence AS (
                SELECT t.owner_id AS uid, t.id, e.profile_url
                FROM native_tickets t JOIN ticket_profiles e ON e.ticket_id=t.id
                WHERE t.guild_id=%s AND t.owner_id = ANY(%s)
                UNION ALL
                SELECT s.player_id, t.id, s.profile_url FROM staff_opgg_evidence s
                LEFT JOIN native_tickets t ON t.id=s.ticket_scope AND t.owner_id=s.player_id
                WHERE (s.ticket_scope=0 OR t.guild_id=%s) AND s.player_id = ANY(%s)
            )
            SELECT e.uid, e.profile_url, e.id, i.verified_by, r.revision,
                   EXISTS (SELECT 1 FROM ticket_review_reasons f WHERE f.ticket_id=e.id)
            FROM evidence e LEFT JOIN ticket_intake i ON i.ticket_id=e.id
            LEFT JOIN ticket_ratings r ON r.ticket_id=e.id AND r.revision=i.revision
                AND NOT r.manual_override
            ORDER BY e.id""", (guild_id, ids, guild_id, ids)).fetchall()
        for uid, url, ticket, reviewer, revision, flagged in rows:
            profile = parse_profile(url or "")
            evidence[uid].add(profile.identity if profile and profile.name else None)
            if flagged:
                review.add(uid)
            if profile and profile.name and reviewer and revision is not None:
                approved_tickets[uid] = (profile, (ticket, revision, reviewer))
                owners[f"{profile.name.lower()}#{profile.tag.lower()}"].add(uid)
    if panel:
        for uid, sid, url, key, status, reviewer, reviewed in conn.execute("""
            SELECT player_id,id,url,account_key,status,reviewer_id,reviewed_at
            FROM opgg_player_submissions WHERE guild_id=%s AND player_id = ANY(%s)
            ORDER BY id DESC""", (guild_id, ids)).fetchall():
            submissions[uid].append((sid, url, key, status, reviewer, reviewed))
            if status == "approved":
                owners[key].add(uid)
        for key, uid in conn.execute("""SELECT DISTINCT account_key, player_id
            FROM opgg_player_submissions WHERE guild_id=%s AND status IN ('approved','pending')
            AND account_key = ANY(%s)""", (guild_id, list(owners))).fetchall():
            owners[key].add(uid)

    # A different ticket owner can also claim the same Riot ID, even outside
    # the verified roster. Read only matching keys, never their ticket contents.
    if tickets and owners:
        for key, uid in conn.execute("""SELECT lower(e.game_name)||'#'||lower(e.tag_line), t.owner_id
            FROM ticket_profiles e JOIN native_tickets t ON t.id=e.ticket_id
            WHERE t.guild_id=%s AND lower(e.game_name)||'#'||lower(e.tag_line) = ANY(%s)
            UNION
            SELECT lower(s.game_name)||'#'||lower(s.tag_line), s.player_id FROM staff_opgg_evidence s
            LEFT JOIN native_tickets t ON t.id=s.ticket_scope AND t.owner_id=s.player_id
            WHERE (s.ticket_scope=0 OR t.guild_id=%s) AND lower(s.game_name)||'#'||lower(s.tag_line) = ANY(%s)""",
                                     (guild_id, list(owners), guild_id, list(owners))).fetchall():
            owners[key].add(uid)

    for uid, linked in active:
        private = evidence[uid]
        history = submissions[uid]
        if linked is not None:
            reason = "Already linked"
        elif uid in review or len(private) > 1:
            reason = "Account review required"
        elif None in private:
            reason = "Invalid saved URL"
        elif not history and uid not in approved_tickets:
            reason = "No matching staff review" if private else "No saved link"
        else:
            sid = ticket_review = None
            if history:
                sid, url, key, status, reviewer, reviewed = history[0]
                if status != "approved" or not reviewer or not reviewed:
                    result[uid] = SavedLink({"pending": "Pending review", "rejected": "Rejected"}.get(
                        status, "No staff approval"))
                    continue
                profile = parse_profile(url)
                if not profile or not profile.name or key != f"{profile.name.lower()}#{profile.tag.lower()}":
                    result[uid] = SavedLink("Invalid saved URL or identity")
                    continue
            else:
                profile, ticket_review = approved_tickets[uid]
                key = f"{profile.name.lower()}#{profile.tag.lower()}"
            if private - {profile.identity} or any(
                    row[3] == "approved" and row[1] != profile.url for row in history[1:]):
                reason = "Multiple accounts need review"
            elif uid == staff_id and not self_management.authorized(proof, guild_id, uid):
                reason = "Another staff member required"
            elif owners[key] != {uid} or public_profile_owner_conflict(conn, uid, profile):
                reason = "Ownership conflict"
            elif conn.execute("""SELECT 1 FROM (SELECT profile_url FROM approved_opgg_profile_audit
                    WHERE discord_id=%s ORDER BY id DESC LIMIT 1) latest WHERE profile_url <> %s""",
                              (uid, profile.url)).fetchone():
                reason = "Public link removed or changed"
            else:
                result[uid] = SavedLink("Ready", profile.url, sid, ticket_review)
                continue
        result[uid] = SavedLink(reason)
    return result


def preview_saved(ids, guild_id, staff_id, proof):
    with connect() as conn:
        return saved_links(conn, ids, guild_id, staff_id, proof)


def publish_saved(preview, verified, guild_id, staff_id, proof):
    outcomes = {}
    with connect() as conn:
        lock_account_links(conn)
        targets = [uid for uid, link in preview.items() if link.url and uid in verified]
        current = saved_links(conn, targets, guild_id, staff_id, proof, publishing=True)
        for uid, link in preview.items():
            if not link.url:
                outcomes[uid] = link.reason
            elif uid not in current:
                outcomes[uid] = "No longer verified or present"
            elif current[uid] != link:
                outcomes[uid] = current[uid].reason if not current[uid].url else "Approval changed"
            else:
                try:
                    with conn.transaction():
                        approve_profile(uid, staff_id, link.url, None, guild_id=guild_id, conn=conn, proof=proof)
                except ProfileLinkError:
                    outcomes[uid] = "Association changed"
                except psycopg.Error as exc:
                    logging.warning("Saved OP.GG publication failed (%s)", type(exc).__name__)
                    outcomes[uid] = "Failed"
                else:
                    outcomes[uid] = "Published"
        counts = Counter(outcomes.values())
        record_event(conn, f"bulk-opgg:{uuid4().hex}", guild_id, "Saved OP.GG publication",
                     {"Staff": f"<@{staff_id}>", "Published": counts["Published"], "Failed": counts["Failed"],
                      "Skipped": len(preview) - counts["Published"] - counts["Failed"]})
    return outcomes
