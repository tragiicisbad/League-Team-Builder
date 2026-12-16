"""Independent Mayrams ratings and idempotent match results."""
import json
from database import connect, ensure_mayram_schema


def setup():
    with connect() as conn:
        ensure_mayram_schema(conn)
        conn.execute('CREATE TABLE IF NOT EXISTS mayram_results (message_id BIGINT PRIMARY KEY, winner TEXT NOT NULL, changes TEXT NOT NULL)')
        conn.execute('INSERT INTO mayram_players (discord_id,name) SELECT discord_id,name FROM players WHERE TRUE ON CONFLICT (discord_id) DO UPDATE SET name=EXCLUDED.name')
        conn.execute('CREATE TABLE IF NOT EXISTS mayram_migrations (name TEXT PRIMARY KEY)')
        reset = conn.execute("INSERT INTO mayram_migrations VALUES ('starting_rating_1000_v1') ON CONFLICT DO NOTHING RETURNING name").fetchone()
        if reset:
            conn.execute('UPDATE mayram_players SET rating=1000')


def get_rating(discord_id):
    with connect() as conn:
        row = conn.execute('SELECT rating,wins,losses,streak FROM mayram_players WHERE discord_id=%s',(discord_id,)).fetchone()
    return dict(zip(('rating','wins','losses','streak'),row or (1000,0,0,0)))


def next_result(rating, streak, won, calculate_change):
    updated = max(0, rating + calculate_change(streak,won))
    next_streak = (streak + 1 if streak > 0 else 1) if won else (streak - 1 if streak < 0 else -1)
    return updated, next_streak


def record(message_id, blue, red, winner, calculate_change, *, guild=None, actor=None, community_roster=None, series=None):
    if not message_id or winner not in ('blue','red') or len(blue) != 5 or len(red) != 5 or len(set(blue+red)) != 10:
        raise ValueError('A valid 5v5 Mayrams match is required.')
    with connect() as conn:
        if series:
            conn.execute("SELECT pg_advisory_xact_lock(737015204303)")
        inserted = conn.execute("INSERT INTO mayram_results VALUES (%s,%s,'[]') ON CONFLICT DO NOTHING RETURNING message_id",(message_id,winner)).fetchone()
        if not inserted:
            old_winner,changes = conn.execute('SELECT winner,changes FROM mayram_results WHERE message_id=%s',(message_id,)).fetchone()
            if old_winner != winner:
                raise ValueError('This Mayrams match already has a different result.')
            return json.loads(changes)
        changes = []
        winners = set(blue if winner == 'blue' else red)
        for uid in sorted(blue+red):
            conn.execute('INSERT INTO mayram_players (discord_id) VALUES (%s) ON CONFLICT DO NOTHING',(uid,))
            rating,streak = conn.execute('SELECT rating,streak FROM mayram_players WHERE discord_id=%s FOR UPDATE',(uid,)).fetchone()
            won = uid in winners
            updated,next_streak = next_result(rating,streak,won,calculate_change)
            conn.execute('UPDATE mayram_players SET rating=%s,streak=%s,wins=wins+%s,losses=losses+%s WHERE discord_id=%s',(updated,next_streak,int(won),int(not won),uid))
            changes.append({'id':str(uid),'rating':updated,'change':updated-rating,'streak':next_streak})
        conn.execute('UPDATE mayram_results SET changes=%s WHERE message_id=%s',(json.dumps(changes),message_id))
        if series:
            import rematch_store
            rematch_store.record(conn, **series)
        if guild and community_roster:
            import community_store
            community_store.game(conn, guild, message_id, "mayram", winner, community_roster, None, None, None)
        if guild:
            import staff_audit
            staff_audit.record(conn, guild, actor, "Matches", "Mayrams result", game=message_id,
                               key=f"mayram:{message_id}", resulting={"winner":winner})
        return changes
