"""Private export of observed team locks and optional tournament facts."""

from collections import Counter
from datetime import datetime, timezone
import match_snapshot as evidence
from pcl_ratings import ROLES

MODES = dict(captains="Draft", open="Open", emerald="Emerald", diamond="Diamond")
MATCH = (
    "SnapshotStatus SignupMode LockedUTC WaitSeconds SwapCount BypassCount TeamGapBlueMinusRed "
    "LockedTeamGap SubstitutionCap ResultSource TimelineStatus DurationSeconds "
    "BluePriorCaptainMMR RedPriorCaptainMMR BluePriorCaptainGames RedPriorCaptainGames"
).split()
PLAYER = (
    "OverallMMR DraftMMR DraftOverallMMR LaneCap LockSide LockRole LockMMR Opponent LaneMMRDiff RankSource "
    "Position ChampionID Kills Deaths Assists EndGold EndCS Damage"
).split()
for minute in ("10", "15"):
    PLAYER.append("FrameMS" + minute)
    for metric in ("Gold", "XP", "CS"):
        PLAYER.extend((metric + minute, "Lane" + metric + "Diff" + minute))


def snapshot(row):
    doc, ids, roles = row.get("snapshot"), row["ids"], row["lanes"]
    if not (doc and ids and roles and len(ids) == len(roles) == 10):
        return {}
    final = {u: (evidence.SIDES[i // 5], roles[i]) for i, u in enumerate(ids)}
    if not evidence.verified(doc, row["mode"], final):
        return {}
    changed = any(final[p["player"]] != (p["side"], p["role"]) for p in doc["roster"])
    if (
        doc.get("lineup_changed") is not changed
        or doc.get("final_gaps") != evidence.margins(doc["roster"], final)
        or (doc.get("teams_message_id") and doc["teams_message_id"] != row["post"])
    ):
        return {}
    return doc


def enrich(item, row, doc, include):
    item["TeamGapBlueMinusRed"] = row["blue_rating"] - row["red_rating"]
    item["SnapshotStatus"] = "locked" if doc else "unknown" if row.get("snapshot") is None else "conflict"
    if not doc:
        return {}
    changes = doc["swaps"]
    source = doc.get("source")
    item.update(
        SignupMode=MODES.get(doc.get("signup_mode")) if isinstance(doc.get("signup_mode"), str) else None,
        LockedUTC=datetime.fromisoformat(doc["locked_at"]).astimezone(timezone.utc).isoformat(),
        LockedTeamGap=doc["locked_gaps"]["team"],
        WaitSeconds=evidence.integer(doc.get("wait_seconds")),
        SubstitutionCap=evidence.integer(doc.get("substitution_cap")),
        SwapCount=len(changes),
        BypassCount=sum(s["bypass"] for s in changes),
        LineupChanged=doc["lineup_changed"],
        ResultSource=source if source in evidence.SOURCES else None,
    )
    if not include or source != "riot_verified":
        return {}
    slots = {u: (evidence.SIDES[i // 5], row["lanes"][i]) for i, u in enumerate(row["ids"])}
    data = evidence.performance(doc.get("performance"), slots)
    if not data:
        return {}
    item.update(DurationSeconds=data["duration_seconds"], TimelineStatus=data["timeline"])
    return {slots[p["player"]]: p for p in data["players"]}


def observed(metrics, side, role):
    """Only subtract position-consistent participants at the same instant."""
    p = metrics.get((side, role))
    if not p:
        return {}
    other = metrics.get(("red" if side == "blue" else "blue", role), {})
    out = dict(
        Position=p["position"],
        ChampionID=p["champion_id"],
        Kills=p["kills"],
        Deaths=p["deaths"],
        Assists=p["assists"],
        EndGold=p["gold"],
        EndCS=p["cs"],
        Damage=p["damage"],
    )
    for minute in ("10", "15"):
        key = "at_" + minute
        f, g = p.get(key), other.get(key)
        if not f:
            continue
        out["FrameMS" + minute] = f["timestamp_ms"]
        for metric in ("Gold", "XP", "CS"):
            name = metric.lower()
            out[metric + minute] = f[name]
            if (
                p["position"] == role == other.get("position")
                and g
                and f["timestamp_ms"] == g["timestamp_ms"]
                and f[name] is not None
                and g[name] is not None
            ):
                out["Lane" + metric + "Diff" + minute] = f[name] - g[name]
    return out


def coverage(matches, players, picks, include):
    def present(rows, key):
        return sum(row.get(key) not in ("", None) for row in rows)

    return dict(
        performance_requested=include,
        captain_form_pairs=present(matches, "BluePriorCaptainGames"),
        matches=len(matches),
        player_slots_expected=10 * len(matches),
        player_slots_available=len(players),
        snapshot_status=Counter(m["SnapshotStatus"] for m in matches),
        rating_evidence=Counter(m["RatingEvidence"] for m in matches),
        result_source=Counter(m.get("ResultSource") or "unknown" for m in matches),
        timeline=Counter(m.get("TimelineStatus") or ("unknown" if include else "withheld") for m in matches),
        match_fields={k: present(matches, k) for k in MATCH},
        player_fields={k: present(players, k) for k in PLAYER + ["preMMR", "Assignment", "currentSolo"]},
        three_preferences=sum(
            all(p.get(k) for k in ("currentPrimary", "secondary", "third")) for p in players
        ),
        full_role_matrix=sum(all(p.get(r + "MMR") is not None for r in ROLES) for p in players),
        paired_gold_15=sum(p.get("LaneGoldDiff15") is not None for p in players) // 2,
        manual_picks=sum(not p["Automatic"] for p in picks),
        auto_slots=sum(p["Automatic"] for p in picks),
    )
