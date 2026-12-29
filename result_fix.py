"""Correct one settled result in place. No team generation or queue restoration."""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import logging

import psycopg
from psycopg.types.json import Jsonb

import coin_correction
import database
import match_snapshot
import rating_correction
import series_correction
import staff_audit


def check(ok, why):
    if not ok:
        raise ValueError(why)


def remember(db, guild, game, data):
    """Keep a private receipt separate from both the queue and the public projection.

    The savepoint must never invalidate an otherwise successful original result.
    Never mutate the live rollback record (its keys are also keyword arguments).
    """
    if not data.get("last_teams_message_id") or len(data.get("player_changes", ())) != 10:
        return
    try:
        with db.transaction():
            changes = rating_correction.capture(db, deepcopy(data["player_changes"]))
            receipt = dict(version=1, guild=guild, match=game, teams=data["last_teams_message_id"],
                           history=data["last_match_history_message_id"], number=data["game_number"],
                           old=data["winner"], changes=changes)
            db.execute("UPDATE matches SET result_review=%s WHERE id=%s AND result_message_id=%s",
                       (Jsonb(receipt), game, receipt["teams"]))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, psycopg.Error) as exc:
        logging.warning("No result correction receipt (%s)", type(exc).__name__)


@dataclass(frozen=True)
class Request:
    guild: int
    actor: int
    channel: int
    history: int
    number: int
    winner: str


@dataclass(frozen=True)
class Review:
    request: Request
    match: int
    post: int
    old: str
    mode: str
    totals: tuple
    ratings: list
    coins: dict
    score: list | None
    series_version: int | None
    community: bool
    wrapped: bool


def transact(db, request, *, expected=None, render=None):
    """Own a fresh connection per call. Confirmation rechecks everything before commit."""
    check(not db.autocommit, "A transaction is required.")
    apply = expected is not None
    db.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE" if apply else
               "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    db.execute("SET LOCAL lock_timeout='1s'")
    db.execute("SET LOCAL statement_timeout='4s'")
    if apply:
        check(expected.request == request, "Preview belongs to another request.")
        check(db.execute("SELECT pg_try_advisory_xact_lock(737015204303)").fetchone()[0],
              "Another result is being recorded. Try again later.")
    r = request
    check(r.winner in ("blue", "red") and all(type(n) is int and n > 0 for n in
          (r.guild, r.actor, r.history, r.channel, r.number)), "Invalid game or side.")
    record = db.execute("""SELECT id,result_message_id,winner,relationship_mode,relationship_ids,
            relationship_roles,match_snapshot,result_review,blue_rating,red_rating,rating_change
            FROM matches ORDER BY id DESC LIMIT 1""" + (" FOR UPDATE" if apply else "")).fetchone()
    check(record, "No active-season results.")
    game, post, old, mode, ids, roles, snap, receipt, blue, red, base = record
    check(snap and snap.get("game_number") == r.number and snap.get("history_message_id") == r.history
          and post and snap.get("teams_message_id") == post,
          "Reply to the latest eligible result in #match-history. Check the game number.")
    check(old != r.winner, "That team is already recorded as the winner.")
    check(snap.get("source") in ("staff", "participant_vote") and mode in match_snapshot.MODES
          and ids and roles and len(ids) == len(roles) == 10
          and match_snapshot.verified(snap, mode, {u: ("blue" if i < 5 else "red", roles[i])
                                                 for i, u in enumerate(ids)}),
          "This result lacks a verifiable manual or voted roster.")
    gaps = snap["final_gaps"]
    check((gaps["blue"], gaps["red"], gaps["team"]) == (blue, red, blue-red),
          "The locked team totals do not match.")
    if receipt is not None:
        check(not receipt.get("corrected"), "Already corrected. Review with staff before another change.")
        check((receipt["version"], receipt["guild"], receipt["match"], receipt["teams"],
               receipt["history"], receipt["number"], receipt["old"]) ==
              (1, r.guild, game, post, r.history, r.number, old) and receipt["changes"],
              "This receipt does not belong to the original game.")
    state = series_correction.prepare(db, r.guild, game, post, r.winner, preview=not apply)
    check(state.history_id == r.history and state.history_channel in (None, r.channel)
          and state.game_number == r.number, "The stored result card changed.")
    # In production, all regular games have an independent, per-guild coin ledger.
    funds = coin_correction.correct(db, guild=r.guild, game=game, post=post, number=r.number,
        blue=ids[:5], red=ids[5:], old=old, new=r.winner, rematch=snap["kind"] == "rematch", apply=apply)
    reprice = rating_correction.apply if apply else rating_correction.plan
    ratings = reprice(db, game, r.winner, receipt["changes"] if receipt else None, guild=r.guild)
    review = Review(r, game, post, old, mode, (blue, red, base), ratings, funds, state.score,
                    state.series_version, state.community, state.wrapped)
    if not apply:
        return review
    check(review == expected, "The match, roster or payout changed. Request a new preview.")
    card = render(review)
    saved = dict(receipt or {}, version=1, guild=r.guild, old=old, corrected=r.winner, actor=r.actor,
                 at=datetime.now(timezone.utc).isoformat(), evidence=ratings[0]["evidence"])
    row = db.execute("""UPDATE matches SET winner=%s,result_review=%s
        WHERE id=%s AND winner=%s AND result_message_id=%s
        AND id=(SELECT max(id) FROM matches) AND result_review->>'corrected' IS NULL""",
        (r.winner, Jsonb(saved), game, old, post))
    check(row.rowcount == 1, "This game has changed. Nothing was applied.")
    series_correction.apply(db, state, embed=card.to_dict())
    staff_audit.record(db, r.guild, r.actor, "Matches", "Winner corrected", game=game,
        key=f"winner-fix:{game}:{post}", prior={"winner": old}, resulting={
            "winner": r.winner, "game_number": r.number, "evidence": ratings[0]["evidence"]})
    return card


def run(request, **kwargs):
    with database.connect() as db:
        return transact(db, request, **kwargs)
