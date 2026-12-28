"""Private, one-season PCL research export. Run with a read-only DATABASE_URL.

python draft_analysis_export.py NEW_DIRECTORY [--after-post MATCH_READY_OR_HISTORY_ID]

If the original card cannot be joined by post ID, use
--after-utc 2026-12-18T06:03:57.225Z --original PATH/TO/PCL-S2-Matches.csv.
All Draft and Open signatures must match the supplied original through the cutoff.
This cross-check does not establish individual post identity. Membership is by teams-post
creation, not settlement order, game number or local timestamps. Output includes
pseudonymous player codes, not names, Discord IDs or public account links.
No current profile is ever substituted for a missing historical observation.
ReportIntervalMinutes measures post to bot settlement, never in-game duration.
DraftFirstSide records a direct choice. FirstPickSide is the stricter field for
analysis, with matching captains and unchanged confirmed lineup required.
RoleMatrixSource marks draft-time snapshots vs pre-settlement Wrapped values.
"""
import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from psycopg.rows import dict_row

import captain_standings
import database
import match_snapshot as evidence
import observation_export as obs
from pcl_ratings import ROLES

MATCH = ("MatchID Game Mode Winner BlueMMR RedMMR PostedUTC ReportedUTC ReportIntervalMinutes "
         "BlueCaptain RedCaptain "
         "CaptainEvidence CaptainSource PriorityCaptain FirstPickCaptain FirstPickSide FirstPickEvidence "
         "OriginalBlueCaptain OriginalRedCaptain DraftFirstSide PriorityChoice "
         "PickCount LineupChanged SeriesStatus RatingEvidence Auction WinningBidder Fallback SideChooser").split() + obs.MATCH
PLAYER = ("id side player role won preMMR currentPrimary secondary third currentSolo Assignment "
          "RoleMatrixSource Eligible Emergency DraftSide DraftRole").split() + [role+"MMR" for role in ROLES] + obs.PLAYER
PICK = "MatchID Slot Decision Automatic Side Player PickedBy Source PickUTC".split()
SIDES = ("blue", "red")
# Optional JSON projection also works on the pre-draft_record schema. The
# subqueries return one row per official result even with missing sources.
QUERY = """
SELECT m.id, m.result_message_id AS post, lower(m.winner) AS winner,
       m.blue_rating, m.red_rating, m.relationship_mode AS mode,
       m.relationship_ids AS ids, m.relationship_roles AS lanes, m.captain_ids AS pair,
       CASE WHEN m.captain_ids IS NULL THEN m.blue_team END AS blue,
       CASE WHEN m.captain_ids IS NULL THEN m.red_team END AS red,
       to_jsonb(m)->'draft_record' AS record, to_jsonb(m)->'match_snapshot' AS snapshot,
       (SELECT jsonb_agg(jsonb_build_object('games',data->'games','mid',data->'mid',
                  'parent',data->'parent','teams',data->'teams','mode',data->'mode','winner',data->'winner'))
          FROM pcl_series_games WHERE season=t.id AND match=m.result_message_id) AS series,
       (SELECT jsonb_agg(fact) FROM community_events
          WHERE season=t.id AND ref=m.id::text AND kind='game') AS facts,
       (SELECT jsonb_object_agg(player, jsonb_build_array(lane,won,previous))
          FROM wrapped_observations WHERE season=t.id AND match_id=m.id AND kind='game') AS observations
FROM matches m JOIN title_seasons t ON t.finalized IS NULL
ORDER BY m.id
"""


# Never join reusable archive identifiers to another season.
ARCHIVE = """
SELECT m.id, NULL AS post, lower(m.winner) AS winner,
       m.blue_rating, m.red_rating, m.relationship_mode AS mode,
       m.relationship_ids AS ids, m.relationship_roles AS lanes, m.captain_ids AS pair,
       NULL AS blue, NULL AS red, NULL AS series, NULL AS facts, NULL AS observations,
       to_jsonb(m)->'draft_record' AS record, to_jsonb(m)->'match_snapshot' AS snapshot
FROM season_match_history m WHERE m.season_name=%s AND m.archived_at=%s
ORDER BY m.id
"""


