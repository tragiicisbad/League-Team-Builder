"""Staff-only correction of a completed #match-history card, with a private preview."""
import asyncio
import logging
import time

import discord
import psycopg

import match_history_ui
import match_posts
import pcl_ui
from pcl_roles import ADMIN_ROLE_NAME
import result_fix as fix


def authorized(app, guild, member):
    return bool(guild and guild.id == app.match_guild_id() and member and not getattr(member, "bot", False)
                and getattr(member, "guild", guild).id == guild.id
                and (member.id == getattr(guild, "owner_id", None)
                     or member.guild_permissions.administrator is True
                     or any(role.name == ADMIN_ROLE_NAME and role.id != guild.id
                            for role in getattr(member, "roles", ()))))


def idle(app):
    fix.check(app.queue_snapshot_restored and not (
        app.other_game or app.queue_locked or app.last_teams_message_id or app.ready_check
        or app.captain_draft or app.pending_results or app.committed_match or app.pending_team_post
        or app.team_generation_lock.locked() or app.queue_start_lock.locked()
        or app.queue_creation_lock.locked() or len(app.player_queue) >= app.MAX_QUEUE_SIZE),
        "Wait for a quiet signup window. A game, team change, ready check or delivery is pending.")


async def verify_card(ctx, review):
    r = review.request
    fix.check(ctx.channel.id == r.channel and match_posts.allowed(ctx.guild, ctx.channel),
              "Use the original #match-history post.")
    message = await match_posts.owned(ctx.channel, r.history)
    marker = f"PCL result {review.post}"
    fix.check(message and not getattr(message, "webhook_id", None) and pcl_ui.marked(message, marker)
              and match_history_ui.completed(message, marker)
              and f"Match #{review.post} • Game #{r.number} • " in pcl_ui.text(message)
              and f"{review.old.title()} Team · Victory" in pcl_ui.text(message),
              "The selected card is missing or disagrees with the saved result.")
    return message


def card(app, review):
    r = review.request
    players, changes, promotions, demotions = [], {}, [], []
    with app.connect() as db:
        names = dict(db.execute("SELECT discord_id,name FROM players WHERE discord_id=ANY(%s::bigint[])",
                                ([row["discord_id"] for row in review.ratings],)).fetchall())
    for row in review.ratings:
        uid, role = row["discord_id"], row["assigned_role"]
        fix.check(names.get(uid), "Player is no longer registered.")
        players.append(dict(discord_id=uid, assigned_role=role, name=names[uid]))
        changes[uid] = (None, row["delta"])
        if row["rank"] != row["previous_rank"]:
            if row["won"]:
                promotions.append(dict(discord_id=uid, role=role, new_rank=row["rank"],
                    old_rating=row["previous_rating"], new_rating=row["role_rating"]))
            else:
                demotions.append(f"<@{uid}> • {app.role_display_name(role)} → {row['rank']}")
    b, red, base = review.totals
    game = dict(teams_message=review.post, queue_type=review.mode, game_number=r.number,
                blue=players[:5], red=players[5:], test_mode=False)
    result = app.result_summary(r.winner, r.actor, changes, round((b + red)/10), base, b, red,
                                promotions, demotions, other=game)
    result.set_footer(text=f"Winner corrected by <@{r.actor}> • {review.old.title()} → {r.winner.title()}")
    return result


def summary(review):
    r = review.request
    source = "Saved result receipt" if review.ratings[0]["evidence"] == "receipt" else "Reconciled match history"
    lines = [f"**Game #{r.number} · {review.old.title()} → {r.winner.title()}**",
             f"Match {review.post} · {source}",
             "Original → corrected lane points for this game"]
    for i, row in enumerate(review.ratings):
        if i in (0, 5):
            lines.append("**Blue**" if i == 0 else "**Red**")
        lines.append(f"{row['assigned_role']} <@{row['discord_id']}>   "
                     f"`{row['old_delta']:+} → {row['delta']:+}`")
    if review.score is not None:
        lines.append(f"Corrected series score  A {review.score[0]}–{review.score[1]} B")
    lines.extend([f"Recalculate 10 records and coin rewards, plus {review.coins['picks']} prediction(s).",
                  "Update the original card. Keep the current signup and waitlist. This can be applied once."])
    return "\n".join(lines)


def refresh_signup(app, review):
    """No awaits between correction and cache update. Keep order and signup-only state."""
    if app.active_queue_type == "mayram":
        return False
    touched = False
    for row in review.ratings:
        uid = row["discord_id"]
        for roster in (app.player_queue, app.waitlist_queue):
            if uid in roster:
                entry = roster[uid]
                ratings = dict(entry["role_ratings"])
                ratings[row["assigned_role"]] = row["role_rating"]
                updated = app.queue_profile(dict(entry, role_ratings=ratings))
                entry.update(rating=updated["rating"], role_ratings=ratings, wins=row["wins"],
                             losses=row["losses"], streak=row["streak"], season_rating_change=row["season"])
                touched = True
    if touched:
        app.save_queue_snapshot()
    return touched


