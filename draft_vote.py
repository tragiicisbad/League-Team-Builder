"""One optional, roster-bound decision before the first Captains Draft pick."""
import asyncio
import copy
from dataclasses import dataclass, field
import logging
from time import time

import discord
import pcl_ui
from pcl_ratings import ROLES


NEEDED = 6
VOTE_SECONDS = 60
CONFIRM_SECONDS = 30


def waitlist_mode(mode, blue):
    """The ten players can change this match, never the next signup."""
    if mode == "open" and any(p.get("queue_opened_as_captains") for p in blue):
        return "captains"
    return mode


@dataclass
class Vote:
    offer: object
    roster: dict
    captains: tuple
    panel: int
    game: int
    deadline: float
    ballots: dict = field(default_factory=dict)
    passed: bool = False
    confirming: bool = False

    @property
    def yes(self):
        return sum(self.ballots.values())

    @property
    def tally(self):
        return f"{self.yes} Yes · {len(self.ballots) - self.yes} No · {10 - len(self.ballots)} abstained"

    def matches(self, draft, queue, panel, game):
        return (draft.format_vote is self and not draft.started and not draft.turn
                and not draft.completed and not draft.is_finished()
                and tuple(draft.captains) == self.captains
                and draft.teams == [[u] for u in self.captains]
                and panel == self.panel and game == self.game
                and queue == self.roster and draft.roster == self.roster)


def _compare(roster, captains):
    from database import calculate_overall_from_selected_roles
    from draft_projection import propose
    # Captains eligibility may have refreshed the stored overall. Recreate the
    # regular Open Queue seed on the worker's copy, never change the signup.
    for p in roster.values():
        p["rating"] = calculate_overall_from_selected_roles(p)
    return propose(roster, captains)


async def prepare(draft, queue, panel, game):
    """Optional work. No votes for bots, unknown lineups or an incomplete search."""
    if (not draft.guaranteed() or len(queue) != 10 or queue != draft.roster or not panel
            or any(p.get("test_player") for p in queue.values())):
        return None
    roster = copy.deepcopy(queue)
    captains = tuple(draft.captains)
    try:
        offer = await asyncio.wait_for(
            asyncio.to_thread(_compare, copy.deepcopy(roster), captains), timeout=1.5)
    except Exception as exc:
        logging.warning("Pre-draft comparison skipped (%s)", type(exc).__name__)
        return None
    if not offer or queue != roster or draft.roster != roster or tuple(draft.captains) != captains:
        return None
    return Vote(offer, roster, captains, panel, game, time() + VOTE_SECONDS)


def display_names(draft):
    raw = {u: draft.available_player_display(u)[0] for u in draft.roster}
    names = {u: name if len(name) <= 21 else name[:20] + "…" for u, name in raw.items()}
    labels = [s.casefold() for s in names.values()]
    result = {}
    for u, name in names.items():
        if labels.count(name.casefold()) > 1:
            # A duplicate nickname must still be identifiable on the board.
            result[u] = f"<@{u}>"
        else:
            result[u] = draft.draft_embed_name(name)
    return result


