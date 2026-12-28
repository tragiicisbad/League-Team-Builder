"""Pass a disposable localhost PostgreSQL port. No production DSN is read."""
import sys
from uuid import uuid4
import psycopg
from psycopg.conninfo import make_conninfo

import database as db
import draft_analysis_export as export
import draft_record
import match_snapshot
from test_draft_record import example


def exercise():
    db.setup_database()
    with db.connect() as c:
        c.execute("ALTER TABLE matches DROP COLUMN draft_record, DROP COLUMN match_snapshot")
        c.execute("ALTER TABLE season_match_history DROP COLUMN draft_record, DROP COLUMN match_snapshot")
        c.execute("""INSERT INTO matches(date_played,winner,blue_team,red_team,blue_rating,
                    red_rating,rating_change,relationship_mode,captain_ids)
                    VALUES ('2026-01-01','red','[]','[]',900,950,30,'captains','{101,106}')""")
        c.execute("""INSERT INTO season_match_history(season_name,archived_at,original_match_id,
                    date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change)
                    VALUES ('Prior','2026-01-01',7,'2025-10-10','blue','[]','[]',10,20,30)""")
        before = [c.execute(f"SELECT to_jsonb(t) FROM {t} t").fetchone()[0]
                  for t in ("matches","season_match_history")]
    with db.connect() as c:
        old = export.fetch(c)[0]
        assert old["record"] is None and old["snapshot"] is None
    with db.connect() as c:
        old = export.fetch(c, season_name="Prior", archived_at="2026-01-01")[0]
        assert old["post"] is None and old["record"] is None and old["snapshot"] is None
    db.setup_database()
    db.setup_database()
    with db.connect() as c:
        for table, old in zip(("matches", "season_match_history"), before):
            assert c.execute(f"SELECT to_jsonb(t) FROM {table} t").fetchone()[0] == dict(
                old, draft_record=None, match_snapshot=None)
    print("PASS legacy export, repeat migration and exact preservation of both tables")
    _, (blue, red) = example(101, red_first=True)
    post = 1583360000000000222

    match_snapshot.lock(blue, red, "captains")

    # Each queue locks a separate copy, including the rematch with switched sides.
    def fresh(team):
        return [{k: v for k, v in p.items() if k not in (draft_record.KEY, match_snapshot.KEY)}
                for p in team]

    open_blue, open_red = fresh(blue), fresh(red)
    for p in open_blue + open_red:
        p.pop("draft_captain")
    open_blue[0]["role_ratings"] = dict(open_blue[0]["role_ratings"], Top=1750)
    match_snapshot.lock(open_blue, open_red, "open")
    match_snapshot.note_swap(open_blue + open_red, 101, 106, False)
    open_blue[0], open_red[0] = open_red[0], open_blue[0]
    again_blue, again_red = fresh(red), fresh(blue)
    for p in again_blue + again_red:
        p["series_id"] = post
    match_snapshot.lock(again_blue, again_red, "captains", parent=post)

    def save(c, key=post, players=None, mode="captains", winner="red"):
        return db.save_match(winner, ["B"] * 5, ["R"] * 5, 7500, 7750 if mode == "open" else 7500, 30,
                             assignments=players or (blue + red), mode=mode, transaction=c,
                             game_number=50 + (key - post), result_message_id=key, teams_message_id=key,
                             history_message_id=key+30, result_source="staff")

    def evidence(c):
        return c.execute("SELECT id,draft_record,match_snapshot FROM matches ORDER BY id").fetchall()

    with db.connect() as c:
        initial = evidence(c)
        assert save(c)
        assert all(evidence(c)[-1][1:])
        c.rollback()
        assert evidence(c) == initial
        key = save(c)
        original = evidence(c)
        assert key and save(c, players=open_blue + open_red, mode="open", winner="blue") is None
        assert evidence(c) == original
        winner, caps, stored, locked = c.execute(
            "SELECT winner,captain_ids,draft_record,match_snapshot FROM matches WHERE id=%s", (key,)
        ).fetchone()
        assert winner == "red" and caps == [101, 106]
        assert draft_record.valid_picks(stored) and stored["first_pick_side"] == "red"
        assert stored["history_message_id"] == post+30 and stored["game_number"] == 50
        assert locked["mode"] == "captains" and locked["kind"] == "original"
        assert locked["teams_message_id"] == post and locked["history_message_id"] == post+30
        assert locked["source"] == "staff" and locked["performance"] is None
        assert locked["locked_gaps"] == locked["final_gaps"] and locked["final_gaps"]["team"] == 0
        opened = save(c, post+1, open_blue + open_red, mode="open")
        replay = save(c, post+2, again_blue + again_red)
        saved = evidence(c)
        assert len(saved) == 4 and saved[2][:2] == (opened, None) and saved[3][0] == replay
        swapped = saved[2][2]
        assert swapped["mode"] == "open" and swapped["swaps"][0]["players"] == [101, 106]
        assert swapped["lineup_changed"] is True
        assert swapped["locked_gaps"]["roles"]["Top"] == swapped["locked_gaps"]["team"] == 250
        assert swapped["final_gaps"]["roles"]["Top"] == swapped["final_gaps"]["team"] == -250
        rematch, again = saved[3][1:]
        assert rematch["kind"] == "rematch" and "picks" not in rematch
        assert again["kind"] == "rematch" and again["previous_post"] == post
        assert again["roster"][0]["player"] == 106
    print("PASS atomic rollback, retry deduplication, draft, Open and rematch")
    with db.connect() as c:
        rows = export.fetch(c)
        assert [(r["id"], r["record"], r["snapshot"]) for r in rows] == saved
        matches, players, picks, coverage = export.convert(rows)
        assert c.execute("SHOW transaction_read_only").fetchone() == ("on",)
        assert coverage["rematch"] == 1 and len(picks) == 8 and len(players) == 20
        assert matches[1]["FirstPickSide"] == "Red" and matches[1]["CaptainSource"] == "captain_ids"
        assert picks[0]["PickedBy"] == matches[1]["FirstPickCaptain"] and picks[0]["PickUTC"]
        assert picks[1]["PickedBy"] is None and picks[1]["Source"] == "web"
        assert matches[1]["RatingEvidence"] == matches[2]["RatingEvidence"] == "locked"
        assert sum(p["Automatic"] for p in picks) == 2
        assert matches[2]["SwapCount"] == 1 and matches[2]["LineupChanged"]
        assert players[10]["LaneMMRDiff"] == -250 and players[15]["LaneMMRDiff"] == 250
    print("PASS read-only exporter with eight snake slots, two reservations and one rematch excluded")
    with db.connect() as c:
        stats = db._archive_season(c, "Current", "2026-12-25", [])
        assert stats["archived_matches"] == 4
        assert c.execute("SELECT count(*) FROM matches").fetchone() == (0,)
        assert c.execute("""SELECT original_match_id,draft_record,match_snapshot FROM season_match_history
                            WHERE season_name='Current' ORDER BY original_match_id""").fetchall() == saved
        assert c.execute("SELECT count(*) FROM season_match_history WHERE draft_record IS NULL").fetchone()==(3,)
        assert c.execute("SELECT count(*) FROM season_match_history WHERE match_snapshot IS NULL").fetchone()==(2,)
    with db.connect() as c:
        archived = export.fetch(c, season_name="Current", archived_at="2026-12-25")
        assert c.execute("SHOW transaction_read_only").fetchone() == ("on",)
        assert [(r["record"], r["snapshot"]) for r in archived] == [row[1:] for row in saved]
        games, people, choices, counts = export.convert(archived)
        assert counts["archive_results"] == 4 and counts["rematch"] == 1
        assert len(games) == 3 and len(people) == 20 and len(choices) == 8
        assert games[1]["FirstPickSide"] == "Red" and games[2]["SwapCount"] == 1
        assert not games[0].get("PostedUTC") and not games[0].get("FirstPickSide")
    print("PASS archive preserves exact JSON, historical nulls and private read-only evidence")


if __name__ == "__main__":
    port = int(sys.argv[1])
    if not 1024 <= port <= 65535 or not __debug__:
        raise SystemExit("Use a disposable local database and enable assertions.")
    local = make_conninfo(host="127.0.0.1", hostaddr="127.0.0.1", port=port,
                          user="postgres", dbname="postgres")
    schema = "draft_check_" + uuid4().hex
    with psycopg.connect(local, autocommit=True) as admin:
        admin.execute("CREATE SCHEMA " + schema)
        try:
            db.DATABASE_URL = make_conninfo(local, options="-c search_path=" + schema)
            with db.connect() as check:
                assert check.execute("SELECT current_schema()").fetchone() == (schema,)
            exercise()
        finally:
            admin.execute("DROP SCHEMA " + schema + " CASCADE")
