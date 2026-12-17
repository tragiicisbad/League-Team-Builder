"""Shared review rules and presentation for live and simulated staff actions."""

from database import calculate_overall_from_selected_roles
from pcl_ratings import ROLES, normalized_preference, rank_for_rating


def overall(player, ratings):
    return calculate_overall_from_selected_roles({
        "primary_role": normalized_preference(player.get("primary_role")),
        "secondary_role": normalized_preference(player.get("secondary_role")),
        "third_role": player.get("third_role"),
        "role_ratings": ratings,
    })


def label(value):
    return f"{rank_for_rating(value)} ({value})"


def changes(previous, ratings):
    return "\n".join(
        f"{role} — " + (f"{label(previous[role])} → " if role in previous else "") + label(ratings[role])
        for role in ROLES
    )


def checklist(peak, ratings, verified, *, override=False):
    peak_line = ("✅ Peak rank confirmed" if peak else
                 "✅ Manual review · no qualifying peak" if ratings else "⬜ Peak rank confirmed")
    if override and peak:
        peak_line = "✅ Peak rank manually confirmed"
    return (f"{peak_line}\n{'✅' if ratings else '⬜'} Ratings assigned\n"
            f"{'✅' if verified else '⬜'} Verified")


def requires_review(context, proposal):
    _, profiles, reasons, _ = context
    return bool(reasons or len(profiles) > 1 or proposal.review_reasons)


def missing_evidence(context):
    player, profiles, _, _ = context
    return not (player and player.get("approved") or any(row[2] for row in profiles))


def validate_verification(context, override):
    if missing_evidence(context) and not override:
        raise ValueError("Confirm manual verification without OP.GG in the current preview.")


def validate_review(context, target, proposal, ratings, reviewed):
    player, profiles, reasons, _ = context
    if not player or proposal.player_id != target:
        raise ValueError("Check the registration and reopen Set Peak Rank.")
    if player.get("completed"):
        raise ValueError("This ticket is already verified.")
    if proposal.peak_rank and any(reason.startswith("No qualifying") for reason in reasons):
        raise ValueError("Use No Qualifying Peak and enter all five ratings manually.")
    if requires_review(context, proposal) and not reviewed:
        raise ValueError("Resolve all account and rating exceptions first.")
    if set(ratings) != set(ROLES) or any(
            type(value) is not int or not proposal.minimum_rating <= value <= 4800 for value in ratings.values()):
        raise ValueError(f"Enter five whole ratings from {proposal.minimum_rating} to 4800.")
    try:
        return overall(player, ratings)
    except KeyError:
        raise ValueError("Correct the registered preferences before applying.") from None
