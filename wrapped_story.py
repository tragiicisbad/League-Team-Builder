"""Personal highlights computed only from supplied archived facts."""
from collections import Counter
from datetime import timezone
from fractions import Fraction

import re
import discord

from pcl_ratings import ROLES, rank_for_rating
import player_relationships as relationships

ROLE_MINIMUM = 5


def clean(value, limit=48):
    value = re.sub(r"https?://\S+|\d{15,}", "", str(value), flags=re.I)
    return discord.utils.escape_markdown(discord.utils.escape_mentions(" ".join(value.split())[:limit]))


def recap(uid, season, row, places, titles, timeline, games, names):
    wins, losses, scores, earned, main, second, avoid, hot, cold = row
    total = wins + losses
    data = dict(season=season.label, wins=wins, losses=losses, scores=scores, earned=earned,
                games=total, rating=scores[0], places=places, titles=titles, roles={}, people=[],
                preferences=[main, second, avoid], evidence=0, series=[])
    if season.complete and hot is not None and cold is not None:
        data.update(hot=hot, cold=cold)

    # A partial record is labeled. Conflicting evidence never replaces official counters.
    outcomes = [(g.roles[g.ids.index(uid)], (g.ids.index(uid)<5) == (g.winner=="blue")) for g in games]
    if sum(w for _, w in outcomes) > wins or sum(not w for _, w in outcomes) > losses:
        games, outcomes = [], []
    data["evidence"] = len(games)
    for lane in ROLES:
        results = [won for role, won in outcomes if role == lane]
        if results:
            data["roles"][lane] = (sum(results), len(results))
    by_role = data["roles"]
    if by_role:
        played = max(n for w, n in by_role.values())
        data["main"] = " / ".join(role for role, (w, n) in by_role.items() if n == played)
        qualified = [(Fraction(w, n), n, role) for role, (w, n) in by_role.items() if n >= ROLE_MINIMUM]
        if qualified:
            data["best"] = max(qualified)[2]
    summary = relationships.summarize(games, uid)
    for board, labels in ((summary.teammates, ("Most frequent teammate", "Best teammate", "Lowest synergy")),
                          (summary.opponents, ("Most frequent rival", None, "Toughest opponent"))):
        qualified = {other: record for other, record in board.items() if other in names}
        for label, other in zip(labels, relationships.highlights(qualified)):
            if label and other is not None:
                record = qualified[other]
                data["people"].append((label, names[other], record.wins, record.losses))

    events = [t for t in timeline if t[0] == "game"]
    if timeline and timeline[0][0] == "start":
        data["start"] = timeline[0][1][0]
        if (len(events) == total and sum(t[5] for t in events) == wins
                and timeline[-1][1] == scores and all(t[0] != "game" or t[2] == timeline[i-1][1]
                                                     for i, t in enumerate(timeline))):
            series = [t[1][0] for t in timeline]
            data.update(series=series, peak=max(series), low=min(series),
                        lane_peaks=[max(t[1][i] for t in timeline) for i in range(1, 6)],
                        adjustments=sum(t[0] == "adjustment" for t in timeline))
            promotions = [(t[1][0], n) for n, t in enumerate(events, 1)
                          if t[1][0] > t[2][0] and rank_for_rating(t[1][0]) != rank_for_rating(t[2][0])]
            if promotions:
                value, n = max(promotions)
                data["milestone"] = f"Game {n}  ·  Promoted to {rank_for_rating(value)}"
            gains = [t[3] for t in events if t[3] is not None]
            if gains:
                data.update(gain=max([0, *gains]), loss=min([0, *gains]))
            days = Counter(t[4].astimezone(timezone.utc).date() for t in events)
            data["day"], data["daily"] = days.most_common(1)[0]
    return data


def record(w, l):
    return f"{w}W  ·  {l}L  ·  {w/(w+l):.1%}"


def spark(values):
    low, high = min(values), max(values)
    sampled = [values[round(i*(len(values)-1)/31)] for i in range(32)] if len(values)>32 else values
    return "".join("▁▂▃▄▅▆▇█"[round(7*(v-low)/max(1, high-low))] for v in sampled)


