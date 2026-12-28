"""Optional post-game observations for a verified PCL tournament result.

The winner is resolved separately. No incoming body, account identifier, name,
token or game code goes into the returned evidence. Only PCL's existing member
keys are used to associate players inside the private settlement transaction.
"""
import asyncio
import os

POSITIONS = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid",
             "BOTTOM": "ADC", "UTILITY": "Support"}
WINDOW_MS = 15_000
TIMEOUT_SECONDS = 1.5
MINUTES = (10, 15)


def _number(value, minimum=0, maximum=2**31-1):
    if type(value) is int and minimum <= value <= maximum:
        return value


def _cs(minions, neutral):
    if _number(minions) is not None and _number(neutral) is not None:
        return _number(minions + neutral)


def _summary(info, snapshot):
    roster, seen, by_number = [], set(), {}
    index = {p["puuid"]: p for p in info["participants"]}
    if len(info["participants"]) != 10 or len(index) != 10:
        raise ValueError("Expected a full unique roster")
    for side, team_id in (("blue", 100), ("red", 200)):
        team = []
        for member in snapshot[side]:
            uid = _number(member["discord_id"], 1, 2**63 - 1)
            puuid = snapshot["puuids"][str(uid)]
            if not uid or not isinstance(puuid, str) or not puuid or uid in seen:
                raise ValueError("Invalid link")
            seen.add(uid)
            p = index.pop(puuid)
            if p["teamId"] != team_id:
                raise ValueError("Wrong roster")
            number = _number(p.get("participantId"), 1, 10)
            pos = p.get("teamPosition")
            row = dict(
                player=uid, side=side, position=POSITIONS.get(pos) if isinstance(pos, str) else None,
                champion_id=_number(p.get("championId"), 1), kills=_number(p.get("kills")),
                deaths=_number(p.get("deaths")), assists=_number(p.get("assists")),
                gold=_number(p.get("goldEarned")), damage=_number(p.get("totalDamageDealtToChampions")),
                cs=_cs(p.get("totalMinionsKilled"), p.get("neutralMinionsKilled")),
                at_10=None, at_15=None,
            )
            team.append(row)
            if number:
                by_number[number] = (puuid, row)
        if len(team) != 5:
            raise ValueError("Incomplete side")
        if {p["position"] for p in team} != set(POSITIONS.values()):
            for row in team:
                row["position"] = None
        roster.extend(team)
    # Live tournament-code games only. Never reinterpret a legacy millisecond duration.
    duration = _number(info.get("gameDuration"), 1, 86_400)
    return dict(version=1, source="riot_match_v5", duration_seconds=duration,
                timeline="disabled", players=roster), by_number


def _bind_timeline(data, match_id, by_number):
    metadata, info = data["metadata"], data["info"]
    if metadata["matchId"] != match_id:
        raise ValueError("Wrong timeline")
    participants = info["participants"]
    identities = {_number(p["participantId"], 1, 10): p["puuid"] for p in participants}
    expected = {n: p for n, (p, _) in by_number.items()}
    if len(participants) != 10 or identities != expected:
        raise ValueError("Mismatched participants")
    if "participants" in metadata:
        accounts = metadata["participants"]
        if not isinstance(accounts, list) or len(accounts) != 10 or set(accounts) != set(expected.values()):
            raise ValueError("Mismatched metadata")
    frames = info["frames"]
    if not isinstance(frames, list) or len(frames) > 1500:
        raise ValueError("Invalid frames")
    return frames


def _sample(frames, minute, duration):
    """Use one observed frame for every player, retaining its real timestamp."""
    target = minute * 60_000
    if duration is not None and duration * 1000 < target:
        return None
    timed = []
    for frame in frames:
        t = _number(frame.get("timestamp"), 0, 86_400_000)
        if t is not None and (duration is None or t < (duration + 1) * 1000):
            timed.append((t, frame))
    if not timed or duration is None and max(t for t, _ in timed) < target:
        return None
    closest = min(abs(t - target) for t, _ in timed)
    choices = [(t, f) for t, f in timed if abs(t - target) == closest]
    if closest > WINDOW_MS or len(choices) != 1:
        return None
    timestamp, frame = choices[0]
    raw = frame["participantFrames"]
    if not isinstance(raw, dict) or set(raw) != {str(n) for n in range(1, 11)}:
        raise ValueError("Incomplete frame")
    values = {}
    for key, p in raw.items():
        if _number(p["participantId"], 1, 10) != int(key):
            raise ValueError("Mismatched frame")
        values[int(key)] = dict(timestamp_ms=timestamp, gold=_number(p.get("totalGold")),
                                xp=_number(p.get("xp")),
                                cs=_cs(p.get("minionsKilled"), p.get("jungleMinionsKilled")))
    return values


async def collect(match, snapshot, match_id, request):
    """Called only after verified_winner succeeded. Failures never decide the match."""
    if os.getenv("PCL_RIOT_PERFORMANCE", "").lower() != "true":
        return None
    if match["metadata"]["matchId"] != match_id:
        return None
    result, participants = _summary(match["info"], snapshot)
    if os.getenv("PCL_RIOT_TIMELINE", "").lower() != "true":
        return result
    seconds = result["duration_seconds"]
    if seconds is not None and seconds < 600:
        result["timeline"] = "too_short"
        return result
    if len(participants) != 10:
        result["timeline"] = "invalid"
        return result
    try:
        data = await asyncio.wait_for(
            request("GET", "/lol/match/v5/matches/" + match_id + "/timeline"),
            timeout=TIMEOUT_SECONDS,
        )
    except Exception:
        result["timeline"] = "unavailable"
        return result
    try:
        frames = _bind_timeline(data, match_id, participants)
        samples = {minute: _sample(frames, minute, seconds) for minute in MINUTES}
    except (KeyError, ValueError, TypeError, AttributeError):
        result["timeline"] = "invalid"
        return result
    observed = 0
    for minute, sample in samples.items():
        if sample is None:
            continue
        for number, values in sample.items():
            participants[number][1][f"at_{minute}"] = values
            observed += sum(values[key] is not None for key in ("gold", "xp", "cs"))
    expected = len(MINUTES) * 10 * 3
    result["timeline"] = "observed" if observed == expected else "partial" if observed else "unavailable"
    return result