def fetch(conn, *, season_name=None, archived_at=None):
    if (season_name is None) != (archived_at is None):
        raise ValueError("Archive selection requires the exact name and timestamp.")
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if season_name is not None:
            rows = cur.execute(ARCHIVE, (season_name, archived_at)).fetchall()
            if not rows:
                raise ValueError("No matching archive. No files written.")
            for row in rows:
                if isinstance(row["snapshot"], dict):
                    key = row["snapshot"].get("teams_message_id")
                    if positive(key):
                        row["post"] = key
                        if not obs.snapshot(row):
                            row["post"] = None
                row["archive"] = True
            return rows
        if cur.execute("SELECT id FROM title_seasons WHERE finalized IS NULL").fetchone() is None:
            raise ValueError("No active season. No files written.")
        return cur.execute(QUERY).fetchall()


def positive(value):
    return type(value) is int and value > 0


def single(values):
    return values[0] if values and len(values) == 1 and isinstance(values[0], dict) else {}


def sources(row):
    record = row["record"] or {}
    if (not isinstance(record, dict) or record.get("version") != 1
            or record.get("kind") not in ("draft", "rematch") or row["mode"] != "captains"):
        record = {}
    series = single(row["series"])
    if series.get("mode") != row["mode"] or series.get("winner") != row["winner"]:
        series = {}
    return record, series


def boundary(rows, anchor):
    if anchor is None:
        return None
    matches = []
    for row in rows:
        record, series = sources(row)
        if anchor in (row["post"], record.get("history_message_id"), obs.snapshot(row).get("history_message_id"), series.get("mid")):
            matches.append(row["post"])
    if not positive(anchor) or len(matches) != 1 or not positive(matches[0]):
        raise ValueError("Expected exactly one verified teams post for this anchor in this season.")
    return matches[0]


def valid_ids(ids):
    return (ids and len(ids) == len(set(ids)) == 10
            and all(positive(uid) and not 900001 <= uid <= 900010 for uid in ids))


def pair_for(row, series):
    """Keep explicit side-bound records separate from reviewed historical evidence."""
    ids = row["ids"]
    if row["mode"] != "captains" or not valid_ids(ids):
        return None, None
    pair, teams = row["pair"], series.get("teams")
    sources = {}
    if pair is not None:
        if len(pair) != 2 or pair[0] not in ids[:5] or pair[1] not in ids[5:]:
            return None, "conflict"
        sources["captain_ids"] = tuple(pair)
    else:
        verified = captain_standings.historical_pair(row["post"], ids, row["blue"], row["red"])
        if verified:
            sources["reviewed"] = verified
    if (isinstance(teams, list) and len(teams) == 10
            and all(isinstance(p, list) and len(p) == 3 and type(p[2]) is bool for p in teams)
            and [p[0] for p in teams] == ids and [p[1] for p in teams] == row["lanes"]):
        captains = tuple(p[0] for p in teams if p[2])
        if len(captains) == 2 and captains[0] in ids[:5] and captains[1] in ids[5:]:
            sources["series"] = captains
    if len(set(sources.values())) > 1:
        return None, "conflict"
    return next(iter(sources.values()), None), next(iter(sources), None)


def roster_for(row, record):
    roster = record.get("roster")
    if not (valid_ids(row["ids"]) and isinstance(roster, list) and len(roster) == 10
            and all(isinstance(p, dict) and positive(p.get("player")) for p in roster)):
        return {}
    indexed = {p["player"]: p for p in roster}
    return indexed if set(indexed) == set(row["ids"]) else {}


