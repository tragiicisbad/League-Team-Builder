"""Pure replay over PCL's validated relationship games. No names or official counters."""

from collections import Counter, defaultdict
from datetime import datetime
from itertools import groupby
import json

from achievement_catalog import CATALOG, ROLES
from player_analytics import CURRENT


def scope(season):
    return "current" if season == CURRENT else json.dumps(season, ensure_ascii=False)


def timeline(rows):
    """Rows are (season, number, played, Game or None). Break runs at uncertain boundaries."""
    dated, unknown = [], set()
    for season, number, played, game in rows:
        try:
            date = datetime.strptime(played, "%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            date = datetime.min
            unknown.add(season)
        dated.append((date, season, number, game))
    epoch, previous = 0, None
    reliable = not unknown
    for _, minute in groupby(sorted(dated, key=lambda x: x[:3]), key=lambda x: x[0]):
        block = list(minute)
        uncertain = (
            any(x[1] in unknown for x in block)
            or len({x[1] for x in block}) > 1
            or any(not x[3] for x in block)
        )
        if uncertain:
            reliable = False
        for _, season, _, game in block:
            if uncertain or previous != season:
                epoch += 1
            previous = season
            if game:
                yield game, epoch, reliable
        if uncertain:
            epoch += 1


def evaluate(uid, games):
    """Compute peak qualifying values. Falling percentages never erase a past threshold."""
    counts, best = Counter(), Counter()
    seasons = defaultdict(Counter)
    friends, foes, shared, beaten = Counter(), Counter(), Counter(), Counter()
    seasonal_duos, distinct, defeated = Counter(), defaultdict(set), defaultdict(set)
    roles, wins, side_roles = Counter(), Counter(), set()
    last_epoch = None
    sources = []
    for game, epoch, reliable in games:
        if epoch != last_epoch:
            last_epoch = epoch
            run = losses = alternating = redemption = 0
            past = []
            streaks, meetings, loyal = Counter(), Counter(), Counter()
            chosen = set()
            previous = None
            targets = []
        i = game.ids.index(uid)
        blue = i < 5
        won = blue == (game.winner == "blue")
        role = game.roles[i]
        season = scope(game.season)
        sources.append([season, game.number, game.provenance[i]])
        s = seasons[season]
        allies = set(game.ids[:5] if blue else game.ids[5:]) - {uid}
        enemies = set(game.ids[5:] if blue else game.ids[:5])
        counts["games"] += 1
        counts["wins"] += won
        s["season_games"] += 1
        s["season_wins"] += won
        if role in ROLES:
            roles[role] += 1
            if won:
                wins[role] += 1
                side_roles.add((role, blue))
                chosen.add(role)
                s[role] += 1
        if won:
            counts["blue" if blue else "red"] += 1
            run += 1
            redemption = 1 if losses >= 5 else redemption + 1 if redemption else 0
            losses = 0
            alternating = alternating + 1 if previous and previous[0] != blue else 1
            for target in targets:
                target.difference_update(enemies)
                if not target:
                    best["world"] = 1
                    targets.clear()
                    break
        else:
            losses += 1
            run = alternating = redemption = 0
            chosen.clear()
        if not best["world"]:
            targets.append(enemies.copy())
        if previous:
            _, old_allies, old_enemies, old_win = previous
            if old_enemies == enemies:
                best["repeat"] = 1
                if old_allies == allies:
                    best["mirror"] = 1
                if won and not old_win:
                    best["rematch"] = 1
            if won and old_win and old_allies <= enemies:
                best["switch"] = 1
        previous = blue, allies, enemies, won
        past = past[-4:] + [(role, allies)]
        unique = len({r for r, _ in past if r})
        best["circle"] = max(best["circle"], unique)
        if run:
            best["five"] = max(best["five"], len({r for r, _ in past[-run:] if r}))
        if (
            run >= 3
            and len({r for r, _ in past[-3:] if r}) == 3
            and set.intersection(*(v for _, v in past[-3:]))
        ):
            best["trio"] = 3
        best["chosen"] = max(best["chosen"], len(chosen))
        best["run"] = max(best["run"], run)
        best["arc"] |= int(redemption >= 5)
        best["sweep"] = max(best["sweep"], alternating)
        if reliable and counts["games"] == 100 and counts["wins"] == 50:
            best["balanced"] = 1
        distinct[season].update(allies)
        loyal = {p: loyal.get(p, 0) + 1 for p in allies}
        best["loyal"] = max(best["loyal"], max(loyal.values()))
        for p in allies:
            friends[p] += 1
            if won:
                shared[p] += 1
                seasonal_duos[season, p] += 1
                s["season_duo"] = max(s["season_duo"], seasonal_duos[season, p])
            streaks[p] = streaks[p] + 1 if won else 0
            best["shared_run"] = max(best["shared_run"], streaks[p])
            if reliable and shared[p] * 4 >= friends[p] * 3:
                best["power"] = max(best["power"], friends[p])
        for p in enemies:
            foes[p] += 1
            if won:
                beaten[p] += 1
                defeated[season].add(p)
                if meetings[p] <= -5:
                    best["revenge"] = 1
                meetings[p] = max(0, meetings[p]) + 1
            else:
                meetings[p] = min(0, meetings[p]) - 1
            if reliable and foes[p] == 20 and beaten[p] == 10:
                best["even"] = 1
            best["rival_run"] = max(best["rival_run"], meetings[p])
    counts.update(best)
    counts.update(wins)
    counts.update(
        roles=min(roles[r] for r in ROLES),
        role_wins=min(wins[r] for r in ROLES),
        all_sides=len(side_roles),
        both=min(counts["blue"], counts["red"]),
        friends=len(friends),
        winning_friends=len(shared),
        foes=len(foes),
        beaten=len(beaten),
        shared=max(friends.values(), default=0),
        duo=max(shared.values(), default=0),
        meet=max(foes.values(), default=0),
        beat=max(beaten.values(), default=0),
        frenemies=max((min(shared[p], beaten[p]) for p in shared), default=0),
        seasons=len(seasons),
        consistent=sum(s["season_games"] >= 50 for s in seasons.values()),
    )
    for key, s in seasons.items():
        s.update(
            season_friends=len(distinct[key]),
            season_foes=len(defeated[key]),
            season_roles=sum(s[r] > 0 for r in ROLES),
        )
    progress, unlocked = {}, {}
    for key, a in CATALOG.items():
        values = seasons if a.seasonal else {"career": counts}
        progress[key] = min(a.goal, values.get("current" if a.seasonal else "career", Counter())[a.metric])
        for label, metrics in values.items():
            if metrics[a.metric] >= a.goal and all(parent in unlocked for parent in a.requires):
                unlocked.setdefault(key, {})[label] = a.version
    return dict(progress=progress, unlocked=unlocked, sources=sources)


def project(rows, ids, baseline=True):
    personal = defaultdict(list)
    for game, epoch, reliable in timeline(rows):
        for uid in game.ids:
            if uid in ids:
                personal[uid].append((game, epoch, reliable and baseline))
    return {uid: evaluate(uid, games) for uid, games in personal.items()}