def panel(draft, role_icon):
    from draft_projection import LARGE_GAP
    vote = draft.format_vote
    plan = vote.offer
    names = display_names(draft)
    deadline = pcl_ui.relative(vote.deadline)
    median = f"{plan.gap:,}".removesuffix(".0")
    embed = discord.Embed(
        title=f"Draft balance · Game #{vote.game}",
        description=(f"Captains Draft  ·  **{median} MMR** projected gap\n"
                     f"Open Queue  ·  **{plan.open_gap:,} MMR** gap\n"
                     f"-# Median across {plan.splits} legal team splits. "
                     f"{plan.high} reach {LARGE_GAP} MMR. Actual picks can change the gap."),
        colour=pcl_ui.TEAL if vote.passed else pcl_ui.AMBER)
    for side, players in (("Blue", plan.blue), ("Red", plan.red)):
        total = sum(p["role_ratings"][r] for r, p in zip(ROLES, players))
        lines = [f"{role_icon(r)}  `{r:<7}`  **{names[p['discord_id']]}**  ·  {p['role_ratings'][r]:,}"
                 for r, p in zip(ROLES, players)]
        embed.add_field(name=f"{side} · Open Queue · {total:,} MMR", value="\n".join(lines))
    if vote.passed:
        title = "Vote passed · Confirmation needed"
        body = (f"**{vote.tally}**\nEither captain or staff can confirm this lineup "
                f"for this game only. Confirmation expires {deadline}.\n"
                "Without confirmation, Captains Draft continues.")
    else:
        title = "Do you want to swap to Open Queue?"
        body = (f"**{NEEDED} Yes votes needed** · Ends {deadline}\n"
                "Only the 10 ready players vote. You can change your vote until all 10 respond or time runs out.\n"
                "Ties keep Captains Draft. A captain or staff member must confirm any switch.")
    embed.add_field(name=title, value=body)
    if draft.auction and draft.auction.get("bids"):
        embed.set_footer(text="Switching cancels this game's captain bid without a charge.")
    return embed


def controls(draft):
    if draft.format_vote.passed:
        draft.bind(draft, discord.ui.Button(label="Confirm Open Queue", style=discord.ButtonStyle.primary),
                   draft.confirm_open_queue)
        return
    for yes, label in ((True, "Yes, switch"), (False, "No, keep draft")):
        async def cast(interaction, yes=yes):
            vote = draft.format_vote
            uid = interaction.user.id
            if uid not in vote.roster or getattr(interaction.user, "bot", False) is True:
                return await interaction.followup.send("Only the 10 ready players can vote.", ephemeral=True)
            if not draft.vote_current() or time() >= vote.deadline:
                return await advance(draft, interaction)
            vote.ballots[uid] = yes
            if len(vote.ballots) == 10:
                return await advance(draft, interaction)
            # The public controls stay dispatchable for simultaneous votes. No
            # names or running Yes/No totals are published during the ballot.
            choice = "Yes, switch to Open Queue" if yes else "No, keep Captains Draft"
            await interaction.followup.send(
                f"Your vote · **{choice}**\n{len(vote.ballots)}/10 voted. "
                "You can change it while voting is open.", ephemeral=True)
        draft.bind(draft, discord.ui.Button(label=label, style=discord.ButtonStyle.secondary), cast)


async def resume(draft, interaction, reason):
    draft.format_vote = None
    await draft.publish(interaction, f"{reason}\nCaptains Draft continues.")
    if draft.vote_timer and draft.vote_timer is not asyncio.current_task():
        draft.vote_timer.cancel()


async def advance(draft, interaction):
    """Caller holds the same mutex as the public buttons."""
    vote = draft.format_vote
    if not draft.vote_current():
        return await resume(draft, interaction, "The lineup changed. The vote was canceled.")
    if vote.passed:
        return await resume(draft, interaction, f"{vote.tally} · Confirmation expired.")
    if vote.yes < NEEDED:
        return await resume(draft, interaction, f"{vote.tally} · {NEEDED} Yes required.")
    vote.passed = True
    vote.deadline = time() + CONFIRM_SECONDS
    await draft.publish(interaction, None)
    # An early last vote can make the new confirmation deadline earlier
    # than the original ballot deadline. Wake at the new time.
    if draft.vote_timer is not asyncio.current_task():
        if draft.vote_timer:
            draft.vote_timer.cancel()
        draft.vote_timer = asyncio.create_task(expire(draft))


async def expire(draft):
    """Absolute deadlines. A vote timeout must never expire the draft itself."""
    while draft.format_vote and not draft.is_finished() and not draft.completed:
        await asyncio.sleep(max(0, draft.format_vote.deadline - time()))
        try:
            async with draft.mutex:
                if (not draft.format_vote or not draft.auction_current()
                        or draft.is_finished() or draft.completed):
                    return
                if time() >= draft.format_vote.deadline:
                    await draft.run_action(lambda _: advance(draft, None), None)
        except Exception as exc:
            logging.warning("Format vote close deferred (%s)", type(exc).__name__)
            await asyncio.sleep(3)
