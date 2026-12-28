"""Offline, aggregate gap audit for a private draft_analysis_export directory."""
import argparse
import csv
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from html import escape
from pathlib import Path

from pcl_ratings import ROLES

SIDES = ("Blue", "Red")
MODES = ("Draft", "Open", "Diamond", "Emerald")
COHORTS = ("Unchanged", "Switched", "Changed", "Other")
RATED = ("locked", "draft", "community", "wrapped", "film")
BANDS = (("1–199", 1, 199), ("200–399", 200, 399), ("400–999", 400, 999),
         ("1,000–1,999", 1000, 1999), ("2,000+", 2000, math.inf),
         ("150–250", 150, 250), ("Exactly 200", 200, 200))
PREDICTORS = ("Blue side", "Team total", "Highest player", "Top two", "Middle three",
              "Bottom three", "Players at 2,800+", "Players at 3,000+", "Widest role",
              "More Diamond+ ranks", "More primary roles")
DRAFT_RULES = ("First pick", "First on Blue", "First on Red", "Priority winner",
               "Chose first pick", "Chose a side", "Captain overall", "Prior captain MMR")
MATCH_FIELDS = "MatchID Mode Winner BlueMMR RedMMR RatingEvidence SeriesStatus LineupChanged"
PLAYER_FIELDS = "id side player role won preMMR"
PICK_FIELDS = "MatchID Slot Decision Automatic Side Player"


def read_rows(path, required):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        keys = reader.fieldnames or []
        if len(keys) != len(set(keys)) or not set(required.split()) <= set(keys):
            raise ValueError(f"Invalid columns in {path.name}")
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError(f"Malformed row in {path.name}")
        return rows


def number(value):
    if value in ("", None):
        return None
    if not re.fullmatch(r"-?[0-9]{1,12}", value):
        raise ValueError("Invalid number in private export")
    return int(value)


def sign(gap):
    return (gap > 0) - (gap < 0)


def side(name):
    return {"Blue": 1, "Red": -1}.get(name)


@dataclass
class Game:
    key: str
    mode: str
    winner: int
    cohort: str
    evidence: str
    edge: dict
    lanes: dict
    gold: dict
    captain_pair: bool
    manual: int | None


def decisions(m, picks, players):
    """Validate click order separately from reserved slots. Return manual count or unknown."""
    if not picks and m.get("PickCount") in ("", "0", None):
        return None
    first = m.get("DraftFirstSide")
    caps = {s: m.get(f"Original{s}Captain") for s in SIDES}
    if (m["Mode"] != "Draft" or len(picks) != 8 or m.get("PickCount") != "8"
            or first not in SIDES or not all(caps.values()) or len(set(caps.values())) != 2):
        raise ValueError("Incomplete draft in picks.csv")
    second = SIDES[1 - SIDES.index(first)]
    remaining = dict(enumerate([first, second, second, first, first, second, second, first], 1))
    taken = set(caps.values())
    count = 0
    for p in picks:
        slot, team = number(p["Slot"]), p["Side"]
        if (slot not in remaining or remaining[slot] != team or not p["Player"]
                or p["Player"] in taken or p["Automatic"] not in ("True", "False")):
            raise ValueError("Invalid draft slot or duplicate player")
        if p["Automatic"] == "False":
            if slot != min(remaining) or (p.get("PickedBy") and p["PickedBy"] != caps[team]):
                raise ValueError("Picker or action conflicts with the snake order")
            count += 1
        elif p.get("PickedBy"):
            raise ValueError("Automatic pick has a picker")
        if not count or number(p["Decision"]) != count:
            raise ValueError("Invalid pick decision group")
        taken.add(p["Player"])
        del remaining[slot]
    if players:
        original = {u: team for team, u in caps.items()}
        original.update({p["Player"]: p["Side"] for p in picks})
        for p in players:
            team = p.get("DraftSide") or (p["side"] if m["LineupChanged"] == "False" else "")
            if p["player"] not in original or (team and team != original[p["player"]]):
                raise ValueError("Draft order conflicts with roster")
    return count


