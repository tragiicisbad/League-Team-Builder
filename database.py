from contextlib import contextmanager, nullcontext
import json
import os
from datetime import datetime

import psycopg
from psycopg.rows import tuple_row


DATABASE_URL = os.getenv("DATABASE_URL")


# Database access and schema creation.
def connect():
    if not DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is missing. Add PostgreSQL to Railway and attach DATABASE_URL to the bot service."
        )

    return psycopg.connect(DATABASE_URL, row_factory=tuple_row)


def membership_guild_id():
    value = os.getenv("PCL_MEMBERSHIP_GUILD_ID") or os.getenv("NATIVE_TICKETS_GUILD_ID") or ""
    return int(value) if value.isdecimal() and 0 < int(value) < 2**63 else None


ACTIVE_LEADERBOARD_PLAYER = """NOT EXISTS (
    SELECT 1 FROM pcl_membership m
    WHERE m.guild_id = %s AND m.discord_id = p.discord_id AND NOT m.present
)"""


DISCORD_LEADERBOARD_PLAYER = """NOT EXISTS (
    SELECT 1 FROM pcl_membership m
    WHERE m.guild_id = %s AND m.discord_id = p.discord_id AND (NOT m.present OR EXISTS (
        SELECT 1 FROM pcl_return_reviews r WHERE r.guild_id=m.guild_id AND r.discord_id=m.discord_id
        AND r.current_cycle AND r.status <> 'approved'))
)"""


# Parameters are guild, guild and a complete snapshot of Verified human member IDs.
SEASONAL_PLAYER = f"""{DISCORD_LEADERBOARD_PLAYER}
    AND NOT EXISTS (SELECT 1 FROM pcl_return_reviews r WHERE r.guild_id=%s
        AND r.discord_id=p.discord_id AND r.current_cycle AND r.status <> 'approved')
    AND p.discord_id NOT BETWEEN 900001 AND 900010
    AND p.discord_id=ANY(%s::bigint[])"""


def ensure_mayram_schema(executor):
    executor.execute('CREATE TABLE IF NOT EXISTS mayram_players (discord_id BIGINT PRIMARY KEY, name TEXT NOT NULL DEFAULT \'Player\', rating INTEGER NOT NULL DEFAULT 1000, wins INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0)')
    # Earlier Mayrams tables required name and did not have streaks.
    executor.execute("ALTER TABLE mayram_players ADD COLUMN IF NOT EXISTS name TEXT NOT NULL DEFAULT 'Player'")
    executor.execute("ALTER TABLE mayram_players ALTER COLUMN name SET DEFAULT 'Player'")
    executor.execute('ALTER TABLE mayram_players ADD COLUMN IF NOT EXISTS streak INTEGER NOT NULL DEFAULT 0')
    executor.execute('ALTER TABLE mayram_players ALTER COLUMN rating SET DEFAULT 1000')


