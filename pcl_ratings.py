"""Shared PCL rank conversions and read-only onboarding proposals."""

from dataclasses import dataclass

ROLES = ["Top", "Jungle", "Mid", "ADC", "Support"]

RANK_RATINGS = {
    "Iron IV": 0,
    "Iron III": 100,
    "Iron II": 200,
    "Iron I": 300,
    "Bronze IV": 400,
    "Bronze III": 500,
    "Bronze II": 600,
    "Bronze I": 700,
    "Silver IV": 800,
    "Silver III": 900,
    "Silver II": 1000,
    "Silver I": 1100,
    "Gold IV": 1200,
    "Gold III": 1300,
    "Gold II": 1400,
    "Gold I": 1500,
    "Platinum IV": 1600,
    "Platinum III": 1700,
    "Platinum II": 1800,
    "Platinum I": 1900,
    "Emerald IV": 2000,
    "Emerald III": 2100,
    "Emerald II": 2200,
    "Emerald I": 2300,
    "Diamond IV": 2400,
    "Diamond III": 2500,
    "Diamond II": 2600,
    "Diamond I": 2700,
    "Master": 2800
}


def rank_for_rating(rating):
    """
    Returns the highest rank a rating qualifies for.
    Example: 1710 -> Platinum III
    """
    qualified_rank = "Iron IV"

    for rank, required_rating in RANK_RATINGS.items():
        if rating >= required_rating:
            qualified_rank = rank

    return qualified_rank


STANDARD_RANKS = tuple(rank for rank in RANK_RATINGS if rank != "Master")
STANDARD_TIERS = tuple(dict.fromkeys(rank.split()[0] for rank in STANDARD_RANKS))
MASTER_TIERS = ("Master", "Grandmaster", "Challenger")
DIVISIONS = ("IV", "III", "II", "I")
MASTER_BRACKET_WIDTH = 200


@dataclass(frozen=True)
class LaneProposal:
    role: str
    rank: str
    rating: int


@dataclass(frozen=True)
class PeakProposal:
    player_id: int
    peak_rank: str
    peak_rating: int
    primary: str | None
    secondary: str | None
    avoided: str | None
    minimum_rating: int
    lanes: tuple[LaneProposal, ...]
    review_reasons: tuple[str, ...]


def master_bracket(lp):
    if type(lp) is not int or lp < 0:
        raise ValueError("Enter a nonnegative whole-number peak LP value.")
    index = max(0, (lp - 1) // MASTER_BRACKET_WIDTH)
    lower = index * MASTER_BRACKET_WIDTH + 1 if index else 0
    return lower, (index + 1) * MASTER_BRACKET_WIDTH, RANK_RATINGS["Master"] + index * MASTER_BRACKET_WIDTH


def normalized_preference(value):
    if not isinstance(value, str):
        return None
    role = value.strip().lower()
    if role == "bot":
        return "ADC"
    return next((name for name in (*ROLES, "Fill") if role == name.lower()), None)


def calculate_peak_proposal(player_id, player, tier, *, division=None, lp=None):
    reasons = []
    if tier in MASTER_TIERS:
        lower, upper, peak_rating = master_bracket(lp)
        peak_rank = f"{tier} {lp} LP (Master+ {lower}–{upper} LP bracket)"
        minimum = RANK_RATINGS["Master"]
    else:
        peak_rank = f"{tier} {division}"
        if peak_rank not in STANDARD_RANKS or lp is not None:
            raise ValueError("Select a valid tier and division.")
        peak_rating = RANK_RATINGS[peak_rank]
        minimum = RANK_RATINGS["Iron IV"]

    primary = secondary = avoided = None
    if player is None:
        reasons.append("The player has not registered their queue roles.")
    else:
        primary = normalized_preference(player.get("primary_role"))
        secondary = normalized_preference(player.get("secondary_role"))
        raw_avoid = player.get("avoided_role")
        avoided = normalized_preference(raw_avoid)
        if primary is None or secondary is None:
            reasons.append("The saved primary and secondary roles are missing or invalid.")
        if primary == secondary and primary is not None:
            reasons.append("The player selected the same primary and secondary role.")
        if primary == "Fill" or player.get("forced_fill_secondary"):
            reasons.append("Primary Fill or a matchmaking override requires manual rating review.")
        if (raw_avoid is not None and str(raw_avoid).strip().lower() not in ("", "none")
                and avoided not in ROLES):
            reasons.append("The saved avoided role is invalid.")
        if avoided in ROLES and avoided in (primary, secondary):
            reasons.append("The avoided role conflicts with a preferred role.")

    lanes = ()
    if not reasons:
        # Apply the same role offsets to the playable bracket, retaining raw peak LP for review.
        base = min(peak_rating, 4800)
        proposed = []
        for role in ROLES:
            deduction = 0 if role == primary else 200 if secondary in (role, "Fill") else 400
            rating = max(minimum, base - deduction)
            proposed.append(LaneProposal(role, rank_for_rating(rating), rating))
        lanes = tuple(proposed)
    if tier in MASTER_TIERS:
        reasons.append("Master+ requires staff review. Check all five ratings (2800–4800), then select Resolve Review.")
        if peak_rating > 4800:
            reasons.append("The peak bracket exceeds the rating limit. Role deductions start at 4800.")
    return PeakProposal(player_id, peak_rank, peak_rating, primary, secondary, avoided, minimum, lanes, tuple(reasons))