def parse(m, players, picks):
    key, mode, result = m["MatchID"], m["Mode"], side(m["Winner"])
    changed, swaps = m["LineupChanged"], number(m.get("SwapCount"))
    evidence = m["RatingEvidence"] or "unknown"
    if (mode not in MODES or not result or evidence not in (*RATED, "unknown", "conflict")
            or changed not in ("True", "False", "") or (swaps is not None and swaps < 0)
            or m["SeriesStatus"] not in ("original", "unknown", "")):
        raise ValueError("Invalid match metadata")
    slots = {(p["side"], "ADC" if p["role"] == "Bot" and evidence == "film" else p["role"]): p
             for p in players}
    ids = {p["player"] for p in players}
    if players and (len(players) != 10 or len(ids) != 10 or "" in ids or
                    set(slots) != {(s, r) for s in SIDES for r in ROLES}):
        raise ValueError("Incomplete or duplicate roster")
    if any(p["won"] != str(side(p["side"]) == result) for p in players):
        raise ValueError("Player and game outcomes conflict")
    totals = [number(m[s + "MMR"]) for s in SIDES]
    gap = None if None in totals else totals[0] - totals[1]
    edge = {"Blue side": 1, "Team total": gap}
    # Require ten observations. Never fill a missing label from a profile today.
    tiers = "Iron Bronze Silver Gold Platinum Emerald Diamond Master Grandmaster Challenger".split()
    ranks = [((p.get("currentSolo") or "").split() or [""])[0] for p in players]
    primary = [p.get("currentPrimary") for p in players]
    if players and all(r in tiers for r in ranks):
        edge["More Diamond+ ranks"] = sum(side(p["side"]) for p, r in zip(players, ranks) if r in tiers[6:])
    if players and all(r in ROLES or (r == "Bot" and evidence == "film") for r in primary):
        edge["More primary roles"] = sum(side(p["side"]) for p, r in zip(players, primary)
                                         if p["role"] == r)
    lanes, gold = {}, {}
    if evidence in RATED:
        if not players or gap is None:
            raise ValueError("Missing players or totals for rated lineup")
        scores = [[number(slots[s, r]["preMMR"]) for r in ROLES] for s in SIDES]
        if any(None in team for team in scores) or list(map(sum, scores)) != totals:
            raise ValueError("Assigned ratings do not reconcile with both totals")
        lanes = {r: b - a for r, b, a in zip(ROLES, *scores)}
        best = max(map(abs, lanes.values()))
        values = set(lanes.values())
        edge["Widest role"] = best * ((best in values) - (-best in values))
        for key_name, view in (("Highest player", lambda a: a[0]), ("Top two", lambda a: sum(a[:2])),
                               ("Middle three", lambda a: sum(a[1:4])), ("Bottom three", lambda a: sum(a[2:])),
                               ("Players at 2,800+", lambda a: sum(x >= 2800 for x in a)),
                               ("Players at 3,000+", lambda a: sum(x >= 3000 for x in a))):
            blue, red = [view(sorted(team, reverse=True)) for team in scores]
            edge[key_name] = blue - red
    for role in ROLES:
        if players:
            blue, red = [number(slots[s, role].get("LaneGoldDiff15")) for s in SIDES]
            if (blue is None) != (red is None) or (blue is not None and blue != -red):
                raise ValueError("Inconsistent paired 15-minute gold evidence")
            if blue is not None:
                gold[role] = blue
    cohort = "Other"
    if changed == "True" or swaps:
        cohort = "Changed"
    elif (m["SeriesStatus"] == "original" and changed == "False" and swaps == 0
          and evidence in ("locked", "draft")):
        cohort = "Switched" if mode == "Open" and m.get("SignupMode") == "Draft" else "Unchanged"
    caps = [m.get(s + "Captain") for s in SIDES]
    valid_caps = (mode == "Draft" and m.get("CaptainEvidence") in ("recorded", "verified", "bot record", "saved board")
                  and all(caps) and all(any(p["side"] == s and p["player"] == c for p in players)
                                        for s, c in zip(SIDES, caps)))
    manual = decisions(m, picks, players)
    if valid_caps and cohort == "Unchanged" and [m.get("Original" + s + "Captain") for s in SIDES] == caps:
        p = {row["player"]: row for row in players}
        overall = [number(p[uid].get("DraftOverallMMR")) for uid in caps]
        if None not in overall:
            edge["Captain overall"] = overall[0] - overall[1]
        experience = [number(m.get(s + "PriorCaptainGames")) for s in SIDES]
        form = [number(m.get(s + "PriorCaptainMMR")) for s in SIDES]
        if None not in form and all(x is not None and x > 0 for x in experience):
            edge["Prior captain MMR"] = form[0] - form[1]
    first = m.get("FirstPickSide")
    if first and (not valid_caps or first not in SIDES or m.get("FirstPickEvidence") != "recorded"
                  or m.get("DraftFirstSide") != first or m.get("FirstPickCaptain") != caps[SIDES.index(first)]
                  or [m.get("Original" + s + "Captain") for s in SIDES] != caps or changed != "False"):
        raise ValueError("First pick evidence conflicts with captains or lineup")
    if first and cohort == "Unchanged":
        edge["First pick"] = edge["First on " + first] = side(first)
        priority = m.get("PriorityCaptain")
        if priority in caps:
            priority_side = SIDES[caps.index(priority)]
            edge["Priority winner"] = side(priority_side)
            choice = m.get("PriorityChoice")
            if choice:
                if choice != ("first_pick" if priority_side == first else priority_side.lower()):
                    raise ValueError("Priority choice conflicts with first pick")
                edge["Chose first pick" if choice == "first_pick" else "Chose a side"] = side(priority_side)
    return Game(key, mode, result, cohort, evidence, edge, lanes, gold, valid_caps, manual)