async def publish(app, guild, message, review, embed, touched):
    """Only after commit. Never re-run scoring to repair a Discord delivery failure."""
    pending = set()

    async def attempt(label, action):
        try:
            if await action() is False:
                pending.add(label)
        except Exception as exc:
            logging.warning("Corrected result sync %s (%s)", label, type(exc).__name__)
            pending.add(label)

    if review.series_version is not None:
        if app.rematch_service:
            app.rematch_service.wake.set()
        else:
            pending.add("series card")
    else:
        await attempt("result card", lambda: message.edit(**match_history_ui.payload(
            embed, None, marker=f"PCL result {review.post}", edit=True)))
    if touched:
        await attempt("signup display", lambda: app.update_queue_message(refresh_only=True))
    if review.coins["pool"] == "settled":
        await attempt("predictions", lambda: app.prediction_service.refresh(review.post))
    app.bot.leaderboard_post.request(result=True)
    for row in review.ratings:
        member = guild.get_member(row["discord_id"])
        if member is None:
            try:
                member = await guild.fetch_member(row["discord_id"])
            except discord.HTTPException:
                pending.add("rank roles")
                continue
        await attempt("rank roles", lambda: app.sync_member_rank_role(member, row["overall"]))
    await attempt("win rates", lambda: app.update_winrate_channel(guild))
    # The season board already polls the official counters every minute.
    return pending


class Confirmation(discord.ui.View):
    def __init__(self, app, ctx, review):
        super().__init__(timeout=90)
        self.app, self.ctx, self.review = app, ctx, review
        self.deadline = time.monotonic() + 90
        self.used = False
        self.confirm.label = f"Confirm {review.request.winner.title()} win"

    async def interaction_check(self, i):
        return i.user.id == self.review.request.actor and not self.used and time.monotonic() < self.deadline

    @discord.ui.button(label="Cancel")
    async def cancel(self, i, _):
        self.used = True
        self.stop()
        await i.response.edit_message(content="Cancelled. No changes made.", view=None)

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(self, i, _):
        if not await self.interaction_check(i):
            return
        self.used = True
        self.stop()
        await i.response.defer()
        app, ctx, review = self.app, self.ctx, self.review
        r = review.request
        committed = False
        try:
            async with app.result_lock:
                message = await verify_card(ctx, review)
                member = await ctx.guild.fetch_member(r.actor)
                fix.check(member.id == i.user.id and authorized(app, ctx.guild, member)
                          and time.monotonic() < self.deadline, "Expired or no longer authorized.")
                idle(app)
                # Same short synchronous settlement boundary as the official scorer.
                # No gateway events interleave until the queued ratings are refreshed.
                corrected = card(app, review)
                embed = fix.run(r, expected=review, render=lambda _: corrected)
                committed = True
                app.last_result_rollback = None
                touched = refresh_signup(app, review)
            pending = await publish(app, ctx.guild, message, review, embed, touched)
            text = f"Game #{r.number} saved as a {r.winner.title()} win. Signup order preserved."
            if review.series_version is not None:
                text += " Series card refresh queued."
            if pending:
                text += " Check Discord sync for " + ", ".join(sorted(pending)) + "."
        except Exception as exc:
            logging.warning("Winner correction stopped (%s, committed=%s)", type(exc).__name__, committed)
            if committed:
                text = "Winner saved. Review Discord and signup sync. Do not score again."
            elif isinstance(exc, ValueError):
                text = f"No change. {exc}"
            else:
                text = "Could not confirm completion. Check the match and staff audit before retrying."
        await i.edit_original_response(content=text, view=None, allowed_mentions=pcl_ui.NONE)


async def request(app, ctx, number, winner, extra):
    if not authorized(app, ctx.guild, ctx.author):
        return
    try:
        ref = getattr(ctx.message, "reference", None)
        fix.check(match_posts.allowed(ctx.guild, ctx.channel) and ref and ref.message_id
                  and ref.channel_id == ctx.channel.id and number.isascii() and number.isdigit()
                  and len(number) <= 9 and winner.lower() in ("blue", "red") and not extra,
                  "Reply to the completed card in #match-history with !fixresult <game number> blue or red.")
        target = fix.Request(ctx.guild.id, ctx.author.id, ctx.channel.id, ref.message_id, int(number), winner.lower())
        idle(app)
        review = await asyncio.to_thread(fix.run, target)
        await verify_card(ctx, review)
        await ctx.author.send(summary(review), view=Confirmation(app, ctx, review), allowed_mentions=pcl_ui.NONE)
    except discord.Forbidden:
        await ctx.send("Check history permissions and enable DMs for private review. No change made.",
                       allowed_mentions=pcl_ui.NONE, delete_after=15)
    except ValueError as exc:
        await match_posts.private(ctx, str(exc))
    except (discord.HTTPException, psycopg.Error, KeyError, TypeError, AttributeError, IndexError, RuntimeError) as exc:
        logging.warning("Result preview unavailable (%s)", type(exc).__name__)
        await match_posts.private(ctx, "Cannot verify the original result. No change made.")