def setup_database():
    """
    Creates the tables used by the bot. The ALTER statements keep older
    deployments compatible when new columns are added.
    """
    from profile_accounts import setup_approved_profiles

    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""CREATE TABLE IF NOT EXISTS pcl_membership (
        guild_id BIGINT, discord_id BIGINT, present BOOLEAN NOT NULL,
        checked_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
        generation INTEGER NOT NULL DEFAULT 1, PRIMARY KEY (guild_id, discord_id)
    )""")

    import return_state
    return_state.setup(cursor)
    ensure_mayram_schema(cursor)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS players (
        discord_id BIGINT PRIMARY KEY,
        name TEXT NOT NULL,
        rank TEXT NOT NULL,
        rating INTEGER NOT NULL,
        top_rating INTEGER NOT NULL,
        jungle_rating INTEGER NOT NULL,
        mid_rating INTEGER NOT NULL,
        adc_rating INTEGER NOT NULL,
        support_rating INTEGER NOT NULL,
        primary_role TEXT NOT NULL,
        secondary_role TEXT NOT NULL,
        avoided_role TEXT DEFAULT 'None',
        wins INTEGER DEFAULT 0,
        losses INTEGER DEFAULT 0,
        streak INTEGER DEFAULT 0,
        season_rating_change INTEGER DEFAULT 0,
        coins BIGINT DEFAULT 0
    )
    """)

    cursor.execute("""
    ALTER TABLE players
    ADD COLUMN IF NOT EXISTS third_role TEXT,
    ADD COLUMN IF NOT EXISTS avoided_role TEXT DEFAULT 'None'
    """)

    cursor.execute("""
    ALTER TABLE players
    ADD COLUMN IF NOT EXISTS wins INTEGER DEFAULT 0
    """)

    cursor.execute("""
    ALTER TABLE players
    ADD COLUMN IF NOT EXISTS losses INTEGER DEFAULT 0
    """)

    cursor.execute("""
    ALTER TABLE players
    ADD COLUMN IF NOT EXISTS streak INTEGER DEFAULT 0
    """)

    # New lane counters start neutral. Existing streaks remain overall records.
    cursor.execute("""
    ALTER TABLE players
        ADD COLUMN IF NOT EXISTS top_streak INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS jungle_streak INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS mid_streak INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS adc_streak INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS support_streak INTEGER NOT NULL DEFAULT 0
    """)

    cursor.execute("""
    ALTER TABLE players
    ADD COLUMN IF NOT EXISTS season_rating_change INTEGER DEFAULT 0
    """)

    cursor.execute("""
    ALTER TABLE players
    ADD COLUMN IF NOT EXISTS coins BIGINT DEFAULT 0
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS matches (
        id SERIAL PRIMARY KEY,
        date_played TEXT NOT NULL,
        winner TEXT NOT NULL,
        blue_team TEXT NOT NULL,
        red_team TEXT NOT NULL,
        blue_rating INTEGER NOT NULL,
        red_rating INTEGER NOT NULL,
        rating_change INTEGER NOT NULL
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS season_player_history (
        id SERIAL PRIMARY KEY,
        season_name TEXT NOT NULL,
        archived_at TEXT NOT NULL,
        discord_id BIGINT NOT NULL,
        name TEXT NOT NULL,
        rank TEXT NOT NULL,
        rating INTEGER NOT NULL,
        top_rating INTEGER NOT NULL,
        jungle_rating INTEGER NOT NULL,
        mid_rating INTEGER NOT NULL,
        adc_rating INTEGER NOT NULL,
        support_rating INTEGER NOT NULL,
        primary_role TEXT NOT NULL,
        secondary_role TEXT NOT NULL,
        avoided_role TEXT DEFAULT 'None',
        wins INTEGER DEFAULT 0,
        losses INTEGER DEFAULT 0,
        streak INTEGER DEFAULT 0,
        season_rating_change INTEGER DEFAULT 0,
        coins BIGINT DEFAULT 0
    )
    """)

    # Pre-counter installations already have the archive table. Leave unknown
    # historical values NULL. Each new archive explicitly copies both counters.
    cursor.execute("""
    ALTER TABLE season_player_history
        ADD COLUMN IF NOT EXISTS season_rating_change INTEGER,
        ADD COLUMN IF NOT EXISTS coins BIGINT
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS season_match_history (
        id SERIAL PRIMARY KEY,
        season_name TEXT NOT NULL,
        archived_at TEXT NOT NULL,
        original_match_id INTEGER NOT NULL,
        date_played TEXT NOT NULL,
        winner TEXT NOT NULL,
        blue_team TEXT NOT NULL,
        red_team TEXT NOT NULL,
        blue_rating INTEGER NOT NULL,
        red_rating INTEGER NOT NULL,
        rating_change INTEGER NOT NULL
    )
    """)

    # Preserve the display-only roster format consumed by Discord and the website.
    # Parallel arrays are in team order (five Blue, then five Red).
    for table in ("matches", "season_match_history"):
        cursor.execute(f"""ALTER TABLE {table}
            ADD COLUMN IF NOT EXISTS relationship_ids BIGINT[],
            ADD COLUMN IF NOT EXISTS relationship_roles TEXT[],
            ADD COLUMN IF NOT EXISTS relationship_mode TEXT,
            ADD COLUMN IF NOT EXISTS captain_ids BIGINT[],
            ADD COLUMN IF NOT EXISTS draft_record JSONB,
            ADD COLUMN IF NOT EXISTS match_snapshot JSONB""")
        cursor.execute(f"""CREATE INDEX IF NOT EXISTS {table}_relationship_ids
            ON {table} USING gin (relationship_ids)""")
    cursor.execute("""CREATE INDEX IF NOT EXISTS season_relationship_key
        ON season_match_history (original_match_id, season_name, archived_at)""")

    cursor.execute("ALTER TABLE matches ADD COLUMN IF NOT EXISTS result_review JSONB")

    # Only the live analytics projection follows result deletion and rollover.
    # The independent append-only ledger survives both.
    cursor.execute("""CREATE TABLE IF NOT EXISTS history_links (
        live_id INTEGER UNIQUE REFERENCES matches(id) ON DELETE CASCADE,
        archive_id INTEGER UNIQUE REFERENCES season_match_history(id) ON DELETE CASCADE,
        source_key INTEGER GENERATED ALWAYS AS (coalesce(live_id, -archive_id)) STORED PRIMARY KEY,
        fingerprint TEXT NOT NULL, decisions JSONB NOT NULL DEFAULT '{}',
        batch TEXT, identities BIGINT[], provenance TEXT[],
        CHECK (num_nonnulls(live_id, archive_id)=1),
        CHECK (batch IS NULL OR (cardinality(identities)=10 AND cardinality(provenance)=10))
    )""")
    cursor.execute("CREATE INDEX IF NOT EXISTS history_ids ON history_links USING gin (identities)")
    cursor.execute("""CREATE TABLE IF NOT EXISTS history_events (
        id BIGSERIAL PRIMARY KEY, happened TIMESTAMPTZ NOT NULL DEFAULT now(),
        actor BIGINT NOT NULL, action TEXT NOT NULL, batch TEXT, affected INTEGER NOT NULL,
        detail JSONB NOT NULL
    )""")
    cursor.execute("""CREATE UNIQUE INDEX IF NOT EXISTS history_batch_once
        ON history_events(batch) WHERE action='apply'""")
    cursor.execute("""CREATE OR REPLACE FUNCTION preserve_history_events() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
            RAISE EXCEPTION 'Recovery events are append-only';
        END $$""")
    cursor.execute("""CREATE OR REPLACE TRIGGER history_events_append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON history_events
        FOR EACH STATEMENT EXECUTE FUNCTION preserve_history_events()""")

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS betting_matches (
        id SERIAL PRIMARY KEY,
        created_at TEXT NOT NULL,
        closes_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open',
        blue_team TEXT NOT NULL,
        red_team TEXT NOT NULL,
        blue_pool BIGINT DEFAULT 0,
        red_pool BIGINT DEFAULT 0,
        winner TEXT,
        message_id BIGINT,
        channel_id BIGINT
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS bets (
        id SERIAL PRIMARY KEY,
        betting_match_id INTEGER NOT NULL REFERENCES betting_matches(id) ON DELETE CASCADE,
        discord_id BIGINT NOT NULL,
        side TEXT NOT NULL,
        amount BIGINT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(betting_match_id, discord_id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS betting_payouts (
        id SERIAL PRIMARY KEY,
        betting_match_id INTEGER NOT NULL REFERENCES betting_matches(id) ON DELETE CASCADE,
        discord_id BIGINT NOT NULL,
        amount BIGINT NOT NULL,
        reason TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """)

    from ticket_activity import setup_activity
    from opgg_submissions import setup_submission_storage
    setup_activity(cursor)
    setup_submission_storage(cursor)
    cursor.execute("""CREATE TABLE IF NOT EXISTS pending_rating_sync (
        discord_id BIGINT PRIMARY KEY, guild_id BIGINT NOT NULL,
        operation TEXT NOT NULL UNIQUE, payload TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS rating_sync_recovery (
        operation TEXT PRIMARY KEY, guild_id BIGINT NOT NULL, discord_id BIGINT NOT NULL,
        actor BIGINT NOT NULL, outcome TEXT NOT NULL, payload TEXT NOT NULL,
        original_at TIMESTAMPTZ NOT NULL, resolved_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")
    setup_approved_profiles(cursor)
    from seasonal_title_storage import setup as setup_titles
    setup_titles(cursor)
    import rematch_store
    rematch_store.setup(cursor)
    import wrapped_store
    wrapped_store.setup(cursor)
    import season_management
    season_management.setup(cursor)
    import community_store
    cursor.execute(community_store.SCHEMA)
    conn.commit()
    conn.close()


def make_role_ratings(base_rating, primary_role, secondary_role):
    """
    Initializes role ratings from the player's starting overall rating.
    Preferred roles start higher; off-roles start lower.
    """
    ratings = {
        "Top": max(0, base_rating - 250),
        "Jungle": max(0, base_rating - 250),
        "Mid": max(0, base_rating - 250),
        "ADC": max(0, base_rating - 250),
        "Support": max(0, base_rating - 250)
    }

    if primary_role == "Fill":
        for role in ratings:
            ratings[role] = base_rating
    else:
        ratings[primary_role] = base_rating

    if secondary_role == "Fill":
        for role in ratings:
            ratings[role] = max(ratings[role], max(0, base_rating - 100))
    else:
        ratings[secondary_role] = max(ratings[secondary_role], max(0, base_rating - 100))

    return ratings


def calculate_overall_from_selected_roles(player):
    ratings = player["role_ratings"]
    fill_rating = round(sum(ratings.values()) / len(ratings))
    selected = [fill_rating if role == "Fill" else ratings[role]
                for role in (player["primary_role"], player["secondary_role"])]
    third = player.get("third_role")
    if not third:
        # Keep the existing two-role Elo until registration is complete.
        return round(sum(selected) / len(selected))
    backup = fill_rating if third == "Fill" else ratings[third]
    return round((5 * selected[0] + 4 * selected[1] + backup) / 10)


def save_player(discord_id, name, rank, rating, primary_role, secondary_role, avoided_role="None", *, third_role=None):
    """Save signup preferences and overall rating atomically, returning (created, overall)."""
    role_ratings = make_role_ratings(rating, primary_role, secondary_role)
    roles = ("Top", "Jungle", "Mid", "ADC", "Support")

    with connect() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO players (
                discord_id, name, rank, rating,
                top_rating, jungle_rating, mid_rating, adc_rating, support_rating,
                primary_role, secondary_role, avoided_role, streak
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0)
            ON CONFLICT (discord_id) DO NOTHING
        """, (discord_id, name, rank, rating, *(role_ratings[role] for role in roles),
              primary_role, secondary_role, avoided_role))
        created = cursor.rowcount == 1
        if created:
            import community_store
            if community_store.eligible(discord_id):
                community_store.record(conn, membership_guild_id(), "signup", discord_id, {})
            cursor.execute('INSERT INTO mayram_players (discord_id,name) VALUES (%s,%s) ON CONFLICT (discord_id) DO UPDATE SET name=EXCLUDED.name', (discord_id,name))
        else:
            # This update locks the existing row through the overall rating write.
            cursor.execute("""
                UPDATE players
                SET primary_role = %s, secondary_role = %s, avoided_role = %s
                WHERE discord_id = %s
                RETURNING top_rating, jungle_rating, mid_rating, adc_rating, support_rating
            """, (primary_role, secondary_role, avoided_role, discord_id))
            saved_ratings = cursor.fetchone()
            if saved_ratings is None:
                raise LookupError("Player was removed during signup.")
            role_ratings = dict(zip(roles, saved_ratings))

        overall = calculate_overall_from_selected_roles({
            "role_ratings": role_ratings, "primary_role": primary_role, "secondary_role": secondary_role,
            "third_role": third_role,
        })
        if third_role is not None:
            cursor.execute("UPDATE players SET third_role = %s, avoided_role = 'None' WHERE discord_id = %s",
                           (third_role, discord_id))
        cursor.execute("UPDATE players SET rating = %s WHERE discord_id = %s", (overall, discord_id))
    return created, overall


def row_to_player(row):
    """
    Converts a positional database row into the player dict used by bot.py.
    """
    if not row:
        return None

    return {
        "discord_id": row[0],
        "name": row[1],
        "rank": row[2],
        "rating": row[3],
        "role_ratings": {
            "Top": row[4],
            "Jungle": row[5],
            "Mid": row[6],
            "ADC": row[7],
            "Support": row[8]
        },
        "primary_role": row[9],
        "secondary_role": row[10],
        "avoided_role": row[11] or "None",
        "third_role": row[17] if len(row) > 17 else None,
        "wins": row[12],
        "losses": row[13],
        "streak": row[14] if len(row) > 14 and row[14] is not None else 0,
        "season_rating_change": row[15] if len(row) > 15 and row[15] is not None else 0,
        "coins": row[16] if len(row) > 16 and row[16] is not None else 0
    }


def get_player(discord_id, *, transaction=None):
    conn = transaction or connect()
    cursor = conn.cursor()

    cursor.execute("""
    SELECT discord_id, name, rank, rating,
           top_rating, jungle_rating, mid_rating, adc_rating, support_rating,
           primary_role, secondary_role, avoided_role, wins, losses, streak, season_rating_change, coins, third_role
    FROM players
    WHERE discord_id = %s
    """, (discord_id,))

    row = cursor.fetchone()
    if transaction is None:
        conn.close()

    return row_to_player(row)


def calculate_streak_rating_change(current_streak, won):
    """
    Base result is 30 rating.
    A streak adds +5 rating per extra game on that streak, capped at 50.

    Win examples:
    current streak 0 or negative -> +30
    current streak 1 -> +35
    current streak 2 -> +40
    current streak 3 -> +45
    current streak 4+ -> +50

    Loss examples:
    current streak 0 or positive -> -30
    current streak -1 -> -35
    current streak -2 -> -40
    current streak -3 -> -45
    current streak -4 or lower -> -50
    """
    base_change = 30
    bonus_per_streak_game = 5
    max_change = 50

    if won:
        streak_bonus_steps = current_streak if current_streak > 0 else 0
        return min(base_change + (streak_bonus_steps * bonus_per_streak_game), max_change)

    streak_bonus_steps = abs(current_streak) if current_streak < 0 else 0
    return -min(base_change + (streak_bonus_steps * bonus_per_streak_game), max_change)


def update_player_after_match(discord_id, assigned_role, rating_change=None, won=False, *, transaction=None, previous=None):
    column_map = {
        "Top": "top_rating",
        "Jungle": "jungle_rating",
        "Mid": "mid_rating",
        "ADC": "adc_rating",
        "Support": "support_rating"
    }

    role_column = column_map[assigned_role]
    streak_column = role_column.removesuffix("_rating") + "_streak"

    if transaction is None:
        with connect() as conn:
            return update_player_after_match(discord_id, assigned_role, rating_change, won,
                                             transaction=conn, previous=previous)
    cursor = transaction.cursor()
    cursor.execute(f"""SELECT streak,season_best_win_streak,season_best_loss_streak,{streak_column}
                      FROM players WHERE discord_id = %s FOR UPDATE""", (discord_id,))
    row = cursor.fetchone()
    if not row:
        raise ValueError("Missing registered participant")
    current_streak = row[0] or 0
    lane_streak = row[3]
    if previous is not None:
        previous.update(previous_streak=current_streak, previous_role_streak=lane_streak,
                        previous_best_win=row[1], previous_best_loss=row[2])

    # Overall streaks still drive records and titles. Only this lane prices the result.
    final_rating_change = calculate_streak_rating_change(lane_streak, won)
    new_lane_streak = max(0, lane_streak) + 1 if won else min(0, lane_streak) - 1

    if won:
        new_streak = current_streak + 1 if current_streak > 0 else 1
        cursor.execute(f"""
        UPDATE players
        SET rating = rating + %s,
            {role_column} = {role_column} + %s,
            {streak_column} = %s,
            wins = wins + 1,
            season_best_win_streak = GREATEST(season_best_win_streak, %s),
            streak = %s,
            season_rating_change = season_rating_change + %s
        WHERE discord_id = %s
        """, (final_rating_change, final_rating_change, new_lane_streak,
              new_streak, new_streak, final_rating_change, discord_id))
    else:
        new_streak = current_streak - 1 if current_streak < 0 else -1
        cursor.execute(f"""
        UPDATE players
        SET rating = rating + %s,
            {role_column} = {role_column} + %s,
            {streak_column} = %s,
            losses = losses + 1,
            season_best_loss_streak = GREATEST(season_best_loss_streak, -(%s)),
            streak = %s,
            season_rating_change = season_rating_change + %s
        WHERE discord_id = %s
        """, (final_rating_change, final_rating_change, new_lane_streak,
              new_streak, new_streak, final_rating_change, discord_id))

    return final_rating_change, new_streak


@contextmanager
def _rollover_step(name):
    """Tag a database failure without logging SQL, parameters or row details."""
    try:
        yield
    except psycopg.Error as exc:
        exc.rollover_step = name
        raise


def full_season_rollover(*, gid, members, token, actor):
    import seasonal_title_storage as titles
    import season_management as seasons
    import wrapped_store
    with connect() as conn:
        conn.execute("SET LOCAL lock_timeout='3s'")
        if not conn.execute("SELECT pg_try_advisory_xact_lock(737015204303)").fetchone()[0]:
            raise titles.Changed("Result or rollover in progress")
        with _rollover_step("readiness locks"):
            titles.exclusive(conn)
            plan = seasons.snapshot(conn, gid, members, locked=True)
        if plan["blocks"] or plan["token"] != token:
            raise titles.Changed("Blocked or stale rollover preview")
        board = plan["board"]
        name = board["name"]
        stamp = conn.execute("SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD HH24:MI:SS.US')").fetchone()[0]
        import rematch_store
        rematch_store.transition(conn, gid)
        with _rollover_step("titles and placements"):
            titles.finalize(conn, name, stamp, gid, members, titles.rollover_token(name, board), actor)
            wrapped_store.places(conn, name, stamp, gid, members)
        with _rollover_step("player and match archive"):
            result = _archive_season(conn, name, stamp, plan["rows"])
        if result["archived_players"] != len(plan["rows"]) or result["archived_matches"] != plan["matches"]:
            raise titles.Changed("Archive size changed")
        with _rollover_step("Wrapped tracking"):
            wrapped_store.begin(conn)
        with _rollover_step("activation and receipt"):
            ending = seasons.activate(conn, plan, result, gid, actor)
        import community_store
        with _rollover_step("community activation"):
            community_store.activate(conn, gid, ending, members, name, stamp)
        return ending


def _archive_season(conn, season_name, archived_at, projections):
    """Freeze the official counters and relationships before applying the approved projections."""
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO season_player_history (
            season_name, archived_at,
            discord_id, name, rank, rating,
            top_rating, jungle_rating, mid_rating, adc_rating, support_rating,
            primary_role, secondary_role, avoided_role,
            wins, losses, streak, season_rating_change, coins, season_best_win_streak, season_best_loss_streak
        )
        SELECT
            %s, %s,
            discord_id, name, rank, rating,
            top_rating, jungle_rating, mid_rating, adc_rating, support_rating,
            primary_role, secondary_role, avoided_role,
            wins, losses, streak, season_rating_change, coins, season_best_win_streak, season_best_loss_streak
        FROM players
    """, (season_name, archived_at))

    archived_players = cursor.rowcount

    cursor.execute("""
        INSERT INTO season_match_history (
            season_name, archived_at,
            original_match_id, date_played, winner,
            blue_team, red_team, blue_rating, red_rating, rating_change,
            relationship_ids, relationship_roles, relationship_mode, captain_ids, draft_record, match_snapshot
        )
        SELECT
            %s, %s,
            id, date_played, winner,
            blue_team, red_team, blue_rating, red_rating, rating_change,
            relationship_ids, relationship_roles, relationship_mode, captain_ids, draft_record, match_snapshot
        FROM matches
    """, (season_name, archived_at))

    archived_matches = cursor.rowcount
    cursor.execute("""UPDATE history_links l SET live_id=NULL, archive_id=(
        SELECT id FROM season_match_history WHERE original_match_id=l.live_id
          AND season_name=%s AND archived_at=%s ORDER BY id DESC LIMIT 1)
        WHERE live_id IS NOT NULL""", (season_name, archived_at))

    cursor.executemany("""UPDATE players SET rating=%s,top_rating=%s,jungle_rating=%s,
        mid_rating=%s,adc_rating=%s,support_rating=%s,wins=0,losses=0,streak=0,
        top_streak=0,jungle_streak=0,mid_streak=0,adc_streak=0,support_streak=0,
        season_best_win_streak=0,season_best_loss_streak=0,season_rating_change=0
        WHERE discord_id=%s""", [(*r["after"],r["uid"]) for r in projections])
    updated_players = cursor.rowcount
    if updated_players != archived_players:
        raise ValueError("Incomplete reset")

    cursor.execute("DELETE FROM matches")
    deleted_matches = cursor.rowcount

    cursor.execute("ALTER SEQUENCE matches_id_seq RESTART WITH 1")

    return {
        "season_name": season_name,
        "archived_players": archived_players,
        "archived_matches": archived_matches,
        "updated_players": updated_players,
        "deleted_matches": deleted_matches
    }


def factory_reset_all_data():
    """
    Permanently clears all player signup data, match history,
    season archives, and betting records.
    """
    conn = connect()
    cursor = conn.cursor()

    tables = [
        "players",
        "matches",
        "season_player_history",
        "season_match_history",
        "betting_matches",
        "bets",
        "betting_payouts"
    ]

    counts = {}
    for table in tables:
        cursor.execute(f"SELECT COUNT(*) FROM {table}")
        counts[table] = cursor.fetchone()[0]

    cursor.execute("""
        TRUNCATE TABLE
            bets,
            betting_payouts,
            betting_matches,
            matches,
            season_match_history,
            season_player_history,
            players
        RESTART IDENTITY CASCADE
    """)

    conn.commit()
    conn.close()

    return counts



def get_all_player_ids():
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("SELECT discord_id FROM players")
    rows = cursor.fetchall()

    conn.close()

    return [row[0] for row in rows]


def get_player_coin_balance(discord_id):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("SELECT coins FROM players WHERE discord_id = %s", (discord_id,))
    row = cursor.fetchone()

    conn.close()

    if not row:
        return None

    return row[0] or 0


def reset_all_player_coins():
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE players
        SET coins = 0
    """)

    rows_changed = cursor.rowcount
    conn.commit()
    conn.close()

    return rows_changed


def add_coins(discord_id, amount):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE players
        SET coins = GREATEST(coins + %s, 0)
        WHERE discord_id = %s
    """, (amount, discord_id))

    rows_changed = cursor.rowcount
    conn.commit()
    conn.close()

    return rows_changed > 0


def award_match_coin_rewards(played_ids, signed_reward=1000, played_reward=30000):
    """
    Awards participation coins after a match.
    Players in the match get the larger reward; all other signed-up players get the smaller one.
    """
    played_ids = set(int(player_id) for player_id in played_ids)

    conn = connect()
    cursor = conn.cursor()

    cursor.execute("SELECT discord_id FROM players")
    player_rows = cursor.fetchall()

    rewards = []

    for (discord_id,) in player_rows:
        reward = played_reward if int(discord_id) in played_ids else signed_reward

        cursor.execute("""
            UPDATE players
            SET coins = coins + %s
            WHERE discord_id = %s
        """, (reward, discord_id))

        rewards.append((discord_id, reward))

    conn.commit()
    conn.close()

    return rewards


def get_coin_leaderboard(limit=10, offset=0):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT name, coins
        FROM players
        ORDER BY coins DESC, name ASC
        LIMIT %s OFFSET %s
    """, (limit, offset))

    rows = cursor.fetchall()
    conn.close()

    return rows


def create_betting_match(blue_team, red_team, closes_at, channel_id=None, message_id=None):
    """
    Stores a betting window tied to the Discord teams message.
    Team data is snapshotted so later result settlement knows who was on each side.
    """
    conn = connect()
    cursor = conn.cursor()

    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute("""
        INSERT INTO betting_matches (
            created_at, closes_at, status,
            blue_team, red_team,
            blue_pool, red_pool,
            channel_id, message_id
        )
        VALUES (%s, %s, 'open', %s, %s, 0, 0, %s, %s)
        RETURNING id
    """, (
        now_text,
        closes_at,
        json.dumps(blue_team),
        json.dumps(red_team),
        channel_id,
        message_id
    ))

    betting_id = cursor.fetchone()[0]
    conn.commit()
    conn.close()

    return betting_id


def set_betting_message(betting_match_id, channel_id, message_id):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE betting_matches
        SET channel_id = %s,
            message_id = %s
        WHERE id = %s
    """, (channel_id, message_id, betting_match_id))

    conn.commit()
    conn.close()


def row_to_betting_match(row):
    if not row:
        return None

    return {
        "id": row[0],
        "created_at": row[1],
        "closes_at": row[2],
        "status": row[3],
        "blue_team": json.loads(row[4]),
        "red_team": json.loads(row[5]),
        "blue_pool": row[6] or 0,
        "red_pool": row[7] or 0,
        "winner": row[8],
        "message_id": row[9],
        "channel_id": row[10]
    }


def get_betting_match(betting_match_id):
    if betting_match_id is None:
        return None

    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, created_at, closes_at, status,
               blue_team, red_team, blue_pool, red_pool,
               winner, message_id, channel_id
        FROM betting_matches
        WHERE id = %s
    """, (betting_match_id,))

    row = cursor.fetchone()
    conn.close()

    return row_to_betting_match(row)


def close_betting_match(betting_match_id):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE betting_matches
        SET status = 'closed'
        WHERE id = %s AND status = 'open'
    """, (betting_match_id,))

    rows_changed = cursor.rowcount
    conn.commit()
    conn.close()

    return rows_changed > 0


def recompute_betting_pools(cursor, betting_match_id):
    cursor.execute("""
        SELECT
            COALESCE(SUM(CASE WHEN side = 'blue' THEN amount ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN side = 'red' THEN amount ELSE 0 END), 0)
        FROM bets
        WHERE betting_match_id = %s
    """, (betting_match_id,))

    blue_pool, red_pool = cursor.fetchone()

    cursor.execute("""
        UPDATE betting_matches
        SET blue_pool = %s,
            red_pool = %s
        WHERE id = %s
    """, (blue_pool, red_pool, betting_match_id))

    return blue_pool, red_pool


def place_or_update_bet(betting_match_id, discord_id, side, amount):
    """
    Reserves coins immediately. If the player changes their bet, the old reserved
    amount is first treated as available balance, then the new amount is reserved.
    """
    amount = int(amount)

    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT status
        FROM betting_matches
        WHERE id = %s
        FOR UPDATE
    """, (betting_match_id,))

    match_row = cursor.fetchone()

    if not match_row:
        conn.close()
        return False, "Betting match not found."

    if match_row[0] != "open":
        conn.close()
        return False, "Betting is already closed."

    cursor.execute("""
        SELECT coins
        FROM players
        WHERE discord_id = %s
        FOR UPDATE
    """, (discord_id,))

    player_row = cursor.fetchone()

    if not player_row:
        conn.close()
        return False, "You need to sign up before betting."

    current_balance = player_row[0] or 0

    cursor.execute("""
        SELECT amount
        FROM bets
        WHERE betting_match_id = %s AND discord_id = %s
        FOR UPDATE
    """, (betting_match_id, discord_id))

    previous_bet = cursor.fetchone()
    previous_amount = previous_bet[0] if previous_bet else 0

    available_balance = current_balance + previous_amount

    if amount > available_balance:
        conn.close()
        return False, f"Not enough coins. Available: {available_balance:,}."

    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if previous_bet:
        cursor.execute("""
            UPDATE bets
            SET side = %s,
                amount = %s,
                created_at = %s
            WHERE betting_match_id = %s AND discord_id = %s
        """, (side, amount, now_text, betting_match_id, discord_id))
    else:
        cursor.execute("""
            INSERT INTO bets (
                betting_match_id, discord_id, side, amount, created_at
            )
            VALUES (%s, %s, %s, %s, %s)
        """, (betting_match_id, discord_id, side, amount, now_text))

    cursor.execute("""
        UPDATE players
        SET coins = %s
        WHERE discord_id = %s
    """, (available_balance - amount, discord_id))

    recompute_betting_pools(cursor, betting_match_id)

    conn.commit()
    conn.close()

    return True, "Bet placed."


def get_bets_for_match(betting_match_id):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT b.discord_id, p.name, b.side, b.amount
        FROM bets b
        LEFT JOIN players p ON p.discord_id = b.discord_id
        WHERE b.betting_match_id = %s
        ORDER BY b.amount DESC
    """, (betting_match_id,))

    rows = cursor.fetchall()
    conn.close()

    return rows


def settle_betting_match(betting_match_id, winner):
    """
    Pays winning bettors from the losing pool, proportional to their winning stake.
    If nobody picked the winner, everyone is refunded.
    """
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT status
        FROM betting_matches
        WHERE id = %s
        FOR UPDATE
    """, (betting_match_id,))

    row = cursor.fetchone()

    if not row:
        conn.close()
        return {"settled": False, "reason": "not_found"}

    if row[0] == "settled":
        conn.close()
        return {"settled": False, "reason": "already_settled"}

    if row[0] == "refunded":
        conn.close()
        return {"settled": False, "reason": "refunded"}

    cursor.execute("""
        SELECT discord_id, side, amount
        FROM bets
        WHERE betting_match_id = %s
    """, (betting_match_id,))

    bets = cursor.fetchall()

    total_pool = sum(row[2] for row in bets)
    winning_pool = sum(row[2] for row in bets if row[1] == winner)
    losing_pool = total_pool - winning_pool

    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    payouts = []

    if total_pool == 0:
        cursor.execute("""
            UPDATE betting_matches
            SET status = 'settled',
                winner = %s
            WHERE id = %s
        """, (winner, betting_match_id))

        conn.commit()
        conn.close()

        return {
            "settled": True,
            "total_pool": 0,
            "winning_pool": 0,
            "losing_pool": 0,
            "payouts": []
        }

    if winning_pool <= 0:
        # Nobody picked the winner. Refund all bets.
        for discord_id, side, amount in bets:
            cursor.execute("""
                UPDATE players
                SET coins = coins + %s
                WHERE discord_id = %s
            """, (amount, discord_id))

            cursor.execute("""
                INSERT INTO betting_payouts (
                    betting_match_id, discord_id, amount, reason, created_at
                )
                VALUES (%s, %s, %s, 'no_winners_refund', %s)
            """, (betting_match_id, discord_id, amount, now_text))

            payouts.append((discord_id, amount))

    else:
        for discord_id, side, amount in bets:
            if side != winner:
                continue

            profit = (amount * losing_pool) // winning_pool
            payout = amount + profit

            cursor.execute("""
                UPDATE players
                SET coins = coins + %s
                WHERE discord_id = %s
            """, (payout, discord_id))

            cursor.execute("""
                INSERT INTO betting_payouts (
                    betting_match_id, discord_id, amount, reason, created_at
                )
                VALUES (%s, %s, %s, 'settlement', %s)
            """, (betting_match_id, discord_id, payout, now_text))

            payouts.append((discord_id, payout))

    cursor.execute("""
        UPDATE betting_matches
        SET status = 'settled',
            winner = %s
        WHERE id = %s
    """, (winner, betting_match_id))

    conn.commit()
    conn.close()

    return {
        "settled": True,
        "total_pool": total_pool,
        "winning_pool": winning_pool,
        "losing_pool": losing_pool,
        "payouts": payouts
    }


def rollback_betting_settlement(betting_match_id):
    """
    Removes settlement payouts so a mistaken result can be corrected.
    Original reserved bets remain in place and the betting match returns to closed.
    """
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT discord_id, amount
        FROM betting_payouts
        WHERE betting_match_id = %s
    """, (betting_match_id,))

    payouts = cursor.fetchall()

    for discord_id, amount in payouts:
        cursor.execute("""
            UPDATE players
            SET coins = GREATEST(coins - %s, 0)
            WHERE discord_id = %s
        """, (amount, discord_id))

    cursor.execute("""
        DELETE FROM betting_payouts
        WHERE betting_match_id = %s
    """, (betting_match_id,))

    cursor.execute("""
        UPDATE betting_matches
        SET status = 'closed',
            winner = NULL
        WHERE id = %s AND status = 'settled'
    """, (betting_match_id,))

    conn.commit()
    conn.close()

    return len(payouts)