def pages(data):
    d = data
    w, l = d["wins"], d["losses"]
    rating = d["rating"]
    net = d["earned"]
    score = f"**{rating:,}**  ·  {rank_for_rating(rating)}"
    change = f"{net:+,} earned" if net is not None else ""
    result = f"**{d['games']} games**  ·  {record(w, l)}"
    place = d["places"]
    standing = f"**#{place[1]}** of {place[0]} eligible competitors" if place else ""
    earned = "  ·  ".join(filter(None, (score, change)))
    titles = "\n".join(d["titles"])
    intro_lines = [result, earned, standing]
    if voice := d.get("voice"):
        day_label = "day" if voice["days"] == 1 else "days"
        intro_lines.extend([
            f"**Your voice time**  ·  {voice['total']} across {voice['days']:,} calendar {day_label} (ET)",
            f"Longest session  **{voice['longest']}**  ·  Best streak  **{voice['streak']}-day run**",
        ])
    intro = ("Your season in numbers", intro_lines)

    lanes = dict(zip(ROLES, d["scores"][1:]))
    high = " / ".join(role for role, value in lanes.items() if value == max(lanes.values()))
    role_lines = [f"**Highest rated**  {high} · {max(lanes.values()):,}"]
    main, second, avoid = d["preferences"]
    if main and second:
        role_lines.append(f"Preferred  {clean(main)} / {clean(second)}" +
                          (f"  ·  Avoided {clean(avoid)}" if avoid and avoid != "None" else ""))
    if d.get("best"):
        role_lines.append(f"Best qualifying role  **{d['best']}** · {ROLE_MINIMUM}+ games")
    if d.get("lane_peaks"):
        peaks = d["lane_peaks"]
        role_lines.append(f"Lane peak  **{ROLES[peaks.index(max(peaks))]} · {max(peaks):,}**")
    if d["roles"]:
        role_lines.append("\n".join(f"**{role}**  {n} games · {w1}W / {n-w1}L" +
                                    (f" · {w1/n:.1%}" if n >= ROLE_MINIMUM else "")
                                    for role, (w1, n) in d["roles"].items()))
        role_lines.append(f"-# {sum(n for _, n in d['roles'].values())} verified assignments · rates from five games")
    role = ("Most played · " + d["main"] if d.get("main") else "Your role preferences", role_lines)
    people = [f"**{title}**  ·  {clean(name)}\n{win+loss} shared games · {record(win, loss)}"
              if win+loss >= relationships.MIN_GAMES else f"**{title}**  ·  {clean(name)}\n{win+loss} shared games"
              for title, name, win, loss in d["people"]]
    people.append(f"-# {d['evidence']} verified rosters · comparisons from {relationships.MIN_GAMES} shared games")
    extremes = []
    if "hot" in d:
        extremes.append(f"**Longest runs**\n{d['hot']} wins  ·  {d['cold']} losses")
    if d.get("gain"):
        extremes.append(f"Best earned gain  **+{d['gain']}**")
    if d.get("loss"):
        extremes.append(f"Largest earned loss  **{d['loss']}**")
    if d.get("day"):
        extremes.append(f"**Busiest result day**\n{d['day']:%d %b %Y} · {d['daily']} games (UTC)")
    if not extremes:
        extremes.append("This archive has no complete streak or game-by-game observations.")
    progression = []
    if "start" in d:
        progression.append(f"**{d['start']:,} → {rating:,}**  ·  {rating-d['start']:+,} overall")
    if d["series"]:
        progression.extend([f"Low {d['low']:,}  ·  Peak {d['peak']:,}",
                            f"`{spark(d['series'])}`\n-# Overall rating · {d['adjustments']} non-game updates included"])
    if d.get("milestone"):
        progression.append(d["milestone"])
    progression.append(earned)
    legacy = [titles]
    if "vote_mutes" in d:
        legacy.append(f"Community vote mutes  **{d['vote_mutes']}**")
    if place:
        legacy.extend([standing, f"Games **#{place[2]}**  ·  Wins **#{place[3]}**  ·  Win rate **#{place[4]}**"])
    if not any(legacy):
        legacy.append("No archived title or official placement to show.")
    summary = [result, earned, standing]
    if d.get("main"):
        summary.append(f"Most played  **{d['main']}**" +
                       (f"  ·  Best qualifying  **{d['best']}**" if d.get("best") else ""))
    for label, name, victories, defeats in d["people"]:
        if label in ("Best teammate", "Most frequent rival"):
            summary.append(f"{label}  **{clean(name)}**  ·  {victories+defeats} games")
    if "hot" in d:
        summary.append(f"Longest runs  **{d['hot']} wins**  ·  **{d['cold']} losses**")
    if "start" in d:
        summary.append(f"Start  **{d['start']:,}**  ·  Overall change  **{rating-d['start']:+,}**")
    if d["series"]:
        summary.append(f"Low **{d['low']:,}**  ·  Peak **{d['peak']:,}**\n`{spark(d['series'])}`")
    if d.get("day"):
        summary.append(f"Most active  **{d['day']:%d %b}** · {d['daily']} games")
    if voice:
        summary.append(f"Time in voice  **{voice['total']}**")
    summary.append(titles)
    partners = any(label == "Best teammate" for label, *_ in d["people"])
    run = f"{d['hot']} wins in a row" if d.get("hot", 0) >= 3 else "Highs & lows"
    return [intro, role, ("Better together" if partners else "Across the Rift", people), (run, extremes),
            ("Your climb" if rating > d.get("start", rating) else "Your rating journey", progression),
            ("Your legacy", legacy), ("Your season, wrapped", summary)]


def sample():
    return dict(voice=dict(total="86h 12m", longest="4h 20m", days=31, streak=8),
                season="Season 8 · Showcase", wins=18, losses=12, games=30, rating=2360,
                scores=[2360, 2010, 1900, 2500, 2220, 2100], earned=190, places=(84, 6, 9, 5, 8),
                titles=["The Climber"], preferences=["Mid", "ADC", "Top"], evidence=30,
                roles={"Mid": (13, 19), "ADC": (4, 8), "Support": (1, 3)}, main="Mid", best="Mid",
                people=[("Best teammate", "Comet", 9, 3), ("Most frequent rival", "Orbit", 5, 6)],
                hot=6, cold=3, gain=35, loss=-30, start=2170, peak=2380, low=2130, adjustments=0,
                series=[2170,2150,2130,2160,2180,2210,2200,2180,2210,2240,2260,2280,2250,2230,2200,
                        2220,2240,2260,2280,2290,2310,2280,2260,2290,2310,2340,2360,2340,2350,2380,2360])
