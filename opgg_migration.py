"""Persist the grace-period cutoff before changing Discord roles."""

from uuid import uuid4


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS opgg_sunset_done (
        guild_id BIGINT PRIMARY KEY, finished_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS opgg_retired_members (
        guild_id BIGINT NOT NULL, discord_id BIGINT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
        completed BOOLEAN NOT NULL DEFAULT FALSE,
        PRIMARY KEY (guild_id, discord_id)
    )""")


def enroll(db, member, verified: bool) -> bool:
    """Called under the ticket guard. Commit before revoking roles.

    Repeated cleanup must neither reset a review in progress nor revoke access
    after a successful re-verification. Only registered players need a return
    cycle. A stray marker without a player record uses ordinary signup.
    """
    if member.bot:
        return False
    key = (member.guild.id, member.id)
    # A stale marker must never override a submitted or approved account.
    # The latest attempt wins over an older rejection. Unknown states fail safe.
    if db.execute("SELECT 1 FROM approved_opgg_profiles WHERE discord_id=%s",
                  (member.id,)).fetchone():
        return False
    latest = db.execute("""SELECT status FROM opgg_player_submissions
        WHERE guild_id=%s AND player_id=%s ORDER BY id DESC LIMIT 1""", key).fetchone()
    if latest and latest[0] != "rejected":
        return False
    if not db.execute("SELECT 1 FROM players WHERE discord_id=%s FOR UPDATE", (member.id,)).fetchone():
        # No history to resume. A later ordinary signup must not inherit this cutoff.
        return True
    inserted = db.execute("""INSERT INTO opgg_retired_members (guild_id, discord_id)
        VALUES (%s, %s) ON CONFLICT (guild_id, discord_id) DO NOTHING
        RETURNING discord_id""", key).fetchone()
    if not inserted:
        row = db.execute("""SELECT completed FROM opgg_retired_members
            WHERE guild_id=%s AND discord_id=%s FOR UPDATE""", key).fetchone()
        return not row[0]

    joined = member.joined_at
    if joined is None or joined.utcoffset() is None:
        raise ValueError("Cannot start return review without Discord membership time.")
    current = db.execute("""SELECT cycle, status, moderation FROM pcl_return_reviews
        WHERE guild_id=%s AND discord_id=%s AND current_cycle FOR UPDATE""", key).fetchone()
    if current and current[1] != "approved":
        # Preserve holds, denials, moderation, reassessment and the ticket binding.
        # Invalidate any approval snapshot taken before the cutoff.
        db.execute("""UPDATE pcl_return_reviews SET
            status=CASE WHEN status IN ('away','syncing') THEN 'pending' ELSE status END,
            joined=%s, reviewed_key=NULL, rank_key=NULL, version=version+1,
            updated_at=CURRENT_TIMESTAMP WHERE cycle=%s""", (joined, current[0]))
    else:
        if current:
            db.execute("UPDATE pcl_return_reviews SET current_cycle=FALSE WHERE cycle=%s", (current[0],))
        moderation = "restricted" if current and current[2] == "restricted" else "unchecked"
        db.execute("""INSERT INTO pcl_return_reviews
            (cycle, guild_id, discord_id, joined, previous_verified, status, moderation)
            VALUES (%s, %s, %s, %s, %s, 'pending', %s)""",
                   (uuid4().hex, *key, joined, verified, moderation))
    return True