def refund_betting_match(betting_match_id):
    """
    Returns all original bet amounts. If the match was already settled,
    settlement payouts are reversed before original bets are refunded.
    """
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT status
        FROM betting_matches
        WHERE id = %s
        FOR UPDATE
    """, (betting_match_id,))

    row = cursor.fetchone()

    if not row:
        conn.close()
        return 0

    if row[0] == "refunded":
        conn.close()
        return 0

    if row[0] == "settled":
        # Undo settlement payouts first, then refund original reserved bets.
        cursor.execute("""
            SELECT discord_id, amount
            FROM betting_payouts
            WHERE betting_match_id = %s
        """, (betting_match_id,))

        payouts = cursor.fetchall()

        for discord_id, amount in payouts:
            cursor.execute("""
                UPDATE players
                SET coins = GREATEST(coins - %s, 0)
                WHERE discord_id = %s
            """, (amount, discord_id))

        cursor.execute("""
            DELETE FROM betting_payouts
            WHERE betting_match_id = %s
        """, (betting_match_id,))

    cursor.execute("""
        SELECT discord_id, amount
        FROM bets
        WHERE betting_match_id = %s
    """, (betting_match_id,))

    bets = cursor.fetchall()

    for discord_id, amount in bets:
        cursor.execute("""
            UPDATE players
            SET coins = coins + %s
            WHERE discord_id = %s
        """, (amount, discord_id))

    cursor.execute("""
        UPDATE betting_matches
        SET status = 'refunded'
        WHERE id = %s
    """, (betting_match_id,))

    conn.commit()
    conn.close()

    return len(bets)


def get_bet_history(discord_id, limit=10):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT bm.id, bm.status, bm.winner, b.side, b.amount, b.created_at
        FROM bets b
        JOIN betting_matches bm ON bm.id = b.betting_match_id
        WHERE b.discord_id = %s
        ORDER BY b.id DESC
        LIMIT %s
    """, (discord_id, limit))

    rows = cursor.fetchall()
    conn.close()

    return rows



