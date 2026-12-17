"""Discord-independent reductions over prospective, ID-backed facts."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from statistics import mean, median
from zoneinfo import ZoneInfo

from pcl_ratings import RANK_RATINGS, ROLES, normalized_preference, rank_for_rating

ET = ZoneInfo("America/New_York")
DEFAULTS = {
    "Games": [100, 250, 500, 1000, 2500],
    "Verified": [100, 150, 200, 250, 500],
    "Participants": [50, 75, 100, 150],
    "Daily": [10, 15, 20, 25],
    "Appearances": [1000, 2500, 5000, 10000],
    "Mayrams": [50, 100, 250, 500],
}
PAGES = [
    "Community Overview",
    "Activity and Participation",
    "Rating Distribution",
    "Game Modes",
    "Match Balance",
    "Role Preferences",
    "Season History",
    "Community Records",
    "Community Milestones",
    "Mayrams",
]
MODES = {
    "open": "Open",
    "emerald": "Emerald",
    "diamond": "Diamond",
    "captains": "Captains Draft",
    "mayram": "Mayrams",
}


def pct(n, d):
    return f"{100 * n / d:.1f}%" if d else "—"


def avg(values):
    return f"{mean(values):,.1f}" if values else "—"


def leaders(counter, low=False):
    if not counter:
        return "—"
    target = (min if low else max)(counter.values())
    return ", ".join(str(k) for k, v in counter.items() if v == target)


def counts(games):
    return Counter(uid for r in games for uid in r["ids"])


def window(now, days):
    return datetime.combine(
        now.date() - timedelta(days=days - 1), datetime.min.time(), ET
    )


def peak(games):
    days = Counter(r["at"].strftime("%A") for r in games)
    hours = Counter(r["at"].hour // 2 for r in games)
    slots = {f"{h * 2:02}–{h * 2 + 2:02}": v for h, v in sorted(hours.items())}
    return days, slots


def distribution(counter, keys, minimum=1):
    total = sum(counter.values())
    return [
        (
            k,
            counter[k] if counter[k] >= minimum or not counter[k] else None,
            pct(counter[k], total)
            if counter[k] >= minimum or not counter[k]
            else "small sample",
        )
        for k in keys
    ]


def ranks(values, detail, minimum):
    def label(r):
        return "Master+" if r == "Master" else r if detail else r.split()[0]

    return distribution(
        Counter(label(rank_for_rating(v)) for v in values),
        dict.fromkeys(map(label, RANK_RATINGS)),
        minimum,
    )


def balance(games):
    blue = sum(r["winner"] == "blue" for r in games)
    gaps = {r["ref"]: abs(r["blue"] - r["red"]) for r in games}
    upsets = {
        r["ref"]: gaps[r["ref"]]
        for r in games
        if gaps[r["ref"]] and (r["blue"] > r["red"]) != (r["winner"] == "blue")
    }
    unequal = sum(bool(x) for x in gaps.values())
    lanes = []
    within = []
    for r in games:
        a, b = dict(r["lanes"][:5]), dict(r["lanes"][5:])
        if set(a) == set(b) == set(ROLES) and all(
            type(v) is int for v in (*a.values(), *b.values())
        ):
            diffs = [abs(a[k] - b[k]) for k in ROLES]
            lanes.extend(diffs)
            within.append(max(diffs) <= r["limit"])
    return {
        "blue": blue,
        "red": len(games) - blue,
        "gaps": gaps,
        "upsets": upsets,
        "unequal": unequal,
        "lanes": lanes,
        "within": within,
    }


def progress(data, now, limits):
    games = [e for e in data["events"] if e["kind"] == "game"]
    current = data["cycles"][0]["sid"]
    values = {
        "Games": len(games),
        "Appearances": 10 * len(games),
        "Daily": sum(e["at"].date() == now.date() for e in games),
        "Verified": data["verified"],
        "Participants": len(counts(r for r in games if r["sid"] == current)),
        "Mayrams": sum(e["kind"] == "mayram" for e in data["events"]),
    }
    return [
        (key, values[key], next((v for v in steps if v > values[key]), steps[-1]))
        for key, steps in limits.items()
        if steps
    ]


def record(values, low=False):
    if not values:
        return "—"
    result = (min if low else max)(values.values())
    winners = [str(k) for k, v in values.items() if v == result]
    return f"{result:,} · " + (
        ", ".join(winners) if len(winners) <= 3 else f"{len(winners)} tied"
    )


def person(values, names):
    high = max(values.values(), default=0)
    if not high:
        return "—"
    winners = [uid for uid, value in values.items() if value == high]
    visible = [names[uid] for uid in winners if uid in names]
    return f"{high:,}" + (
        f" · {', '.join(visible)}"
        if len(visible) == len(winners) <= 3
        else f" · {len(winners)} tied"
        if len(winners) > 1
        else ""
    )


def voice_lines(voice):
    connected = voice["connected"]
    presence = f"{connected:,} connected at update" if connected is not None else "Live count unavailable"
    return [
        f"{voice['today']} today • {voice['week']} this week",
        f"{voice['month']} this month • {voice['season']} this season",
        f"{voice['lifetime']} since {voice['since']}",
        f"{presence} • {voice['peak']:,} all-time peak",
    ]


def build(data, cfg, page=0, days=0, sid="", option="", now=None, names=None):
    """Return JSON-ready summaries only. Current member snapshots never masquerade as historical values."""
    now = (now or datetime.now(UTC)).astimezone(ET)
    today = window(now, 1)
    week = today - timedelta(days=today.weekday())
    active_since = now.timestamp() - 14 * 86400
    cycles = data["cycles"]
    current = cycles[0]
    sid = sid or current["sid"]
    current_scope = not days and sid == current["sid"]
    cycle = next((c for c in cycles if c["sid"] == sid), current)
    start = (
        window(now, days)
        if days
        else cycles[-1]["start"]
        if sid == "*"
        else cycle["start"]
    )
    events = data["events"]

    def selected(r):
        return r["at"] >= start and (days or sid == "*" or r["sid"] == sid)

    all_games = [r for r in events if r["kind"] == "game"]
    all_may = [r for r in events if r["kind"] == "mayram"]
    games = [r for r in all_games if selected(r)]
    may = [r for r in all_may if selected(r)]
    players = data["players"]
    minimum = cfg["minimum"]
    visible = {
        p[0]: names[p[0]][:32] for p in players if p[7] and names and p[0] in names
    }
    ratings = [p[1] for p in players if p[1] and p[1] > 0]
    sample = counts(games)
    milestones = progress(data, now, cfg["limits"])
    period = (
        ("Today" if days == 1 else f"Last {days} days")
        if days
        else "All tracked history"
        if sid == "*"
        else cycle["name"]
    )
    result = {
        "title": PAGES[page],
        "period": period,
        "sections": [],
        "bars": [],
        "chart": [],
        "progress": [],
    }

    def add(title, *lines):
        result["sections"].append((title, list(lines)))

    def chart(label, rows):
        result["chart"] = [label, [(k, v) for k, v in rows if v is not None]]

    def bars(label, rows):
        result["bars"] = rows
        chart(label, [(k, v) for k, v, _ in rows])

    def activity(rows):
        return len(counts(r for r in rows if r["at"].timestamp() >= active_since))

    def trend(source, subset):
        if not days:
            return "Select a date range to compare activity."
        prior_start = start - timedelta(days=days)
        if prior_start < cycles[-1]["start"]:
            return "Insufficient tracked history for comparison."
        prior = [
            r for r in source if prior_start <= r["at"] < now - timedelta(days=days)
        ]
        previous = counts(prior)
        people = counts(subset)
        return (
            f"Prior equal calendar window to {now:%H:%M} ET · {len(prior)} games • {len(previous)} players\n"
            f"Participation {len(people) - len(previous):+} • {len(set(previous) & set(people))} returning"
        )

    def total(source, from_date):
        return sum(r["at"] >= from_date for r in source)

    def by_date(rows):
        return Counter(r["at"].date().isoformat() for r in rows)

    def series(rows, size):
        daily = by_date(rows)
        dates = [(today - timedelta(days=n)).date() for n in reversed(range(size))]
        points = [
            (d.strftime("%m/%d"), daily[d.isoformat()])
            for d in dates
            if d >= cycles[-1]["start"].date()
        ]
        chart("Daily games · ET", points)
        if points:
            add(
                "Daily games · oldest first",
                f"{points[0][0]} – {points[-1][0]} • "
                + " · ".join(str(v) for _, v in points),
            )

    if page == 0:
        result["period"] = current["name"]
        days_, hours = peak(games)
        add(
            "Community",
            f"{data['registered']:,} registered • {data['verified']:,} Verified • {activity(all_games)} active (14d)",
            f"{sum(r['kind'] == 'signup' and r['at'] >= week for r in events)} new registrations this week",
        )
        add(
            "Match activity",
            f"{total(all_games, today)} today • {total(all_games, week)} this week • {len(games):,} this season",
        )
        add(
            "Server performance",
            f"{len(sample)} participants • {len(games) * 10:,} appearances",
            f"{avg(list(sample.values()))} games per player • {avg(ratings) if len(ratings) >= minimum else '—'} average rating",
        )
        if games:
            add("Peak activity", f"{leaders(days_)} • {leaders(hours)} ET")
        else:
            add("Activity", "No completed standard games this season.")
        if voice := data.get("voice"):
            add("Community voice activity", *voice_lines(voice))
        result["progress"] = milestones[:2]
    elif page == 1:
        weekdays, hours = peak(games)
        add(
            "Standard games",
            f"{total(all_games, today)} today • {total(all_games, week)} this week • {total(all_games, today.replace(day=1))} this month",
            f"{len(games)} in period • {len(sample)} participants • {avg(list(sample.values()))} games each",
            f"{activity(all_games)} active now • {sum(r['kind'] == 'signup' and selected(r) for r in events)} registrations",
            trend(all_games, games),
        )
        add("Peak activity", f"{leaders(weekdays)} • {leaders(hours)} ET")
        if len(sample) >= minimum:
            buckets = Counter(
                "1–4" if n < 5 else "5–19" if n < 20 else "20+" for n in sample.values()
            )
            add(
                "Games per participant",
                " • ".join(
                    f"{k} games · {v if v is not None else '—'} players"
                    for k, v, _ in distribution(
                        buckets, ["1–4", "5–19", "20+"], minimum
                    )
                ),
            )
        if option == "hours":
            bars("Two-hour blocks · ET", distribution(hours, hours))
        elif option == "weekdays":
            bars(
                "Games by weekday",
                distribution(
                    weekdays,
                    [
                        "Monday",
                        "Tuesday",
                        "Wednesday",
                        "Thursday",
                        "Friday",
                        "Saturday",
                        "Sunday",
                    ],
                ),
            )
        elif current_scope or days:
            series(all_games, days or 7)
        else:
            bars("Games by weekday", distribution(weekdays, weekdays))
    elif page == 2:
        result["period"] = "Current eligible players"
        if len(ratings) >= minimum:
            add(
                "Rating spread",
                f"{len(ratings)} rated • Mean {avg(ratings)} • Median {median(ratings):,.1f}",
                f"Low {min(ratings):,} • High {max(ratings):,} • Season change (mean) {avg([p[2] for p in players if p[1] and p[1] > 0 and p[2] is not None])}",
            )
            bars("Rating distribution", ranks(ratings, option == "divisions", minimum))
            add(
                "Most populated",
                leaders({k: v for k, v, _ in result["bars"] if v}),
                "Master+ includes the top bracket. PCL has no separate Grandmaster or Challenger cutoffs.",
            )
    elif page == 3:
        checks = [r for r in events if r["kind"] == "ready" and selected(r)]
        mode_count = Counter(r["mode"] for r in games)
        add(
            "Standard queues",
            f"{len(games)} games • Most played {leaders({MODES[k]: v for k, v in mode_count.items()})}",
            trend(all_games, games),
        )
        for key, label in MODES.items():
            rows = may if key == "mayram" else [r for r in games if r["mode"] == key]
            checks_ = [r for r in checks if r["mode"] == key]
            waits = [r["seconds"] for r in rows if r.get("seconds") is not None]
            comparison = ""
            if days and start - timedelta(days=days) >= cycles[-1]["start"]:
                source = all_may if key == "mayram" else all_games
                previous = sum(
                    r["mode"] == key
                    and start - timedelta(days=days)
                    <= r["at"]
                    < now - timedelta(days=days)
                    for r in source
                )
                comparison = f" • {len(rows) - previous:+} games vs prior"
            add(
                label + comparison,
                f"{len(rows)} games • {len(counts(rows))} players • {avg(waits)}s wait (n={len(waits)})",
                f"Ready checks {pct(sum(r['passed'] for r in checks_), len(checks_))} passed (n={len(checks_)})",
            )
        add(
            "Formation",
            f"Balanced {len(games) - mode_count['captains']} • Draft {mode_count['captains']} • Mayrams separate",
        )
        bars(
            "Standard games",
            distribution(
                {label: mode_count[key] for key, label in MODES.items()},
                list(MODES.values())[:-1],
            ),
        )
    elif page == 4:
        if option:
            games = [
                r for r in games if (r["mode"] == "captains") == (option == "draft")
            ]
        if len(counts(games)) >= minimum:
            b = balance(games)
            gaps = list(b["gaps"].values())
            add(
                f"{len(games)} games · {option or 'All formations'}",
                f"Mean gap {avg(gaps)} • Median {median(gaps):,.1f}",
                f"Lane gap {avg(b['lanes'])} (n={len(b['lanes'])}) • Within lane limit {pct(sum(b['within']), len(b['within']))} (n={len(b['within'])})",
                f"Favorite {pct(b['unequal'] - len(b['upsets']), b['unequal'])} • Underdog {pct(len(b['upsets']), b['unequal'])} (n={b['unequal']})",
                f"Closest {record(b['gaps'], True)} • Biggest upset {record(b['upsets'])}",
            )
            for draft, label in ((True, "Draft"), (False, "Balanced")):
                group = [r for r in games if (r["mode"] == "captains") == draft]
                if len(counts(group)) >= minimum:
                    add(
                        label,
                        f"{len(group)} games • Mean gap {avg(list(balance(group)['gaps'].values()))}",
                    )
            bars(
                "Wins by side",
                distribution({"Blue": b["blue"], "Red": b["red"]}, ["Blue", "Red"]),
            )
    elif page == 5:
        if len(players) >= minimum:
            for i, label in enumerate(("Primary", "Secondary", "Third"), 3):
                dist = Counter(normalized_preference(p[i]) or "None" for p in players)
                roles = {k: dist[k] for k in ROLES}
                add(
                    label + " · current",
                    f"Most {leaders(roles) if max(roles.values()) >= minimum else '—'}"
                    + (
                        f" • Potential shortage {leaders(roles, True)}"
                        if i == 3
                        else ""
                    ),
                )
                if (option or "primary") == label.lower():
                    bars(
                        label + " preferences",
                        distribution(dist, [*ROLES, "Fill", "None"], minimum),
                    )
        outcomes = Counter(a for r in games for a in r["assignments"] if a)
        if len(sample) >= minimum and outcomes:
            add(
                "At match time",
                f"{sum(outcomes.values())} recorded choices",
                " • ".join(
                    f"{k} {pct(outcomes[k], sum(outcomes.values()))}"
                    for k in ["Primary", "Secondary", "Third", "Fill", "Off-role"]
                ),
            )
    elif page == 6:
        rows = []
        result["period"] = "Tracked seasons"
        grouped = defaultdict(list)
        for event in all_games:
            grouped[event["sid"]].append(event)
        for c in cycles:
            group = grouped[c["sid"]]
            people = counts(group)
            mean_rating = (
                (avg(ratings) if len(ratings) >= minimum else "—")
                if c == current
                else f"{c['average']:,.1f}"
                if c["average"] and c["sample"] >= minimum
                else "—"
            )
            rows.append((c["name"], len(people)))
            add(
                c["name"] + f" · {c['start']:%b %Y}",
                f"{len(group)} games • {len(people)} players • {avg(list(people.values()))} games each • Rating {mean_rating}",
                " • ".join(
                    f"{MODES[m]} {v}"
                    for m, v in Counter(r["mode"] for r in group).items()
                )
                or "No games",
                "Participant milestones reached · "
                + (
                    ", ".join(
                        str(x)
                        for x in cfg["limits"].get("Participants", [])
                        if x <= len(people)
                    )
                    or "—"
                ),
            )
        if len(rows) >= 3:
            add(
                "Last two completed seasons",
                f"Participation {rows[1][1] - rows[2][1]:+}",
            )
        chart("Participants by season", rows[:10][::-1])
    elif page == 7:
        if len(sample) >= minimum:
            daily = defaultdict(set)
            wins = Counter()
            best = Counter()
            for r in games:
                daily[r["at"].date()].update(r["ids"])
                for i, uid in enumerate(r["ids"]):
                    key = (r["sid"], uid)
                    wins[key] = (
                        wins[key] + 1 if (i < 5) == (r["winner"] == "blue") else 0
                    )
                    best[uid] = max(best[uid], wins[key])
            add(
                "Participation records",
                f"Games in a day • {record(by_date(games))}",
                f"Games in a week • {record(Counter(r['at'].strftime('%G-W%V') for r in games))}",
                f"Players in a day • {record({d: len(v) for d, v in daily.items()})}",
                f"Games by one player • {person(sample, visible)}",
                f"Season win streak • {person(best, visible)}",
            )
            b = balance(games)
            refs = {r["ref"]: f"#{r['ref']} ({r['at']:%b %d, %Y})" for r in games}

            def dated(values):
                return {refs[k]: v for k, v in values.items()}

            add(
                "Match records · gap and match number",
                f"Upset • {record(dated(b['upsets']))}",
                f"Closest • {record(dated(b['gaps']), True)}",
                f"Highest combined • {record({refs[r['ref']]: r['blue'] + r['red'] for r in games})}",
            )
            season_totals = Counter(r["sid"] for r in all_games)
            add(
                "All tracked seasons",
                record(
                    {
                        f"{c['name']} ({c['start']:%Y-%m})": season_totals[c["sid"]]
                        for c in cycles
                    }
                ),
            )
        if len(counts(may)) >= minimum:
            people = defaultdict(set)
            for r in may:
                people[r["at"].date()].update(r["ids"])
            add(
                "Mayrams • peak unique players",
                record({d: len(v) for d, v in people.items()}),
            )
    elif page == 8:
        result["period"] = (
            "Lifetime since activation • seasonal participants • daily ET"
        )
        result["progress"] = milestones
        add("Announced", f"{len(data['reached'])} milestones since activation")
        if data["reached"]:
            add("Latest", *[f"{k} • {v:,}" for _, k, v in data["reached"][:5]])
    else:
        sample = counts(may)
        may_people = counts(all_may)
        values = [p[6] for p in players if p[6] and p[6] > 0 and p[0] in may_people]
        add(
            "Mayrams only",
            f"{len(may)} games • {len(sample)} participants • {activity(all_may)} active now",
            f"{total(all_may, today)} today • {total(all_may, week)} this week",
            trend(all_may, may),
        )
        if len(sample) >= minimum:
            add("Most games", person(sample, visible))
        if days:
            series(all_may, days)
        if len(values) >= minimum:
            add(
                "Current Mayram MMR", f"Average {avg(values)} • Highest {max(values):,}"
            )
            bars("Mayram MMR", ranks(values, False, minimum))
        result["progress"] = [m for m in milestones if m[0] == "Mayrams"]
    if not result["sections"]:
        add(
            "Insufficient data",
            f"Requires {minimum} eligible participants and recorded evidence.",
        )
    return result