def load(directory):
    matches = read_rows(directory / "matches.csv", MATCH_FIELDS)
    players = read_rows(directory / "players.csv", PLAYER_FIELDS)
    picks = read_rows(directory / "picks.csv", PICK_FIELDS)
    manifest = json.loads((directory / "coverage.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Invalid coverage manifest")
    for field, group in (("matches", matches), ("players", players), ("picks", picks)):
        if type(manifest.get(field)) is not int or manifest[field] != len(group):
            raise ValueError("Coverage counts do not match the exported files")
    per_game, actions = defaultdict(list), defaultdict(list)
    for p in players:
        per_game[p["id"]].append(p)
    for p in picks:
        actions[p["MatchID"]].append(p)
    keys = {m["MatchID"] for m in matches}
    if (len(keys) != len(matches) or not all(re.fullmatch(r"(?:Result #[1-9][0-9]{0,9}|F[0-9]{2})", k) for k in keys)
            or (set(per_game) | set(actions)) - keys):
        raise ValueError("Duplicate, invalid or orphan match key")
    games = []
    excluded = manifest.get("rematch", 0)
    if type(excluded) is not int or excluded < 0:
        raise ValueError("Invalid excluded count")
    for m in matches:
        if m["SeriesStatus"] == "rematch":
            excluded += 1
            continue
        games.append(parse(m, per_game[m["MatchID"]], actions[m["MatchID"]]))
    return games, excluded


def counts(samples):
    """One sample is (game key, signed success). Ties and blanks make no call."""
    items = list(samples)
    tally = Counter(sign(x) if x is not None else None for _, x in items)
    w, l = tally[1], tally[-1]
    n = w + l
    games = len({key for key, x in items if x})
    interval = None
    if n and n == games:
        z = 1.95996398454
        center = (w + z*z/2) / (n + z*z)
        half = z * math.sqrt(w*l/n + z*z/4) / (n + z*z)
        interval = [round(100*max(0, center-half), 1), round(100*min(1, center+half), 1)]
    return dict(wins=w, losses=l, tied=tally[0], unknown=tally[None], calls=n,
                games_called=games, pct=round(100*w/n, 1) if n else None, wilson95_pct=interval)


def snapshot(games):
    return dict(games=len(games), rated=sum(bool(g.lanes) for g in games),
                captain_pairs=sum(g.captain_pair for g in games),
                complete_orders=sum(g.manual is not None for g in games),
                manual_actions=sum(g.manual for g in games if g.manual is not None),
                automatic_slots=sum(8-g.manual for g in games if g.manual is not None),
                scorable_first_picks=sum("First pick" in g.edge for g in games),
                lane_gold_observed=sum(len(g.gold) for g in games),
                lane_gold_paired_with_ratings=sum(len(g.gold.keys() & g.lanes.keys()) for g in games),
                rating_sources=dict(Counter(g.evidence for g in games)))


def summarize(games, opposition):
    def outcome(g, name):
        x = g.edge.get(name)
        return x*g.winner if x is not None else None

    def by_group(samples):
        bands = {label: counts((k, x) for k, x in samples if x is not None and lo <= abs(x) <= hi)
                 for label, lo, hi in BANDS}
        return {"All gaps": counts(samples), **bands}

    names = PREDICTORS + (DRAFT_RULES if games[0].mode == "Draft" else ())
    rules = {name: counts((g.key, outcome(g, name)) for g in games) for name in names}
    for name in ("First on Blue", "First on Red", "Chose first pick", "Chose a side"):
        if name in rules:
            rules[name] = counts((g.key, outcome(g, name)) for g in games if name in g.edge)
    team = by_group([(g.key, outcome(g, "Team total")) for g in games])
    sides = {s: counts((g.key, outcome(g, "Team total")) for g in games
                       if sign(g.edge["Team total"] or 0) == side(s)) for s in SIDES}
    comparisons = [("Top two", "Team total"), ("Top two", "Blue side"),
                   ("Widest role", "Team total"), ("More Diamond+ ranks", "Team total"),
                   ("More primary roles", "Team total")]
    if games[0].mode == "Draft":
        comparisons.extend([("First pick", "Team total"), ("First pick", "Top two"),
                            ("First pick", "Prior captain MMR")])
    conflicts = {}
    for rule, baseline in comparisons:
        comparable = [g for g in games if g.edge.get(rule) and g.edge.get(baseline)]
        called = counts((g.key, outcome(g, rule)) for g in comparable if g.edge[rule]*g.edge[baseline] < 0)
        conflicts[rule + " vs " + baseline] = dict(called, comparable=len(comparable),
                                                   agree=len(comparable)-called["calls"])
    roles, gold_by_gap, balanced = {}, {}, {}
    for role in ["All roles", *ROLES]:
        samples = [(g, r, g.lanes.get(r)) for g in games for r in ROLES if role in ("All roles", r)]
        summary = by_group([(g.key, x*g.winner if x is not None else None) for g, _, x in samples])
        for label, check in (("Other four ahead", 1), ("Other four even", 0), ("Other four behind", -1)):
            summary[label] = counts((g.key, x*g.winner) for g, _, x in samples
                                    if x and sign(x*(g.edge["Team total"]-x)) == check)
        balanced[role] = by_group([(g.key, x*g.winner) for g, _, x in samples
                                   if x is not None and abs(g.edge["Team total"] - x) <= 200])
        # Gold is a separate endpoint. A zero lead is a real observation.
        # Bin on the absolute rating difference, never the currency difference.
        gold = [(g.key, abs(x), sign(x)*g.gold[r] if r in g.gold else None)
                for g, r, x in samples if x]
        summary["Gold lead at 15"] = counts((key, gold_gap) for key, _, gold_gap in gold)
        gold_by_gap[role] = {label: counts((key, v) for key, gap, v in gold if lo <= gap <= hi)
                             for label, lo, hi in BANDS}
        roles[role] = summary
    one, two = [], []
    for g in games:
        if any(abs(v) >= opposition for v in g.lanes.values()):
            directions = {sign(v) for v in g.lanes.values() if abs(v) >= opposition}
            (one if len(directions) == 1 else two).append((g.key, outcome(g, "Widest role")))
    return dict(coverage=snapshot(games), rules=rules, team=team, higher_total_by_side=sides,
                roles=roles, gold_by_gap=gold_by_gap, balanced=balanced, conflicts=conflicts,
                unanswered=counts(one), both_sides=counts(two))


def analyze(games, excluded, opposition=1000):
    if type(opposition) is not int or not 1 <= opposition <= 1000000:
        raise ValueError("Use a positive opposition threshold up to 1000000")
    groups = {}
    for cohort in COHORTS:
        for mode in MODES:
            selected = [g for g in games if g.mode == mode and g.cohort == cohort]
            if selected:
                groups[f"{mode} · {cohort}"] = summarize(selected, opposition)
    return dict(coverage=snapshot(games), excluded_rematches=excluded,
                opposition_threshold=opposition, groups=groups)


def matchup_rows(games):
    for g in games:
        for role in ROLES:
            x = g.lanes.get(role)
            team = g.edge["Team total"]
            yield dict(match=g.key, mode=g.mode, cohort=g.cohort, source=g.evidence, role=role,
                       winner=SIDES[int(g.winner == -1)], team_blue_minus_red=team,
                       role_blue_minus_red=x, other_four_blue_minus_red=team-x if x is not None else None,
                       higher_role_team_won=x*g.winner > 0 if x else None,
                       gold15_blue_minus_red=g.gold.get(role),
                       higher_role_at_15={-1: "Behind", 0: "Tied", 1: "Ahead"}[sign(x*g.gold[role])]
                       if x and role in g.gold else None)


def table(records, heading="Team wins", empty=False):
    rows = []
    for label, r in records.items():
        if not empty and r["calls"] + r["tied"] + r["unknown"] == 0:
            continue
        ci = r["wilson95_pct"]
        span = f"{ci[0]:g}–{ci[1]:g}%" if ci else "—"
        ratio = "—" if not r["calls"] else f'{r["pct"]:g}%'
        bar = f'<i style="width:{r["pct"]}%"></i>' if r["calls"] else ""
        rows.append(f'<tr><th scope="row">{escape(label)}</th>'
                    f'<td>{r["wins"]}–{r["losses"]}</td><td>{r["games_called"]}</td>'
                    f'<td>{r["tied"]}</td><td>{r["unknown"]}</td>'
                    f'<td><b>{ratio}</b><div>{bar}</div></td><td>{span}</td></tr>')
    return (f'<div class="scroll"><table><thead><tr><th>{escape(heading)}</th><th>W–L</th>'
            '<th>Games¹</th><th>Ties</th><th>Missing</th><th>Rate</th><th>95% range</th>'
            '</tr></thead><tbody>'+''.join(rows)+'</tbody></table></div>')


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>PCL · Rating gaps</title><style>
*{box-sizing:border-box}body{margin:auto;max-width:1040px;background:#0c1621;color:#ecf3f8;
font:16px/1.5 system-ui,sans-serif;padding:32px 4%;font-variant-numeric:tabular-nums}
small,h3{color:#6ee5c3;letter-spacing:.13em;font:bold 13px monospace;text-transform:uppercase}
h1{font-size:clamp(34px,5vw,60px);margin:12px 0;line-height:1.04;letter-spacing:-.035em}
h2{font-size:23px;margin:26px 0 5px}p{max-width:83ch;color:#b5c5d6;margin:8px 0 16px}
.summary{display:flex;gap:15px;flex-wrap:wrap;margin:25px 0}.summary div{flex:1 1 130px;
font-size:14px;color:#b7cad9;border-top:2px solid #526780;padding-top:10px}
.summary strong{display:block;color:#83eace;font-size:30px}.scroll{overflow-x:auto}
details{border:1px solid #384d61;border-radius:10px;padding:12px 20px;background:#142332;margin:13px 0}
details details{background:#101c28;padding:8px 15px}summary{cursor:pointer;font-weight:700;padding:6px 0}
summary span{color:#ffcd83}summary:hover{color:#6ee5c3}table{width:100%;border-collapse:collapse}
td,th{border-bottom:1px solid #324557;text-align:right;white-space:nowrap;padding:10px 8px;font-size:14px}
th:first-child{text-align:left}thead th{font-size:12px;color:#a9bed0}td b{color:#6ee5c3}
td div{background:#30445c;min-width:84px;height:5px;position:relative;margin:5px 0 0 auto}
td i{display:block;height:100%;background:#6ee5c3}td div:after{content:'';position:absolute;left:50%;
height:9px;top:-2px;border-left:1px solid white}.hint{font-size:14px}
.headline{background:#152b38;padding:15px 20px;border-left:3px solid #62dfbc;margin:16px 0}
.headline p{margin:5px 0 0}.headline strong{color:#fff}.headline span{color:#ffcd83}
@media(max-width:650px){body{padding:18px 3%}details,details details{padding:8px}td,th{padding:8px 5px}}
</style><body><small>PCL &nbsp; / &nbsp; Private match research</small><h1>When does a rating gap matter?</h1>
<p>The higher-rated side gets a win if it won the game. The role rows use the player’s assigned
role rating. For example, a 200-point Top advantage counts as a win if that team won, even if Top
fell behind in gold.</p>"""


def render(report):
    overall = report["coverage"]
    tiles = [(overall["games"], "Results"), (overall["rated"], "Reconciled lineups"),
             (overall["scorable_first_picks"], "Scorable first picks"),
             (overall["lane_gold_paired_with_ratings"], "Gold pairs at 15"),
             (report["excluded_rematches"], "Rematches excluded")]
    parts = [PAGE, '<div class="summary">'+''.join(f"<div><strong>{x}</strong>{label}</div>"
                                                    for x, label in tiles)+'</div>']
    if overall["rating_sources"].get("film"):
        parts.append("<p><strong>Historical cards included.</strong> Film ratings are reviewed originals. "
                     "Missing pick order, swaps and lane measurements remain unverified.</p>")
    if not overall["games"]:
        parts.append("<h2>No qualifying results yet</h2><p>Keep this export for its coverage log. "
                     "No result has been estimated.</p></body></html>")
        return "".join(parts)
    featured, first = next(iter(report["groups"].items()))
    near = first["roles"]["All roles"]["150–250"]
    parts.append(f'<div class="headline"><small>{escape(featured)} &nbsp; / &nbsp; Around 200 MMR</small>')
    if near["calls"]:
        parts.append(f'<p>The team with the higher role rating went '
                     f'<strong>{near["wins"]}–{near["losses"]}</strong> at gaps of 150 to 250 points. '
                     f'Those <span>{near["calls"]} matchups</span> came from '
                     f'<span>{near["games_called"]} distinct games</span>.</p>')
    else:
        parts.append("<p>No verified matchup falls between 150 and 250 points in this group.</p>")
    parts.append("""</div><p class="hint"><b>Unchanged</b> requires an original game, a pre-match snapshot,
an unchanged lineup and zero recorded swaps. <b>Switched</b> separates qualifying Open games that
began as Draft. <b>Changed</b> includes reversed swaps.
<b>Other</b> covers historical or incomplete evidence.</p>
<p class="hint">¹ Count distinct games with a decision. Multiple roles can share one result.
Ties and missing values stay out of percentages. The vertical mark is 50%. Wilson 95% ranges assume
independent games and are omitted when calls repeat within a game. Recurring players, different
opponents and exploring many cutoffs limit interpretation. These are associations.</p>""")
    for index, (title, info) in enumerate(report["groups"].items()):
        c = info["coverage"]
        labels = {"film": "film cards", "draft": "draft snapshots", "locked": "locked snapshots",
                  "community": "community records", "wrapped": "pre-settlement records",
                  "unknown": "unknown", "conflict": "conflicts"}
        src = ", ".join(f"{n} {labels[s]}" for s, n in sorted(c["rating_sources"].items()))
        parts.append(f'<details{" open" if index == 0 else ""}><summary>{escape(title)}'
                     f' &nbsp; <span>{c["games"]} games</span></summary>'
                     f'<p>{c["rated"]} lineups match both team totals. Rating sources include {src}.</p>')
        rules = info["rules"]
        parts += ["<h2>Which team won?</h2><p>Top two adds the two highest ratings on each side. "
                  "Middle three uses the second through fourth. Widest role backs the biggest single "
                  "advantage. Equal opposite extremes tie. Rank comparisons require ten ranked Solo/Duo "
                  "labels. Primary comparisons require ten specific first choices. Film profile labels "
                  "may differ from the original signups.</p>",
                  table({name: rules[name] for name in PREDICTORS})]
        if "First pick" in rules:
            parts.append(f'<h2>Who had the choice?</h2><p>{c["captain_pairs"]} captain pairs, '
                         f'{c["complete_orders"]} full orders, {c["manual_actions"]} recorded manual picks and '
                         f'{c["automatic_slots"]} recorded automatic placements. First pick requires a '
                         'recorded side with matching captains in the unchanged group. Choice rows '
                         'follow the draw winner, who can take first pick or choose a side. '
                         'Captain overall compares player ratings. Prior captain MMR uses the separate '
                         'standings before pick one and requires prior recorded games for both.</p>')
            parts.append(table({name: rules[name] for name in DRAFT_RULES
                                if name not in ("First on Blue", "First on Red", "Chose first pick", "Chose a side")}))
            parts.append(table({name: rules[name]
                                for name in ("First on Blue", "First on Red", "Chose first pick", "Chose a side")},
                               "Known subset", True))
        opposite = {f"{name} · {row['agree']} agree": row for name, row in info["conflicts"].items()
                    if row["comparable"]}
        if opposite:
            parts += ["<h2>Do these signals tell us anything different?</h2>"
                      "<p>Take the games where two rules pick opposite sides. W–L follows the first "
                      "rule. If both rules always agree, this sample cannot separate them. "
                      "Ties and unknowns in either rule sit out.</p>",
                      table(opposite, "When they disagree", True)]
        parts += ["<h2>Full team rating gaps</h2><p>Use the sum across all five assigned roles. "
                  "The final two bands zoom in on 200 and overlap the main bands.</p>",
                  table(info["team"], "MMR difference", True),
                  table(info["higher_total_by_side"], "Side with higher total", True)]
        threshold = report["opposition_threshold"]
        parts += [f"<h2>Can another role offset the advantage?</h2><p>Focus on complete lineups "
                  f"with a role gap of at least {threshold:,}. Count the team with the widest "
                  "advantage once per game.</p>",
                  table({"One side only": info["unanswered"], "Both sides": info["both_sides"]},
                        "Where a gap occurs", True),
                  "<h2>Role gaps</h2><p>For each matchup, remove that role and add the other four "
                  "ratings on each side. Check whether the higher-rated player had stronger teammates "
                  "or had to overcome a deficit.</p>"]
        for role, values in info["roles"].items():
            metrics = {name: r for name, r in values.items() if name != "Gold lead at 15"}
            parts.append(f'<details{" open" if role == "All roles" else ""}><summary>{role}</summary>'
                         + table(metrics, "Role MMR difference", True) + "</details>")
        parts += ["<h2>What if the other four are closely matched?</h2>"
                  "<p>Keep matchups where the two groups of four are within 200 points in total. "
                  "A 350-point Mid edge in a game with a 250-point team edge leaves a 100-point "
                  "deficit elsewhere and qualifies. This descriptive filter still mixes different "
                  "players and role combinations.</p>"]
        for role, values in info["balanced"].items():
            if values["All gaps"]["calls"] + values["All gaps"]["tied"]:
                parts.append(f'<details><summary>{role} · Other four within 200</summary>'
                             + table(values, "Role MMR difference", True) + "</details>")
        if not (info["balanced"]["All roles"]["All gaps"]["calls"]
                or info["balanced"]["All roles"]["All gaps"]["tied"]):
            parts.append("<p>No eligible matchups in this group.</p>")
        parts.append("<h2>Was the higher-rated player ahead at 15 minutes?</h2>")
        if c["lane_gold_paired_with_ratings"]:
            parts += ["<p>W means more gold at the time check. L means less. Equal gold is a tie. "
                      "Equal ratings give no favored player. This measures a gold lead only.</p>",
                      table({role: vals["Gold lead at 15"] for role, vals in info["roles"].items()},
                            "Gold comparison", True)]
            for role, gold_bands in info["gold_by_gap"].items():
                if not any(r["calls"] + r["tied"] for r in gold_bands.values()):
                    continue
                parts.append(f'<details><summary>{role} · Gold at 15 by rating gap</summary>'
                             + table(gold_bands, "Role MMR difference", True) + "</details>")
        else:
            parts.append("<p>No verified gold observations paired with ratings. "
                         "The team result cannot establish who won lane.</p>")
        parts.append("</details>")
    return "".join(parts) + "</body></html>"


def run(directory, target, opposition=1000):
    games, excluded = load(directory)
    result = analyze(games, excluded, opposition)
    page = render(result)
    target.mkdir(mode=0o700, exist_ok=False)
    (target / "report.html").write_text(page, encoding="utf-8")
    (target / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    with (target / "matchups.csv").open("x", encoding="utf-8", newline="") as f:
        columns = ("match mode cohort source role winner team_blue_minus_red role_blue_minus_red "
                   "other_four_blue_minus_red higher_role_team_won gold15_blue_minus_red higher_role_at_15")
        writer = csv.DictWriter(f, columns.split())
        writer.writeheader()
        writer.writerows(matchup_rows(games))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--opposition", type=int, default=1000, help="Opposing role gap threshold")
    args = parser.parse_args()
    print(json.dumps(run(args.directory, args.target, args.opposition)["coverage"]))