def role_scores(row, roster, *, locked=False):
    """Whole source only. A disagreement with posted totals cannot be patched by filling a residual."""
    ids, lanes = row["ids"], row["lanes"]
    facts, obs = single(row["facts"]), row["observations"] or {}
    candidates, categories, matrices = {}, [None] * 10, {}
    if roster and all(isinstance(p.get("role_ratings"), dict) for p in roster.values()):
        name = "locked" if locked else "draft"
        matrix = matrices[name] = [roster[uid]["role_ratings"] for uid in ids]
        candidates[name] = [p.get(role) for p, role in zip(matrix, lanes)]
    if (facts.get("ids") == ids and facts.get("mode") == row["mode"]
            and facts.get("winner") == row["winner"] and facts.get("blue") == row["blue_rating"]
            and facts.get("red") == row["red_rating"] and isinstance(facts.get("lanes"), list)
            and all(isinstance(p, list) and len(p) == 2 for p in facts["lanes"])
            and [p[0] for p in facts["lanes"]] == lanes):
        candidates["community"] = [p[1] for p in facts["lanes"]]
        if isinstance(facts.get("assignments"), list) and len(facts["assignments"]) == 10:
            categories = facts["assignments"]
    previous = []
    for i, (uid, role) in enumerate(zip(ids, lanes)):
        lane, won, scores = obs.get(str(uid), (None, None, None))
        if (lane == role and won is (SIDES[i // 5] == row["winner"])
                and isinstance(scores, list) and len(scores) == 6):
            previous.append(dict(zip(ROLES, scores[1:])))
    if len(previous) == 10:
        matrices["wrapped"] = previous
        candidates["wrapped"] = [p[role] for p, role in zip(previous, lanes)]
    complete = {s: v for s, v in candidates.items() if all(type(x) is int for x in v)}
    if locked and "locked" not in complete:
        return "unknown", [None]*10, categories, "locked", matrices.get("locked", [{}]*10)
    # Prefer the recorded draft and posted game over later pre-settlement snapshots.
    # Even if both sums match, disagreement between posted slots invalidates a comparison.
    if complete:
        source, scores = next(iter(complete.items()))
        if (sum(scores[:5]) == row["blue_rating"] and sum(scores[5:]) == row["red_rating"]
                and complete.get("community", scores) == scores):
            matrix_source = next((s for s in matrices if complete.get(s) == scores), None)
            return source, scores, categories, matrix_source, matrices.get(matrix_source, [{}]*10)
    return "conflict" if complete else "unknown", [None]*10, categories, None, [{}]*10


def export_order(record, pair, ids, lanes, roster, item, code, picks):
    """Never grade first pick against the final winner after a swap or on an unknown lineup."""
    import draft_record

    caps, side = record.get("captains"), record.get("first_pick_side")
    if not (isinstance(caps, list) and len(caps) == 2 and caps[0] != caps[1]
            and all(positive(x) and x in ids for x in caps) and side in SIDES
            and record.get("priority_captain") in caps
            and record.get("first_pick_captain") == caps[SIDES.index(side)]):
        return
    complete = draft_record.valid_picks(record)
    if (record.get("roster") is not None and not roster) or (not complete and record.get("picks") is not None):
        return
    item.update(PriorityCaptain=code(record["priority_captain"]),
                FirstPickCaptain=code(record["first_pick_captain"]), DraftFirstSide=side.title(),
                OriginalBlueCaptain=code(caps[0]), OriginalRedCaptain=code(caps[1]))
    form = record.get("captain_form")
    if (isinstance(form, list) and len(form) == 2 and all(isinstance(v,dict)
            and type(v.get("standing")) is int and type(v.get("games")) is int and v["games"] >= 0
            for v in form)):
        for team, value in zip(("Blue","Red"),form):
            item[team+"PriorCaptainMMR"] = value["standing"]
            item[team+"PriorCaptainGames"] = value["games"]
    if record.get("priority_choice") in (*SIDES, "first_pick"):
        item["PriorityChoice"] = record["priority_choice"]
    for field, key in (("Auction", "auction"), ("Fallback", "fallback")):
        if type(record.get(key)) is bool:
            item[field] = record[key]
    for field, key in (("WinningBidder", "winning_bidder"), ("SideChooser", "side_chooser")):
        if record.get(key) in caps:
            item[field] = code(record[key])
    if roster and lanes and len(lanes) == 10:
        changed = any(roster[u].get("side") != SIDES[i//5] or roster[u].get("role") != lanes[i]
                      for i, u in enumerate(ids))
        item["LineupChanged"] = True if changed else record.get("lineup_changed")
        if type(item["LineupChanged"]) is not bool:
            item["LineupChanged"] = None
        if pair and list(pair) == caps and item["LineupChanged"] is False:
            item.update(FirstPickSide=side.title(), FirstPickEvidence="recorded")
    if complete:
        item["PickCount"] = 8
        for p in record["picks"]:
            try:
                when = datetime.fromisoformat(p.get("at"))
            except (TypeError, ValueError):
                when = None
            picks.append(dict(MatchID=item["MatchID"], Slot=p["slot"], Decision=p["decision"],
                              Automatic=p["automatic"], Side=p["side"].title(), Player=code(p["player"]),
                              PickedBy=code(p["picked_by"]) if p.get("picked_by") in caps else None,
                              Source=p["source"] if p.get("source") in ("discord", "web") else None,
                              PickUTC=when.astimezone(timezone.utc).isoformat(timespec="milliseconds")
                              if when and when.tzinfo else None))


def post_time(post):
    # Discord snowflake timestamp in milliseconds.
    return datetime.fromtimestamp(((post >> 22) + 1420070400000) / 1000, timezone.utc)


def utc_boundary(value):
    try:
        result = datetime.fromisoformat(value.removesuffix("Z") + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        raise ValueError("Supply an explicit UTC timestamp, e.g. 2026-12-18T06:03:57.225Z.") from None
    if result.tzinfo is None or result.utcoffset() != timezone.utc.utcoffset(result):
        raise ValueError("The cutoff must be UTC with a Z or +00:00 offset.")
    return result


def check_original(path, through):
    # Verify multiplicity as well as totals. Do not treat two same-signature games as one.
    expected = Counter()
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        for game in csv.DictReader(source):
            mode = {"Open": "open", "Draft": "captains"}[game["Mode"]]
            expected[mode, game["Winner"].lower(), int(game["BlueMMR"]), int(game["RedMMR"])] += 1
    included = Counter({key: n for key, n in through.items() if key[0] in ("open", "captains")})
    if not expected or expected != included:
        raise ValueError("The original season results do not reconcile through this boundary. No files written.")
    return sum(expected.values())


def convert(rows, after_post=None, *, after_utc=None, original=None, include_performance=False):
    if after_utc and (after_post is not None or not original):
        raise ValueError("Use --after-utc with --original and without --after-post.")
    if original and not after_utc and after_post is None:
        raise ValueError("Choose either --after-utc or --after-post to check --original.")
    when = utc_boundary(after_utc) if after_utc else None
    assigned = {}
    matches, players, picks, counts = [], [], [], Counter()
    archive = bool(rows and rows[0].get("archive"))
    if any(bool(r.get("archive")) != archive for r in rows):
        raise ValueError("Do not mix current and archived rows.")
    counts["archive_results" if archive else "current_season_results"] = len(rows)
    # A fallback history message cannot establish teams-post time.
    rows = [dict(r, post=None) if isinstance(r.get("snapshot"), dict)
            and (not positive(r["snapshot"].get("teams_message_id"))
                 or r["snapshot"]["teams_message_id"] != r["post"]) else r for r in rows]
    cutoff = boundary(rows, after_post)
    posts = Counter(row["post"] for row in rows)
    through, modes = Counter(), {name: Counter() for name in (*obs.MODES.values(), "Other")}

    def code(uid):
        return assigned.setdefault(uid, f"P{len(assigned) + 1:04d}")

    for row in rows:
        post, mode = row["post"], row["mode"]
        label = obs.MODES.get(mode, "Other")
        scope = modes[label]
        scope["all"] += 1
        if (cutoff or when) and not positive(post):
            scope["missing_post_unplaced"] += 1
            continue
        if post and posts[post] > 1:
            scope["duplicate_post"] += 1
            continue
        if (cutoff and post <= cutoff) or (when and post_time(post) <= when):
            scope["through_anchor"] += 1
            through[mode, row["winner"], row["blue_rating"], row["red_rating"]] += 1
            continue
        if label == "Other" or row["winner"] not in SIDES:
            scope["unclassified_or_other_mode"] += 1
            continue
        record, series = sources(row)
        snap = obs.snapshot(row)
        games = series.get("games")
        if not isinstance(games, list) or not all(positive(n) for n in games):
            games = []
        if (record.get("kind") == "rematch" or snap.get("kind") == "rematch"
                or series.get("parent") or len(games) > 1):
            scope["rematch"] += 1
            continue
        scope["included"] += 1
        number = snap.get("game_number") or record.get("game_number") or (games[-1] if games else None)
        key = f"Result #{row['id']}"
        item = dict(MatchID=key, Game=f"Game #{number}" if positive(number) else None,
                    Mode=label, Winner=row["winner"].title(),
                    BlueMMR=row["blue_rating"], RedMMR=row["red_rating"], RatingEvidence="unknown",
                    SeriesStatus="original" if games or record or snap else "unknown")
        metrics = obs.enrich(item, row, snap, include_performance)
        if positive(post):
            start = post_time(post)
            item["PostedUTC"] = start.isoformat(timespec="milliseconds")
            try:
                reported = datetime.fromisoformat((snap or record).get("reported_at"))
            except (TypeError, ValueError):
                reported = None
            if reported and reported.tzinfo is not None and reported >= start:
                item["ReportedUTC"] = reported.astimezone(timezone.utc).isoformat(timespec="milliseconds")
                item["ReportIntervalMinutes"] = round((reported - start).total_seconds() / 60, 2)
        matches.append(item)
        ids, lanes = row["ids"], row["lanes"]
        pair, source = pair_for(row, series)
        item["CaptainSource"] = source
        if pair:
            item.update(BlueCaptain=code(pair[0]), RedCaptain=code(pair[1]),
                        CaptainEvidence="verified" if source == "reviewed" else "recorded")
        roster = roster_for(row, record)
        if record and valid_ids(ids):
            export_order(record, pair, ids, lanes, roster, item, code, picks)
        locked = roster_for(row, snap)
        if locked:
            differs = any((p.get("side"), p.get("role")) != (locked[u]["side"], locked[u]["role"])
                          for u,p in roster.items())
            item["LineupChanged"] = differs or snap["lineup_changed"] or item.get("LineupChanged") is True
        if item.get("SwapCount") or item.get("LineupChanged") or item["SnapshotStatus"] == "conflict":
            item.pop("FirstPickSide", None)
            item.pop("FirstPickEvidence", None)
        if not (valid_ids(ids) and lanes and len(lanes) == 10
                and set(lanes[:5]) == set(lanes[5:]) == set(ROLES)):
            scope["included_without_lineup"] += 1
            continue
        item["RatingEvidence"], scores, categories, matrix_source, matrix = role_scores(
            row, locked or roster, locked=bool(locked))
        if item["SnapshotStatus"] == "conflict":
            item["RatingEvidence"], scores, matrix_source, matrix = "conflict", [None]*10, None, [{}]*10
        slots = {(SIDES[i//5], lane): i for i, lane in enumerate(lanes)}
        for i, uid in enumerate(ids):
            draft = roster.get(uid, {})
            p = locked.get(uid, draft)
            prefs = p.get("preferences")
            if not isinstance(prefs, list) or len(prefs) != 3:
                prefs = [None] * 3
            primary, secondary, third = [x if x in (*ROLES, "Fill") else None for x in prefs]
            rank = p.get("solo_rank") or draft.get("solo_rank") or ""
            if not isinstance(rank, str) or not re.fullmatch(
                    r"(?:Iron|Bronze|Silver|Gold|Platinum|Emerald|Diamond) (?:I|II|III|IV)|"
                    r"(?:Master|Grandmaster|Challenger) [\d,]+ LP|Unranked", rank):
                rank = None
            category = categories[i] if categories[i] in ("Primary", "Secondary", "Third", "Fill", "Off-role") else None
            ratings = {r+"MMR": matrix[i][r] for r in ROLES if type(matrix[i].get(r)) is int}
            eligible = p.get("eligible")
            if isinstance(eligible, list) and all(r in ROLES for r in eligible):
                ratings["Eligible"] = "|".join(eligible)
            if type(p.get("emergency")) is bool:
                ratings["Emergency"] = p["emergency"]
            if draft.get("side") in SIDES and draft.get("role") in ROLES:
                ratings.update(DraftSide=draft["side"].title(), DraftRole=draft["role"],
                               DraftOverallMMR=evidence.integer(draft.get("rating")))
                if isinstance(draft.get("role_ratings"),dict):
                    ratings["DraftMMR"] = evidence.integer(draft["role_ratings"].get(draft["role"]))
            if locked:
                category = evidence.assignment(prefs, lanes[i])
                ratings.update(LockSide=p["side"].title(), LockRole=p["role"],
                               LockMMR=evidence.integer(p["role_ratings"].get(p["role"])))
            if rank:
                ratings["RankSource"] = "locked" if locked and p.get("solo_rank") else "draft"
            j = slots[SIDES[1-i//5], lanes[i]]
            ratings.update(OverallMMR=evidence.integer(p.get("rating")), LaneCap=evidence.integer(p.get("lane_cap")),
                           Opponent=code(ids[j]), **obs.observed(metrics, SIDES[i//5], lanes[i]))
            if scores[i] is not None and scores[j] is not None:
                ratings["LaneMMRDiff"] = scores[i] - scores[j]
            players.append(dict(id=key, side=SIDES[i//5].title(), player=code(uid), role=lanes[i],
                                won=SIDES[i//5] == row["winner"], preMMR=scores[i], currentPrimary=primary,
                                secondary=secondary, third=third, currentSolo=rank, Assignment=category,
                                RoleMatrixSource=matrix_source, **ratings))
    for mode_counts in modes.values():
        counts.update(mode_counts)
    counts.update(matches=len(matches), players=len(players), picks=len(picks))
    coverage = dict(counts, modes=modes, boundary="post" if cutoff else "utc" if when else "all")
    coverage["field_coverage"] = obs.coverage(matches, players, picks, include_performance)
    drafts = [m for m in matches if m["Mode"] == "Draft"]
    coverage["draft_evidence"] = dict(
        included=len(drafts),
        recorded_pairs=sum(m.get("CaptainEvidence") == "recorded" for m in drafts),
        reviewed_pairs=sum(m.get("CaptainEvidence") == "verified" for m in drafts),
        unknown_or_conflicting_pairs=sum(not m.get("CaptainEvidence") for m in drafts),
        direct_first_side=sum(bool(m.get("DraftFirstSide")) for m in drafts),
        scorable_first_side=sum(bool(m.get("FirstPickSide")) for m in drafts),
        complete_orders=sum(m.get("PickCount") == 8 for m in drafts),
        changed_lineup=sum(m.get("LineupChanged") is True for m in drafts),
        unknown_series_status=sum(m["SeriesStatus"] == "unknown" for m in drafts),
    )
    if cutoff or when:
        coverage["cutoff_utc"] = (when or post_time(cutoff)).isoformat(timespec="milliseconds")
    if original:
        coverage["original_signatures_checked"] = check_original(original, through)
    return matches, players, picks, coverage


def write(directory, data):
    matches, players, picks, counts = data
    directory.mkdir(mode=0o700, exist_ok=False)
    for name, fields, rows in (("matches", MATCH, matches), ("players", PLAYER, players), ("picks", PICK, picks)):
        with (directory / (name + ".csv")).open("x", encoding="utf-8", newline="") as stream:
            csv_out = csv.DictWriter(stream, fields)
            csv_out.writeheader()
            csv_out.writerows(rows)
    (directory / "coverage.json").write_text(json.dumps(counts, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    anchor = parser.add_mutually_exclusive_group()
    anchor.add_argument("--after-post", type=int)
    anchor.add_argument("--after-utc", help="UTC timestamp of the final original result. Requires --original.")
    parser.add_argument("--original", type=Path, help="Original match CSV with modes, winners and team totals.")
    parser.add_argument("--season-name", help="Exact archived season name. Requires --archived-at.")
    parser.add_argument("--archived-at", help="Exact archive stamp. Requires --season-name.")
    parser.add_argument("--include-performance", action="store_true", help="Include private verified match measures.")
    args = parser.parse_args()
    if args.after_utc and not args.original:
        parser.error("--after-utc requires --original")
    with database.connect() as connection:
        results = fetch(connection, season_name=args.season_name, archived_at=args.archived_at)
    export = convert(results, args.after_post, after_utc=args.after_utc, original=args.original,
                     include_performance=args.include_performance)
    write(args.directory, export)
    print(json.dumps(export[-1]))