def get_leaderboard(limit=10, offset=0):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute(f"""
    SELECT name, rank, rating, primary_role, secondary_role, wins, losses, season_rating_change
    FROM players p
    WHERE {DISCORD_LEADERBOARD_PLAYER}
    ORDER BY rating DESC
    LIMIT %s OFFSET %s
    """, (membership_guild_id(), limit, offset))

    rows = cursor.fetchall()
    conn.close()

    return rows


def save_match(winner, blue_team, red_team, blue_rating, red_rating, rating_change, *,
               assignments=None, mode=None, transaction=None, result_message_id=None,
               game_number=None, history_message_id=None, teams_message_id=None,
               result_source=None, measurements=None):
    ids = roles = captains = record = snapshot = None
    if assignments and len(blue_team) == len(red_team) == 5 and len(assignments) == 10:
        ids = [p["discord_id"] for p in assignments]
        roles = [p.get("assigned_role") for p in assignments]
        import match_snapshot
        from psycopg.types.json import Jsonb
        lock = match_snapshot.settle(assignments, mode, game_number, teams_message_id,
                                     history_message_id, result_source, measurements)
        if lock is not None:
            snapshot = Jsonb(lock)
        if mode == "captains" and len(set(ids)) == 10:
            import draft_record
            evidence = draft_record.for_result(assignments, game_number, history_message_id)
            if evidence is not None:
                record = Jsonb(evidence)
            sides = [[p["discord_id"] for p in team if p.get("draft_captain") is True]
                     for team in (assignments[:5], assignments[5:])]
            if all(len(side) == 1 for side in sides):
                captains = [side[0] for side in sides]
    with (nullcontext(transaction) if transaction is not None else connect()) as conn:
        saved = conn.execute("""
            INSERT INTO matches (
                date_played, winner, blue_team, red_team, blue_rating, red_rating, rating_change,
                relationship_ids, relationship_roles, relationship_mode, match_snapshot, draft_record, captain_ids, result_message_id
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (result_message_id) WHERE result_message_id IS NOT NULL DO NOTHING RETURNING id
        """, (datetime.now().strftime("%Y-%m-%d %H:%M"), winner, json.dumps(blue_team),
              json.dumps(red_team), blue_rating, red_rating, rating_change, ids, roles, mode, snapshot, record, captains, result_message_id)).fetchone()
        return saved[0] if saved else None


def get_match_history(limit=5):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
    SELECT id, date_played, winner, blue_team, red_team, blue_rating, red_rating, rating_change
    FROM matches
    ORDER BY id DESC
    LIMIT %s
    """, (limit,))

    rows = cursor.fetchall()
    conn.close()

    return rows

