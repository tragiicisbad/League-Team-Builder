"""Unit checks. Run this file with --postgres for the disposable loopback exercise."""
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import series_correction as correction


class ResultSeries(unittest.TestCase):
    def test_only_corrected_card_for_exact_match(self):
        import match_history_ui
        team = [{"discord_id": 50, "assigned_role": "Mid"}]
        result = match_history_ui.build(12345, "Open", team, team, str, str, winner="blue").to_dict()
        self.assertTrue(correction._verified_card(result, 12345, "blue"))
        self.assertFalse(correction._verified_card(result, 1234, "blue"))
        self.assertFalse(correction._verified_card(result, 12345, "red"))
        self.assertFalse(correction._verified_card(dict(result, footer=None), 12345, "blue"))

    def test_blue_in_game_one_and_two(self):
        self.assertEqual(correction._score([152], [0, 1], "red", "blue", [0, 0]), [1, 0])
        self.assertEqual(correction._score([152, 159], [2, 0], "red", "blue", [1, 0]), [1, 1])

    def test_change_only_last_point(self):
        self.assertEqual(correction._score([3, 5, 8], [1, 2], "blue", "red", [0, 2]), [0, 3])

    def test_inconsistent_history(self):
        for games, score, previous in (([1], [0, 1], [0, 0]),
                                       ([1, 2], [0, 2], [0, 0]),
                                       ([1, 1], [0, 2], [0, 1]),
                                       ([1, 8], [0, 2], [1, 0]),
                                       ([1], [1, 0], [-1, 1])):
            with self.assertRaises(ValueError):
                correction._score(games, score, "blue", "red", previous)


def postgres():
    import psycopg
    import community_store
    import database
    import rematch_store
    import riot_integration
    import wrapped_store
    from postgres_relationships_smoke import LOCAL, TEAM, NAMES

    schema = "result_series_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            with patch.object(database, "DATABASE_URL", LOCAL + f" options=-csearch_path={schema}"):
                database.setup_database()
                riot_integration.setup()
                for p in TEAM:
                    database.save_player(p["discord_id"], p["name"], "Silver IV", 800, "Mid", "ADC")
                with database.connect() as db:
                    wrapped_store.begin(db)
                    db.execute("""INSERT INTO community_config(guild,config,active)
                        SELECT 42,'{"announce":false}'::jsonb,id FROM title_seasons WHERE finalized IS NULL""")
                    db.execute("""INSERT INTO community_cycles(guild,season,started)
                        SELECT 42,active,now() FROM community_config""")
                    mid = database.save_match("red", NAMES[:5], NAMES[5:], 800, 800, 30, assignments=TEAM,
                                              mode="open", result_message_id=12345, transaction=db)
                    rematch_store.record(db, 42, 12345, 152, "open", TEAM[:5], TEAM[5:], "red", 20, 21, 22)
                    community_store.game(db, 42, mid, "open", "red", TEAM, 800, 800, 400)
                    old = wrapped_store.before_result(db, TEAM)
                    for i, player in enumerate(TEAM):
                        database.update_player_after_match(player["discord_id"], player["assigned_role"],
                                                          won=i >= 5, transaction=db)
                    wrapped_store.after_result(db, old, mid)

                    def prepare(**kwargs):
                        return correction.prepare(db, 42, mid, 12345, "blue", **kwargs)

                    case = unittest.TestCase()
                    with case.assertRaisesRegex(ValueError, "series"):
                        prepare()
                    data = rematch_store.get(db, 42, 12345)
                    data.update(embed={"title": "old"}, state="done", reason="Expired")
                    rematch_store.save(db, data, False)
                    x = prepare(preview=True)
                    assert x.score == [1, 0] and x.history_id == 22 and x.game_number == 152
                    assert x.has_series and x.wrapped and x.community
                    with case.assertRaisesRegex(ValueError, "transaction"):
                        correction.apply(db, x)
                    with db.transaction(force_rollback=True):
                        db.execute("UPDATE players SET rating=rating+1")
                        with case.assertRaisesRegex(ValueError, "Wrapped"):
                            prepare()
                    with db.transaction(force_rollback=True):
                        db.execute("UPDATE community_events SET fact='{}'")
                        with case.assertRaisesRegex(ValueError, "community"):
                            prepare()
                    with db.transaction(force_rollback=True):
                        db.execute("""INSERT INTO riot_games(code,token,snapshot,local_match_id,status)
                                   VALUES('synthetic','demo','{}',%s,'completed')""", (mid,))
                        with case.assertRaisesRegex(ValueError, "Riot"):
                            prepare()

                    before = db.execute("SELECT * FROM community_counts ORDER BY 1,2,3").fetchall()
                    timeline = db.execute("SELECT seq,player,recorded,previous FROM wrapped_observations ORDER BY seq").fetchall()
                    event = db.execute("SELECT at,seq FROM community_events").fetchone()
                    state = prepare()
                    with case.assertRaisesRegex(ValueError, "Official"):
                        correction.apply(db, state)
                    for i, player in enumerate(TEAM):
                        lane = player["assigned_role"].lower() + "_rating"
                        delta = 60 if i < 5 else -60
                        db.execute(f"""UPDATE players SET {lane}={lane}+%s,season_rating_change=season_rating_change+%s,
                            rating=rating+%s WHERE discord_id=%s""", (delta, delta, delta, player["discord_id"]))
                    db.execute("UPDATE matches SET winner='blue' WHERE id=%s", (mid,))
                    with case.assertRaisesRegex(ValueError, "card"):
                        correction.apply(db, state, embed={})
                    import match_history_ui
                    card = match_history_ui.build(12345, "Game #152", TEAM[:5], TEAM[5:], str, str,
                                                  winner="blue").to_dict()
                    correction.apply(db, state, embed=card)
                    assert db.execute("SELECT at,seq FROM community_events").fetchone() == event
                    assert db.execute("SELECT fact->>'winner' FROM community_events").fetchone() == ("blue",)
                    assert db.execute("SELECT corrections,generation FROM community_config").fetchone() == (1, 2)
                    assert db.execute("SELECT * FROM community_counts ORDER BY 1,2,3").fetchall() == before
                    assert db.execute("SELECT seq,player,recorded,previous FROM wrapped_observations ORDER BY seq").fetchall() == timeline
                    assert db.execute("SELECT earned,won FROM wrapped_observations WHERE kind='game' ORDER BY player").fetchall() == [(30,True)]*5+[(-30,False)]*5
                    series = rematch_store.get(db, 42, 12345)
                    assert series["embed"] == card and series["score"] == [1,0] and series["winner"] == "blue"
                    assert series["reason"] == "Expired" and series["state"] == "done"
                    assert rematch_store.due(db, 42) == [(series, True)]
                    assert db.execute("SELECT current_setting('pcl.wrapped_result')").fetchone() == ("no",)
                    with case.assertRaisesRegex(ValueError, "unchanged"):
                        prepare()
                    db.rollback()
                print("PASS series, Wrapped, community, pending, mismatch, duplicate and Riot protections")
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")


if __name__ == "__main__":
    if sys.argv[1:] == ["--postgres"]:
        postgres()
    else:
        unittest.main()
