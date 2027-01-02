import match_posts
import match_history_ui
import match_ready
import pcl_ui
import os
import time
from uuid import uuid4
import queue_recovery as recovery
from queue_panel import SignupSync
from queue_worker import QueueBot
import queue_enforcement as penalties
import queue_commands
import staff_dashboard
import command_directory
import wrapped_store
import wrapped_discord
import travo_vote
import voice_access
import voice_lobbies
import queue_ranks
import interactive_board
import leaderboard_post
import voice_controls
import sys
import rematch_discord
import rematch_store
import itertools
import json
import copy
import asyncio
import random
import re
import logging
import mayram_ratings
from types import SimpleNamespace
from datetime import datetime, timedelta
from pathlib import Path
from weakref import WeakValueDictionary

from discord_rank_roles import RANK_ROLE_NAMES, sync_member_rank_role
from return_roles import QUEUE_ROLE_BY_SELECTION, QUEUE_ROLE_NAMES
from pcl_roles import STAFF_ROLE_NAMES, VERIFIED_ROLE_NAME
import discord
import self_management as self_mgmt
import staff_audit
import psycopg
import riot_integration as riot
import return_state
from membership import MembershipMonitor, reconcile_member
from ticket_activity import setup_activity, record_event
from ticketing import TicketConfig, TicketError, TicketService, open_peak_rating
from rating_application import RatingApplication
from signup_sandbox import SignupSandbox, parse_test_scenario
from season_standings import SeasonStandings
from pcl_ratings import ROLES, RANK_RATINGS, rank_for_rating
from discord.ext import commands
from dotenv import load_dotenv
from profile_accounts import ProfileLinkError, approve_profile, approved_profile_url, approved_profile_urls
from opgg_profiles import league_of_graphs_url
from opgg_management import register_opgg_commands
import opgg_sunset
import role_sync
import seasonal_title_discord
from history_recovery_discord import register_history
from relationship_discord import register_relationships
from player_analytics import AnalyticsView, load_player_matches

from database import (
    connect,
    SEASONAL_PLAYER,
    membership_guild_id,
    setup_database,
    save_player,
    calculate_overall_from_selected_roles,
    get_player,
    update_player_after_match,
    get_leaderboard,
    save_match,
    get_all_player_ids,
    get_player_coin_balance,
    reset_all_player_coins,
    add_coins,
    award_match_coin_rewards,
    get_coin_leaderboard,
    create_betting_match,
    get_betting_match,
    close_betting_match,
    place_or_update_bet,
    get_bets_for_match,
    settle_betting_match,
    rollback_betting_settlement,
    refund_betting_match,
    get_bet_history,
    factory_reset_all_data
)


# Bot setup and server-specific constants.
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
SYNC_SLASH_COMMANDS = os.getenv("SYNC_SLASH_COMMANDS", "").lower() in ("1", "true", "yes", "on")

intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.members = True
intents.voice_states = True

bot = QueueBot(command_prefix="!", intents=intents, help_command=pcl_ui.Help())
rematch_service = None
result_lock = asyncio.Lock()
team_generation_lock = asyncio.Lock()
tournament_service = None

GAMETIME_CHANNEL_NAME = "queues"
QUEUE_TYPES = {"open":"Open - All Ranks", "emerald":"Emerald and Below", "diamond":"Diamond and Up", "mayram":"Mayrams"}
QUEUE_TYPES["captains"] = "Captains Draft"
QUEUE_THEMES = {
    "open": ("🌐", 0x38BDF8),
    "emerald": ("💚", 0x22C55E),
    "diamond": ("💎", 0x818CF8),
    "mayram": ("🔥", 0xF97316),
    "captains": ("👑", 0xFACC15),
}


def queue_heading():
    return f"{QUEUE_THEMES[active_queue_type][0]} {QUEUE_TYPES[active_queue_type]}"


def queue_color():
    return QUEUE_THEMES[active_queue_type][1]

captain_draft = None
active_queue_type = "open"
queue_start_lock = asyncio.Lock()
queue_creation_lock = asyncio.Lock()
signup_sync = SignupSync(sys.modules[__name__])


def awaiting_return(uid, member=None):
    guild_id = membership_guild_id()
    if guild_id:
        if member and getattr(member, "guild", None) and member.guild.id == guild_id:
            reconcile_member(guild_id, member)
        with connect() as conn:
            return return_state.blocked(conn, guild_id, uid)
    return False


def queued_return(uid):
    guild_id = membership_guild_id()
    guild = bot.get_guild(guild_id) if guild_id else None
    return awaiting_return(uid, guild.get_member(uid) if guild else None)


def admission_status(uid):
    if globals().get("other_game") and queue_commands.in_game(other_game, uid):
        return queue_commands.ACTIVE_GAME_NOTICE
    player = get_player(uid)
    if not player:
        return "Registration required."
    if queued_return(uid):
        return "Return review required."
    return queue_eligibility(player)


def in_active_game(uid):
    from draft_departure import protected
    return (protected(globals(), uid) or queue_commands.in_game(globals().get("other_game"), uid)
            or (queue_locked and any(p["discord_id"] == uid for p in last_blue_team + last_red_team)))


def queue_eligibility(player, mode=None):
    mode = mode or active_queue_type
    rating = player["rating"]
    if mode == "emerald" and rating >= RANK_RATINGS["Diamond IV"]:
        return "This queue is for Emerald and below (PCL rating below Diamond IV)."
    if mode == "diamond" and rating < RANK_RATINGS["Diamond IV"]:
        return "This queue is for Diamond and up (PCL rating Diamond IV or higher)."
    return None
WINRATE_CHANNEL_NAME = "winrates"
BETTING_WINDOW_SECONDS = 180
MIN_BET_AMOUNT = 1000
import captain_auction
from captain_eligibility import load as captain_participation
prediction_service = None

COINS_ENABLED = False
TRIGGER_GIFS = {
    "chatbbc, what is your opinion on this guy": Path(__file__).resolve().parent / "assets" / "chatbbc-opinion.gif",
    "good bot": "https://klipy.com/gifs/good-boy-good-boi",
    "bot dont lie": "https://tenor.com/view/patrick-patrick-star-jolly-happy-rainbow-and-sunshine-gif-11154688262827409004"
}
MAX_QUEUE_SIZE = 10
SUBSTITUTION_SECONDS = 60  # Private pre-match offer, bounded by the ready deadline.
QUEUE_INACTIVITY_TIMEOUT_SECONDS = 60 * 60
BASE_RATING_CHANGE = 30
MIN_RATING_CHANGE = 30
MAX_RATING_CHANGE = 50
MIN_LEADERBOARD_GAMES = 5
MAX_LANE_RATING_DIFF = 400
EDIT_RATING_MIN = 0
EDIT_RATING_MAX = 4800
EDIT_RATING_STEP = 200
ROLE_DISPLAY_NAMES = {
    "ADC": "Bot"
}
ROLE_ALIASES = {
    "Bot": "ADC"
}

COLOR_QUEUE = discord.Color.blue()
COLOR_SUCCESS = discord.Color.green()
COLOR_WARNING = discord.Color.orange()
COLOR_ERROR = discord.Color.red()
COLOR_PROFILE = discord.Color.purple()
COLOR_BLUE_TEAM = discord.Color.from_rgb(52, 152, 219)
COLOR_RED_TEAM = discord.Color.from_rgb(231, 76, 60)

RANK_ALIASES = {
    "Iron": "Iron IV",
    "Bronze": "Bronze IV",
    "Silver": "Silver IV",
    "Gold": "Gold IV",
    "Platinum": "Platinum IV",
    "Emerald": "Emerald IV",
    "Diamond": "Diamond IV",
    "Grandmaster": "Master",
    "Challenger": "Master"
}

OLD_RANK_RATINGS = {
    "Iron": 800,
    "Bronze": 950,
    "Silver": 1100,
    "Gold": 1250,
    "Platinum": 1400,
    "Emerald": 1550,
    "Diamond": 1700,
    "Master": 1900,
    "Grandmaster": 2100,
    "Challenger": 2300
}

RANK_EMOJIS = {
    "Iron": "<:iron:1515345800354332783>",
    "Bronze": "<:bronze:1515345342374215821>",
    "Silver": "<:silver:1515345381595283559>",
    "Gold": "<:gold:1515345215328751657>",
    "Platinum": "<:platinum:1515345359612674188>",
    "Emerald": "<:emerald:1515346336453623859>",
    "Diamond": "<:diamond:1515345320169439404>",
    "Master": "<:master:1515345415594180618>",
    "Grandmaster": "<:grandmaster:1515345456786571325>",
    "Challenger": "<:challenger:1515345436527952084>"
}

ROLE_EMOJIS = {
    "Top": "<:top:1515345567553683589>",
    "Jungle": "<:jungle:1515345505142444125>",
    "Mid": "<:mid:1515345549086298192>",
    "ADC": "<:bot:1515345591218208810>",
    "Support": "<:support:1515347187473580123>",
    "Fill": "🎲"
}


# Display and rating helpers.
def rank_emoji(rank):
    return RANK_EMOJIS.get(rank.split()[0], "")


def role_emoji(role):
    if role == "Fill":
        client = globals().get("bot")
        guild = client.get_guild(1515283503657259108) if client else None
        for emoji in getattr(guild, "emojis", ()):
            if emoji.name.lower() in {"fill", "autofill", "role_fill", "fill_role"} and emoji.is_usable():
                return str(emoji)
    return ROLE_EMOJIS.get(role, "")


def role_display_name(role):
    return ROLE_DISPLAY_NAMES.get(role, role)


def streak_display(streak):
    if streak > 0:
        return f"🔥 {streak}W"
    if streak < 0:
        return f"❄️ {abs(streak)}L"
    return "—"


def calculate_streak_rating_change(current_streak, won):
    base_change = 30
    bonus_per_streak_game = 5
    max_change = 50

    if won:
        streak_bonus_steps = current_streak if current_streak > 0 else 0
        return min(base_change + (streak_bonus_steps * bonus_per_streak_game), max_change)

    streak_bonus_steps = abs(current_streak) if current_streak < 0 else 0
    return -min(base_change + (streak_bonus_steps * bonus_per_streak_game), max_change)


def option_emoji(emoji_text):
    """
    Converts a custom emoji string like <:top:123> into a Discord PartialEmoji
    so it can appear inside select menu options.
    Unicode emoji such as 🎲 and ✅ still work normally.
    """
    try:
        return discord.PartialEmoji.from_str(emoji_text)
    except Exception:
        return emoji_text


def rank_option(rank):
    return discord.SelectOption(
        label=rank,
        emoji=option_emoji(rank_emoji(rank)),
        description=f"Starting rating: {RANK_RATINGS[rank]}"
    )


def role_option(role, description=None):
    return discord.SelectOption(
        label=role_display_name(role),
        value=role,
        emoji=option_emoji(role_emoji(role)),
        description=description
    )


def avoid_role_display(role):
    if not role or role == "None":
        return "None"
    return f"{role_emoji(role)} {role_display_name(role)}"


def normalize_rank(rank):
    normalized_input = " ".join(rank.split())

    for valid_rank in RANK_RATINGS:
        if valid_rank.lower() == normalized_input.lower():
            return valid_rank

    for alias, canonical_rank in RANK_ALIASES.items():
        if alias.lower() == normalized_input.lower():
            return canonical_rank

    return None


def normalize_role(role):
    normalized_input = " ".join(role.split())

    for valid_role in ROLES:
        if valid_role.lower() == normalized_input.lower():
            return valid_role

    for alias, canonical_role in ROLE_ALIASES.items():
        if alias.lower() == normalized_input.lower():
            return canonical_role

    return None


def valid_role_names(include_none=False):
    names = [role_display_name(role) for role in ROLES]

    if include_none:
        names.append("None")

    return ", ".join(names)


def update_overall_rating_from_selected_roles(discord_id, *, transaction=None):
    """
    Recalculates and saves overall rating from selected primary/secondary roles.
    Does not change role ratings.
    """
    player = get_player(discord_id, transaction=transaction)

    if not player:
        return None

    new_overall = calculate_overall_from_selected_roles(player)

    conn = transaction or connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE players
        SET rating = %s
        WHERE discord_id = %s
    """, (new_overall, discord_id))

    if transaction is None:
        conn.commit()
        conn.close()

    return new_overall


async def sync_member_primary_queue_role(member, primary_role):
    """
    Updates the Discord queue role for a member's saved primary role.
    The in-bot ADC selection maps to the Discord role named Bot.
    """
    if member is None or member.guild is None:
        return False

    role_name_to_add = QUEUE_ROLE_BY_SELECTION.get(primary_role)

    if role_name_to_add is None:
        print(f"Unknown primary queue role: {primary_role}")
        return False

    queue_roles = [
        role for role in member.guild.roles
        if role.name in QUEUE_ROLE_NAMES
    ]

    role_to_add = discord.utils.get(member.guild.roles, name=role_name_to_add)

    if role_to_add is None:
        print(f"Queue role not found: {role_name_to_add}")
        return False

    roles_to_remove = [
        role for role in queue_roles
        if role in member.roles and role.name != role_name_to_add
    ]

    try:
        if roles_to_remove:
            await member.remove_roles(
                *roles_to_remove,
                reason="League bot primary queue role sync"
            )

        if role_to_add not in member.roles:
            await member.add_roles(
                role_to_add,
                reason="League bot primary queue role sync"
            )

        return True

    except discord.Forbidden:
        print("Could not update queue role: missing Manage Roles permission or role hierarchy issue.")
    except Exception as e:
        print(f"Could not update queue role: {e}")

    return False


def check_role_promotion(player, assigned_role, rating_change):
    """
    Checks whether a player's role rating crossed into a new rank after a win.
    Only announces promotions, not demotions.
    """
    old_rating = role_rating(player, assigned_role)
    new_rating = old_rating + rating_change

    old_rank = rank_for_rating(old_rating)
    new_rank = rank_for_rating(new_rating)

    if new_rank == old_rank:
        return None

    if RANK_RATINGS[new_rank] <= RANK_RATINGS[old_rank]:
        return None

    return {
        "discord_id": player["discord_id"],
        "name": player["name"],
        "role": assigned_role,
        "old_rating": old_rating,
        "new_rating": new_rating,
        "old_rank": old_rank,
        "new_rank": new_rank
    }


def role_column(role):
    return {
        "Top": "top_rating",
        "Jungle": "jungle_rating",
        "Mid": "mid_rating",
        "ADC": "adc_rating",
        "Support": "support_rating"
    }[role]


def update_player_rank_manual(discord_id, rank, rating, *, transaction=None):
    conn = transaction or connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE players
        SET rank = %s, rating = %s
        WHERE discord_id = %s
    """, (rank, rating, discord_id))

    rows_changed = cursor.rowcount
    if transaction is None:
        conn.commit()
        conn.close()

    return rows_changed > 0


def update_player_rating_manual(discord_id, rating, *, transaction=None):
    conn = transaction or connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE players
        SET rating = %s
        WHERE discord_id = %s
    """, (rating, discord_id))

    rows_changed = cursor.rowcount
    if transaction is None:
        conn.commit()
        conn.close()

    return rows_changed > 0


def update_player_role_rating_manual(discord_id, role, rating, *, transaction=None):
    column = role_column(role)

    conn = transaction or connect()
    cursor = conn.cursor()

    cursor.execute(f"""
        UPDATE players
        SET {column} = %s
        WHERE discord_id = %s
    """, (rating, discord_id))

    rows_changed = cursor.rowcount
    if transaction is None:
        conn.commit()
        conn.close()

    return rows_changed > 0


def rating_select_options():
    return [
        discord.SelectOption(
            label=f"{rating_select_rank_label(rating)} - {rating}",
            value=str(rating),
            description=f"Set rating to {rating_select_rank_label(rating)}"
        )
        for rating in range(EDIT_RATING_MIN, EDIT_RATING_MAX + 1, EDIT_RATING_STEP)
    ]


def rating_select_rank_label(rating):
    rank = rank_for_rating(rating)

    if rank == "Master" and rating > RANK_RATINGS["Master"]:
        return f"Master +{rating - RANK_RATINGS['Master']}"

    return rank


def build_edit_ratings_embed(member, player):
    current_overall = calculate_overall_from_selected_roles(player)
    current_rank = rank_for_rating(current_overall)

    embed = discord.Embed(
        title=f"Edit Ratings — {member.display_name}",
        description=(
            "Choose a role and rating, then press Apply Rating.\n"
            f"Rating options start at Iron IV - {EDIT_RATING_MIN} and go up in {EDIT_RATING_STEP}-point steps."
        ),
        color=COLOR_PROFILE
    )

    embed.add_field(
        name="Current Overall",
        value=f"{rank_emoji(current_rank)} **{current_rank}** — **{current_overall}**",
        inline=False
    )

    embed.add_field(
        name="Role Ratings",
        value="\n".join(
            f"{role_emoji(role)} **{role}:** {rank_emoji(rank_for_rating(player['role_ratings'][role]))} "
            f"**{rank_for_rating(player['role_ratings'][role])}** - `{player['role_ratings'][role]}`"
            for role in ROLES
        ),
        inline=False
    )

    embed.add_field(
        name="Queue Roles",
        value=(
            f"Primary: {role_emoji(player['primary_role'])} **{role_display_name(player['primary_role'])}**\n"
            f"Secondary: {role_emoji(player['secondary_role'])} **{role_display_name(player['secondary_role'])}**\n"
            f"Third: **{player.get('third_role') or 'Choose at JOIN'}**"
        ),
        inline=False
    )

    url = approved_profile_url(member.id)
    embed.add_field(name="Approved OP.GG", value=url or "Not linked", inline=False)
    graphs = league_of_graphs_url(url) if url else None
    if graphs:
        embed.add_field(name="Ranked account", value=f"[View League of Graphs]({graphs})", inline=False)
    embed.set_footer(text="Manual edits affect current rating/rank, but do not change Season Rating gained from games.")
    return embed


def update_player_avoided_role_manual(discord_id, avoided_role, *, transaction=None):
    conn = transaction or connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE players
        SET avoided_role = %s
        WHERE discord_id = %s
    """, (avoided_role, discord_id))

    rows_changed = cursor.rowcount
    if transaction is None:
        conn.commit()
        conn.close()

    return rows_changed > 0


def update_player_role_preferences_manual(discord_id, primary_role, secondary_role, third_role, *, transaction=None):
    """
    Updates only role preferences.
    Does NOT reset rank, overall rating, role ratings, wins, losses, or match history.
    """
    conn = transaction or connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE players
        SET primary_role = %s,
            secondary_role = %s,
            third_role = %s,
            avoided_role = 'None'
        WHERE discord_id = %s
    """, (primary_role, secondary_role, third_role, discord_id))

    rows_changed = cursor.rowcount
    if transaction is None:
        conn.commit()
        conn.close()

    return rows_changed > 0


def reset_player_ratings_manual(discord_id):
    player = get_player(discord_id)

    if not player:
        return False

    base_rating = RANK_RATINGS[normalize_rank(player["rank"])]
    role_ratings = make_manual_role_ratings(
        base_rating,
        player["primary_role"],
        player["secondary_role"]
    )

    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE players
        SET rating = %s,
            top_rating = %s,
            jungle_rating = %s,
            mid_rating = %s,
            adc_rating = %s,
            support_rating = %s,
            wins = 0,
            losses = 0
        WHERE discord_id = %s
    """, (
        base_rating,
        role_ratings["Top"],
        role_ratings["Jungle"],
        role_ratings["Mid"],
        role_ratings["ADC"],
        role_ratings["Support"],
        discord_id
    ))

    rows_changed = cursor.rowcount
    conn.commit()
    conn.close()

    return rows_changed > 0


def make_manual_role_ratings(base_rating, primary_role, secondary_role):
    ratings = {
        "Top": max(0, base_rating - 250),
        "Jungle": max(0, base_rating - 250),
        "Mid": max(0, base_rating - 250),
        "ADC": max(0, base_rating - 250),
        "Support": max(0, base_rating - 250)
    }

    if primary_role == "Fill":
        for role in ratings:
            ratings[role] = base_rating
    else:
        ratings[primary_role] = base_rating

    if secondary_role == "Fill":
        for role in ratings:
            ratings[role] = max(ratings[role], max(0, base_rating - 100))
    else:
        ratings[secondary_role] = max(ratings[secondary_role], max(0, base_rating - 100))

    return ratings


def convert_old_rating_to_new_scale(old_rating):
    old_points = list(OLD_RANK_RATINGS.values())
    new_points = [
        RANK_RATINGS["Iron IV"],
        RANK_RATINGS["Bronze IV"],
        RANK_RATINGS["Silver IV"],
        RANK_RATINGS["Gold IV"],
        RANK_RATINGS["Platinum IV"],
        RANK_RATINGS["Emerald IV"],
        RANK_RATINGS["Diamond IV"],
        RANK_RATINGS["Master"],
        RANK_RATINGS["Master"] + 200,
        RANK_RATINGS["Master"] + 400
    ]

    if old_rating <= old_points[0]:
        return 0

    for index in range(1, len(old_points)):
        previous_old = old_points[index - 1]
        next_old = old_points[index]

        if old_rating <= next_old:
            previous_new = new_points[index - 1]
            next_new = new_points[index]
            progress = (old_rating - previous_old) / (next_old - previous_old)
            return round(previous_new + (progress * (next_new - previous_new)))

    return round(new_points[-1] + (old_rating - old_points[-1]))


def convert_all_players_to_new_rating_scale():
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT discord_id, top_rating, jungle_rating, mid_rating, adc_rating, support_rating, primary_role, secondary_role, third_role
        FROM players
    """)
    players = cursor.fetchall()

    for discord_id, top, jungle, mid, adc, support, primary_role, secondary_role, third_role in players:
        new_role_ratings = {
            "Top": convert_old_rating_to_new_scale(top),
            "Jungle": convert_old_rating_to_new_scale(jungle),
            "Mid": convert_old_rating_to_new_scale(mid),
            "ADC": convert_old_rating_to_new_scale(adc),
            "Support": convert_old_rating_to_new_scale(support)
        }

        new_rating = calculate_overall_from_selected_roles(dict(
            role_ratings=new_role_ratings, primary_role=primary_role,
            secondary_role=secondary_role, third_role=third_role))
        new_rank = rank_for_rating(new_rating)

        cursor.execute("""
            UPDATE players
            SET rank = %s,
                rating = %s,
                top_rating = %s,
                jungle_rating = %s,
                mid_rating = %s,
                adc_rating = %s,
                support_rating = %s
            WHERE discord_id = %s
        """, (
            new_rank,
            new_rating,
            new_role_ratings["Top"],
            new_role_ratings["Jungle"],
            new_role_ratings["Mid"],
            new_role_ratings["ADC"],
            new_role_ratings["Support"],
            discord_id
        ))

    conn.commit()
    conn.close()

    return len(players)


def clear_match_history_manual():
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("DELETE FROM matches")
    deleted_matches = cursor.rowcount

    # Reset PostgreSQL sequence for match IDs.
    cursor.execute("ALTER SEQUENCE matches_id_seq RESTART WITH 1")

    conn.commit()
    conn.close()

    return deleted_matches


def reset_all_players_ratings_manual():
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT discord_id, rank, primary_role, secondary_role
        FROM players
    """)
    players = cursor.fetchall()

    for discord_id, rank, primary_role, secondary_role in players:
        base_rating = RANK_RATINGS[normalize_rank(rank)]
        role_ratings = make_manual_role_ratings(base_rating, primary_role, secondary_role)

        cursor.execute("""
            UPDATE players
            SET rating = %s,
                top_rating = %s,
                jungle_rating = %s,
                mid_rating = %s,
                adc_rating = %s,
                support_rating = %s,
                wins = 0,
                losses = 0
            WHERE discord_id = %s
        """, (
            base_rating,
            role_ratings["Top"],
            role_ratings["Jungle"],
            role_ratings["Mid"],
            role_ratings["ADC"],
            role_ratings["Support"],
            discord_id
        ))

    conn.commit()
    conn.close()

    return len(players)




def delete_match_by_id(match_id):
    if match_id is None:
        return False

    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        DELETE FROM matches
        WHERE id = %s
    """, (match_id,))

    rows_deleted = cursor.rowcount
    conn.commit()
    conn.close()

    return rows_deleted > 0


def rollback_player_match_update(conn, discord_id, assigned_role, role_rating_delta, wins_delta,
                                 losses_delta, previous_streak, previous_best_win, previous_best_loss,
                                 previous_role_streak=0):
    column = role_column(assigned_role)
    streak_column = column.removesuffix("_rating") + "_streak"
    restored = conn.execute(f"""
        UPDATE players
        SET {column} = {column} + %s,
            {streak_column} = %s,
            wins = GREATEST(wins + %s, 0),
            losses = GREATEST(losses + %s, 0),
            streak = %s, season_best_win_streak = %s, season_best_loss_streak = %s,
            season_rating_change = season_rating_change + %s
        WHERE discord_id = %s
    """, (role_rating_delta, previous_role_streak, wins_delta, losses_delta, previous_streak, previous_best_win,
          previous_best_loss, role_rating_delta, discord_id))
    if restored.rowcount != 1:
        raise ValueError("Missing participant during rollback")


def remove_player_from_database(discord_id):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        DELETE FROM players
        WHERE discord_id = %s
    """, (discord_id,))

    rows_deleted = cursor.rowcount
    conn.commit()
    conn.close()

    return rows_deleted > 0


def find_player_for_removal(raw_target):
    """
    Finds a saved player by mention, Discord ID, or exact saved database name.
    This helps remove players who are no longer resolvable as Discord members.
    """
    target = str(raw_target).strip()
    cleaned_id = target.replace("<@", "").replace(">", "").replace("!", "")

    try:
        discord_id = int(cleaned_id)
        return get_player(discord_id)
    except ValueError:
        pass

    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT discord_id, name, rank, rating,
               top_rating, jungle_rating, mid_rating, adc_rating, support_rating,
               primary_role, secondary_role, avoided_role, wins, losses, streak, season_rating_change, coins, third_role
        FROM players
        WHERE LOWER(name) = LOWER(%s)
    """, (target,))

    row = cursor.fetchone()
    conn.close()

    if not row:
        return None

    return {
        "discord_id": row[0],
        "name": row[1],
        "rank": row[2],
        "rating": row[3],
        "role_ratings": {
            "Top": row[4],
            "Jungle": row[5],
            "Mid": row[6],
            "ADC": row[7],
            "Support": row[8]
        },
        "primary_role": row[9],
        "secondary_role": row[10],
        "avoided_role": row[11] or "None",
        "third_role": row[17] if len(row) > 17 else None,
        "wins": row[12],
        "losses": row[13],
        "streak": row[14] if row[14] is not None else 0,
        "season_rating_change": row[15] if row[15] is not None else 0,
        "coins": row[16] if row[16] is not None else 0
    }


def refresh_player_in_queues(discord_id):
    """
    Replaces any queued copy of a player after their saved profile changes.
    Queue entries are snapshots, so edits need to be pushed into memory too.
    """
    player = get_player(discord_id)

    if not player:
        return

    if (globals().get("queue_locked") or globals().get("ready_check") or globals().get("captain_draft")) and discord_id in player_queue:
        return
    adjusted_player = queue_profile(player)
    if active_queue_type == "mayram":
        adjusted_player = dict(adjusted_player, **mayram_ratings.get_rating(discord_id))

    if discord_id in player_queue:
        player_queue[discord_id] = adjusted_player

    if discord_id in waitlist_queue:
        waitlist_queue[discord_id] = adjusted_player

    from draft_departure import waiting_for_sub
    if waiting_for_sub(globals()):
        refill_active_queue_from_waitlist()


# Short-lived runtime state. These values reset when the bot restarts.
queue_message_id = None
queue_channel_id = None
queue_started_at = None
queue_last_activity_at = None
queue_expire_at = None
queue_expire_task = None

player_queue = {}
waitlist_queue = {}
# Only the foreground slot accepts signups, ready checks and a draft.
game_number = 1
other_game = None
committed_match = None
queue_locked = False
ready_check = None
ready_retry = 0
READY_CHECK_SECONDS = 180
last_blue_team = []
last_red_team = []
voice_game = None
test_voice_recalls = {}
last_teams_message_id = None
pending_team_post = None
match_revision = 0
result_vote_state = {}
lobby_hosts = {}
result_vote_attempts = set()
history_problem = False
pending_results = {}
launcher_lock = asyncio.Lock()
history_lock = asyncio.Lock()
last_teams_channel_id = None
last_teams_embed_title = "PCL Match Ready"
last_teams_embed_description = None
last_match_history_message_id = None
last_match_history_channel_id = None
last_result_rollback = None
winrate_message_id = None
active_betting_id = None
queue_test_mode = False
persistent_views_registered = False


# Permission helpers.
def is_admin(ctx):
    if ctx.author.guild_permissions.administrator:
        return True

    return any(
        role.name in STAFF_ROLE_NAMES
        for role in ctx.author.roles
    )


async def require_admin(ctx):
    if is_admin(ctx):
        return True

    embed = discord.Embed(
        title="Admin Only",
        description=(
            "You need Administrator permissions or one of these roles:\n"
            + ", ".join(f"`{role}`" for role in STAFF_ROLE_NAMES)
        ),
        color=COLOR_ERROR
    )
    await ctx.send(**pcl_ui.card(embed=embed))
    return False


def is_admin_member(member):
    if member.guild_permissions.administrator:
        return True

    return any(
        role.name in STAFF_ROLE_NAMES
        for role in member.roles
    )


def find_text_channel(guild, channel_name):
    if guild is None:
        return None

    return discord.utils.get(guild.text_channels, name=channel_name)


def role_rating(player, role):
    return player["role_ratings"].get(role, player["rating"])


def matchmaking_rating(player):
    """
    Uses the player's current overall rating for matchmaking seed strength.
    """
    try:
        return calculate_overall_from_selected_roles(player)
    except Exception:
        return player.get("rating", 0)


def queue_profile(player):
    return dict(player, rating=matchmaking_rating(player), avoided_role="None")


def clean_player_line(player, solo=""):
    name = discord.utils.escape_markdown(" ".join(str(player["name"]).split())[:40])
    if active_queue_type == "mayram":
        return f"🔥 **{name}** — **{player['rating']} Mayrams MMR**"
    third = player.get("third_role")
    third_text = "/" + role_emoji(third) if third else " · Choose third"
    if player.get("emergency_fill"):
        third_text += " · Volunteer"
    current_overall = calculate_overall_from_selected_roles(player)
    current_rank = rank_for_rating(current_overall)

    return (
        f"{rank_emoji(current_rank)} **{name}** — "
        f"{role_emoji(player['primary_role'])}/{role_emoji(player['secondary_role'])}{third_text} — "
        f"**{current_overall}**{solo}"
    )


def clean_waitlist_line(index, player):
    return f"**#{index}** {clean_player_line(player)}"


def clean_assigned_line(player, solo=""):
    role = player["assigned_role"]
    rating = role_rating(player, role)
    from three_roles import bonus
    warning = " · Emergency Fill +20" if bonus(player) else ""
    external = solo.removeprefix(" — ").removeprefix(" - ")
    link = f" — {external}" if external and external != "N/A" else ""
    return (f"{role_emoji(role)} **{role}** · {match_ready.player_label(player)} · "
            f"{rank_emoji(rank_for_rating(rating))} **{rating:,}**{link}{warning}")


def find_player_by_swap_arg(arg, *, other=None):
    """Resolve one mention, ID or unique exact name within a single match."""
    cleaned_arg = str(arg).strip()
    cleaned_arg = cleaned_arg.replace("<@", "").replace(">", "").replace("!", "")

    try:
        member_id = int(cleaned_arg)
    except ValueError:
        member_id = None

    teams = (last_blue_team, last_red_team) if other is None else (other["blue"], other["red"])
    found = None
    for team_name, team in zip(("blue", "red"), teams):
        for index, player in enumerate(team):
            if member_id is not None:
                if player["discord_id"] != member_id:
                    continue
            elif player["name"].casefold() != cleaned_arg.casefold():
                continue
            if found is not None:
                return None
            found = team_name, team, index, player
    return found


def player_swap_display(ctx, player):
    member = ctx.guild.get_member(player["discord_id"]) if ctx.guild and not player.get("test_player") else None

    if member:
        return member.mention

    return player["name"]


def calculate_current_team_totals(blue, red):
    blue_total = sum(role_rating(p, p["assigned_role"]) for p in blue)
    red_total = sum(role_rating(p, p["assigned_role"]) for p in red)
    return blue_total, red_total


async def panel_ranks(players, *, other=None):
    if (active_queue_type if other is None else other["queue_type"]) == "mayram":
        return None
    ids = tuple(p["discord_id"] for p in players if not p.get("test_player"))
    return await queue_ranks.labels(ids, approved_profile_urls)


def build_teams_embed(title="PCL Match Ready", description=None, *, ranks=None, other=None):
    if other is None:
        mode, teams = active_queue_type, (last_blue_team, last_red_team)
        heading, color = queue_heading(), queue_color()
        number = globals().get("game_number", 1)
        betting_id = globals().get("active_betting_id")
    else:
        mode, teams = other["queue_type"], (other["blue"], other["red"])
        icon, color = QUEUE_THEMES[mode]
        heading = f"{icon} {QUEUE_TYPES[mode]}"
        number = other["game_number"]
        betting_id = other.get("active_betting_id")
    embed = discord.Embed(title=f"{heading} | {title} • Game #{number}", description=description, color=color)
    label = teams[0][0].get("series_label") if teams[0] else None
    if label:
        embed.description = "\n".join(filter(None, (description, label)))
    footer = history_footer(bot.get_guild(membership_guild_id() or 1515283503657259108))
    embed.set_footer(text=footer.split("\n")[-1] if label else footer)
    if mode == "mayram":
        embed.description = "Separate Mayrams ratings • No lane assignments" + ("\n" + label if label else "")
        totals = [sum(p["rating"] for p in team) for team in teams]
        match_ready.columns(embed, totals, *(
            [f"{match_ready.player_label(p)}\n**{p['rating']:,}**" for p in team] for team in teams
        ))
        return embed

    totals = calculate_current_team_totals(*teams)
    ordered = [sorted(team, key=lambda p: ROLES.index(p["assigned_role"])) for team in teams]
    if mode in ("open", "captains") and getattr(ranks, "profiles", None):
        match_ready.add_team_links(embed, ordered, ranks.profiles)
    match_ready.columns(embed, totals, *(
        [clean_assigned_line(p, (ranks or {}).get(p["discord_id"], "")) for p in team]
        for team in ordered
    ))
    if all(teams):
        lane_diff, largest, _, over_cap = lane_balance_stats(*teams)
        embed.add_field(
            name="Balance Statistics",
            value=(
                f"Team Difference **{abs(totals[0] - totals[1]):,}** • Lane Difference **{int(lane_diff):,}**\n"
                f"Largest Gap **{int(largest):,} / {teams[0][0].get('lane_cap', MAX_LANE_RATING_DIFF):,}** • "
                f"Over-Cap Lanes **{', '.join(over_cap) or 'None'}**"
            ),
            inline=False,
        )

    if COINS_ENABLED and betting_id is not None:
        betting_match = get_betting_match(betting_id)

        if betting_match:
            status = betting_match["status"]
            status_text = {
                "open": f"Open - closes {betting_closes_timestamp(betting_match['closes_at'])}",
                "closed": "Closed - waiting for result",
                "settled": f"Settled - {str(betting_match.get('winner', '')).capitalize()} won",
                "refunded": "Refunded"
            }.get(status, status.title())

            total_pool = betting_match["blue_pool"] + betting_match["red_pool"]

            embed.add_field(
                name=f"Betting #{betting_match['id']}",
                value=(
                    f"**Status:** {status_text}\n"
                    f"**Blue Pool:** {format_coins(betting_match['blue_pool'])} coins\n"
                    f"**Red Pool:** {format_coins(betting_match['red_pool'])} coins\n"
                    f"**Total Pot:** {format_coins(total_pool)} coins\n"
                    f"**Minimum Bet:** {format_coins(MIN_BET_AMOUNT)} coins"
                ),
                inline=False
            )

    return embed


def build_match_history_teams_embed(*, winner=None, actor=None, changes=None, other=None):
    game = other or {}
    mode = game.get("queue_type", active_queue_type)
    number = game.get("game_number", globals().get("game_number", 1))
    embed = match_history_ui.build(
        game.get("teams_message", last_teams_message_id), f"Game #{number} • {QUEUE_TYPES[mode]}",
        game.get("blue", last_blue_team), game.get("red", last_red_team),
        role_emoji, role_display_name, mayram=mode == "mayram", testing=game.get("test_mode", queue_test_mode),
        winner=winner, actor=actor, changes=changes,
    )

    import result_votes
    if not winner:
        summary = result_votes.summary(globals(), other)
        if summary:
            import lobby_host
            embed.description += "\n" + summary + "\n" + lobby_host.summary(globals(), other)
    elif result_votes.confirmed(game.get("teams_message", last_teams_message_id), winner):
        embed.set_footer(text=f"Confirmed by 7 match participants • {embed.footer.text}")
    return embed


def match_guild_id():
    return membership_guild_id() or 1515283503657259108


def history_footer(guild):
    channel = match_posts.history(guild)
    destination = channel.name if channel else "match-history"
    return f"Staff can adjust teams using !swap.\nResults are recorded in #{destination}."


async def sync_history(guild, *, closing=None, reopen=False, other=None):
    # Team generation and result handling may enter through different locks.
    expected = other["teams_message"] if other else last_teams_message_id
    async with history_lock:
        if other is not None and other is not other_game:
            return False
        if other is None and expected != last_teams_message_id:
            return False
        return await sync_history_locked(guild, closing, reopen, other)


async def sync_history_locked(guild, closing, reopen, other=None):
    global last_match_history_message_id, last_match_history_channel_id, history_problem
    channel = match_posts.history(guild)
    game = other or {}
    match = game.get("teams_message", last_teams_message_id)
    if (not match or not game.get("locked", queue_locked) or not guild
            or guild.id != (membership_guild_id() or 1515283503657259108)):
        return False
    if match_posts.allowed(guild, channel):
        try:
            mid = game.get("history_message", last_match_history_message_id)
            if game.get("history_channel", last_match_history_channel_id) != channel.id:
                mid = None
            if closing and not mid:
                return False
            message = await match_posts.render(channel, match, mid,
                closing or build_match_history_teams_embed(other=other), None if closing else MatchResultView(show_host=can_offer_host(other)), reopen=reopen)
            if other:
                other.update(history_message=message.id, history_channel=channel.id, history_problem=False)
            else:
                last_match_history_message_id, last_match_history_channel_id = message.id, channel.id
                history_problem = False
            save_queue_snapshot()
            return True
        except (discord.HTTPException, ValueError, OSError) as exc:
            logging.warning("Match history unavailable (%s)", type(exc).__name__)
    if other:
        other["history_problem"] = True
    else:
        history_problem = True
    bot.staff_dashboard.wake.set()
    return False


async def post_generated_teams_to_match_history(guild):
    if await sync_history(guild):
        return True
    logging.warning("Match history unavailable, automatic retry pending")
    return False


async def update_match_history_teams_message():
    guild = bot.get_guild(membership_guild_id() or 1515283503657259108)
    return await sync_history(guild, reopen=True)


async def flush_results(guild):
    for match, item in list(pending_results.items()):
        if item["guild"] != guild.id:
            continue
        channel = match_posts.history(guild)
        if not match_posts.allowed(guild, channel):
            break
        try:
            render = rematch_service.deliver if globals().get('rematch_service') else match_posts.render
            await render(channel, int(match),
                item["message"] if item["channel"] == channel.id else None,
                discord.Embed.from_dict(item["embed"]))
        except (discord.HTTPException, ValueError, OSError, psycopg.Error) as exc:
            logging.warning("Final result delivery deferred (%s)", type(exc).__name__)
            continue
        pending_results.pop(match)
        save_queue_snapshot()
    bot.staff_dashboard.wake.set()


async def finish_match(guild, embed, *, rollback=None, other=None):
    """Save the final card before releasing the signup. A retry edits only the history post."""
    global last_teams_message_id, last_teams_channel_id, queue_locked, queue_test_mode, active_queue_type
    global last_blue_team, last_red_team, last_match_history_message_id, last_match_history_channel_id
    global history_problem, match_revision, other_game, committed_match
    if other is not None:
        if other is not other_game:
            raise ValueError("This match is no longer active")
        pending_results[str(other["teams_message"])] = dict(guild=guild.id, channel=other["history_channel"],
            message=other["history_message"], embed=embed.to_dict())
        other_game = None
        if rollback is not None and not (queue_message_id or queue_locked or player_queue or waitlist_queue):
            rollback["successor"] = (None, (), ())
        save_queue_snapshot()
        await flush_results(guild)
        if not queue_message_id or (queue_locked and last_teams_message_id):
            await ensure_queue_launcher(repost=True)
        return
    if waitlist_queue:
        from draft_vote import waitlist_mode
        active_queue_type = waitlist_mode(active_queue_type, last_blue_team)
    clear_completed_game_players()
    promoted = refill_active_queue_from_waitlist()
    if promoted:
        embed.add_field(name="Promoted from waitlist", value=", ".join(p["name"] for p in promoted))
    pending_results[str(last_teams_message_id)] = dict(guild=guild.id, channel=last_match_history_channel_id,
        message=last_match_history_message_id, embed=embed.to_dict())
    committed_match = None
    match_revision += 1
    last_blue_team, last_red_team = [], []
    last_teams_message_id = last_teams_channel_id = None
    last_match_history_message_id = last_match_history_channel_id = None
    queue_test_mode = history_problem = queue_locked = False
    async with queue_start_lock:
        channel = await delete_queue_message()
        save_queue_snapshot()
        await flush_results(guild)
        if player_queue or waitlist_queue:
            await create_queue_message(channel, replace_existing=False)
        else:
            active_queue_type = "open"
        if rollback is not None:
            rollback["successor"] = (queue_message_id, tuple(player_queue), tuple(waitlist_queue))
        save_queue_snapshot()
        if not queue_message_id:
            await ensure_queue_launcher(repost=True)


async def check_result_channel(ctx):
    global history_problem
    if not ctx.guild or ctx.guild.id != (membership_guild_id() or 1515283503657259108):
        await match_posts.private(ctx)
        return False
    if not match_posts.allowed(ctx.guild, ctx.channel):
        if not match_posts.allowed(ctx.guild, match_posts.history(ctx.guild)):
            history_problem = True
            bot.staff_dashboard.wake.set()
        await match_posts.private(ctx)
        return False
    if team_generation_lock.locked():
        if getattr(ctx, "author", None):
            await match_posts.private(ctx, "Teams are still being published. Review #match-history shortly.")
        return False
    if not queue_locked or not last_teams_message_id or not last_blue_team or not last_red_team:
        if getattr(ctx, "author", None) and not getattr(ctx, "interaction", None):
            await match_posts.private(ctx, "No active match is awaiting a result.")
        return False
    if (last_result_rollback or {}).get("last_teams_message_id") == last_teams_message_id:
        return False
    if not await sync_history(ctx.guild):
        await match_posts.private(ctx)
        return False
    return True


async def update_teams_message(embed=None, *, other=None):
    message_id = last_teams_message_id if other is None else other["teams_message"]
    channel_id = last_teams_channel_id if other is None else other["teams_channel"]
    if message_id is None or channel_id is None:
        return False

    channel = bot.get_channel(channel_id)

    if channel is None:
        return False

    try:
        msg = await channel.fetch_message(message_id)

        if embed is None:
            roster = last_blue_team + last_red_team if other is None else other["blue"] + other["red"]
            embed = build_teams_embed(
                ranks=await panel_ranks(roster, other=other),
                title=last_teams_embed_title if other is None else "PCL Match Ready",
                description=last_teams_embed_description if other is None else other.get("embed_description"),
                other=other,
            )

        if msg.author.id != bot.user.id:
            return False
        await match_ready.edit(msg, embed)
        return True

    except Exception as e:
        print(f"Could not update teams message: {e}")
        return False


def add_to_queue_or_waitlist(user_id, player, member=None):
    """Synchronous admission for callers outside the interaction handlers."""
    return place_queue_player(user_id, prepare_queue_player(user_id, player, member))


def prepare_queue_player(user_id, player, member):
    """
    First 10 players go into the active queue.
    Any player after 10 automatically goes to the waitlist.

    Role choices remain locked for a ready check and its match.
    """
    if globals().get("other_game") and queue_commands.in_game(other_game, user_id):
        raise ValueError(queue_commands.ACTIVE_GAME_NOTICE)
    if awaiting_return(user_id, member):
        raise ValueError("Use Sign Up and wait for staff approval before joining a queue.")
    if getattr(bot, "season_transition", False) and active_queue_type != "mayram":
        raise ValueError("Season transition in progress. Retry shortly.")
    reason = penalties.restriction(user_id) or queue_eligibility(player)
    if reason:
        raise ValueError(reason)
    import three_roles
    if active_queue_type != "mayram" and not three_roles.registered(player):
        raise ValueError("Select three different roles in your profile or press JOIN in Discord.")
    player = queue_profile(player)
    if active_queue_type == "mayram":
        player = dict(player, **mayram_ratings.get_rating(user_id))

    return player


def place_queue_player(user_id, player):
    # After every I/O yield recheck the live game and transition gates on
    # the event loop. Only the event loop can allocate a roster position.
    if globals().get("other_game") and queue_commands.in_game(other_game, user_id):
        raise ValueError(queue_commands.ACTIVE_GAME_NOTICE)
    if getattr(bot, "season_transition", False) and active_queue_type != "mayram":
        raise ValueError("Season transition in progress. Retry shortly.")
    if user_id in player_queue:
        return "active"

    if user_id in waitlist_queue:
        return "waitlist"

    if globals().get("rematch_service"):
        rematch_service.joined(user_id)
    if queue_locked:
        waitlist_queue[user_id] = player
        return "waitlist_locked"

    from draft_departure import waiting_for_sub
    if waiting_for_sub(globals()):
        waitlist_queue[user_id] = player
        refill_active_queue_from_waitlist()
        return "active" if user_id in player_queue else "waitlist"

    if waitlist_queue and len(player_queue) < MAX_QUEUE_SIZE:
        refill_active_queue_from_waitlist()
    if len(player_queue) < MAX_QUEUE_SIZE:
        player_queue[user_id] = player
        return "active"

    waitlist_queue[user_id] = player
    return "waitlist"


def promotion_eligible(uid, player):
    if globals().get("other_game") and queue_commands.in_game(other_game, uid):
        return False
    if queue_test_mode and player.get("test_player"):
        return True
    current = get_player(uid)
    return bool(current and not queued_return(uid) and not queue_eligibility(current)
                and not penalties.restriction(uid))


def promote_next_waitlisted_player():
    promoted = refill_active_queue_from_waitlist()
    return promoted[0] if promoted else None


async def send_embed(ctx, title, description, color):
    embed = discord.Embed(title=title, description=description, color=color)
    await ctx.send(**pcl_ui.card(embed=embed))


# Queue message builders and queue-post lifecycle.
def build_queue_embed(ranks=None):
    from draft_departure import waiting_for_sub
    size = len(player_queue)
    state = "Locked • Waitlist open" if queue_locked else (
        "Ready check • Waitlist open" if ready_check else
        "Waitlist open" if size == MAX_QUEUE_SIZE else "Registration open")
    expiry = queue_expiration_text()
    if queue_locked:
        from draft_vote import waitlist_mode
        if waitlist_mode(active_queue_type, globals().get("last_blue_team", [])) != active_queue_type:
            state += " · Waitlist stays in Captains Draft"
    if expiry:
        state += f" • Closes {expiry}"
    embed = discord.Embed(title=f"PCL | {QUEUE_TYPES[active_queue_type]} • Game #{globals().get('game_number', 1)}",
        description=f"**{state}**\n{pcl_ui.progress(size, MAX_QUEUE_SIZE)}  {size}/{MAX_QUEUE_SIZE} registered",
        colour=queue_color())
    if waiting_for_sub(globals()):
        embed.description += "\n**9 places held** · Waiting for a player who can complete both lineups."
    elif ready_check and ready_check.get("gap_notice"):
        embed.description += "\n" + ready_check["gap_notice"]
    elif coverage_blocked() and (diagnosis := current_rescue()):
        import rescue_ui
        embed.description += "\n" + rescue_ui.summary(signup_sync.app, diagnosis)
    elif coverage_blocked():
        embed.description += ("\n**Waiting for a valid lineup** · Everyone keeps priority. "
                              + ("More players can join, or volunteer with Emergency Fill for +20 coins."
                                 if active_queue_type == "captains" else
                                 "Tap Emergency Fill to preview your role privately before volunteering for +20 coins."))
    roster = []
    for n, (uid, player) in enumerate(player_queue.items(), 1):
        solo = ranks.get(uid, " — N/A") if ranks is not None else ""
        roster.append(f"`{n:02}` {clean_player_line(player, solo)}")
    roster.extend(f"`{n:02}` Available" for n in range(size+1, MAX_QUEUE_SIZE+1))
    embed.add_field(name="Players", value="\n".join(roster))
    if size:
        ratings = [player["rating"] for player in player_queue.values()]
        embed.add_field(name="Ratings", value=f"Average {round(sum(ratings)/size)} • High {max(ratings)} • Low {min(ratings)}")
    waiting = list(waitlist_queue.values())
    lines = [clean_waitlist_line(n, player) for n, player in enumerate(waiting[:8], 1)]
    while lines and (len(embed) + len("\n".join(lines)) > 3420 or len("\n".join(lines)) > 930):
        lines.pop()
    if len(waiting) > len(lines):
        lines.append(f"+ {len(waiting)-len(lines)} more in order")
    embed.add_field(name=f"Waitlist · {len(waiting)}", value="\n".join(lines) or "No players waiting.")
    embed.set_footer(text="Select JOIN on the signup post. Once ten fit, everyone confirms within three minutes. "
                          "Confirmed players keep priority after a timeout. Activity resets the one-hour idle timer.")
    return embed


def fill_queue_with_test_players():
    global queue_test_mode

    test_players = [
        {"discord_id": 900001, "name": "TestTop", "rank": "Gold IV", "rating": 1200, "role_ratings": {"Top": 1200, "Jungle": 950, "Mid": 1100, "ADC": 950, "Support": 950}, "primary_role": "Top", "secondary_role": "Mid", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900002, "name": "TestJungle", "rank": "Silver I", "rating": 1100, "role_ratings": {"Top": 850, "Jungle": 1100, "Mid": 850, "ADC": 850, "Support": 1000}, "primary_role": "Jungle", "secondary_role": "Support", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900003, "name": "TestMid", "rank": "Gold II", "rating": 1400, "role_ratings": {"Top": 1150, "Jungle": 1150, "Mid": 1400, "ADC": 1300, "Support": 1150}, "primary_role": "Mid", "secondary_role": "ADC", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900004, "name": "TestADC", "rank": "Silver III", "rating": 900, "role_ratings": {"Top": 650, "Jungle": 650, "Mid": 650, "ADC": 900, "Support": 800}, "primary_role": "ADC", "secondary_role": "Support", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900005, "name": "TestSupport", "rank": "Platinum I", "rating": 1900, "role_ratings": {"Top": 1650, "Jungle": 1800, "Mid": 1650, "ADC": 1650, "Support": 1900}, "primary_role": "Support", "secondary_role": "Jungle", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900006, "name": "TestFill1", "rank": "Platinum IV", "rating": 1600, "role_ratings": dict.fromkeys(ROLES, 1600), "primary_role": "Fill", "secondary_role": "Top", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900007, "name": "TestFill2", "rank": "Diamond IV", "rating": 2400, "role_ratings": {"Top": 2400, "Jungle": 2300, "Mid": 2150, "ADC": 2150, "Support": 2150}, "primary_role": "Top", "secondary_role": "Jungle", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900008, "name": "TestFill3", "rank": "Gold III", "rating": 1300, "role_ratings": {"Top": 1050, "Jungle": 1050, "Mid": 1300, "ADC": 1050, "Support": 1200}, "primary_role": "Mid", "secondary_role": "Support", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900009, "name": "TestFill4", "rank": "Silver II", "rating": 1000, "role_ratings": {"Top": 900, "Jungle": 750, "Mid": 750, "ADC": 1000, "Support": 750}, "primary_role": "ADC", "secondary_role": "Top", "wins": 0, "losses": 0, "streak": 0},
        {"discord_id": 900010, "name": "TestFill5", "rank": "Gold IV", "rating": 1200, "role_ratings": {"Top": 1100, "Jungle": 1100, "Mid": 1100, "ADC": 1100, "Support": 1200}, "primary_role": "Support", "secondary_role": "Fill", "wins": 0, "losses": 0, "streak": 0}
    ]

    added = 0

    for player in test_players:
        if len(player_queue) >= MAX_QUEUE_SIZE:
            break
        uid = player["discord_id"]
        while globals().get("other_game") and queue_commands.in_game(other_game, uid):
            uid += len(test_players)
        if uid in player_queue or uid in waitlist_queue:
            continue

        third = next(r for r in ROLES if r not in (player["primary_role"], player["secondary_role"]))
        player_queue[uid] = dict(player, discord_id=uid, test_player=True, third_role=third)
        added += 1

    if added:
        queue_test_mode = True

    return added


async def run_test_fill_from_button(interaction, queue_name):
    if not is_admin_member(interaction.user):
        await interaction.response.send_message("Only staff can use test fill.", ephemeral=True)
        return

    if queue_locked or interaction.message.id != queue_message_id:
        return await interaction.response.send_message("Use the current open signup.", ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    if queue_locked or interaction.message.id != queue_message_id or not is_admin_member(interaction.user):
        return await interaction.followup.send("Refresh the signup and try again.", ephemeral=True)
    added = fill_queue_with_test_players()
    await update_queue_message()

    await interaction.followup.send(
        f"Added **{added}** test players. This queue is now in test mode and will not count results.",
        ephemeral=True
    )


async def clear_5v5_queue_state(refund_reason="Queue was cleared."):
    async with result_lock:
        return await clear_5v5_queue_state_unlocked(refund_reason)


async def clear_5v5_queue_state_unlocked(refund_reason="Queue was cleared."):
    global captain_draft, active_queue_type, voice_game, pending_team_post
    if captain_draft:
        captain_draft.stop()
        captain_draft = None
    global queue_locked, last_blue_team, last_red_team, last_teams_message_id, last_teams_channel_id
    global last_match_history_message_id, last_match_history_channel_id, queue_test_mode
    global queue_started_at, queue_last_activity_at, queue_expire_at

    global history_problem, match_revision
    if last_match_history_message_id and last_teams_message_id:
        guild_id = membership_guild_id() or 1515283503657259108
        guild = bot.get_guild(guild_id)
        cancelled = discord.Embed(title=f"Game #{globals().get('game_number', 1)} cancelled", color=COLOR_WARNING)
        if not guild or not await sync_history(guild, closing=cancelled):
            pending_results[str(last_teams_message_id)] = dict(guild=guild_id, channel=last_match_history_channel_id,
                message=last_match_history_message_id, embed=cancelled.to_dict())
    history_problem = False
    match_revision += 1
    cancel_ready_check()
    queue_locked = True
    if active_queue_type != "mayram" and riot.enabled():
        game = riot.pending_game()
        if game:
            riot.set_status(game["code"], "cancelled")
    refunded_bets = await refund_active_betting(refund_reason)

    player_queue.clear()
    waitlist_queue.clear()
    bot.draft_priority = None
    active_queue_type = "open"
    queue_locked = False
    last_blue_team = []
    last_red_team = []
    voice_game = pending_team_post = None
    last_teams_message_id = None
    last_teams_channel_id = None
    last_match_history_message_id = None
    last_match_history_channel_id = None
    queue_test_mode = False
    queue_started_at = None
    queue_last_activity_at = None
    queue_expire_at = None
    save_queue_snapshot()

    return refunded_bets


async def run_clear_queue_from_button(interaction, queue_name):
    if not is_admin_member(interaction.user):
        await interaction.response.send_message("Only staff can clear queues.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)

    async with result_lock, team_generation_lock:
        if interaction.message.id != queue_message_id:
            return await interaction.followup.send("This signup is no longer active.", ephemeral=True)
        previous_game = last_teams_message_id
        await clear_5v5_queue_state_unlocked("Queue was cleared.")
        await delete_queue_message()
        await update_queue_message()
        await ensure_queue_launcher(repost=True)
    await staff_audit.observed(interaction.guild.id, interaction.user.id, "Matches" if previous_game else "Queue",
                               "Match cancelled" if previous_game else "Queue cleared",
                               key=interaction.id, game=previous_game)
    await interaction.followup.send(
        "Queue cleared. Choose a queue type using the five buttons in #queues.",
        ephemeral=True
    )


async def run_command_from_button(interaction, command_name, *args):
    if not is_admin_member(interaction.user):
        await interaction.response.send_message("Only staff can generate teams.", ephemeral=True)
        return

    command = bot.get_command(command_name)

    if command is None:
        await interaction.response.send_message("That team command could not be found.", ephemeral=True)
        return

    await interaction.response.defer()
    ctx = InteractionResultContext(interaction)
    await command.callback(ctx, *args)


async def record_other_result(ctx, winner, game):
    if (game is not other_game or not game["locked"] or not game["blue"] or not game["red"]
            or ctx.guild.id != (membership_guild_id() or 1515283503657259108)
            or ctx.channel.id != game["history_channel"] or not match_posts.allowed(ctx.guild, ctx.channel)
            or game["teams_message"] == (last_result_rollback or {}).get("last_teams_message_id")):
        return False
    mid = game["history_message"]
    if not await sync_history(ctx.guild, other=game) or mid != game["history_message"]:
        await match_posts.private(ctx, "Review the current result card in #match-history.")
        return False
    return await apply_result(ctx, winner, other=game)


async def confirm_match_result(interaction, match_message_id, winner, revision=None):
    if not is_admin_member(interaction.user):
        await interaction.response.send_message("Only staff can record results.",ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    async with result_lock:
        if not match_posts.allowed(interaction.guild, interaction.channel):
            await interaction.followup.send(match_posts.guidance(interaction.guild), ephemeral=True)
            return
        other = globals().get("other_game")
        if other and match_message_id == other["history_message"]:
            if (interaction.channel.id != other["history_channel"]
                    or (revision is not None and revision != other["revision"])):
                return await interaction.followup.send("This match changed. Review the current card.", ephemeral=True)
            ctx = SimpleNamespace(send=interaction.channel.send, channel=interaction.channel, guild=interaction.guild,
                                  author=interaction.user, interaction=interaction)
            try:
                await record_other_result(ctx, winner, other)
            except Exception:
                logging.exception("Match result button failed for message %s", match_message_id)
                return await interaction.followup.send("Check Railway logs before retrying. Ratings may have been saved.", ephemeral=True)
            return await interaction.followup.send("Result recorded." if other is not other_game else
                                                   "Review the active match in #match-history.", ephemeral=True)
        if (match_message_id != last_match_history_message_id or interaction.channel.id != last_match_history_channel_id
                or (revision is not None and revision != match_revision)
                or not queue_locked or not last_blue_team or not last_red_team):
            await interaction.followup.send("This match is no longer awaiting a result.",ephemeral=True)
            return
        ctx = SimpleNamespace(send=interaction.channel.send,channel=interaction.channel,guild=interaction.guild,author=interaction.user,interaction=interaction)
        try:
            game = riot.pending_game() if active_queue_type != 'mayram' else None
            if game and game['status'] in ('processing','needs_review'):
                await interaction.followup.send("This result needs staff review before it can be recorded.",ephemeral=True)
                return
            if game:
                await record_tournament_result(ctx,winner,game)
            else:
                await record_result(ctx,winner)
        except Exception:
            logging.exception("Match result button failed for message %s",match_message_id)
            await interaction.followup.send("Result could not finish. Check Railway logs before retrying; ratings may already have been saved.",ephemeral=True)
            return
        if not queue_locked:
            await interaction.followup.send("Result recorded.",ephemeral=True)
        else:
            await interaction.followup.send("The match is still awaiting a result. Check the bot's message in this channel.",ephemeral=True)


class MatchResultConfirmView(pcl_ui.View):
    def __init__(self, match_message_id, winner):
        super().__init__(timeout=60)
        game = globals().get("other_game")
        self.revision = game["revision"] if game and match_message_id == game["history_message"] else match_revision
        self.match_message_id = match_message_id
        self.winner = winner

    @discord.ui.button(label="Confirm Winner",style=discord.ButtonStyle.success)
    async def confirm(self,interaction,button):
        await confirm_match_result(interaction, self.match_message_id, self.winner, self.revision)
        self.stop()
        try:
            await interaction.delete_original_response()
        except discord.HTTPException:
            logging.info("Private confirmation already unavailable")


def can_offer_host(other):
    import lobby_host
    import result_votes
    game = other if other is not None else result_votes.slots(globals())[0][0]
    return bool(result_votes.roster(game)) and str(game["teams_message"]) not in lobby_host.snapshot(globals())


class MatchResultView(discord.ui.View):
    def __init__(self, *, show_host=False):
        super().__init__(timeout=None)
        if not show_host:
            self.remove_item(self.host_lobby)

    @discord.ui.button(label="Host Lobby", style=discord.ButtonStyle.success, custom_id="pcl_lobby_host")
    async def host_lobby(self, interaction, button):
        import lobby_host
        await lobby_host.claim(globals(), interaction)

    async def choose(self,interaction,winner):
        if not is_admin_member(interaction.user):
            import result_votes
            return await result_votes.vote(globals(), interaction, winner)
        if not match_posts.allowed(interaction.guild, interaction.channel):
            await interaction.response.send_message(match_posts.guidance(interaction.guild), ephemeral=True)
            return
        game = globals().get("other_game")
        if game and interaction.message.id == game["history_message"] and interaction.channel.id == game["history_channel"]:
            testing = game["test_mode"]
            number = game["game_number"]
        elif (interaction.message.id == last_match_history_message_id and queue_locked
                and interaction.channel.id == last_match_history_channel_id):
            testing = queue_test_mode
            number = globals().get("game_number", 1)
        else:
            await interaction.response.send_message("This is not the current active match.",ephemeral=True)
            return
        impact = "Test only. No ratings change." if testing else "This updates player ratings."
        await interaction.response.send_message(ephemeral=True, **pcl_ui.card(content=f'Game #{number} • Record **{winner.title()} Team** as the winner? {impact}',
            view=MatchResultConfirmView(interaction.message.id, winner)))

    @discord.ui.button(label="Blue Victory",emoji="🔵",style=discord.ButtonStyle.primary,custom_id="pcl_match_result_blue")
    async def blue(self,interaction,button):
        await self.choose(interaction,'blue')

    @discord.ui.button(label="Red Victory",emoji="🔴",style=discord.ButtonStyle.danger,custom_id="pcl_match_result_red")
    async def red(self,interaction,button):
        await self.choose(interaction,'red')


def checkpoint_team_post(guild_id, channel_id, message_id, drafted):
    global last_teams_message_id, last_teams_channel_id, pending_team_post, voice_game
    last_teams_message_id, last_teams_channel_id = message_id, channel_id
    pending_team_post = voice_game = None
    try:
        voice_game = voice_lobbies.seed(guild_id, message_id, active_queue_type, last_blue_team,
                                        last_red_team, queue_test_mode, drafted)
        if voice_game:
            voice_game["game_number"] = globals().get("game_number", 1)
    except Exception as exc:
        voice_lobbies.failure("finalize", exc)
    save_queue_snapshot()


async def recover_team_post(guild):
    """Called under both lifecycle locks. A historical snapshot can only adopt an existing post."""
    intent = pending_team_post or {}
    panel = intent.get("panel", queue_message_id)
    channel = guild.get_channel(intent.get("channel", queue_channel_id))
    if (not panel or not channel or channel.id != queue_channel_id or intent.get("number", game_number) != game_number
            or len(last_blue_team) != 5 or len(last_red_team) != 5
            or {p["discord_id"] for p in last_blue_team + last_red_team} != set(player_queue)):
        return
    embed = build_teams_embed()
    post = await match_ready.find_teams(channel, panel, embed)
    if post is None:
        if not intent or intent["tournament"]:
            return
        if active_queue_type in ("open", "captains"):
            embed = build_teams_embed(ranks=await panel_ranks(last_blue_team + last_red_team))
        post = await channel.send(embed=embed, nonce=f"team:{panel}", allowed_mentions=discord.AllowedMentions.none())
    captains = [p["discord_id"] for p in last_blue_team + last_red_team if p.get("draft_captain")]
    draft = SimpleNamespace(captains=captains, confirmed=[True, True]) if captains else None
    checkpoint_team_post(guild.id, channel.id, post.id, draft)


async def restore_match_result_buttons(*, missing_only=False):
    guild = bot.get_guild(membership_guild_id() or 1515283503657259108)
    if not guild:
        return
    async with result_lock, team_generation_lock:
        if not missing_only:
            await flush_results(guild)
        if queue_locked and not last_teams_message_id and last_blue_team and last_red_team and not committed_match:
            try:
                await recover_team_post(guild)
            except (discord.HTTPException, OSError, ValueError, psycopg.Error) as exc:
                logging.warning("Teams publication recovery deferred (%s)", type(exc).__name__)
        for other in ([other_game, None] if other_game else [None]):
            game = other or {}
            match = game.get("teams_message", last_teams_message_id)
            if (not game.get("locked", queue_locked) or not match or str(match) in pending_results
                    or game.get("committed_result") or (not other and committed_match)):
                continue
            if missing_only:
                if not missing_scorecard(other):
                    continue
            else:
                channel = bot.get_channel(game.get("teams_channel", last_teams_channel_id))
                if channel:
                    try:
                        post = await channel.fetch_message(match)
                        if post.author.id == bot.user.id:
                            await match_ready.restore(post)
                    except (discord.HTTPException, OSError):
                        logging.warning("Teams post unavailable during restoration")
            try:
                await sync_history(guild, other=other)
            except psycopg.Error as exc:
                logging.warning("Scorecard checkpoint deferred (%s)", type(exc).__name__)


def missing_scorecard(other):
    if other:
        return not other.get("history_message") or other.get("history_problem")
    return queue_locked and last_blue_team and (not last_match_history_message_id or history_problem)


async def retry_missing_match_posts():
    if not queue_snapshot_restored or not bot.is_ready() or team_generation_lock.locked() or result_lock.locked():
        return
    if missing_scorecard(None) or (other_game and missing_scorecard(other_game)):
        try:
            await restore_match_result_buttons(missing_only=True)
        except Exception as exc:
            logging.warning("Match publication retry deferred (%s)", type(exc).__name__)
    # A restart between saving the seventh vote and committing the result is recoverable.
    try:
        import result_votes
        await result_votes.recover(globals())
    except Exception as exc:
        logging.warning("Participant result recovery deferred (%s)", type(exc).__name__)


async def queue_control_error(i, error):
    logging.warning("Queue control failed (%s)", type(error).__name__)
    try:
        send = i.followup.send if i.response.is_done() else i.response.send_message
        await send("Check the current signup before retrying. Staff can use Queue Diagnostics.", ephemeral=True)
    except discord.HTTPException:
        logging.warning("Queue control response expired")


blocked_signup = None
blocked_rescue = None


def coverage_blocked():
    return (not ready_check and not queue_locked and not captain_draft and blocked_signup is not None
            and blocked_signup == signup_sync.version())


def current_rescue():
    """Only the exact blocked signup may use these offers or the reviewed plan."""
    if (active_queue_type == "open" and queue_snapshot_restored and not queue_test_mode
            and not last_teams_message_id and not pending_team_post
            and len(player_queue) == MAX_QUEUE_SIZE and coverage_blocked()):
        return blocked_rescue


async def allow_open_gap(diagnosis, actor_id):
    """Claim a single normal ready check, never a standing change to matchmaking."""
    async with result_lock, team_generation_lock:
        if (not diagnosis or diagnosis is not current_rescue() or not diagnosis.plan
                or not diagnosis.cap or diagnosis.cap <= 500):
            return False
        return bool(await start_ready_check(bot.get_channel(queue_channel_id),
                                            rescue=diagnosis, actor_id=actor_id))


class QueueTeamsView(discord.ui.View):
    primary_row = True

    def __init__(self, *, volunteer=False, register=False):
        super().__init__(timeout=None)
        if not volunteer:
            self.remove_item(self.volunteer)
        else:
            import rescue_ui
            rescue_ui.configure(signup_sync.app, self, current_rescue(), register=register)

    async def interaction_check(self, interaction):
        if (queue_snapshot_restored and interaction.message.id == queue_message_id
                and interaction.channel_id == queue_channel_id):
            return True
        await interaction.response.send_message("Use the current signup in #queues.", ephemeral=True)
        return False

    async def on_error(self, interaction, error, item):
        await queue_control_error(interaction, error)

    async def change(self, i, join):
        from aiohttp import web
        await i.response.defer(ephemeral=True, thinking=True)
        uid = i.user.id
        if (not bot.is_ready() or not queue_snapshot_restored or i.channel_id != queue_channel_id
                or i.message.id != queue_message_id):
            return await i.followup.send("Open the current queue to try again.", ephemeral=True)
        try:
            if join:
                mode = active_queue_type
                player = await asyncio.to_thread(get_player, uid)
                import three_roles, role_prompts
                if player and mode != "mayram" and not three_roles.registered(player):
                    if player["primary_role"] == player["secondary_role"]:
                        return await i.followup.send("Use /changeroles to select three different roles.", ephemeral=True)
                    prompt = role_prompts.ThirdRole(signup_sync.app, uid, player)
                    return await i.followup.send(prompt.prompt(), view=prompt, ephemeral=True)
                if player:
                    player = await asyncio.to_thread(prepare_queue_player, uid, player, i.user)
                if mode != active_queue_type or not bot.is_ready() or i.message.id != queue_message_id or i.channel_id != queue_channel_id:
                    return await i.followup.send("Open the current queue to try again.", ephemeral=True)
                if not player:
                    return await i.followup.send("Complete /signup before joining.", ephemeral=True)
                already = uid in player_queue or uid in waitlist_queue
                place_queue_player(uid, player)
                if not already:
                    touch_queue_activity()
                # Repeat JOIN also reconciles a missing or stale public roster.
                if not await update_queue_message():
                    text = "Signup sync pending. Check the current panel or press JOIN again. The bot will retry."
                elif uid in player_queue:
                    text = "You’re registered."
                elif uid in waitlist_queue:
                    text = "You’re on the waitlist."
                else:
                    text = "Your position changed. Check the current signup and eligibility before retrying."
            elif uid in player_queue or uid in waitlist_queue:
                await website_leave_queue(uid)
                text = "You left the queue."
            else:
                text = "You’re not in this queue."
        except (discord.HTTPException, psycopg.Error, OSError) as exc:
            logging.warning("Queue change incomplete (%s)", type(exc).__name__)
            text = "Check your position on the current signup before retrying. Staff can refresh the panel."
        except web.HTTPException as exc:
            text = exc.text
        except ValueError as exc:
            text = str(exc)
        await i.followup.send(text, ephemeral=True, allowed_mentions=pcl_ui.NONE)

    @discord.ui.button(label="JOIN", style=discord.ButtonStyle.success, custom_id="pcl:queue:join", row=0)
    async def join(self, i, button):
        await self.change(i, True)

    @discord.ui.button(label="LEAVE", style=discord.ButtonStyle.danger, custom_id="pcl:queue:leave", row=0)
    async def leave(self, i, button):
        await self.change(i, False)

    @discord.ui.button(label="Emergency Fill", custom_id="pcl:queue:volunteer", row=0)
    async def volunteer(self, i, button):
        import role_prompts
        await role_prompts.offer_fill(signup_sync.app, i)

    @discord.ui.button(label="Generate Teams", style=discord.ButtonStyle.success, custom_id="queue_generate_teams", row=1)
    async def generate_teams(self, interaction: discord.Interaction, button: discord.ui.Button):
        await run_command_from_button(interaction, "teams")

    @discord.ui.button(label="Clear", style=discord.ButtonStyle.danger, custom_id="queue_clear", row=1)
    async def clear_queue(self, interaction: discord.Interaction, button: discord.ui.Button):
        await run_clear_queue_from_button(interaction, "5v5")

    @discord.ui.button(label="Test", style=discord.ButtonStyle.secondary, custom_id="queue_test_fill", row=1)
    async def test_fill(self, interaction: discord.Interaction, button: discord.ui.Button):
        await run_test_fill_from_button(interaction, "5v5")


def captain_ratings(roster):
    ratings = {uid: player.get("rating") for uid, player in roster.items()
               if queue_test_mode and player.get("test_player")}
    player_ids = [uid for uid in roster if uid not in ratings]
    if player_ids:
        with connect() as conn:
            rows = conn.execute("SELECT discord_id, rating FROM players WHERE discord_id = ANY(%s)",
                                (player_ids,)).fetchall()
            ratings.update(rows)
    return ratings


def captain_eligibility_order(ratings):
    order = []
    for _, tied in itertools.groupby(sorted(ratings, key=ratings.get), key=ratings.get):
        group = list(tied)
        if len(group) > 1:
            random.shuffle(group)
        order.extend(group)
    return order


def captain_player_line(label, player):
    if player.get("third_role"):
        label += " " + " / ".join(role_emoji(player[k]) for k in ("primary_role", "secondary_role", "third_role"))
        return label
    return f"{label} {role_emoji(player.get('primary_role', 'Fill'))} / {role_emoji(player.get('secondary_role', 'Fill'))}"


@bot.listen("on_interaction")
async def draft_delivery_guard(i):
    # A superseded ID (including a pre-restart private editor) never reaches
    # a View callback. Normal callbacks acknowledge before their first lock.
    if not (i.data or {}).get("custom_id", "").startswith("pcl:draft:"):
        return
    await asyncio.sleep(1.5)
    if not i.response.is_done():
        try:
            await i.response.send_message(
                "That control expired. Reopen the current draft or Assign Roles. "
                "If it persists, ask staff to refresh draft controls.", ephemeral=True)
        except (discord.HTTPException, discord.InteractionResponded):
            logging.warning("Draft fallback acknowledgement unavailable")


class CaptainRoleView(pcl_ui.View):
    def __init__(self, draft, side):
        super().__init__(timeout=900)
        self.draft = draft
        self.side = side
        self.refresh_controls()

    def embed(self):
        draft, side = self.draft, self.side
        embed = discord.Embed(title=f"{'Blue' if side == 0 else 'Red'} Team - Assign Roles", color=QUEUE_THEMES['captains'][1])
        lines = []
        fixed = draft.fixed_roles(side)
        for role in ROLES:
            uid = draft.assignments[side].get(role)
            player = (captain_player_line(draft.draft_label(uid), draft.roster[uid])
                      if uid is not None else "Choose below")
            suffix = " · **Locked**" if role in fixed else ""
            lines.append(f"{role_display_name(role)} · {player}{suffix}")
        embed.description = "\n".join(lines)
        embed.set_footer(text="Locked roles have only one valid player. Confirm your team on the shared draft.")
        return embed

    def refresh_controls(self):
        self.clear_items()
        draft, side = self.draft, self.side
        fixed = draft.fixed_roles(side)
        for index,role in enumerate(ROLES):
            if role in fixed:
                continue
            select = discord.ui.Select(placeholder=f"Assign {role_display_name(role)}",
                                       options=[draft.draft_player_option(uid, show_preferences=True)
                                                for uid in draft.teams[side] if draft.can_assign(side, role, uid)], row=index)
            select.lane = role
            for option in select.options:
                option.default = draft.assignments[side].get(role) == int(option.value)
            async def assign(interaction, role=role):
                if interaction.user.id != draft.captains[side] and not (queue_test_mode and is_admin_member(interaction.user)):
                    await interaction.followup.send("Only this team's captain can assign its roles.",ephemeral=True)
                    return
                uid = int(interaction.data["values"][0])
                if uid not in draft.teams[side]:
                    await interaction.followup.send("Choose a player on your own team.",ephemeral=True)
                    return
                if not draft.can_assign(side, role, uid):
                    return await interaction.followup.send("That assignment cannot complete the lineup.", ephemeral=True)
                if draft.assignments[side].get(role) == uid:
                    return await interaction.followup.send("Already assigned. Reopen Assign Roles to refresh.", ephemeral=True)
                draft.assignments[side] = {r:p for r,p in draft.assignments[side].items() if p != uid}
                draft.assignments[side][role] = uid
                if draft.guaranteed():
                    import three_roles
                    if not three_roles.possible(draft.roster, draft.teams, draft.assignments):
                        # Keep the new assignment and release incompatible earlier choices.
                        draft.assignments[side] = {role: uid}
                draft.complete_forced(side)
                draft.confirmed[side] = False
                await draft.publish(interaction, "Captains: assign roles, then each confirm your team below.",
                                    private=self)
            draft.bind(self, select, assign)


class CaptainDraftView(pcl_ui.View):
    def __init__(self, channel):
        super().__init__(timeout=900)
        self.channel = channel
        self.roster = dict(player_queue)
        self._usernames = {}  # Presentation only. Never saved to the roster or draft checkpoint.
        self.captains = []
        self.teams = [[], []]
        self.solo_ranks = {}
        self.eligibility_order = []
        self.participation = None
        self.fallback_pair = False
        self.excused = set()
        self.invalid_ratings = []
        self.rating_lookup_failed = False
        self.started = False
        self.priority_captain = None
        self.first_pick_captain = None
        self.pick_history = []
        self.draft_context = None
        self.rank_labels = {}
        self.completed = False
        self.turn = 0
        self.assignments = [{},{}]
        self.confirmed = [False,False]
        self.order = []
        self.message = None
        self.mutex = asyncio.Lock()
        self.revision = 0
        self.draw = None
        self.saved = None
        self.auction = None
        self.auction_task = None
        self.format_vote = None
        self.vote_timer = None
        self.vote_refresh = None
        self.interrupted = False
        self.editors = {}
        self.role_controls = ()

    def guaranteed(self):
        return any("third_role" in p for p in self.roster.values())

    def can_assign(self, side, role, uid):
        import three_roles
        locks = [{}, {}]
        locks[side][role] = uid
        return not self.guaranteed() or three_roles.possible(self.roster, self.teams, locks)

    def fixed_roles(self, side):
        if not self.guaranteed() or len(self.teams[side]) != 5:
            return {}
        import draft_roles
        return draft_roles.unique(self, side, {})

    def complete_forced(self, side):
        if self.guaranteed() and len(self.teams[side]) == 5:
            import draft_roles
            self.assignments[side].update(draft_roles.unique(self, side, self.assignments[side]))

    def chart_attachment(self):
        if self.guaranteed() and self.started and self.turn < len(self.order):
            import draft_roles
            return draft_roles.attachment(self)

    def auction_current(self):
        return captain_draft is self and not queue_locked and set(player_queue) == set(self.roster)

    def open_auction(self):
        import captain_auction as auction
        if self.captains and not queue_test_mode and auction.bidding_enabled():
            self.fallback_pair = False  # Auction pairings replace the provisional draw.
            self.auction = auction.begin()

    def schedule_auction(self):
        if self.auction and not self.auction["closed"]:
            import captain_auction as auction
            self.auction_task = asyncio.create_task(auction.close_at_deadline(self))

    async def checkpoint(self):
        from draft_recovery import checkpoint
        if captain_draft is not self or queue_locked or not self.message:
            return
        self.saved = checkpoint(self, queue_message_id, queue_test_mode)
        try:
            await flush_queue_snapshot()
        except (psycopg.Error, OSError):
            # The periodic writer will retry the committed view.
            logging.warning("Draft checkpoint deferred", exc_info=True)

    def bind(self, owner, control, action):
        async def dispatch(interaction):
            # A deferred component update still targets the clicked message.
            side = self.role_controls.index(control) if control in self.role_controls else None
            seen = dict(self.assignments[side]) if side is not None else None
            try:
                await interaction.response.defer()
            except discord.HTTPException as exc:
                await queue_control_error(interaction, exc)
                return
            async with self.mutex:
                if not await self.valid(interaction):
                    return
                if (owner.is_finished() or control not in owner.children
                        or (owner is not self and self.editors.get(owner.side, owner) is not owner)
                        or (owner is self and self.message and interaction.message.id != self.message.id)):
                    text = ("This pick menu is outdated. Use the current draft menu."
                            if owner is self and isinstance(control, discord.ui.Select) else "That control changed. Use the latest draft menu.")
                    return await interaction.followup.send(text, ephemeral=True)
                if seen is not None and seen != self.assignments[side]:
                    return await interaction.followup.send(
                        "Roles changed while confirming. Review the current lineup and confirm again.", ephemeral=True)
                await self.run_action(action, interaction)

        control.custom_id = "pcl:draft:" + control.custom_id
        control.callback = dispatch
        owner.add_item(control)

    async def run_action(self, action, interaction):
        """Shared rollback boundary for actions serialized by self.mutex."""
        revision = self.revision
        fields = ("captains", "teams", "excused", "assignments", "confirmed", "order", "turn",
                  "priority_captain", "first_pick_captain", "started", "invalid_ratings",
                  "rating_lookup_failed", "eligibility_order", "participation", "fallback_pair", "auction",
                  "format_vote")
        previous = {key: copy.deepcopy(getattr(self, key)) for key in fields}
        previous["roster"] = self.roster.copy()
        try:
            previous.update(pick_history=copy.deepcopy(self.pick_history),
                            draft_context=copy.deepcopy(self.draft_context))
            return await action(interaction)
        except (Exception, asyncio.CancelledError) as exc:
            if self.revision != revision:
                # Public state is already authoritative even if the private edit failed.
                text = "Role saved. Reopen Assign Roles for an updated menu."
            elif not self.completed and not queue_locked:
                self.__dict__.update(previous)
                self.sync_role_controls()
                self.register_again()
                text = "Draft update failed. Retry on the current draft or ask staff to check the channel."
            else:
                self.completed = True
                self.stop()
                text = "Match setup advanced. Ask staff to check the teams post before continuing."
            if isinstance(exc, asyncio.CancelledError):
                raise
            logging.warning("Draft %s failed (%s)", action.__name__, type(exc).__name__)
            if interaction is None:
                raise
            await interaction.followup.send(text, ephemeral=True)

    async def confirm_lineup(self, side, interaction):
        self.confirmed[side] = True
        complete = all(self.confirmed)
        if complete:
            ctx = SimpleNamespace(send=self.channel.send, channel=self.channel, guild=self.channel.guild)
            async with team_generation_lock:
                if not self.auction_current() or self.is_finished() or self.completed:
                    self.confirmed[side] = False
                    return
                if await generate_teams(ctx, drafted=self) is False:
                    self.confirmed[side] = False
                    if interaction is None:
                        return False
                    await interaction.followup.send("Resolve the match setup issue, then confirm again.", ephemeral=True)
                    return
            self.completed = True
            edit = interaction.edit_original_response if interaction else self.message.edit
            await edit(**pcl_ui.card(
                split=True, content="Both captains confirmed. Match created.",
                embed=await self.embed(), edit=True))
            self.stop()
        else:
            await self.publish(interaction, "Waiting for the other captain to confirm.")
        return True

    async def repair(self, resume):
        """Caller holds only the draft mutex. Never redraw captains or replay picks."""
        if (not self.auction_current() or self.completed or self.is_finished() or not self.saved
                or self.saved["panel"] != queue_message_id or self.saved["expires"] <= time.time()):
            return False
        try:
            message = await self.channel.fetch_message(self.saved["message"])
            if message.author.id != bot.user.id:
                return False
        except discord.NotFound as exc:
            if not resume or exc.code != 10008:
                return False
            message = None
        if not self.children:
            self.refresh_controls()
        embed = await self.embed()
        remaining = self.saved["expires"] - time.time()
        if remaining <= 0 or not self.auction_current() or self.is_finished():
            return False
        self.timeout = remaining
        payload = pcl_ui.card(embed, self, split=True, edit=message is not None,
                              content="Continue the current draft. Reopen Assign Roles if needed.",
                              allowed_mentions=discord.AllowedMentions.none())
        if message is None:
            self.message = await self.channel.send(**payload)
            self.saved = dict(self.saved, message=self.message.id)
            await flush_queue_snapshot()
        else:
            self.message = message
            try:
                await message.edit(**payload)
            except discord.HTTPException:
                self.register_again()
                raise
        self.interrupted = False
        if not self.auction_task or self.auction_task.done():
            self.schedule_auction()
        return True

    def register_again(self):
        # Restore message tracking removed by discord.py before a failed HTTP edit.
        if self.message and self.auction_current() and not self.is_finished():
            bot._connection.store_view(self, self.message.id)

    def sync_role_controls(self):
        for side, button in enumerate(self.role_controls):
            button.disabled = self.confirmed[side] or len(self.assignments[side]) != 5
            button.label = ("Blue", "Red")[side] + (": Confirmed" if self.confirmed[side] else ": Confirm Team")

    async def publish(self, interaction, content, *, private=None, public=False):
        embed = await self.embed()
        if captain_draft is not self or self.is_finished() or queue_locked or set(player_queue) != set(self.roster):
            raise RuntimeError("Draft superseded")
        from contextlib import nullcontext
        # Both captains and all five private selects share one role phase.
        # Replace callback identities only when the available actions change.
        stable = self.role_controls and all(b in self.children for b in self.role_controls)
        with nullcontext() if stable else self.replacing_controls():
            if stable:
                self.sync_role_controls()
            else:
                self.refresh_controls()
            mentions = (discord.AllowedMentions.none() if self.format_vote else
                        discord.AllowedMentions(users=True, roles=False, everyone=False))
            payload = pcl_ui.card(split=True, content=content, embed=embed, view=self, edit=True,
                                  allowed_mentions=mentions)
            if interaction is not None and private is None and not public:
                await interaction.edit_original_response(**payload)
            else:
                await self.message.edit(**payload)
        self.revision += 1
        self.timeout = 900
        await self.checkpoint()
        if private is not None:
            # The public assignment is committed. A private refresh failure
            # must never roll it back or let a stale menu change it silently.
            try:
                for select in private.children:
                    role = select.lane
                    for option in select.options:
                        option.default = self.assignments[private.side].get(role) == int(option.value)
                await interaction.edit_original_response(**pcl_ui.card(private.embed(), private, edit=True))
            except Exception:
                private.stop()
                raise

    async def load_solo_ranks(self):
        try:
            from draft_ranks import draft_snapshot
            members = tuple(uid for uid, p in self.roster.items() if not p.get("test_player"))
            urls = await asyncio.to_thread(approved_profile_urls, members)
            self.solo_ranks = await draft_snapshot(urls)
        except Exception:
            # Optional display data must never prevent a draft from starting.
            logging.warning("Captains Draft Solo/Duo lookup unavailable")

    async def load_ratings(self):
        try:
            ratings = await asyncio.to_thread(captain_ratings, dict(self.roster))
            self.participation = (None if queue_test_mode else
                                  await asyncio.to_thread(captain_participation, tuple(self.roster)))
        except psycopg.Error:
            logging.exception("Could not retrieve Captains Draft ratings or participation")
            self.rating_lookup_failed = True
            return
        self.rating_lookup_failed = False
        # The stored overall rating is a nonnegative PostgreSQL INTEGER.
        self.invalid_ratings = [uid for uid in self.roster
                                if type(ratings.get(uid)) is not int or not 0 <= ratings[uid] < 2**31]
        if self.invalid_ratings:
            return
        self.eligibility_order = captain_eligibility_order(ratings)
        for uid, rating in ratings.items():
            self.roster[uid] = dict(self.roster[uid], rating=rating)

        self.draw_captains(*self.draw_options())

    def draw_options(self):
        from captain_auction import draw_options
        return draw_options(self.roster, self.eligibility_order, self.participation,
                            self.excused.union(self.captains))

    def available_pairs(self):
        return self.draw_options()[0]

    choose_pair = staticmethod(random.choice)

    def draw_captains(self, pairs, fallback=False):
        self.fallback_pair = fallback
        if pairs:
            self.captains = list(self.choose_pair(pairs))
            self.teams = [[uid] for uid in self.captains]

    def no_pair(self):
        return bool(self.eligibility_order and not self.captains and
                    not self.invalid_ratings and not self.rating_lookup_failed)

    def sync_ratings(self):
        if (self.captains or self.no_pair()) and captain_draft is self and set(player_queue) == set(self.roster):
            for uid, player in self.roster.items():
                player_queue[uid] = dict(player_queue[uid], rating=player["rating"])

    def next_captain(self):
        return next((uid for uid in self.eligibility_order if uid not in self.captains and uid not in self.excused), None)

    def account_name(self, uid):
        """Plain text for selects and the captain-only web room. Never use a saved nickname."""
        player = self.roster[uid]
        if player.get("test_player"):
            return " ".join(player["name"].split()) or "Player"
        name = getattr(self.channel.guild.get_member(uid), "name", None)
        if (not isinstance(name, str) or not name.strip()) and hasattr(bot, "get_user"):
            name = getattr(bot.get_user(uid), "name", None)
        if isinstance(name, str) and name.strip():
            self._usernames[uid] = name.strip()
        return self._usernames.get(uid)

    async def resolve_missing_names(self):
        # One bounded lookup per cache miss on start/resume. Rendering and polling never do I/O.
        guild = self.channel.guild
        if not hasattr(guild, "fetch_member"):
            return

        async def resolve(uid):
            try:
                member = await guild.fetch_member(uid)
                name = getattr(member, "name", None)
                if getattr(member, "id", None) == uid and isinstance(name, str) and name.strip():
                    self._usernames[uid] = name.strip()
            except (discord.DiscordException, OSError):
                pass

        missing = [uid for uid in self.roster if not self.account_name(uid)]
        if missing:
            try:
                await asyncio.wait_for(asyncio.gather(*(resolve(uid) for uid in missing)), timeout=2)
            except asyncio.TimeoutError:
                pass

    def draft_name(self, uid):
        # Same ordering as the web room, without revealing Discord IDs.
        return self.account_name(uid) or f"Player {sorted(self.roster).index(uid) + 1:02}"

    def draft_label(self, uid):
        if self.started:
            return self.draft_embed_name(self.draft_name(uid))
        player = self.roster[uid]
        return player["name"] if player.get("test_player") else f"<@{uid}>"

    def setup_content(self):
        if self.auction and not self.auction["closed"]:
            return "Live captain bidding"
        if self.no_pair():
            return ("Captains Draft paused. No standard pair qualified and ranks #9 and #10 "
                    "cannot draft two complete teams.")
        if not self.captains:
            return "Captains Draft paused. Staff can retry once ratings and game history are available."
        return " ".join(self.draft_label(uid) for uid in self.captains)

    def remaining_players(self):
        drafted = set(self.teams[0] + self.teams[1])
        return [uid for uid in self.roster if uid not in drafted]

    def available_player_display(self, uid):
        player = self.roster[uid]
        guild = self.channel.guild
        if self.started:
            name = self.draft_name(uid)
        else:
            member = None if player.get("test_player") else guild.get_member(uid)
            name = " ".join((member.display_name if member else player["name"]).split()) or "Player"
        rank = rating_select_rank_label(player["rating"])
        configured_emoji = rank_emoji(rank)
        # Application emojis are not in the guild emoji cache.
        if configured_emoji.startswith("<:pcl_rank_"):
            return name, rank, option_emoji(configured_emoji)
        emoji = bot.get_emoji(option_emoji(configured_emoji).id) if configured_emoji else None
        if emoji and (not emoji.is_usable() or (
            emoji.guild_id != guild.id and not self.channel.permissions_for(guild.me).external_emojis
        )):
            emoji = None
        return name, rank, emoji

    def draft_player_option(self, uid, *, show_preferences=False):
        name, rank, emoji = self.available_player_display(uid)
        description = rank
        if show_preferences:
            player = self.roster[uid]
            primary = role_display_name(player.get("primary_role", "Fill"))
            secondary = role_display_name(player.get("secondary_role", "Fill"))
            if self.guaranteed():
                third = role_display_name(player["third_role"])
                description += f" · {primary} / {secondary} / {third}"
                if player.get("emergency_fill"):
                    description += " · Volunteer"
                return discord.SelectOption(label=name[:100], value=str(uid), description=description[:100], emoji=emoji)
            avoided = role_display_name(player.get("avoided_role") or "None")
            description += f" • Primary: {primary} | Secondary: {secondary} | Avoid: {avoided}"
        return discord.SelectOption(label=name[:100], value=str(uid), description=description[:100], emoji=emoji)

    def pick_prompt(self, *, notify=True):
        side = self.order[self.turn]
        captain = self.captains[side]
        team = ("Blue", "Red")[side]
        turn_text = "you pick again" if self.turn and self.order[self.turn - 1] == side else "your pick"
        if notify and not self.roster[captain].get("test_player"):
            # Discord controls the ping text. Keep it separate from the account name on the board.
            return f"-# <@{captain}>, {turn_text}. {team} Team | Pick {self.turn + 1}/{len(self.order)}."
        return f"{self.draft_label(captain)}, {turn_text}. {team} Team | Pick {self.turn + 1}/{len(self.order)}."

    def refresh_controls(self):
        self.clear_items()
        if self.format_vote:
            import draft_vote
            return draft_vote.controls(self)
        if self.auction and not self.auction["closed"]:
            import captain_auction as auction
            return auction.controls(self)
        if self.started and self.guaranteed():
            import os
            origin = os.getenv("WEBSITE_PUBLIC_URL", "").rstrip("/")
            if origin.startswith("https://"):
                self.add_item(discord.ui.Button(label="Open Draft Room", url=origin + "/draft", row=2))
        remaining = self.remaining_players()
        if self.started and self.turn == len(self.order) and not remaining:
            self.role_controls = []
            for side in (0,1):
                self.complete_forced(side)
                button = discord.ui.Button(label=f"{'Blue' if side == 0 else 'Red'} Captain: Assign Roles",style=discord.ButtonStyle.primary if side == 0 else discord.ButtonStyle.danger,row=0)
                if len(self.fixed_roles(side)) == 5:
                    button.disabled = True
                    button.label = ("Blue", "Red")[side] + ": All roles locked"
                async def open_roles(interaction, side=side):
                    if interaction.user.id != self.captains[side] and not (queue_test_mode and is_admin_member(interaction.user)):
                        await interaction.followup.send("Only this team's captain can open its role menu.",ephemeral=True); return
                    view = CaptainRoleView(self,side)
                    await interaction.followup.send(ephemeral=True, **pcl_ui.card(embed=view.embed(),
                        view=view))
                    self.editors[side] = view
                self.bind(self, button, open_roles)
                confirm = discord.ui.Button(label=f"{'Blue' if side == 0 else 'Red'}: {'Confirmed' if self.confirmed[side] else 'Confirm Team'}",style=discord.ButtonStyle.success,row=1,disabled=self.confirmed[side] or len(self.assignments[side]) != 5)
                async def confirm_team(interaction, side=side):
                    if interaction.user.id != self.captains[side] and not (queue_test_mode and is_admin_member(interaction.user)):
                        await interaction.followup.send("Only this team's captain can confirm it.",ephemeral=True); return
                    if self.confirmed[side]:
                        return await interaction.followup.send("Your team is already confirmed.", ephemeral=True)
                    if len(self.assignments[side]) != 5 or set(self.assignments[side].values()) != set(self.teams[side]):
                        await interaction.followup.send("Assign all five players to different roles first.",ephemeral=True); return
                    await self.confirm_lineup(side, interaction)
                self.bind(self, confirm, confirm_team)
                self.role_controls.append(confirm)
        elif not self.started and self.priority_captain is not None:
            self.add_priority_controls()
        elif not self.started:
            self.add_setup_controls()
        elif remaining and self.turn < len(self.order):
            if self.guaranteed():
                import draft_roles
                return draft_roles.controls(self, lambda member: queue_test_mode and is_admin_member(member))
            turn = self.turn
            options = [self.draft_player_option(uid) for uid in remaining]
            labels = [option.label for option in options]
            for option in options:
                if labels.count(option.label) > 1:
                    option.description += f" • ID {option.value}"
            select = discord.ui.Select(placeholder="Draft a player", options=options)
            async def pick(interaction):
                if turn != self.turn:
                    await interaction.followup.send("This pick menu is outdated. Use the current draft menu.",ephemeral=True); return
                side = self.order[self.turn]
                if interaction.user.id != self.captains[side] and not (queue_test_mode and is_admin_member(interaction.user)):
                    await interaction.followup.send("It is the other captain's turn.",ephemeral=True); return
                uid = int(interaction.data["values"][0])
                if uid not in self.remaining_players():
                    await interaction.followup.send("That player has already been picked.",ephemeral=True); return
                if len(self.teams[side]) >= 5:
                    await interaction.followup.send("This team already has five players.", ephemeral=True)
                    return
                import draft_record
                draft_record.note_pick(self, [(self.turn, side, uid)], "discord")
                self.teams[side].append(uid)
                self.turn += 1
                content = ("Teams drafted. Captains: assign your players to roles below."
                           if self.turn == len(self.order) else self.pick_prompt())
                await self.publish(interaction, content)
            self.bind(self, select, pick)

    def add_setup_controls(self):
        if not self.captains:
            retry = discord.ui.Button(label="Recheck eligibility", emoji="🔄", style=discord.ButtonStyle.primary)

            async def retry_ratings(interaction):
                if not is_admin_member(interaction.user):
                    await interaction.followup.send("Only staff can recheck eligibility.", ephemeral=True)
                    return
                await self.load_ratings()
                if self.captains:
                    await self.load_solo_ranks()
                self.open_auction()
                await self.publish(interaction, self.setup_content())
                self.schedule_auction()
                self.sync_ratings()

            self.bind(self, retry, retry_ratings)
            return

        if not self.auction:
            redraw = discord.ui.Button(label="Excuse pair", style=discord.ButtonStyle.secondary,
                                       disabled=not self.available_pairs())

            async def redraw_pair(interaction):
                if not is_admin_member(interaction.user):
                    return await interaction.followup.send("Only staff can excuse captains.", ephemeral=True)
                pairs, fallback = self.draw_options()
                if not pairs:
                    return await interaction.followup.send("No other eligible pairs remain.", ephemeral=True)
                self.excused.update(self.captains)
                self.draw_captains(pairs, fallback)
                await self.publish(interaction, self.setup_content())

            self.bind(self, redraw, redraw_pair)
        else:
            # Auction winners and their opponents can be excused individually.
            for side in (0, 1):
                button = discord.ui.Button(label=f"Excuse Captain {side + 1}", style=discord.ButtonStyle.secondary,
                                           disabled=self.next_captain() is None)

                async def excuse(interaction, side=side):
                    if not is_admin_member(interaction.user):
                        await interaction.followup.send("Only staff can excuse captains.", ephemeral=True)
                        return
                    replacement = self.next_captain()
                    if replacement is None:
                        await interaction.followup.send("No eligible replacements remain.", ephemeral=True)
                        return
                    self.excused.add(self.captains[side])
                    self.captains[side] = replacement
                    self.teams[side] = [replacement]
                    if self.auction and self.auction["bids"]:
                        import captain_auction as auction
                        auction.pair(self)
                    await self.publish(interaction, self.setup_content())

                self.bind(self, button, excuse)

        start = discord.ui.Button(label="Start Draft", style=discord.ButtonStyle.success)

        async def begin(interaction):
            if interaction.user.id not in self.captains and not is_admin_member(interaction.user):
                await interaction.followup.send("A captain or staff member must start the draft.", ephemeral=True)
                return
            # A failed Discord edit must not grant a second draw on retry.
            if self.draw is None or self.draw[0] != tuple(self.captains):
                self.draw = (tuple(self.captains), random.choice(self.captains))
            self.priority_captain = self.draw[1]
            if self.guaranteed() and not queue_test_mode:
                import draft_vote
                # Save the ordinary priority draw, never an in-flight vote. If
                # interrupted, recovery resumes Captains without a second draw.
                self.format_vote = await draft_vote.prepare(
                    self, player_queue, queue_message_id, globals().get("game_number", 1))
                if self.format_vote and self.vote_current():
                    await self.publish(interaction, None)
                    self.vote_timer = asyncio.create_task(draft_vote.expire(self))
                    return
                self.format_vote = None
            await self.publish(interaction, f'{self.draft_label(self.priority_captain)}, you won the draw. Choose first pick or a side.')

        self.bind(self, start, begin)

    @property
    def primary_row(self):
        # Put the player decision above both lineups. Admin overrides stay below.
        return self.format_vote is not None

    def vote_current(self):
        return (self.format_vote is not None and self.auction_current() and not queue_test_mode
                and active_queue_type == "captains" and not self.interrupted
                and self.format_vote.matches(self, player_queue, queue_message_id,
                                             globals().get("game_number", 1)))

    async def confirm_open_queue(self, interaction, *, override=False):
        import draft_vote
        from types import SimpleNamespace
        vote = self.format_vote
        async with team_generation_lock:
            if (not self.auction_current() or self.is_finished() or self.completed
                    or vote is None or self.format_vote is not vote):
                return
            if override:
                if not draft_vote.is_vote_admin(interaction.user, self.channel.guild):
                    return await interaction.followup.send("Only admins can override this vote.", ephemeral=True)
                if vote.passed:
                    return
            elif interaction.user.id not in vote.captains and not is_admin_member(interaction.user):
                return await interaction.followup.send("Either captain or staff must confirm.", ephemeral=True)
            if not self.vote_current() or draft_vote.time() >= vote.deadline:
                return await draft_vote.advance(self, interaction)
            if not override and (not vote.passed or vote.yes < draft_vote.NEEDED):
                return
            ctx = SimpleNamespace(send=self.channel.send, channel=self.channel, guild=self.channel.guild)
            if override:
                ctx.vote_admin = interaction.user
            vote.confirming = True
            try:
                await generate_teams(ctx, open_vote=self)
            finally:
                vote.confirming = False
        if not self.completed:
            if self.auction_current():
                return await draft_vote.resume(self, interaction, "Open Queue setup failed.")
            return
        decision = "An admin switched this game" if override else vote.tally
        await interaction.edit_original_response(**pcl_ui.card(
            content=f"**Open Queue confirmed · Game #{vote.game}**\n{decision} · "
                    f"{vote.offer.open_gap:,} MMR gap. See the teams post.", edit=True))

    def stop(self):
        if self.vote_refresh and not self.vote_refresh.done():
            self.vote_refresh.cancel()
        if self.vote_timer and not self.vote_timer.done():
            self.vote_timer.cancel()
        super().stop()

    def add_priority_controls(self):
        choosing_priority = self.first_pick_captain is None
        other_captain = next(uid for uid in self.captains if uid != self.priority_captain)
        chooser = self.priority_captain if choosing_priority else other_captain
        choices = [("Blue Side", 0), ("Red Side", 1)]
        if choosing_priority:
            choices.insert(0, ("First Pick", None))

        for label, side in choices:
            button = discord.ui.Button(label=label, style=discord.ButtonStyle.primary)

            async def choose(interaction, side=side):
                if self.started or choosing_priority != (self.first_pick_captain is None):
                    await interaction.followup.send("This decision has already been made.", ephemeral=True)
                    return
                if interaction.user.id != chooser and not (queue_test_mode and is_admin_member(interaction.user)):
                    await interaction.followup.send("Only the captain named above can make this decision.", ephemeral=True)
                    return
                if side is None:
                    self.first_pick_captain = chooser
                    content = f"{self.draft_label(other_captain)}, choose Blue Side or Red Side."
                else:
                    opponent = other_captain if choosing_priority else self.priority_captain
                    self.first_pick_captain = opponent
                    self.captains = [chooser, opponent] if side == 0 else [opponent, chooser]
                    self.teams = [[uid] for uid in self.captains]
                    first_side = self.captains.index(self.first_pick_captain)
                    other_side = 1 - first_side
                    self.order = [first_side, other_side, other_side, first_side,
                                  first_side, other_side, other_side, first_side]
                    self.started = True
                    await self.resolve_missing_names()
                    import draft_record
                    # Confirm rank approvals again after bidding and before the first pick.
                    self.rank_labels = {}
                    if self.solo_ranks:
                        try:
                            members = tuple(u for u, p in self.roster.items() if not p.get("test_player"))
                            profiles = await asyncio.to_thread(approved_profile_urls, members)
                            self.rank_labels = {u: self.solo_ranks[url] for u, url in profiles.items()
                                                if url in self.solo_ranks}
                        except Exception:
                            logging.warning("Optional draft rank confirmation unavailable")
                    self.draft_context = draft_record.at_start(self, choosing_priority)
                    if not queue_test_mode:
                        try:
                            self.draft_context["captain_form"] = await asyncio.wait_for(
                                asyncio.to_thread(draft_record.captain_form, connect, tuple(self.captains)), 1)
                        except Exception:
                            logging.warning("Prior captain standings unavailable. Continuing without them.")
                    content = self.pick_prompt()
                await self.publish(interaction, content)

            self.bind(self, button, choose)

    async def valid(self, interaction):
        if captain_draft is not self or self.is_finished() or self.completed or set(player_queue) != set(self.roster) or queue_locked:
            await interaction.followup.send("This draft is no longer active. The queue changed.",ephemeral=True)
            return False
        return True

    async def embed(self):
        if self.format_vote:
            import draft_vote
            return draft_vote.panel(self, role_emoji)
        if self.auction and not self.auction["closed"]:
            import captain_auction as auction
            return auction.panel(self)
        if not self.captains:
            description = ("The rating or game history lookup failed. Staff can retry." if self.rating_lookup_failed else
                           "Staff must correct these missing or invalid overall PCL ratings, then select **Recheck eligibility**.")
            embed = discord.Embed(title=f"⚠️ Captains Draft Paused • Game #{globals().get('game_number', 1)}", description=description, color=COLOR_WARNING)
            if self.no_pair():
                embed.description = (self.setup_content() + " Staff can retry after records change "
                                     "or reopen the queue for a different roster.")
            if self.invalid_ratings:
                embed.add_field(name="Affected Players", value="\n".join(self.draft_label(uid) for uid in self.invalid_ratings))
            return embed
        # Re-read the approved associations on each public refresh so a
        # removed or replaced approval never survives in a draft snapshot.
        try:
            profiles = await asyncio.to_thread(approved_profile_urls, tuple(uid for uid, p in self.roster.items() if not p.get("test_player")))
        except (psycopg.Error, RuntimeError):
            logging.warning("Could not load approved Captains Draft OP.GG links", exc_info=True)
            profiles = {}
        embed = self.render_draft_embed(profiles)
        if len(embed) > 6000:
            embed = self.render_draft_embed(profiles, compact=True)
            # During picks this is only a layout model. Components V2 moves long
            # OP.GG URLs to buttons to fit the actual 4,000-character payload.
            if not self.started and len(embed) > 6000:
                embed = self.render_draft_embed({}, compact=True)
        return embed

    def draft_player_line(self, uid, profiles, *, side=None, compact=False):
        name, rank, _ = self.available_player_display(uid)
        bold = "**" if uid in self.captains else ""
        url = profiles.get(uid)
        solo = self.solo_ranks.get(url, "N/A")
        link = f"[{solo}]({url})" if url else "N/A"
        suffix = f" — {rank} - {link}"
        if not compact or side is None:
            player = self.roster[uid]
            # Keep preferences visible even when long profile links force compact rows.
            display = role_display_name if compact else role_emoji
            suffix += f" ({display(player.get('primary_role', 'Fill'))} / {display(player.get('secondary_role', 'Fill'))})"
            if player.get("third_role"):
                suffix = suffix[:-1] + f" / {display(player['third_role'])})"
                if player.get("emergency_fill"):
                    suffix += " · Fill"
        if side is not None:
            assigned = next((r for r, player_id in self.assignments[side].items() if player_id == uid), None)
            if assigned:
                if assigned in self.fixed_roles(side):
                    suffix += f" — **Locked {role_display_name(assigned)}**"
                else:
                    suffix += f" - {role_display_name(assigned)}"
            elif self.started and self.turn < len(self.order) and self.guaranteed():
                import draft_roles
                locked = draft_roles.locked_lane(self, side, uid)
                if locked:
                    suffix += f" — **Locked {role_display_name(locked)}**"
        # Budget each row in the compact layout to fit ten maximum-length links.
        limit = max(2, min(96, 550 - 2 * len(bold) - len(suffix))) if compact else 96
        if limit < 64 and self.started and len(name) <= 32:
            # Two real handles may differ only at the last character.
            limit = 64  # Include Markdown escapes.
        return f"{bold}{self.draft_embed_name(name, limit)}{bold}{suffix}"

    @staticmethod
    def draft_embed_name(name, limit=64):
        name = discord.utils.escape_markdown(discord.utils.escape_mentions(" ".join(name.split())))
        return name if len(name) <= limit else name[:limit - 1].rstrip("\\") + "…"

    @staticmethod
    def add_draft_roster(embed, title, lines, *, inline=False):
        field = ""
        for line in lines:
            if field and len(field) + 1 + len(line) > 1024:
                embed.add_field(name=title, value=field, inline=False)
                title, field, inline = "\u200b", "", False
            field = f"{field}\n{line}" if field else line
        if field:
            embed.add_field(name=title, value=field, inline=inline)

    def render_draft_embed(self, profiles, *, compact=False):
        if self.priority_captain is None:
            description = ("Random pair from ranks 1/2, 3/4, 5/6, 7/8 or 9/10 within 400 PCL. "
                           "A separate draw decides who chooses first pick or map side.")
            if self.fallback_pair:
                description = ("**Fallback draw** · No pair qualified, so lobby ranks #9 and #10 are captains. "
                               "A separate draw decides who chooses first pick or map side.")
            elif self.participation is not None and not self.auction:
                from captain_eligibility import pool
                _, waived = pool(self.participation, self.excused)
                description += ("\n**Eligibility** · 15 lifetime games. Recent activity waived for this draw."
                                if waived else "\n**Eligibility** · 15 lifetime games, including 5 in the last 30 days.")
            if self.auction:
                description = "Captain auction complete. First pick or side is drawn separately."
            if self.auction and self.auction["bids"]:
                uid, amount = self.auction["bids"][-1]
                if uid in self.excused:
                    description = "Winning bid released. " + description
                else:
                    from captain_auction import required_opponent
                    gap = abs(self.roster[uid]["rating"] - self.roster[self.captains[1]]["rating"])
                    fixed = required_opponent(self.eligibility_order, uid) == self.captains[1]
                    matchup = "Paired by lobby rank" if fixed else "Closest eligible opponent"
                    description = (f"<@{uid}> won for **{amount} coins**. {matchup} "
                                   f"• {gap} PCL rating difference. Staff may excuse either captain "
                                   "before the independent first pick or side draw.")
                    if fixed:
                        description += " Excusing the opponent releases the bid and replaces both captains."
        else:
            winner = self.priority_captain
            winner_name = self.draft_embed_name(self.roster[winner]["name"], 24 if compact else 64)
            description = (f"Draw winner: {self.draft_label(winner)}." if self.started else
                           f"Draw winner: {winner_name} ({self.draft_label(winner)}).")
            if self.started and self.guaranteed():
                if self.turn < len(self.order):
                    import draft_roles
                    upcoming = draft_roles.next_team(self)
                    side = self.order[self.turn]
                    team = ("Blue", "Red")[side]
                    captain = self.draft_label(self.captains[side])
                    description = f"**{captain} picks for {team}** · Pick {self.turn + 1}/{len(self.order)}"
                    if upcoming:
                        description += f" · {upcoming} next"
                else:
                    description = "Both captains must confirm their lineups."
            elif self.started:
                order = " → ".join(("Blue", "Red")[side] for side in self.order)
                description += f"\n**Pick order:** {order}"
                if self.turn < len(self.order):
                    description += f"\n{self.pick_prompt(notify=False)}"
            elif self.first_pick_captain is None:
                description += f"\n{winner_name} must choose first pick or a side."
            else:
                chooser = next(uid for uid in self.captains if uid != winner)
                description += f"\n{self.draft_embed_name(self.roster[chooser]['name'])} must choose Blue Side or Red Side."
        embed = discord.Embed(title=f"Captains Draft • Game #{globals().get('game_number', 1)}",description=description,color=QUEUE_THEMES["captains"][1])
        for side, captain in enumerate(self.captains):
            if not self.started:
                name = self.draft_embed_name(self.roster[captain]['name'])
                embed.add_field(name=f"Captain {side + 1} — {name}",
                                value=self.draft_player_line(captain, profiles, side=side))
                continue
            label = ("Blue", "Red")[side]
            if self.guaranteed():
                title = f"{label} Team · {len(self.teams[side])}/5"
            else:
                title = f"{label} Team" + ("" if compact else f" — {self.draft_label(captain)}")
            if self.confirmed[side]:
                title += " - Confirmed"
            elif self.turn == len(self.order) and len(self.teams[side]) == 5:
                missing = [role for role in ROLES if role not in self.assignments[side]]
                title += " • Missing " + ", ".join(missing) if missing else " • Ready to confirm"
            self.add_draft_roster(embed, title, (
                self.draft_player_line(uid, profiles, side=side, compact=compact) for uid in self.teams[side]
            ), inline=True)
        if self.started and self.turn < len(self.order):
            remaining = self.remaining_players()
            self.add_draft_roster(embed, f"Available Players ({len(remaining)} Remaining)", (
                self.draft_player_line(uid, profiles, compact=compact) for uid in remaining
            ))
        if self.priority_captain is None and not self.auction:
            alternatives, fallback_next = self.draw_options()
            gap = abs(self.roster[self.captains[0]]["rating"] - self.roster[self.captains[1]]["rating"])
            ranks = sorted(10 - self.eligibility_order.index(uid) for uid in self.captains)
            embed.add_field(name=f"Lobby ranks #{ranks[0]} and #{ranks[1]} · {gap} PCL gap", inline=False,
                            value=("Staff can excuse this pair to draw another. Both players stay in the draft."
                                   if alternatives and not fallback_next else
                                   "Excusing this pair selects ranks #9 and #10 as fallback captains."
                                   if fallback_next else "No other eligible pairs remain."))
        elif self.priority_captain is None:
            replacement = self.next_captain()
            embed.add_field(name="Next Eligible Captain", inline=False, value=(
                self.draft_player_line(replacement, profiles) if replacement is not None else
                "No eligible replacements remain."
            ))
        if self.started and self.turn < len(self.order) and self.guaranteed():
            import draft_roles
            embed.add_field(name="Available by role", value=draft_roles.chart(self), inline=False)
        footer = "Both captains must confirm before the match starts."
        if self.started and self.guaranteed():
            if not compact and self.turn < len(self.order):
                embed.set_footer(text="PCL rank · Solo/Duo rank · Roles in preference order")
            return embed
        embed.set_footer(text=footer if compact else f"PCL rank • Solo/Duo (OP.GG) • Primary / secondary / third • Assigned role. {footer}")
        return embed

    async def on_timeout(self):
        global captain_draft
        async with self.mutex:
            if captain_draft is self and not self.completed:
                captain_draft = None
                await clear_5v5_queue_state("Captains draft timed out.")
                await delete_queue_message()
                await update_queue_message()
                if self.message:
                    await self.message.edit(**pcl_ui.card(split=True, allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False), content='Draft timed out. Queue canceled.',
                        edit=True))
                await ensure_queue_launcher(repost=True)


async def start_captain_draft(channel, *, confirmed_ids=None):
    global captain_draft
    if (captain_draft is not None or active_queue_type != "captains" or queue_locked
            or len(player_queue) != MAX_QUEUE_SIZE):
        return
    if not queue_test_mode and (confirmed_ids is None or set(player_queue) != confirmed_ids):
        return
    import three_roles
    if any("third_role" in p for p in player_queue.values()) and not three_roles.possible(player_queue):
        await channel.send("Waiting for two complete teams. Check your three roles on the queue panel.")
        return
    draft = CaptainDraftView(channel)
    captain_draft = draft
    try:
        await draft.load_ratings()
        if captain_draft is not draft:
            draft.stop()
            return
        draft.sync_ratings()
        if draft.captains:
            await draft.load_solo_ranks()
            if captain_draft is not draft:
                draft.stop()
                return
        draft.open_auction()
        draft.refresh_controls()
        embed = await draft.embed()
        if captain_draft is not draft:
            draft.stop()
            return
        draft.message = await channel.send(**pcl_ui.card(split=True, allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False), content=draft.setup_content(),
            embed=embed,
            view=draft))
    except (Exception, asyncio.CancelledError):
        if captain_draft is draft:
            captain_draft = None
        draft.stop()
        raise
    if captain_draft is draft:
        stop_queue_expire_task()
        await draft.checkpoint()
        draft.schedule_auction()
    else:
        await draft.message.edit(**pcl_ui.card(split=True, allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False), content='Draft canceled because the queue changed.',
            edit=True))


def reserve_game_number():
    """Allocate once per new signup. Never recycle cancelled or failed posts."""
    with connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS pcl_game_counter (
            id INTEGER PRIMARY KEY CHECK (id = 1), last_number BIGINT NOT NULL)""")
        # Numbers 1 and 2 belonged to the reusable slots before this release.
        return conn.execute("""INSERT INTO pcl_game_counter (id, last_number) VALUES (1, 3)
            ON CONFLICT (id) DO UPDATE SET last_number = pcl_game_counter.last_number + 1
            RETURNING last_number""").fetchone()[0]


def rotate_signup(panel_id, channel_id, mode, number):
    """Save both slots before releasing the signup. No Discord awaits during handoff."""
    global other_game, game_number, queue_message_id, queue_channel_id, active_queue_type
    global queue_started_at, queue_last_activity_at, queue_expire_at, player_queue, waitlist_queue
    global captain_draft, ready_check, ready_retry, queue_locked, queue_test_mode
    global last_blue_team, last_red_team, last_teams_channel_id, last_teams_message_id
    global last_match_history_message_id, last_match_history_channel_id, match_revision
    global active_betting_id, voice_game, last_teams_embed_description, history_problem

    # Waitlist joins can arrive while Discord publishes the new panel.
    if waitlist_queue:
        from draft_vote import waitlist_mode
        expected = waitlist_mode(active_queue_type, last_blue_team)
        if mode != expected:
            raise ValueError(f"Keep the waitlist in order by choosing {QUEUE_TYPES[expected]}.")
    waiting = recovery.recover({}, waitlist_queue, (),
                               lambda uid, player: uid not in player_queue and promotion_eligible(uid, player))
    previous = queue_snapshot()
    votes = previous.pop("result_votes", {})
    for key in ("other_game", "pending_results", "test_voice_recalls"):
        previous.pop(key, None)
    previous.update(waitlist={}, draft=None, ready=None)
    now = datetime.now()
    state = dict(other_game=previous, game_number=number, queue_type=mode,
                 message_id=panel_id, channel_id=channel_id, locked=False, test_mode=False,
                 players=waiting.players, waitlist=waiting.waiting, revision=match_revision + 1,
                 started=now.isoformat(), activity=now.isoformat(), expires=None,
                 pending_results=pending_results, test_voice_recalls=test_voice_recalls,
                 result_votes=votes, lobby_hosts=previous.pop("lobby_hosts", {}))
    global last_queue_snapshot
    state["retired_checks"] = previous.pop("retired_checks", [])
    with connect() as conn:
        payload = recovery.save(conn, state)
    last_queue_snapshot = payload

    other_game, game_number = previous, number
    queue_message_id, queue_channel_id = panel_id, channel_id
    active_queue_type, queue_locked, queue_test_mode = mode, False, False
    player_queue, waitlist_queue = waiting.players, waiting.waiting
    queue_started_at = queue_last_activity_at = now
    queue_expire_at = captain_draft = ready_check = None
    ready_retry = 0
    last_blue_team, last_red_team = [], []
    last_teams_channel_id = last_teams_message_id = last_teams_embed_description = None
    last_match_history_message_id = last_match_history_channel_id = None
    history_problem = False
    match_revision += 1
    active_betting_id = voice_game = None


def queue_opening_mentions(channel, mode):
    """Allow exactly one role on an intentional opening, never on a refresh."""
    if mode not in QUEUE_TYPES:
        return {}
    name = "Chuds" if mode == "emerald" else VERIFIED_ROLE_NAME
    roles = [role for role in getattr(getattr(channel, "guild", None), "roles", ())
             if role.name.casefold() == name.casefold()]
    if len(roles) != 1:
        logging.warning("Queue opening ping skipped: expected one %s role, found %s", name, len(roles))
        return {}
    role = roles[0]
    return dict(content=role.mention, allowed_mentions=discord.AllowedMentions(
        everyone=False, users=False, roles=[role], replied_user=False))


async def open_second_queue(channel, queue_type):
    """Caller holds result, generation and start locks. Never clear the running match."""
    if other_game:
        raise ValueError("Both games are in use. Wait for a result in #match-history.")
    if (not queue_locked or not last_teams_message_id or not last_blue_team or not last_red_team
            or committed_match or queue_type not in QUEUE_TYPES or channel.id != queue_channel_id):
        raise ValueError("Finish the current ready check and draft before opening another queue.")
    if riot.pending_game():
        raise ValueError("Finish the pending Riot tournament game before opening another queue.")
    if waitlist_queue:
        from draft_vote import waitlist_mode
        expected = waitlist_mode(active_queue_type, last_blue_team)
        if queue_type != expected:
            raise ValueError(f"Keep the waitlist in order by choosing {QUEUE_TYPES[expected]}.")
    if not await sync_history(channel.guild):
        raise ValueError("Repair the current match in #match-history before starting another queue.")
    async with queue_creation_lock:
        number = reserve_game_number()
        panel = await channel.send(**pcl_ui.card(
            embed=discord.Embed(title=f"PCL | {QUEUE_TYPES[queue_type]} • Game #{number}",
                                description="Opening registration…", colour=pcl_ui.TEAL),
            view=QueueTeamsView(), **queue_opening_mentions(channel, queue_type)))
        try:
            rotate_signup(panel.id, channel.id, queue_type, number)
        except Exception:
            try:
                await panel.delete()
            except discord.HTTPException:
                logging.warning("Inactive signup could not be removed")
            raise
        restart_queue_expire_task()
    await update_queue_message()
    if not other_game.get("message_id"):
        return panel
    try:
        old = await channel.fetch_message(other_game["message_id"])
        if old.author.id == bot.user.id:
            await old.delete()
    except discord.HTTPException:
        logging.info("Previous signup unavailable. Its controls are inactive.")
    return panel


class QueueLauncherView(discord.ui.View):
    async def on_error(self, interaction, error, item):
        await queue_control_error(interaction, error)

    def __init__(self):
        super().__init__(timeout=None)

    async def start_selected(self, interaction, queue_type):
        await interaction.response.defer(ephemeral=True)
        async with result_lock, team_generation_lock, queue_start_lock:
            if not queue_snapshot_restored or not bot.is_ready():
                return await interaction.followup.send("Queue is reconnecting. Try again shortly.", ephemeral=True)
            async with launcher_lock:
                def current_launcher():
                    with connect() as conn:
                        return conn.execute("SELECT message_id FROM queue_launcher WHERE channel_id=%s",
                                            (interaction.channel.id,)).fetchone()
                current = await asyncio.to_thread(current_launcher)
                if current != (interaction.message.id,):
                    return await interaction.followup.send("Use the latest queue selection panel.", ephemeral=True)
            if queue_locked and last_teams_message_id:
                try:
                    posted = await open_second_queue(interaction.channel, queue_type)
                except ValueError as exc:
                    return await interaction.followup.send(str(exc), ephemeral=True)
                except (discord.HTTPException, psycopg.Error, OSError):
                    logging.exception("Second signup publication failed")
                    return await interaction.followup.send("Check the current signup in #queues. The first match is preserved.", ephemeral=True)
            elif queue_message_id or queue_locked or player_queue or waitlist_queue:
                return await interaction.followup.send("There is already an active signup or draft.", ephemeral=True)
            else:
                posted = await create_queue_message(interaction.channel, replace_existing=False, queue_type=queue_type)
        if posted and is_admin_member(interaction.user):
            await staff_audit.observed(interaction.guild.id, interaction.user.id, "Queue", "Queue published", key=interaction.id)
        await interaction.followup.send("Queue started.", ephemeral=True)

    @discord.ui.button(label="Open - All Ranks", emoji="🌐", style=discord.ButtonStyle.primary, custom_id="pcl_queue_open", row=0)
    async def open_queue(self, interaction, button):
        await self.start_selected(interaction, "open")

    @discord.ui.button(label="Emerald and Below", emoji="💚", style=discord.ButtonStyle.success, custom_id="pcl_queue_emerald", row=0)
    async def emerald_queue(self, interaction, button):
        await self.start_selected(interaction, "emerald")

    @discord.ui.button(label="Diamond and Up", emoji="💎", style=discord.ButtonStyle.primary, custom_id="pcl_queue_diamond", row=1)
    async def diamond_queue(self, interaction, button):
        await self.start_selected(interaction, "diamond")

    @discord.ui.button(label="Mayrams", emoji="🔥", style=discord.ButtonStyle.danger, custom_id="pcl_queue_mayram", row=1)
    async def mayram_queue(self, interaction, button):
        await self.start_selected(interaction, "mayram")

    @discord.ui.button(label="Captains Draft", emoji="👑", style=discord.ButtonStyle.secondary, custom_id="pcl_queue_captains", row=2)
    async def captains_queue(self, interaction, button):
        await self.start_selected(interaction, "captains")


async def ensure_queue_launcher(repost=False):
    async with launcher_lock:
        return await publish_launcher(repost)


async def publish_launcher(repost):
    from draft_vote import waitlist_mode
    guild = bot.get_guild(membership_guild_id() or 1515283503657259108)
    if guild is None:
        return
    channel = discord.utils.get(guild.text_channels, name=GAMETIME_CHANNEL_NAME)
    if channel is None:
        return
    with connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS queue_launcher (channel_id BIGINT PRIMARY KEY, message_id BIGINT NOT NULL)")
        row = conn.execute("SELECT message_id FROM queue_launcher WHERE channel_id=%s",(channel.id,)).fetchone()
    embed = discord.Embed(title="PCL | Custom Games", colour=pcl_ui.TEAL,
        description="Up to two games can run at once. Once teams are posted, open the next signup here."
                    + (f"\nPlayers are waiting for **{QUEUE_TYPES[waitlist_mode(active_queue_type, last_blue_team)]}**. Choose that mode to keep their spots."
                       if queue_locked and waitlist_queue else ""))
    actions = {}
    for key, details in (("open", "All ranks welcome."), ("emerald", "PCL rating below Diamond IV."), ("diamond", "PCL rating Diamond IV or higher."), ("mayram", "Balanced teams without lanes. No lane-rating changes."), ("captains", "Random captains by PCL rank: 1/2, 3/4, 5/6, 7/8 or 9/10. Pairs must be within 400 PCL and allow both teams to cover every role. First pick or side is drawn separately.")):
        if key == "captains" and captain_auction.bidding_enabled():
            details = ("Public bids start at 30 coins, in steps of 5. By lobby PCL rating, a winning #2 faces #1 "
                       "and #9 faces #10. Other winners face the closest eligible rating. No bids keeps the two "
                       "lowest. First pick or side is drawn separately.")
        actions["pcl_queue_" + key] = details
    embed.set_footer(text="Complete signup to join. All ten players must pass a three-minute ready check.")
    payload = pcl_ui.card(embed, QueueLauncherView(), actions=actions, marker="PCL queue launcher")
    previous = None
    if row:
        try:
            message = await channel.fetch_message(row[0])
        except discord.NotFound as exc:
            if exc.code != 10008:
                raise
        else:
            if message.author.id == bot.user.id:
                if not repost:
                    if not pcl_ui.current(message, payload["view"]):
                        await message.edit(content=None, embed=None, **payload)
                    return
                previous = message
    message = await channel.send(**payload)
    with connect() as conn:
        conn.execute("INSERT INTO queue_launcher VALUES (%s,%s) ON CONFLICT (channel_id) DO UPDATE SET message_id=EXCLUDED.message_id",(channel.id,message.id))
    if previous:
        try:
            await previous.delete()
        except discord.NotFound:
            pass
        except discord.HTTPException:
            try:
                await previous.edit(**pcl_ui.card(content="Queue selection moved below.", edit=True))
            except discord.HTTPException:
                logging.warning("Old queue launcher unavailable. Stale clicks blocked.")


class QueueRestartView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Start Queue Again", style=discord.ButtonStyle.primary, custom_id="queue_restart")
    async def restart_queue(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Use the latest PCL Custom Games panel in #queues.", ephemeral=True)


def parse_queue_duration(duration_text):
    if not duration_text:
        return None

    text = duration_text.strip().lower()

    try:
        if text.endswith("h"):
            return int(float(text[:-1]) * 60 * 60)
        if text.endswith("m"):
            return int(float(text[:-1]) * 60)
        if text.endswith("s"):
            return int(float(text[:-1]))
        return int(float(text) * 60)
    except ValueError:
        return None


def format_queue_duration(seconds):
    if seconds % 3600 == 0:
        hours = seconds // 3600
        return f"{hours} hour{'s' if hours != 1 else ''}"

    if seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes} minute{'s' if minutes != 1 else ''}"

    return f"{seconds} second{'s' if seconds != 1 else ''}"


def queue_expiration_timestamp():
    if queue_message_id is None:
        return None

    times = [
        expires_at
        for expires_at in (queue_expire_at, queue_last_activity_at + timedelta(seconds=QUEUE_INACTIVITY_TIMEOUT_SECONDS) if queue_last_activity_at else None)
        if expires_at is not None
    ]

    if not times:
        return None

    return min(times)


def queue_expiration_text():
    expires_at = queue_expiration_timestamp()

    if expires_at is None:
        return None

    return f"<t:{int(expires_at.timestamp())}:R>"


def touch_queue_activity():
    global queue_last_activity_at
    if queue_message_id is None:
        return

    queue_last_activity_at = datetime.now()
    restart_queue_expire_task()


async def expire_queue_if_needed():
    global queue_expire_task

    while queue_message_id is not None:
        expires_at = queue_expiration_timestamp()

        if expires_at is None or last_teams_message_id:
            return

        seconds_until_expiry = (expires_at - datetime.now()).total_seconds()

        if seconds_until_expiry > 0:
            await asyncio.sleep(min(seconds_until_expiry, 60))
            continue

        channel = bot.get_channel(queue_channel_id) if queue_channel_id else None
        refunded_bets = await clear_5v5_queue_state("Queue expired.")
        await delete_queue_message()

        if channel:
            await channel.send(**pcl_ui.card(embed=discord.Embed(title='Queue Expired', description=f'The queue was closed because its timer expired or there was no signup activity for 1 hour.\nRefunded active bets: **{refunded_bets}**', color=COLOR_WARNING),
                ))
        await ensure_queue_launcher(repost=True)

        break

    queue_expire_task = None


def restart_queue_expire_task():
    global queue_expire_task

    if queue_expire_task and not queue_expire_task.done() and queue_expire_task is not asyncio.current_task():
        queue_expire_task.cancel()

    queue_expire_task = bot.loop.create_task(expire_queue_if_needed())


def stop_queue_expire_task():
    global queue_started_at, queue_last_activity_at, queue_expire_at, queue_expire_task

    queue_started_at = None
    queue_last_activity_at = None
    queue_expire_at = None

    if queue_expire_task and not queue_expire_task.done() and queue_expire_task is not asyncio.current_task():
        queue_expire_task.cancel()
    queue_expire_task = None


async def replace_missing_panel(channel, panel):
    global queue_message_id
    async with queue_creation_lock:
        if panel != queue_message_id or channel.id != queue_channel_id:
            return
        ranks = await panel_ranks(player_queue.values())
        if panel != queue_message_id:
            return
        msg = await channel.send(**pcl_ui.card(embed=build_queue_embed(ranks),
            view=QueueTeamsView()))
        if panel != queue_message_id:
            return
        queue_message_id = msg.id
        if captain_draft and captain_draft.saved and captain_draft.saved["panel"] == panel:
            # Rebind only the published snapshot. A new panel does not extend draft time.
            captain_draft.saved = dict(captain_draft.saved, panel=msg.id)
        if ready_check and ready_check.get("panel") == panel:
            ready_check["panel"] = msg.id
            ready_check["uncertain"] = True
        await flush_queue_snapshot()
        return msg


async def update_queue_message(*, refresh_only=False):
    global captain_draft
    if refresh_only:
        if not await signup_sync.sync():
            raise ValueError("Signup sync pending. Check Queue Diagnostics.")
        return True
    if captain_draft and set(player_queue) != set(captain_draft.roster):
        old_draft = captain_draft
        captain_draft = None
        old_draft.stop()
        if old_draft.message:
            try:
                await old_draft.message.edit(**pcl_ui.card(content='Draft canceled because the queue changed.',
                    edit=True))
            except discord.HTTPException:
                pass
        restart_queue_expire_task()
    if ready_check and not ready_check.get("passed") and not check_current(ready_check):
        cancel_ready_check()
    game = game_number
    if not await signup_sync.sync():
        return False
    # Eligibility changes may trigger another panel render. Release the edit
    # lock first, and check the exact roster again before returning a receipt.
    try:
        await signup_sync.ensure_ready()
    except (discord.HTTPException, psycopg.Error, OSError) as exc:
        logging.warning("Ready startup deferred game=%s error=%s", game, type(exc).__name__)
        return False
    return game == game_number and signup_sync.verified == signup_sync.version()


def check_current(check):
    expiry = queue_expiration_timestamp()
    if check.get("gap_signature"):
        import queue_substitution
        if check["gap_signature"] != queue_substitution.active_signature(signup_sync.app):
            return False
    return (ready_check is check and check["panel"] == queue_message_id
            and tuple(player_queue) == check["roster"] and check["mode"] == active_queue_type
            and not queue_locked and not queue_test_mode and captain_draft is None
            and (expiry is None or datetime.now() < expiry))


def retirement(check, title):
    message = check["message"]
    return dict(message=getattr(message, "id", message), channel=check.get("channel", queue_channel_id),
                guild=check["guild"], title=title, retry=0, failures=0)


def remember_retirement(item):
    if not hasattr(bot, "pending_ready_edits"):
        bot.pending_ready_edits = {}
    bot.pending_ready_edits[item["message"]] = item


async def retry_retirements(*, force=False):
    if not hasattr(bot, "ready_repair_lock"):
        bot.ready_repair_lock = asyncio.Lock()
    async with bot.ready_repair_lock:
        pending = getattr(bot, "pending_ready_edits", {})
        for mid, item in list(pending.items()):
            if not force and item["retry"] > time.time():
                continue
            if ready_check and getattr(ready_check.get("message"), "id", None) == mid:
                continue
            try:
                channel = bot.get_channel(item["channel"])
                if not channel or channel.guild.id != item["guild"]:
                    raise ValueError("Channel unavailable")
                message = await channel.fetch_message(mid)
                if message.id != mid or message.author.id != bot.user.id:
                    raise ValueError("Unexpected message")
                controls = [c for c in pcl_ui.walk(pcl_ui.components(message))
                            if c.get("custom_id") in ("pcl:ready:confirm", "pcl:ready:decline")]
                if not controls:
                    raise ValueError("Missing ready controls")
                if any(not c.get("disabled") for c in controls):
                    embed = discord.Embed(title=item["title"], color=COLOR_WARNING,
                                          description="This check has ended. Use the current queue panel.")
                    await message.edit(**pcl_ui.card(embed, ReadyControls(closed=True), edit=True))
                pending.pop(mid, None)
            except (discord.HTTPException, OSError, ValueError) as exc:
                if isinstance(exc, discord.NotFound) and exc.code == 10008:
                    pending.pop(mid, None)
                    continue
                item["failures"] += 1
                item["retry"] = time.time() + min(300, 2 ** min(item["failures"], 9))
                logging.warning("Ready retirement retry %s (%s)", mid, type(exc).__name__)


async def close_check_post(check, embed):
    if not check.get("message"):
        return
    if check.get("game_number") and not check.get("passed"):
        embed.title = f"{embed.title} • Game #{check['game_number']}"
    item = retirement(check, embed.title)
    remember_retirement(item)
    async with check["edit"]:
        try:
            await check["message"].edit(**pcl_ui.card(view=ReadyControls(closed=True), split=True,
                                                       embed=embed, edit=True))
            bot.pending_ready_edits.pop(item["message"], None)
        except (discord.HTTPException, OSError) as exc:
            logging.warning("Ready final edit queued for retry (%s)", type(exc).__name__)


def cancel_ready_check():
    global ready_check
    check, ready_check = ready_check, None
    if not check:
        return
    # The passing timer is also the task that publishes Open Queue teams.
    if not check.get("passed"):
        if check.get("task") and check["task"] is not asyncio.current_task():
            check["task"].cancel()
        if check.get("message"):
            remember_retirement(retirement(check, "Ready Check Cancelled"))
        asyncio.create_task(close_check_post(check, discord.Embed(
            title="Ready Check Cancelled", description="This check is no longer active.", color=COLOR_WARNING)))


class ReadyControls(discord.ui.View):
    async def on_error(self, interaction, error, item):
        await queue_control_error(interaction, error)

    def __init__(self, *, closed=False):
        super().__init__(timeout=None)
        for button in self.children:
            button.disabled = closed

    @staticmethod
    def available(post):
        controls = {c["custom_id"] for c in pcl_ui.walk(pcl_ui.components(post))
                    if c["type"] == 2 and c.get("custom_id") and not c.get("disabled")}
        return (post.author.id == bot.user.id
                and {"pcl:ready:confirm", "pcl:ready:decline"} <= controls)

    async def respond(self, i, accept):
        check, uid, received = ready_check, i.user.id, time.time()
        current = (check and check["message"] and check["message"].id == i.message.id
                   and i.channel_id == queue_channel_id and uid in check["players"]
                   and check["deadline"] and not check.get("passed"))
        # Reserve an on-time click before the first yield. Timeout processing must
        # not commit a miss while Discord is still acknowledging this button.
        pending = asyncio.Event()
        if current:
            if received < check["deadline"]:
                check["pending"].add(pending)
            elif i.created_at.timestamp() < check["deadline"]:
                check["uncertain"] = True
        text = "This ready check is no longer available to you."
        try:
            await i.response.defer(ephemeral=True, thinking=True)
            # Membership mutation/confirmation happens before the next yield.
            # Slow progress edits must not consume the acknowledgement grace period.
            pending.set()
            if current and pending in check["pending"] and check_current(check) and not check.get("passed"):
                if not bot.is_ready():
                    check["uncertain"] = True
                elif accept:
                    if await confirm_ready(check, uid, received=received):
                        text = "✅ Ready confirmed."
                elif check["players"] == check["confirmed"] and check["mode"] == "captains":
                    from draft_departure import ASK_STAFF
                    text = ASK_STAFF
                else:
                    await website_leave_queue(uid)
                    text = "You left the queue. The remaining players keep their positions."
            elif not current and globals().get("rematch_service"):
                text = await rematch_service.vote(i, accept)
        except asyncio.CancelledError:
            if current:
                check["uncertain"] = True
            raise
        except Exception:
            if current:
                check["uncertain"] = True
            if not i.response.is_done():
                raise
            logging.warning("Ready interaction interrupted", exc_info=False)
            text = "Could not verify your response. Check the current ready panel."
        finally:
            if current:
                check["pending"].discard(pending)
                pending.set()
        await i.followup.send(text, ephemeral=True)

    @discord.ui.button(label="READY", style=discord.ButtonStyle.success, custom_id="pcl:ready:confirm")
    async def ready(self, i, button):
        await self.respond(i, True)

    @discord.ui.button(label="DECLINE", style=discord.ButtonStyle.danger, custom_id="pcl:ready:decline")
    async def decline(self, i, button):
        await self.respond(i, False)


def ready_check_embed(check, title="Ready Check"):
    confirmed = check["confirmed"]
    size = len(check["roster"])
    clock = f"Closes {pcl_ui.relative(check['deadline'])}" if check["deadline"] else "Preparing check…"
    done = title != "Ready Check"
    decline = "cancels the rematch" if check.get("rematch") else "leaves the queue"
    heading = f"{QUEUE_TYPES[check['mode']]} Rematch" if check.get("rematch") else queue_heading()
    embed = discord.Embed(title=f"{heading} | {title} • Game #{check.get('game_number', 1)}", color=pcl_ui.GREEN if done else pcl_ui.AMBER,
        description=f"{pcl_ui.progress(len(confirmed), size)}  **{len(confirmed)}/{size} confirmed**"
                    + ("" if done else f"\n{clock} • Select READY to confirm. DECLINE {decline}."))
    if check.get("gap_notice"):
        embed.description += "\n" + check["gap_notice"]
    for state, label in ((False, "Waiting"), (True, "Confirmed")):
        players = [f"<@{uid}>" for uid in check["roster"] if (uid in confirmed) == state]
        if players:
            embed.add_field(name=f"{label} · {len(players)}", value=" • ".join(players))
    return embed


async def discover_expired_checks(channel):
    """Bounded staff repair for pre-upgrade messages with no retirement receipt."""
    import re
    async for post in channel.history(limit=50):
        if post.author.id != bot.user.id or not ReadyControls.available(post):
            continue
        if ready_check and getattr(ready_check.get("message"), "id", None) == post.id:
            continue
        text = pcl_ui.text(post)
        game = re.search(r"\| Ready Check • Game #(\d+)", text)
        end = re.search(r"Closes <t:(\d+):R>", text)
        if (game and end and int(end[1]) + 1 < time.time()
                and "rematch" not in text.lower()):
            remember_retirement(retirement(
                dict(message=post, guild=channel.guild.id, channel=channel.id),
                f"Ready Check Expired • Game #{game[1]}"))


async def repair_ready_check(check, channel):
    """Only replace a confirmed deletion. Keep the original deadline and evidence."""
    if not check or not check.get("deadline") or not check.get("message"):
        return False
    async with check["edit"]:
        def active():
            return (check_current(check) and not check.get("passed")
                    and channel.id == queue_channel_id and time.time() < check["deadline"])
        if not active():
            return False
        try:
            message = await channel.fetch_message(check["message"].id)
            if not active() or message.author.id != bot.user.id:
                return False
            if not ReadyControls.available(message):
                check["uncertain"] = True
            await message.edit(**pcl_ui.card(ready_check_embed(check), ReadyControls(), edit=True,
                                             allowed_mentions=discord.AllowedMentions.none()))
            check["message"] = message
        except discord.NotFound as exc:
            check["uncertain"] = True
            if exc.code != 10008 or not active():
                return False
            message = await channel.send(**pcl_ui.card(ready_check_embed(check), ReadyControls(),
                                                       allowed_mentions=discord.AllowedMentions.none()))
            if not active():
                remember_retirement(retirement(dict(check, message=message), "Ready Check Expired"))
                return False
            check["message"] = message
            await flush_queue_snapshot()
        except (discord.HTTPException, OSError):
            check["uncertain"] = True
            raise
        return True


async def confirm_ready(check, uid, *, received=None):
    received = time.time() if received is None else received
    if (not check_current(check) or not check["deadline"] or received >= check["deadline"]
            or uid not in check["players"] or check.get("passed")):
        return False
    if uid in check["confirmed"]:
        return True
    check["confirmed"].add(uid)
    count = len(check["confirmed"])
    if check["confirmed"] == check["players"]:
        check["event"].set()
    try:
        await flush_queue_snapshot()
        async with check["edit"]:
            if check_current(check) and count == len(check["confirmed"]) and not check.get("passed"):
                await check["message"].edit(**pcl_ui.card(ready_check_embed(check), ReadyControls(), edit=True))
    except (discord.HTTPException, psycopg.Error, OSError):
        check["uncertain"] = True
    return True


async def start_ready_check(channel, *, rescue=None, actor_id=None):
    global ready_check, ready_retry
    if (ready_check or queue_locked or queue_test_mode or captain_draft or not queue_message_id
            or len(player_queue) != MAX_QUEUE_SIZE or time.time() < ready_retry):
        return
    channel = bot.get_channel(queue_channel_id)
    if not channel or not bot.is_ready() or (riot.enabled() and riot.pending_game()):
        return
    global blocked_signup, blocked_rescue
    if rescue is None and blocked_signup is not None and blocked_signup == signup_sync.version():
        return
    roster, panel, mode = tuple(player_queue.items()), queue_message_id, active_queue_type
    invalid = await asyncio.to_thread(lambda: [uid for uid, p in roster if not promotion_eligible(uid, p)])
    if (ready_check or queue_locked or queue_test_mode or captain_draft or panel != queue_message_id
            or tuple(player_queue.items()) != roster or mode != active_queue_type or not bot.is_ready()):
        return
    if invalid:
        for uid in invalid:
            del player_queue[uid]
        refill_active_queue_from_waitlist()
        await update_queue_message()
        return
    if active_queue_type != "mayram":
        import three_roles
        version = signup_sync.version()
        pool = {**player_queue, **waitlist_queue}
        import queue_substitution
        cap = (queue_substitution.exception_cap(signup_sync.app)
               if getattr(globals().get("bot"), "substitution_exception", None) else None)
        diagnosis = None
        if rescue is not None:
            # Recheck authorization after eligibility I/O. A stale click cannot
            # replace a running check or bypass FIFO for a changed signup.
            member = await channel.guild.fetch_member(actor_id)
            if (not can_set_roles(channel.guild, member) or member.id != actor_id
                    or current_rescue() is not rescue or cap is not None
                    or getattr(bot, "season_transition", False) or not rescue.plan
                    or not rescue.cap or rescue.cap <= 500):
                return False
            selected = tuple(player_queue)
        elif cap is not None:
            # Only the exact accepted ten may use this exception, never a
            # different set drawn from the waitlist.
            selected = tuple(player_queue)
        else:
            bot.substitution_exception = None
            selected = await asyncio.to_thread(three_roles.earliest, pool, mode == "captains")
            if not selected and mode == "open" and version == signup_sync.version():
                import open_rescue
                diagnosis = await asyncio.to_thread(open_rescue.diagnose, player_queue.copy(), waitlist_queue.copy())
        if (version != signup_sync.version() or ready_check or captain_draft or queue_locked
                or not bot.is_ready()):
            return
        if not selected:
            if blocked_signup == version:
                return
            blocked_rescue = diagnosis
            blocked_signup = version
            signup_sync.verified = None
            await signup_sync.sync()
            return
        blocked_signup = blocked_rescue = None
        if selected != tuple(player_queue):
            player_queue.clear()
            player_queue.update((uid, pool[uid]) for uid in selected)
            waitlist_queue.clear()
            for uid, p in pool.items():
                if uid not in player_queue:
                    waiting = dict(p)
                    waiting.pop("emergency_fill", None)
                    waiting.pop("emergency_role", None)
                    waitlist_queue[uid] = waiting
            if not await signup_sync.sync() or tuple(player_queue) != selected:
                return
            # Recheck promoted players before any ready timer starts.
            return await start_ready_check(channel)
    check = dict(id=uuid4().hex, channel=channel.id, guild=channel.guild.id, mode=active_queue_type, panel=queue_message_id,
                 game_number=globals().get("game_number", 1),
                 roster=tuple(player_queue), players=set(player_queue), confirmed=set(), deadline=None,
                 event=asyncio.Event(), pending=set(), message=None, edit=asyncio.Lock(), uncertain=False)
    if rescue is not None:
        # Attach to this check only. A cancellation, restart or roster change
        # drops the exception. Waitlist-only activity leaves the ten intact.
        import rescue_ui
        check.update(gap_plan=rescue.plan, gap_notice=rescue_ui.gap_notice(signup_sync.app, rescue.plan),
                     gap_signature=queue_substitution.active_signature(signup_sync.app))
    ready_check = check
    if not check_current(check):
        ready_check = None
        return
    try:
        if rescue is not None:
            signup_sync.verified = None
            if not await signup_sync.sync() or not check_current(check):
                return False
        await channel.fetch_message(check["panel"])
        if not check_current(check):
            return
        check["message"] = await channel.send(
            **pcl_ui.card(ready_check_embed(check), ReadyControls(),
                          allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False)))
        if not check_current(check):
            return
        penalties.begin(channel, check)
        check["deadline"] = time.time() + READY_CHECK_SECONDS
        await flush_queue_snapshot()
        async with check["edit"]:
            await check["message"].edit(**pcl_ui.card(ready_check_embed(check), ReadyControls(), edit=True))
        if check_current(check):
            check["task"] = asyncio.create_task(finish_ready_check(check, channel))
            return True
    except (discord.HTTPException, psycopg.Error, OSError) as exc:
        logging.warning("Check publication deferred (%s)", type(exc).__name__)
        ready_retry = time.time() + 30
    finally:
        if "task" not in check:
            if ready_check is check:
                ready_check = None
            await close_check_post(check, discord.Embed(title="Ready Check Cancelled", color=COLOR_WARNING))


async def finish_ready_check(check, channel):
    global ready_check, last_queue_snapshot, ready_retry
    try:
        while check_current(check) and check["confirmed"] != check["players"]:
            remaining = check["deadline"] - time.time()
            if remaining <= 0:
                break
            try:
                await asyncio.wait_for(check["event"].wait(), remaining)
            except asyncio.TimeoutError:
                break
        if check["pending"]:
            await asyncio.wait_for(asyncio.gather(*(p.wait() for p in check["pending"])), timeout=5)
        if not check_current(check):
            if ready_check is check:
                cancel_ready_check()
            return
        if check["confirmed"] == check["players"]:
            check["passed"] = True
            await close_check_post(check, ready_check_embed(check, "Everyone Is Ready"))
            if not check_current(check):
                return
            if getattr(bot, "community_stats", None):
                bot.dispatch("community_ready", check, True)
            ctx = SimpleNamespace(send=channel.send, channel=channel, guild=channel.guild)
            if active_queue_type == "captains":
                # Release the finished timer before draft setup can yield to panel edits.
                ready_check = None
                await start_captain_draft(channel, confirmed_ids=check["players"])
            else:
                await teams.callback(ctx)
            if ready_check is check:
                ready_check = None
            return

        # Confirmations are monotonic within one generation. Only an intact
        # panel and uninterrupted delivery establish an enforceable timeout.
        await channel.fetch_message(check["panel"])
        async with check["edit"]:
            post = await channel.fetch_message(check["message"].id)
        if not check_current(check):
            return
        if (not ReadyControls.available(post) or not bot.is_ready() or check["uncertain"]
                or time.time() - check["deadline"] > 15):
            raise ValueError("Interrupted ready check")
        roster, waiting = dict(player_queue), dict(waitlist_queue)

        def evaluate():
            if not all(promotion_eligible(uid, p) for uid, p in roster.items()):
                raise ValueError("Eligibility changed")
            result = recovery.recover(roster, waiting, check["confirmed"], promotion_eligible)
            if check["mode"] == "captains" and getattr(bot, "draft_priority", None):
                from draft_departure import keep_priority
                return keep_priority(result, bot.draft_priority, check["game_number"])
            return result

        # JOIN/LEAVE can change the waitlist during database lookups. Recompute
        # promotions against the new order without restarting all ten players.
        for attempt in range(3):
            result = await asyncio.to_thread(evaluate)
            async with bot.queue_write_lock:
                pass
            if (not check_current(check) or check["uncertain"] or not bot.is_ready()
                    or tuple(roster.items()) != tuple(player_queue.items())):
                raise ValueError("Roster or connection changed")
            if tuple(waiting.items()) == tuple(waitlist_queue.items()):
                break
            waiting = dict(waitlist_queue)
        else:
            raise ValueError("Waitlist still changing")
        # No yields from final validation through durable commit and roster swap.
        remember_retirement(retirement(check, "Ready Check Expired"))

        snapshot = dict(queue_snapshot(), players=result.players, waitlist=result.waiting, ready=None)
        with connect() as db:
            payload = recovery.commit(db, check, snapshot, result)
            penalties.enforce(db, channel, check, result.removed, discord.utils.utcnow())
        if getattr(bot, "community_stats", None):
            bot.dispatch("community_ready", check, False)
        last_queue_snapshot = payload
        ready_check = None
        player_queue.clear()
        player_queue.update(result.players)
        waitlist_queue.clear()
        waitlist_queue.update(result.waiting)
        await close_check_post(check, recovery.expired_embed(result, COLOR_WARNING))
        await update_queue_message()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logging.warning("Check interrupted (%s)", type(exc).__name__)
        if ready_check is check:
            ready_retry = time.time() + 15
            cancel_ready_check()

            def record_interruption(reason):
                with connect() as db:
                    recovery.event(db, check, "Interrupted check exempted", Reason=reason)
            try:
                await asyncio.to_thread(record_interruption, type(exc).__name__)
            except psycopg.Error:
                logging.warning("Database unavailable for interruption log")


@bot.listen("on_disconnect")
async def interrupt_ready_check():
    if ready_check and not ready_check.get("passed"):
        check = ready_check
        check["uncertain"] = True
        # Preserve this generation and acknowledged clicks until its deadline.
        # A partial check with uncertain delivery cannot issue penalties.
        logging.warning("Ready delivery interrupted; enforcement suspended")


async def delete_queue_message():
    global queue_message_id, queue_channel_id
    global queue_started_at, queue_last_activity_at, queue_expire_at
    global queue_expire_task

    if queue_message_id is None or queue_channel_id is None:
        return None

    cancel_ready_check()
    original = queue_message_id
    channel = bot.get_channel(queue_channel_id)

    queue_message_id = None
    if not player_queue and not waitlist_queue:
        queue_channel_id = None
    stop_queue_expire_task()
    save_queue_snapshot()
    if channel is None:
        return None

    try:
        msg = await channel.fetch_message(original)
        await msg.delete()
    except discord.NotFound:
        # Queue post was already deleted. Clear the stale saved IDs.
        pass
    except discord.Forbidden:
        print("Could not delete queue message: missing permissions.")
    except Exception as e:
        print(f"Could not delete queue message: {e}")

    return channel


async def create_queue_message(channel, replace_existing=True, duration_seconds=None, queue_type=None):
    async with queue_creation_lock:
        if replace_existing and (globals().get("last_teams_message_id") or globals().get("captain_draft")
                                 or globals().get("ready_check")):
            return None
        if not replace_existing and (queue_message_id or queue_locked):
            return None
        return await create_queue_message_unlocked(channel, replace_existing, duration_seconds, queue_type)


async def create_queue_message_unlocked(channel, replace_existing=True, duration_seconds=None, queue_type=None):
    global active_queue_type, game_number
    global queue_message_id, queue_channel_id
    global queue_started_at, queue_last_activity_at, queue_expire_at

    if channel is None:
        return None
    if queue_type is not None:
        if queue_type not in QUEUE_TYPES:
            raise ValueError("Unknown queue type")
        active_queue_type = queue_type

    # Reposts and rollback keep their existing identity. A promoted waitlist
    # becomes a new signup once the old match is released.
    mentions = {}
    if queue_message_id is None and not queue_locked:
        game_number = reserve_game_number()
        # Explicit launcher/dashboard openings or a brand-new !queuepost.
        # Automatic waitlist promotion and recovery use neither opening path.
        if queue_type is not None or (replace_existing and not player_queue and not waitlist_queue):
            mentions = queue_opening_mentions(channel, active_queue_type)
    if replace_existing and queue_message_id is not None:
        await delete_queue_message()

    now = datetime.now()
    queue_started_at = now
    queue_last_activity_at = now
    queue_expire_at = now + timedelta(seconds=duration_seconds) if duration_seconds else None

    msg = await channel.send(**pcl_ui.card(embed=build_queue_embed(),
        view=QueueTeamsView(), **mentions))
    queue_message_id = msg.id
    queue_channel_id = channel.id

    restart_queue_expire_task()
    await update_queue_message()

    return msg


# Betting helpers. Betting is attached to the main teams message, not a separate post.
def format_coins(amount):
    return f"{int(amount):,}"


def betting_team_payload(team):
    return [
        {
            "discord_id": player["discord_id"],
            "name": player["name"],
            "assigned_role": player.get("assigned_role")
        }
        for player in team
    ]


def betting_team_ids(betting_match, side):
    team = betting_match["blue_team"] if side == "blue" else betting_match["red_team"]
    return {int(player["discord_id"]) for player in team}


def betting_closes_timestamp(closes_at_text):
    try:
        dt = datetime.fromisoformat(closes_at_text)
    except Exception:
        return "soon"

    return f"<t:{int(dt.timestamp())}:R>"


async def update_betting_message(betting_id, other=None):
    """
    Refreshes the original teams message so the betting pools and buttons stay current.
    """
    betting_match = get_betting_match(betting_id)

    if not betting_match:
        return False

    channel_id = betting_match.get("channel_id")
    message_id = betting_match.get("message_id")

    if not channel_id or not message_id:
        return False

    # Delayed closes and bet buttons carry just the betting id. Resolve the
    # owning game before loading ranks, then recheck after Discord/network I/O.
    detached = globals().get("other_game")
    if other is None and detached and detached.get("active_betting_id") == betting_id:
        other = detached

    def owns_message():
        if other is None:
            return (active_betting_id, last_teams_channel_id, last_teams_message_id) == (
                betting_id, channel_id, message_id)
        return (other is globals().get("other_game")
                and (other.get("active_betting_id"), other["teams_channel"], other["teams_message"])
                == (betting_id, channel_id, message_id))

    if not owns_message():
        return False
    channel = bot.get_channel(channel_id)

    if channel is None:
        return False

    try:
        msg = await channel.fetch_message(message_id)
        roster = last_blue_team + last_red_team if other is None else other["blue"] + other["red"]
        ranks = await panel_ranks(roster, other=other)
        if not owns_message():
            return False
        view = BettingView(betting_id) if betting_match["status"] == "open" else None
        await msg.edit(**pcl_ui.card(embed=build_teams_embed(
            title=last_teams_embed_title if other is None else other.get("embed_title", "PCL Match Ready"),
            description=last_teams_embed_description if other is None else other.get("embed_description"),
            ranks=ranks, other=other),
            view=view,
            edit=True))
        return True
    except Exception as e:
        print(f"Could not update betting message: {e}")
        return False


async def update_any_betting_message(betting_id):
    return await update_betting_message(betting_id)


async def close_betting_after_delay(betting_id, delay_seconds):
    """
    Background task started when teams are generated. It closes betting after the window.
    """
    await asyncio.sleep(delay_seconds)

    betting_match = get_betting_match(betting_id)

    if not betting_match or betting_match["status"] != "open":
        return

    close_betting_match(betting_id)
    await update_any_betting_message(betting_id)


async def open_betting_for_current_match(guild=None, *, other=None):
    """Attach the betting window to this match's team post only."""
    global active_betting_id

    if not COINS_ENABLED:
        return None
    if other is None:
        blue, red = last_blue_team, last_red_team
        channel_id, message_id = last_teams_channel_id, last_teams_message_id
        testing, mode = queue_test_mode, active_queue_type
    else:
        blue, red = other["blue"], other["red"]
        channel_id, message_id = other["teams_channel"], other["teams_message"]
        testing, mode = other.get("test_mode"), other["queue_type"]
    if not blue or not red or testing or mode == "mayram":
        return None

    if channel_id is None or message_id is None:
        print("Could not open betting: teams message has not been posted yet.")
        return None

    closes_at = (datetime.now() + timedelta(seconds=BETTING_WINDOW_SECONDS)).isoformat(timespec="seconds")

    betting_id = create_betting_match(
        blue_team=betting_team_payload(blue),
        red_team=betting_team_payload(red),
        closes_at=closes_at,
        channel_id=channel_id,
        message_id=message_id
    )

    if other is None:
        active_betting_id = betting_id
    else:
        other["active_betting_id"] = betting_id
    save_queue_snapshot()
    await update_betting_message(betting_id, other=other)

    bot.loop.create_task(close_betting_after_delay(betting_id, BETTING_WINDOW_SECONDS))

    return betting_id


async def refund_active_betting(reason="Betting refunded.", other=None):
    """
    Refunds the current betting match when teams change before a result is recorded.
    """
    global active_betting_id

    predictions = globals().get("prediction_service")
    if predictions:
        predictions.cancel(globals().get("last_teams_message_id") if other is None else other.get("teams_message"))
    betting_id = active_betting_id if other is None else other.get("active_betting_id")
    if betting_id is None:
        return 0

    refunded_count = refund_betting_match(betting_id)
    await update_betting_message(betting_id, other=other)
    if other is None:
        if active_betting_id == betting_id:
            active_betting_id = None
    elif other.get("active_betting_id") == betting_id:
        other["active_betting_id"] = None

    return refunded_count


async def settle_active_betting(winner, other=None):
    """
    Closes any open betting window, pays winners, and refreshes the teams message.
    """
    global active_betting_id

    betting_id = active_betting_id if other is None else other.get("active_betting_id")
    if not COINS_ENABLED or betting_id is None:
        return None

    betting_match = get_betting_match(betting_id)

    if not betting_match:
        if other is None:
            active_betting_id = None
        else:
            other["active_betting_id"] = None
        return None

    if betting_match["status"] == "open":
        close_betting_match(betting_id)

    result = settle_betting_match(betting_id, winner)
    await update_betting_message(betting_id, other=other)

    return result


class BetAmountModal(discord.ui.Modal):
    """
    Modal shown after a user clicks Bet Blue or Bet Red.
    It validates balance, minimum bet, and player-team restrictions.
    """
    def __init__(self, betting_id, side):
        super().__init__(title=f"Bet on {side.capitalize()}")
        self.betting_id = betting_id
        self.side = side

        self.amount = discord.ui.TextInput(
            label="Bet amount",
            placeholder="Example: 10000",
            min_length=1,
            max_length=12
        )

        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        if not COINS_ENABLED:
            await interaction.response.send_message("Coins and wagering have been removed.", ephemeral=True)
            return
        betting_match = get_betting_match(self.betting_id)

        if not betting_match:
            await interaction.response.send_message("This betting match no longer exists.", ephemeral=True)
            return

        if betting_match["status"] != "open":
            await interaction.response.send_message("Betting is already closed for this match.", ephemeral=True)
            return

        try:
            closes_at = datetime.fromisoformat(betting_match["closes_at"])
            if datetime.now() >= closes_at:
                close_betting_match(self.betting_id)
                await update_any_betting_message(self.betting_id)
                await interaction.response.send_message("Betting just closed for this match.", ephemeral=True)
                return
        except Exception:
            pass

        try:
            amount = int(str(self.amount.value).replace(",", "").strip())
        except ValueError:
            await interaction.response.send_message("Enter a valid whole number of coins.", ephemeral=True)
            return

        if amount < MIN_BET_AMOUNT:
            await interaction.response.send_message(
                f"Minimum bet is {format_coins(MIN_BET_AMOUNT)} coins.",
                ephemeral=True
            )
            return

        user_id = interaction.user.id
        blue_ids = betting_team_ids(betting_match, "blue")
        red_ids = betting_team_ids(betting_match, "red")

        if user_id in blue_ids and self.side == "red":
            await interaction.response.send_message(
                "You are playing on Blue Team, so you can only bet on Blue.",
                ephemeral=True
            )
            return

        if user_id in red_ids and self.side == "blue":
            await interaction.response.send_message(
                "You are playing on Red Team, so you can only bet on Red.",
                ephemeral=True
            )
            return

        success, message = place_or_update_bet(
            betting_match_id=self.betting_id,
            discord_id=user_id,
            side=self.side,
            amount=amount
        )

        if not success:
            await interaction.response.send_message(message, ephemeral=True)
            return

        await update_any_betting_message(self.betting_id)

        await interaction.response.send_message(
            f"Bet placed: **{format_coins(amount)}** coins on **{self.side.capitalize()}**.",
            ephemeral=True
        )


class BettingView(pcl_ui.View):
    """
    Button row attached to the teams message while betting is open.
    """
    def __init__(self, betting_id):
        super().__init__(timeout=None)
        self.betting_id = betting_id

    @discord.ui.button(label="Bet Blue", style=discord.ButtonStyle.primary, emoji="🔵")
    async def bet_blue(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not COINS_ENABLED:
            await interaction.response.send_message("Wagering has been removed.", ephemeral=True)
            return
        await interaction.response.send_modal(BetAmountModal(self.betting_id, "blue"))

    @discord.ui.button(label="Bet Red", style=discord.ButtonStyle.danger, emoji="🔴")
    async def bet_red(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not COINS_ENABLED:
            await interaction.response.send_message("Wagering has been removed.", ephemeral=True)
            return
        await interaction.response.send_modal(BetAmountModal(self.betting_id, "red"))



# Signup and role preference UI.
signup_locks = WeakValueDictionary()


async def save_signup_preferences(member, primary, secondary, third, *, can_continue=None, expected=None):
    # Serialize signup writes and their Discord side effects for this player.
    lock = signup_locks.setdefault(member.id, asyncio.Lock())
    async with lock:
        # A ticket may have completed while the interaction deferred or waited its turn.
        if can_continue is not None and not can_continue():
            return None
        if awaiting_return(member.id, member):
            return None
        import three_roles
        if expected is not None:
            existing = get_player(member.id)
            if not existing or three_roles.preferences(existing) != expected:
                return None
        if not three_roles.registered(dict(zip(three_roles.KEYS, (primary, secondary, third)))):
            raise ValueError("Choose three different roles.")
        created, overall = save_player(
            member.id, member.display_name, "Iron IV", RANK_RATINGS["Iron IV"],
            primary, secondary, third_role=third,
        )
        if created and getattr(member, "guild", None):
            import staff_audit
            await staff_audit.observed(member.guild.id, None, "Players", "Player registered", target=member.id)
        await sync_member_rank_role(member, overall)
        queue_role_synced = await sync_member_primary_queue_role(member, primary)
        if not created:
            refresh_player_in_queues(member.id)
            await update_queue_message()
        bot.dispatch("signup_saved", member.id)
        return created, overall, queue_role_synced


class SignupView(pcl_ui.View):
    def __init__(self, player_id, can_continue=None, *, test_save=None, initial=None, test_check=None):
        super().__init__(timeout=300)
        self.player_id = player_id
        self.can_continue = can_continue
        self.test_save = test_save
        self.test_check = test_check
        self.signup_data = dict(initial or {})
        self.save_lock = asyncio.Lock()
        self.refresh_choices()

    def refresh_choices(self):
        for menu, key in zip(self.children, ("primary_role", "secondary_role", "third_role")):
            for option in menu.options:
                option.default = self.signup_data.get(key) == option.value
                if option.value == "Fill":
                    option.emoji = role_option("Fill", "All roles").emoji
        self.save_choices.disabled = len({self.signup_data.get(k) for k in
            ("primary_role", "secondary_role", "third_role")} - {None}) != 3

    async def interaction_check(self, interaction):
        if interaction.user.id != self.player_id:
            await interaction.response.send_message("This signup menu belongs to another player.", ephemeral=True)
            return False
        if self.can_continue is not None and not self.can_continue():
            await interaction.response.send_message("This ticket signup menu is no longer active.", ephemeral=True)
            return False
        if self.test_check is not None:
            return await self.test_check(interaction)
        return True

    async def try_save_signup(self, interaction: discord.Interaction, incomplete_message: str):
        data = self.signup_data
        if "primary_role" not in data or "secondary_role" not in data:
            await interaction.response.send_message(incomplete_message, ephemeral=True)
            return

        primary_role = data["primary_role"]
        secondary_role = data["secondary_role"]
        third_role = data.get("third_role")
        if not third_role:
            return await interaction.response.send_message("Choose your third role or Fill to finish.", ephemeral=True)
        if third_role in (primary_role, secondary_role):
            return await interaction.response.send_message("Choose three different roles.", ephemeral=True)
        if primary_role == secondary_role:
            await interaction.response.send_message(
                "Your primary and secondary role cannot be the same. Please choose a different secondary role.",
                ephemeral=True,
            )
            return

        async with self.save_lock:
            await interaction.response.defer(thinking=True, ephemeral=True)
            if self.test_save is not None:
                await self.test_save(interaction, primary_role, secondary_role, third_role)
                return
            try:
                result = await save_signup_preferences(
                    interaction.user, primary_role, secondary_role, third_role, can_continue=self.can_continue
                )
                if result is None:
                    await interaction.followup.send("This ticket signup menu is no longer active.", ephemeral=True)
                    return
                created, overall, synced = result
            except (psycopg.Error, LookupError):
                logging.exception("Could not finish signup")
                await interaction.followup.send("Could not finish signup. Please try again or ask staff.", ephemeral=True)
                return

        summary = "Signup complete. Your queue roles were saved." if created else "Queue roles updated."
        details = (
            "Staff will set your ratings."
            if created else f"Overall Rating: **{overall}** ({rank_emoji(rank_for_rating(overall))} **{rank_for_rating(overall)}**)"
        )
        queue_role_text = (
            f"Primary Discord Role: **{QUEUE_ROLE_BY_SELECTION[primary_role]}**"
            if synced else "Primary Discord Role: could not be updated. Ask staff to check my role permissions."
        )
        await interaction.followup.send(
            f"{summary}\n\n"
            f"Primary: {role_emoji(primary_role)} **{role_display_name(primary_role)}**\n"
            f"Secondary: {role_emoji(secondary_role)} **{role_display_name(secondary_role)}**\n"
            f"Third: **{role_display_name(third_role)}**\n\n"
            f"{details}\n{queue_role_text}",
            ephemeral=True,
        )

    async def choose(self, i, key, value):
        for other in ("primary_role", "secondary_role", "third_role"):
            if other != key and self.signup_data.get(other) == value:
                self.signup_data[other] = self.signup_data.get(key)
                break
        self.signup_data[key] = value
        self.refresh_choices()
        await i.response.edit_message(view=self)

    @discord.ui.select(row=0, placeholder="1 · Primary role",
                       options=[role_option(r, "Primary") for r in (*ROLES, "Fill")])
    async def primary_select(self, i, select):
        await self.choose(i, "primary_role", select.values[0])

    @discord.ui.select(row=1, placeholder="2 · Secondary role",
                       options=[role_option(r, "Secondary") for r in (*ROLES, "Fill")])
    async def secondary_select(self, i, select):
        await self.choose(i, "secondary_role", select.values[0])

    @discord.ui.select(row=2, placeholder="3 · Backup role",
                       options=[role_option(r, "Backup") for r in (*ROLES, "Fill")])
    async def third_select(self, i, select):
        await self.choose(i, "third_role", select.values[0])

    @discord.ui.button(label="Save roles", row=3, style=discord.ButtonStyle.success)
    async def save_choices(self, i, button):
        await self.try_save_signup(i, "Choose three different roles.")


class RoleChangeView(SignupView):
    def __init__(self, player):
        super().__init__(player["discord_id"], initial={k: player.get(k) for k in ("primary_role", "secondary_role", "third_role")})


# Discord event handlers and player-facing profile/signup commands.
@bot.event
async def on_ready():
    global persistent_views_registered
    global season_standings_board, prediction_service

    setup_database()
    bot.travo_vote.start()
    if captain_auction.enabled():
        captain_auction.setup(connect)
    mayram_ratings.setup()
    riot.setup()
    global rematch_service
    if rematch_service is None:
        rematch_service = rematch_discord.Service(sys.modules[__name__])
        bot.rematches = rematch_service
        bot.add_dynamic_items(rematch_discord.Choice)
    start_native_tickets()
    start_membership_monitor()
    if not persistent_views_registered:
        bot.add_view(QueueTeamsView(volunteer=True, register=True))
        bot.add_view(ReadyControls())
        import queue_substitution
        bot.add_view(queue_substitution.Reply(signup_sync.app))
        bot.add_view(QueueRestartView())
        bot.add_view(QueueLauncherView())
        bot.add_view(MatchResultView(show_host=True))
        persistent_views_registered = True
        import rank_icons
        rank_icons.start(bot, membership_guild_id() or 1515283503657259108, RANK_EMOJIS)
    await restore_queue_snapshot()
    opgg_sunset.start(sys.modules[__name__])
    if captain_auction.enabled() and queue_snapshot_restored and prediction_service is None:
        from coin_predictions import Service
        service = Service(
            bot, result_lock, queue_snapshot, seasonal_scope,
            lambda uid: captain_draft and not captain_draft.completed and uid in captain_draft.roster,
        )
        await service.recover(membership_guild_id() or 1515283503657259108)
        prediction_service = service
    if prediction_service and not getattr(bot, "duels", None):
        try:
            import duel_discord
            bot.duels = duel_discord.Service(sys.modules[__name__])
            bot.duels.start()
        except Exception as exc:
            print("Optional 1v1 startup failed", type(exc).__name__)
    if season_standings_board is None:
        season_standings_board = SeasonStandings(bot, MIN_WINRATE_GAMES)
    season_standings_board.start()
    bot.leaderboard_post.start()
    if riot.enabled() or os.getenv("WEBSITE_ENABLED", "false").lower() == "true":
        await start_tournament_service()

    bot.voice_service.start()
    await ensure_queue_launcher()
    await restore_match_result_buttons()
    rematch_service.start()

    if SYNC_SLASH_COMMANDS:
        try:
            for guild in bot.guilds:
                bot.tree.copy_global_to(guild=guild)
                synced = await bot.tree.sync(guild=guild)
                print(f"Synced {len(synced)} slash commands to {guild.name}")

        except Exception as e:
            print(f"Could not sync slash commands: {e}")
    else:
        print("Slash command sync skipped. Set SYNC_SLASH_COMMANDS=true to sync intentionally.")

    print(f"Logged in as {bot.user}")


@bot.tree.command(name="linkriot", description="Link your NA Riot ID to your customs profile")
async def linkriot(interaction: discord.Interaction, riot_id: str, share_match_history: bool = False):
    await interaction.response.defer(ephemeral=True)
    if not get_player(interaction.user.id):
        await interaction.followup.send("Complete /signup first.", ephemeral=True)
        return
    if riot.pending_game():
        await interaction.followup.send("Account links cannot change during an active tournament game.", ephemeral=True)
        return
    try:
        data = await riot.lookup(riot_id)
        riot.save_account(interaction.user.id, data, share_match_history)
    except riot.RiotError as exc:
        await interaction.followup.send(str(exc), ephemeral=True)
        return
    except Exception:
        await interaction.followup.send("Could not save this account. It may already be linked, or Riot may be unavailable.", ephemeral=True)
        return
    await interaction.followup.send(
        f"Linked {data['gameName']}#{data['tagLine']}. "
        f"Public match history sharing: {'enabled' if share_match_history else 'disabled'}.", ephemeral=True
    )


@bot.command()
async def riotsetup(ctx):
    if not await require_admin(ctx):
        return
    callback = os.getenv("RIOT_CALLBACK_URL", "")
    if not callback.startswith(("https://", "http://")) or not callback.endswith("/riot/callback"):
        await ctx.send("Set RIOT_CALLBACK_URL to your public server URL ending in /riot/callback first.")
        return
    try:
        provider = await riot.request("POST", "/lol/tournament/v5/providers", body={"region": "NA", "url": callback})
    except riot.RiotError as exc:
        await ctx.send(str(exc))
        return
    await ctx.send(f"Provider registered. Set RIOT_PROVIDER_ID to `{provider}` in your hosting settings, then restart the bot.")


@bot.command()
async def riotstatus(ctx):
    if not await require_admin(ctx):
        return
    game = riot.pending_game()
    await ctx.send(
        f"Automatic results: {'enabled' if riot.enabled() else 'disabled'}. "
        f"API key: {'configured' if os.getenv('RIOT_API_KEY') else 'missing'}. "
        f"Provider: {'configured' if os.getenv('RIOT_PROVIDER_ID') else 'missing'}. "
        f"Active tournament: {game['status'] if game else 'none'}."
    )


@bot.tree.command(name="sharehistory", description="Share or hide your public PCL profile and match history")
async def sharehistory(interaction: discord.Interaction, share: bool):
    await interaction.response.defer(ephemeral=True, thinking=True)
    if not await asyncio.to_thread(riot.set_sharing, interaction.user.id, share):
        return await interaction.followup.send("Complete /signup first.", ephemeral=True)
    bot.leaderboard_post.request()
    await interaction.followup.send(
        f"Public PCL profile and match history sharing {'enabled' if share else 'disabled'}. "
        "Leaderboard links update on refresh.", ephemeral=True)


async def start_tournament_service():
    global tournament_service, last_blue_team, last_red_team, queue_locked
    global queue_channel_id, last_teams_channel_id, last_teams_message_id, active_betting_id
    global queue_message_id, last_match_history_message_id, last_match_history_channel_id
    global last_teams_embed_description, active_queue_type, game_number
    if tournament_service is not None:
        return
    game = riot.pending_game()
    if game:
        state = game["snapshot"]
        # Queue recovery precedes tournament recovery. Keep evidence only for an exact match.
        import match_snapshot
        blue, red = state["blue"], state["red"]
        saved = last_blue_team + last_red_team
        checkpoint = match_snapshot.one(saved)

        def same_team(previous, pending):
            keys = ("discord_id", "assigned_role", "draft_captain", "captain_price", "series_id",
                    "primary_role", "secondary_role", "third_role", "rating", "role_ratings")
            return (len(previous) == len(pending) == 5 and
                    all(a.get(k) == b.get(k) for a, b in zip(previous, pending) for k in keys))

        if not (queue_snapshot_restored and queue_locked and not queue_test_mode
                and last_teams_message_id and last_teams_message_id == state.get("teams_message_id")
                and last_teams_channel_id == state["channel_id"] and match_guild_id() == state.get("guild_id")
                and checkpoint and active_queue_type == state.get("queue_type", active_queue_type)
                and same_team(last_blue_team, blue) and same_team(last_red_team, red)
                and match_snapshot.verified(checkpoint, active_queue_type, match_snapshot.positions(saved))):
            last_blue_team, last_red_team = blue, red
            if state.get("queue_type") in match_snapshot.MODES:
                active_queue_type = state["queue_type"]
                if type(state.get("game_number")) is int and state["game_number"] > 0:
                    game_number = state["game_number"]
        player_queue.update({p["discord_id"]: p for p in blue + red})
        queue_locked = True
        queue_channel_id = state.get("queue_channel_id") or state["channel_id"]
        queue_message_id = state.get("queue_message_id")
        last_teams_channel_id = state["channel_id"]
        if last_teams_message_id != state.get("teams_message_id") or not last_match_history_message_id:
            last_match_history_message_id = state.get("history_message_id")
            last_match_history_channel_id = state.get("history_channel_id")
        last_teams_message_id = state.get("teams_message_id")
        last_teams_embed_description = f"Tournament lobby code: `{game['code']}`"
        active_betting_id = state.get("betting_id")
    tournament_service = riot.TournamentService(resolve_tournament_result, draft_source=lambda: (captain_draft, game_number), profile_scope=seasonal_scope, moderate=website_moderate, sync_roles=website_sync_roles, join_queue=website_join_queue, leave_queue=website_leave_queue, queue_status=website_queue_status, ready_queue=website_queue_ready, voice=website_voice_channels, activity=lambda: {
        "queued": len(player_queue), "capacity": MAX_QUEUE_SIZE,
        "waitlist": len(waitlist_queue),
        "state": "In game" if queue_locked else "Ready check" if ready_check else "Queue open" if queue_message_id else "No active queue"
    })
    tournament_service.live_source = (bot, lambda: queue_snapshot() if queue_snapshot_restored else {})
    await tournament_service.start()


queue_snapshot_restored = False
queue_snapshot_task = None
last_queue_snapshot = None


def queue_snapshot():
    import lobby_host
    import result_votes
    committed = globals().get("committed_match")
    description = globals().get("last_teams_embed_description") if last_teams_message_id else None
    return {
        "other_game": globals().get("other_game"), "game_number": globals().get("game_number", 1),
        "result_votes": result_votes.snapshot(globals()),
        "lobby_hosts": lobby_host.snapshot(globals()),
        "replacement": getattr(bot, "replacement", None),
        "substitution_exception": getattr(bot, "substitution_exception", None),
        "revision": globals().get("match_revision", 0), "active_betting_id": globals().get("active_betting_id"),
        "committed_result": committed[1] if committed and committed[0] == last_teams_message_id else None,
        "embed_description": None if (description or "").startswith("Tournament lobby code:") else description,
        "players": player_queue, "waitlist": waitlist_queue,
        "draft_priority": getattr(bot, "draft_priority", None) if active_queue_type == "captains" and not queue_locked else None,
        "draft": captain_draft.saved if captain_draft and not queue_locked else None,
        "retired_checks": list(getattr(bot, "pending_ready_edits", {}).values()),
        "ready": None if captain_draft or (ready_check or {}).get("passed") else recovery.checkpoint(ready_check),
        "test_mode": queue_test_mode,
        "pending_team_post": globals().get("pending_team_post") if queue_locked and not last_teams_message_id else None,
        "queue_type": active_queue_type,
        "message_id": queue_message_id, "channel_id": queue_channel_id,
        "locked": queue_locked,
        "blue": last_blue_team, "red": last_red_team,
        "teams_channel": last_teams_channel_id, "teams_message": last_teams_message_id,
        "history_message": last_match_history_message_id, "history_channel": last_match_history_channel_id,
        "pending_results": pending_results,
        "test_voice_recalls": {key: end for key, end in test_voice_recalls.items() if end > time.time()},
        "voice": globals().get("voice_game") if last_teams_message_id else None,
        "started": queue_started_at.isoformat() if queue_started_at else None,
        "activity": queue_last_activity_at.isoformat() if queue_last_activity_at else None,
        "expires": queue_expire_at.isoformat() if queue_expire_at else None
    }


async def flush_queue_snapshot():
    """Capture only on the loop. Never let a slow write overwrite a later transition."""
    global last_queue_snapshot
    if not queue_snapshot_restored:
        return
    if not hasattr(bot, "queue_write_lock"):
        bot.queue_write_lock = asyncio.Lock()
    async with bot.queue_write_lock:
        payload = json.dumps(queue_snapshot())
        expected = last_queue_snapshot
        if payload == expected:
            return

        def write():
            with connect() as db:
                return db.execute(
                    "INSERT INTO bot_queue_state (id, payload) VALUES (1, %s) "
                    "ON CONFLICT (id) DO UPDATE SET payload = EXCLUDED.payload "
                    "WHERE bot_queue_state.payload = %s", (payload, expected)).rowcount

        start = asyncio.get_running_loop().time()
        worker = asyncio.create_task(asyncio.to_thread(write))
        try:
            changed = await asyncio.shield(worker)
        except asyncio.CancelledError:
            if await worker and expected == last_queue_snapshot:
                last_queue_snapshot = payload
            raise
        finally:
            bot.queue_write_ms = round((asyncio.get_running_loop().time() - start) * 1000)
        if expected != last_queue_snapshot:
            return  # A synchronous transition superseded this checkpoint.
        if not changed:
            raise OSError("Queue snapshot ownership changed")
        last_queue_snapshot = payload
        if voice := getattr(bot, "voice_service", None):
            voice.checkpoint(globals().get("voice_game"), queue_locked, last_teams_message_id)
        if panel := getattr(bot, "staff_dashboard", None):
            panel.wake.set()


def save_queue_snapshot(*, audit=None):
    global last_queue_snapshot
    if not queue_snapshot_restored:
        return
    payload = json.dumps(queue_snapshot())
    if payload == last_queue_snapshot:
        return
    with connect() as conn:
        if audit:
            if conn.execute("UPDATE bot_queue_state SET payload = %s WHERE id = 1 AND payload = %s",
                            (payload, last_queue_snapshot)).rowcount != 1:
                raise OSError("Queue snapshot ownership changed")
            audit(conn)
        else:
            conn.execute("INSERT INTO bot_queue_state (id, payload) VALUES (1, %s) "
                         "ON CONFLICT (id) DO UPDATE SET payload = EXCLUDED.payload", (payload,))
    last_queue_snapshot = payload
    if voice := getattr(bot, "voice_service", None):
        voice.checkpoint(globals().get("voice_game"), queue_locked, last_teams_message_id)
    if panel := getattr(bot, "staff_dashboard", None):
        panel.wake.set()


async def deliver_queue_notices():
    while not bot.is_closed():
        guild = bot.get_guild(membership_guild_id())
        try:
            if guild and bot.is_ready() and await penalties.deliver(guild):
                continue
        except (discord.HTTPException, psycopg.Error, OSError) as exc:
            logging.warning("Private queue notification deferred (%s)", type(exc).__name__)
        await asyncio.sleep(5)


async def monitor_ready_delivery():
    # Measure gateway responsiveness independently of slow signup API calls,
    # rank refreshes and database work in the persistence loop.
    last = time.monotonic()
    while True:
        check = ready_check
        await asyncio.sleep(2)
        now = time.monotonic()
        stalled = now - last > 10
        last = now
        if not check or check is not ready_check or check.get("passed"):
            continue
        try:
            if stalled or not bot.is_ready():
                check["uncertain"] = True
            if check.get("policy"):
                channel = bot.get_channel(queue_channel_id)
                if not channel or channel.guild.unavailable:
                    check["uncertain"] = True
                else:
                    check["eligible"].intersection_update(
                        penalties.opportunity(channel, check["roster"]))
        except Exception as exc:
            check["uncertain"] = True
            logging.warning("Ready monitoring interrupted (%s)", type(exc).__name__)


async def persist_queue_loop():
    last = time.monotonic()
    next_repair = last + 15
    repair = None
    while True:
        try:
            now = time.monotonic()
            bot.queue_tick_ms = round((now - last) * 1000)
            last = now
            if getattr(bot, "pending_ready_edits", None):
                await retry_retirements()
            await flush_queue_snapshot()
            draft = captain_draft
            if draft and draft.interrupted and not draft.mutex.locked():
                if time.time() >= draft.saved["expires"]:
                    await draft.on_timeout()
                elif time.time() >= getattr(draft, "retry_at", 0):
                    draft.retry_at = time.time() + 30
                    async with draft.mutex:
                        if draft.interrupted:
                            await draft.repair(False)
            await signup_sync.tick()
        except Exception as exc:
            if ready_check:
                ready_check["uncertain"] = True
            logging.warning("Queue persistence interrupted (%s)", type(exc).__name__)
        if last >= next_repair and (repair is None or repair.done()):
            # Keep slow Discord reads off the two-second signup checkpoint path.
            next_repair = last + 30
            repair = asyncio.create_task(retry_missing_match_posts())
        await asyncio.sleep(2)


async def retire_interrupted(check):
    with connect() as db:
        recovery.event(db, check, "Queue recovered after restart")
        recovery.event(db, check, "Interrupted check exempted", Reason="Worker restart")
    remember_retirement(retirement(check, "Ready Check Expired • Queue restored"))
    await retry_retirements(force=True)


async def resume_captain_draft(data):
    global captain_draft
    from draft_recovery import restore
    channel = bot.get_channel(queue_channel_id)
    if not channel or queue_locked or active_queue_type != "captains" or not queue_message_id:
        return False
    draft = CaptainDraftView(channel)
    if not restore(draft, data, queue_message_id, queue_test_mode, ROLES):
        draft.stop()
        return False
    captain_draft = draft
    restored = False
    try:
        if draft.started:
            await draft.resolve_missing_names()
        if draft.captains:
            await draft.load_solo_ranks()
        for delay in (0, 1, 3):
            if delay:
                await asyncio.sleep(delay)
            if captain_draft is not draft or queue_locked or set(player_queue) != set(draft.roster):
                return False
            try:
                message = await channel.fetch_message(data["message"])
                if message.author.id != bot.user.id:
                    return False
                draft.message = message
                draft.refresh_controls()
                embed = await draft.embed()
                remaining = data["expires"] - time.time()
                if (remaining <= 0 or captain_draft is not draft or queue_locked
                        or set(player_queue) != set(draft.roster)):
                    return False
                draft.timeout = remaining
                await message.edit(**pcl_ui.card(
                    split=True, content="Draft resumed. Continue here. Reopen Assign Roles if needed.",
                    embed=embed, view=draft, edit=True, allowed_mentions=discord.AllowedMentions.none()))
            except (discord.NotFound, discord.Forbidden):
                logging.warning("Saved draft message missing or inaccessible")
                break
            except (discord.HTTPException, OSError) as exc:
                logging.warning("Draft restoration interrupted (%s)", type(exc).__name__)
                continue
            if captain_draft is not draft or queue_locked:
                return False
            stop_queue_expire_task()
            draft.schedule_auction()
            restored = True
            return True
        # A validated checkpoint owns this signup even if Discord cannot
        # restore its message yet. Do not silently initiate another draft.
        if draft.auction_current() and data["expires"] > time.time():
            draft.interrupted = True
            stop_queue_expire_task()
            restored = True
            return True
        return False
    finally:
        if not restored:
            draft.stop()
            if captain_draft is draft:
                captain_draft = None


def saved_other_result(game):
    if game["queue_type"] != "mayram":
        return game.get("committed_result")
    with connect() as conn:
        completed = conn.execute(
            """SELECT winner, changes, (SELECT actor FROM pcl_audit_events WHERE guild=%s
               AND game=message_id AND action='Mayrams result' ORDER BY created LIMIT 1)
               FROM mayram_results WHERE message_id=%s""",
            (membership_guild_id() or 1515283503657259108, game["teams_message"])).fetchone()
    if completed:
        return mayram_summary(completed[0], json.loads(completed[1]), completed[2], other=game).to_dict()


async def restore_queue_snapshot():
    global pending_team_post, result_vote_state, lobby_hosts
    global other_game, game_number, match_revision, active_betting_id, last_teams_embed_description, committed_match
    global last_match_history_message_id, last_match_history_channel_id, pending_results
    global voice_game
    global active_queue_type, queue_test_mode
    global queue_snapshot_restored, queue_snapshot_task, last_queue_snapshot
    global player_queue, waitlist_queue, queue_message_id, queue_channel_id
    global queue_locked, queue_started_at, queue_last_activity_at, queue_expire_at
    global last_blue_team, last_red_team, last_teams_channel_id, last_teams_message_id
    if queue_snapshot_restored:
        return
    with connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS bot_queue_state "
                     "(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        recovery.setup_activity(conn)
        penalties.setup(conn)
        row = conn.execute("SELECT payload FROM bot_queue_state WHERE id = 1").fetchone()
    if row:
        last_queue_snapshot = row[0]
        state = json.loads(row[0])
        bot.pending_ready_edits = {item["message"]: item for item in state.get("retired_checks", [])}
        bot.replacement = state.get("replacement")
        bot.substitution_exception = state.get("substitution_exception")
        game_number = state.get("game_number", 1)
        match_revision = state.get("revision", 0)
        result_vote_state = state.get("result_votes", {})
        lobby_hosts = state.get("lobby_hosts", {})
        active_betting_id = state.get("active_betting_id")
        last_teams_embed_description = state.get("embed_description")
        other_game = state.get("other_game")
        if other_game:
            other_game["players"] = {int(uid): player for uid, player in other_game["players"].items()}
        active_queue_type = state.get("queue_type", "open")
        bot.draft_priority = state.get("draft_priority")
        queue_test_mode = state.get("test_mode", False)
        player_queue = {int(uid): player for uid, player in state["players"].items()}
        waitlist_queue = {int(uid): player for uid, player in state["waitlist"].items()}
        queue_message_id = state["message_id"]
        queue_channel_id = state["channel_id"]
        queue_locked = state["locked"]
        for roster in ([waitlist_queue] if queue_locked else [player_queue, waitlist_queue]):
            for uid in list(roster):
                if not queue_test_mode and not promotion_eligible(uid, roster[uid]):
                    del roster[uid]
                elif (not queue_test_mode and active_queue_type != "mayram"
                      and not state.get("draft") and "third_role" not in roster[uid]):
                    current = get_player(uid)
                    if current:
                        roster[uid] = queue_profile(current)
        last_blue_team = state.get("blue", [])
        last_red_team = state.get("red", [])
        last_teams_channel_id = state.get("teams_channel")
        last_teams_message_id = state.get("teams_message")
        pending_team_post = state.get("pending_team_post")
        last_match_history_message_id = state.get("history_message")
        last_match_history_channel_id = state.get("history_channel")
        pending_results = state.get("pending_results", {})
        voice_game = state.get("voice")
        test_voice_recalls.update(state.get("test_voice_recalls", {}))
        queue_started_at = datetime.fromisoformat(state["started"]) if state["started"] else None
        queue_last_activity_at = datetime.fromisoformat(state["activity"]) if state["activity"] else None
        queue_expire_at = datetime.fromisoformat(state["expires"]) if state["expires"] else None
    committed = state.get("committed_result") if row and queue_locked and last_teams_message_id else None
    if active_queue_type == "mayram" and queue_locked and last_teams_message_id:
        with connect() as conn:
            completed = conn.execute(
                """SELECT winner, changes, (SELECT actor FROM pcl_audit_events WHERE guild=%s
                   AND game=message_id AND action='Mayrams result' ORDER BY created LIMIT 1)
                   FROM mayram_results WHERE message_id=%s""",
                (membership_guild_id() or 1515283503657259108, last_teams_message_id)).fetchone()
        if completed:
            committed = mayram_summary(completed[0], json.loads(completed[1]), completed[2]).to_dict()
    if committed:
        committed_match = (last_teams_message_id, committed)
    finished_other = saved_other_result(other_game) if other_game else None
    queue_snapshot_restored = True
    if finished_other:
        async with result_lock:
            guild = bot.get_guild(membership_guild_id() or 1515283503657259108)
            if not guild:
                queue_snapshot_restored = False
                raise RuntimeError("Reconnect the server to deliver the saved match result.")
            if other_game.get("voice"):
                bot.voice_service.result(other_game["voice"])
            await finish_match(guild, discord.Embed.from_dict(finished_other), other=other_game)
    if committed:
        async with result_lock:
            guild = bot.get_guild(membership_guild_id() or 1515283503657259108)
            if not guild:
                queue_snapshot_restored = False
                raise RuntimeError("Reconnect the queue server to finish delivering the saved result.")
            if voice_game:
                bot.voice_service.result(voice_game)
                voice_game = None
            await finish_match(guild, discord.Embed.from_dict(committed))
    elif not queue_locked and not queue_message_id and queue_channel_id and (player_queue or waitlist_queue):
        channel = bot.get_channel(queue_channel_id)
        if channel:
            await create_queue_message(channel, replace_existing=False)
    if queue_message_id and not committed:
        if state.get("draft") and await resume_captain_draft(state["draft"]):
            await update_queue_message()
        else:
            if state.get("ready") and not (queue_locked and last_blue_team and last_red_team):
                await retire_interrupted(state["ready"])
            expiry = queue_expiration_timestamp()
            if expiry and datetime.now() >= expiry and not last_teams_message_id:
                await expire_queue_if_needed()
            else:
                if not queue_locked and not queue_test_mode:
                    refill_active_queue_from_waitlist()
                restart_queue_expire_task()
                await update_queue_message()
    bot.ready_delivery_task = asyncio.create_task(monitor_ready_delivery())
    queue_snapshot_task = asyncio.create_task(persist_queue_loop())
    if penalties.policy().enabled:
        asyncio.create_task(deliver_queue_notices())


website_mod_lock = asyncio.Lock()


async def website_moderate(discord_id, body):
    from aiohttp import web
    from database import get_all_player_ids
    global queue_locked, queue_expire_at
    panel = globals().get("queue_message_id")
    guild = bot.get_guild(1515283503657259108)
    if guild is None or not bot.is_ready():
        raise web.HTTPServiceUnavailable(text="Discord is reconnecting.")
    try:
        member = await guild.fetch_member(discord_id)
    except discord.NotFound:
        raise web.HTTPForbidden(text="Moderator access required.")
    except discord.HTTPException:
        raise web.HTTPServiceUnavailable(text="Could not verify Discord permissions.")
    if not any(role.id == 1515379329566245054 for role in member.roles):
        raise web.HTTPForbidden(text="Moderator access required.")
    async with website_mod_lock:
        if body is not None:
            action = body.get("action")
            if action in ("review80", "recover80"):
                import cleared_match
                return await cleared_match.handle(sys.modules[__name__], guild, member, body)
            if action == "start":
                if queue_message_id or player_queue or queue_locked:
                    raise web.HTTPConflict(text="A queue or game already exists.")
                channel = discord.utils.get(guild.text_channels, name=GAMETIME_CHANNEL_NAME)
                if channel is None:
                    raise web.HTTPConflict(text="#queues was not found.")
                if not await create_queue_message(channel, replace_existing=False, queue_type="open"):
                    raise web.HTTPConflict(text="Queue changed. Refresh and try again.")
            elif action == "cancel":
                async with result_lock, team_generation_lock, queue_creation_lock:
                    if not panel or panel != queue_message_id or body.get("queue_id") != str(panel):
                        raise web.HTTPConflict(text="Queue changed. Refresh and try again.")
                    if queue_locked:
                        raise web.HTTPConflict(text="Cannot cancel a game already in progress.")
                    await clear_5v5_queue_state_unlocked("Canceled by a website moderator.")
                    await delete_queue_message()
                await ensure_queue_launcher(repost=True)
            elif action == "remove":
                if not panel or panel != queue_message_id or body.get("queue_id") != str(panel):
                    raise web.HTTPConflict(text="Queue changed. Refresh and try again.")
                try:
                    uid = int(body.get("player_id"))
                except (TypeError, ValueError):
                    raise web.HTTPBadRequest(text="Invalid player.")
                await website_leave_queue(uid)
            elif action == "delete_player":
                try:
                    uid = int(body.get("player_id"))
                except (TypeError,ValueError):
                    raise web.HTTPBadRequest(text="Invalid player.")
                if body.get("confirm_id") != str(uid):
                    raise web.HTTPBadRequest(text="Confirm the player to remove.")
                existing = get_player(uid)
                if not existing:
                    raise web.HTTPNotFound(text="Player not found.")
                if in_active_game(uid):
                    raise web.HTTPConflict(text="Finish or clear the active game before removing this player.")
                try:
                    target = await guild.fetch_member(uid)
                except discord.NotFound:
                    target = None
                except discord.HTTPException:
                    raise web.HTTPServiceUnavailable(text="Could not check the player's Discord roles. Please retry.")
                if in_active_game(uid):
                    raise web.HTTPConflict(text="This player's game just started. Finish or clear it before removal.")
                if target:
                    names = set(RANK_ROLE_NAMES) | set(QUEUE_ROLE_BY_SELECTION.values()) | {VERIFIED_ROLE_NAME}
                    roles = [role for role in target.roles if role.name in names]
                    if roles:
                        try:
                            await target.remove_roles(*roles,reason=f"Signup removed by moderator {discord_id}")
                        except discord.HTTPException:
                            raise web.HTTPConflict(text="Cannot remove signup roles. Check bot Manage Roles permission and role order.")
                if in_active_game(uid):
                    raise web.HTTPConflict(text="This player's game just started. Finish or clear it before removal.")
                if not remove_player_from_database(uid):
                    raise web.HTTPNotFound(text="Player already removed.")
                await website_leave_queue(uid)
                await update_winrate_channel(guild)
            elif action == "rating":
                uid = body.get("player_id")
                ratings = body.get("ratings")
                try:
                    uid = int(uid)
                except (ValueError, TypeError):
                    raise web.HTTPBadRequest(text="Invalid player.")
                if not isinstance(ratings, dict) or set(ratings) != set(ROLES) or any(type(v) is not int or not 0 <= v <= 10000 for v in ratings.values()):
                    raise web.HTTPBadRequest(text="Provide all five lane ratings between 0 and 10000.")
                existing = get_player(uid)
                if not existing:
                    raise web.HTTPNotFound(text="Player not found.")
                from psycopg import sql
                with connect() as conn:
                    conn.execute("SELECT 1 FROM players WHERE discord_id=%s FOR UPDATE", (uid,))
                    prior = get_player(uid, transaction=conn)
                    if prior is None:
                        raise web.HTTPNotFound(text="Player not found.")
                    assignments = sql.SQL(', ').join(sql.SQL('{} = %s').format(sql.Identifier(role_column(role))) for role in ROLES)
                    conn.execute(sql.SQL('UPDATE players SET {} WHERE discord_id = %s').format(assignments), tuple(ratings[role] for role in ROLES) + (uid,))
                    rating = update_overall_rating_from_selected_roles(uid, transaction=conn)
                    staff_audit.record(conn, guild.id, discord_id, "Players", "Website rating adjustment",
                                       target=uid, source="Website",
                                       prior={"rating": prior["rating"], "role_ratings": prior["role_ratings"]},
                                       resulting={"rating": rating, "role_ratings": ratings})
                bot.leaderboard_post.request()
                target = guild.get_member(uid)
                if target:
                    await sync_member_rank_role(target, rating)
                refresh_player_in_queues(uid)
                await update_queue_message()
            else:
                raise web.HTTPBadRequest(text="Unknown moderator action.")
            if action != "rating":
                label = {"start": "Queue published", "cancel": "Queue cleared",
                         "remove": "Queue removal", "delete_player": "Player deleted"}[action]
                await staff_audit.observed(guild.id, discord_id, "Players" if action == "delete_player" else "Queue",
                                           label, source="Website", target=uid if action in ("remove", "delete_player") else None,
                                           outcome="recorded" if action == "remove" else "success")
        players = []
        for uid in get_all_player_ids():
            player = get_player(uid)
            if player:
                players.append({"id": str(uid), "name": player["name"], "rating": player["rating"], "rank": rank_for_rating(player["rating"]), "ratings": player["role_ratings"]})
        queue = website_queue_status(discord_id)
        queue["queue_id"] = str(queue_message_id) if queue_message_id else None
        queue["players"] = [{"id":str(uid),"name":p["name"],"rank":rank_for_rating(p["rating"]),"ready":bool(ready_check and uid in ready_check["confirmed"])} for uid,p in player_queue.items()]
        queue["waitlist"] = [{"id":str(uid),"name":p["name"],"rank":rank_for_rating(p["rating"])} for uid,p in waitlist_queue.items()]
        with connect() as conn:
            account_rows = conn.execute("SELECT w.discord_id, w.identity, p.name FROM website_profiles w LEFT JOIN players p ON p.discord_id::text = w.discord_id").fetchall()
        accounts = []
        for uid, identity_json, signup_name in account_rows:
            identity = json.loads(identity_json)
            accounts.append({"id":str(uid), "name":identity.get("name", "Discord user"),
                             "signup_completed":signup_name is not None, "signup_name":signup_name})
        import cleared_match
        return {"can_recover80": cleared_match.available() and can_set_roles(guild, member),
                "players": sorted(players, key=lambda p:p["name"].casefold()), "queue": queue,
                "accounts":sorted(accounts, key=lambda a:a["name"].casefold()),
                "rating_options": [{"value":rating,"label":rating_select_rank_label(rating)} for rating in range(EDIT_RATING_MIN, EDIT_RATING_MAX + 1, EDIT_RATING_STEP)]}


def website_queue_status(discord_id):
    from aiohttp import web
    if not bot.is_ready():
        raise web.HTTPServiceUnavailable()
    expiry = queue_expiration_timestamp()
    waiting = list(waitlist_queue)
    return {"signed_up": get_player(discord_id) is not None,
            "active": bool(queue_message_id), "locked": queue_locked,
            "in_other_game": queue_commands.in_game(globals().get("other_game"), discord_id),
            "queue_notice": penalties.private_status(discord_id),
            "queued": discord_id in player_queue,
            "waitlist_position": waiting.index(discord_id) + 1 if discord_id in waiting else None,
            "player_index": list(player_queue).index(discord_id) if discord_id in player_queue else None,
            "expires": expiry.timestamp() if expiry and not queue_locked else None,
            "ready_check": bool(ready_check and ready_check["deadline"] and discord_id in ready_check["players"]),
            "check_id": ready_check["id"] if ready_check and ready_check["deadline"] else None,
            "confirmed": bool(ready_check and discord_id in ready_check["confirmed"]),
            "deadline": ready_check["deadline"] if ready_check else None}


async def website_queue_ready(discord_id, check_id):
    from aiohttp import web
    check = ready_check
    if not bot.is_ready():
        raise web.HTTPServiceUnavailable()
    if not check or check_id != check["id"] or not await confirm_ready(check, discord_id):
        raise web.HTTPConflict(text="This ready check expired. Refresh to see the latest check.")


async def website_leave_queue(discord_id):
    from aiohttp import web
    from draft_departure import ASK_STAFF, protected
    if not bot.is_ready():
        raise web.HTTPServiceUnavailable(text="Discord bot is reconnecting.")
    if discord_id in player_queue and queue_locked:
        raise web.HTTPConflict(text="The game has started. You cannot leave this lineup.")
    if protected(globals(), discord_id):
        raise web.HTTPConflict(text=ASK_STAFF)
    changed = False
    if discord_id in player_queue:
        del player_queue[discord_id]
        cancel_ready_check()
        promote_next_waitlisted_player()
        changed = True
    if discord_id in waitlist_queue:
        del waitlist_queue[discord_id]
        changed = True
    if changed:
        touch_queue_activity()
    if not await update_queue_message():
        raise web.HTTPServiceUnavailable(text="Queue sync pending. Check your position before retrying.")


async def website_join_queue(discord_id):
    from aiohttp import web
    panel = queue_message_id
    guild = bot.get_guild(1515283503657259108)
    if guild is None or not bot.is_ready():
        raise web.HTTPServiceUnavailable(text="Discord bot is reconnecting.")
    member = guild.get_member(discord_id)
    if member is None:
        try:
            member = await guild.fetch_member(discord_id)
        except discord.NotFound:
            raise web.HTTPForbidden(text="Join the PCL Discord first.")
        except discord.HTTPException:
            raise web.HTTPServiceUnavailable(text="Discord is unavailable.")
    player = await asyncio.to_thread(get_player, discord_id)
    if player is None:
        raise web.HTTPForbidden(text="Complete /signup in Discord first.")
    if not queue_message_id:
        raise web.HTTPConflict(text="There is no active queue. Start one in Discord first.")
    if panel != queue_message_id:
        raise web.HTTPConflict(text="Queue changed. Refresh and try again.")
    mode = active_queue_type
    try:
        player = await asyncio.to_thread(prepare_queue_player, discord_id, player, member)
        if mode != active_queue_type or panel != queue_message_id or not bot.is_ready():
            raise web.HTTPConflict(text="Queue changed. Refresh and try again.")
        already_joined = discord_id in player_queue or discord_id in waitlist_queue
        place_queue_player(discord_id, player)
    except ValueError as exc:
        raise web.HTTPForbidden(text=str(exc))
    if not already_joined:
        touch_queue_activity()
    if not await update_queue_message():
        raise web.HTTPServiceUnavailable(text="Signup sync pending. Check your position or retry JOIN shortly.")
    if discord_id in player_queue:
        return "active"
    if discord_id in waitlist_queue:
        return "waitlist_locked" if queue_locked else "waitlist"
    raise web.HTTPConflict(text="Your position changed. Refresh the queue.")


async def website_sync_roles(discord_id, primary, secondary, third=None):
    from aiohttp import web
    guild = bot.get_guild(1515283503657259108)
    if guild is None or not bot.is_ready():
        raise web.HTTPServiceUnavailable(text="Discord bot is reconnecting.")
    member = guild.get_member(discord_id)
    if member is None:
        try:
            member = await guild.fetch_member(discord_id)
        except discord.NotFound:
            raise web.HTTPForbidden(text="Join the PCL Discord before changing roles.")
        except discord.HTTPException:
            raise web.HTTPServiceUnavailable(text="Discord is unavailable.")
    primary = "ADC" if primary == "Bot" else primary
    secondary = "ADC" if secondary == "Bot" else secondary
    third = "ADC" if third == "Bot" else third
    try:
        result = await save_signup_preferences(member, primary, secondary, third)
        if result is None:
            raise web.HTTPConflict(text="Use Sign Up in Discord for returning player review.")
        created, _, synced = result
    except LookupError:
        raise web.HTTPConflict(text="Player signup was not found.")
    if created:
        refresh_player_in_queues(discord_id)
        await update_queue_message()
    return bool(synced)


def website_voice_channels():
    guild = bot.get_guild(1515283503657259108)
    if guild is None or not bot.is_ready():
        return None
    verified = discord.utils.get(guild.roles, name="Verified")
    channels = []
    if guild.id == membership_guild_id() and not bot.voice_service.loaded:
        return None
    managed = bot.voice_service.managed
    for channel in guild.voice_channels:
        if voice_access.private_voice(channel, managed):
            continue
        permissions = channel.permissions_for(verified or guild.default_role)
        if not permissions.view_channel:
            continue
        channels.append({
            "id": str(channel.id), "name": channel.name, "position": channel.position,
            "members": [
                {"name": member.display_name,
                 "avatar_url": str(member.display_avatar.with_size(64))}
                for member in channel.members if not member.bot
            ]
        })
    def queue_members(players):
        result = []
        for uid, player in players.items():
            member = guild.get_member(int(uid))
            result.append({"name": member.display_name if member else player.get("name", "Player"),
                           "rank": rank_for_rating(player.get("rating", 0)),
                           "avatar_url": str(member.display_avatar.with_size(64)) if member else None})
        return result
    return {"channels": channels, "queue": {
        "capacity": MAX_QUEUE_SIZE,
        "type": active_queue_type, "label": QUEUE_TYPES[active_queue_type],
        "state": "In game" if queue_locked else "Ready check" if ready_check else "Queue open" if queue_message_id else "No active queue",
        "players": queue_members(player_queue), "waitlist": queue_members(waitlist_queue)
    }}


async def resolve_tournament_result(game, winner, match_id):
    guild = bot.get_guild(game["snapshot"]["guild_id"])
    async with result_lock:
        current = riot.pending_game()
        if not current or current["code"] != game["code"] or current["status"] != "pending":
            return
        channel = match_posts.history(guild)
        ctx = SimpleNamespace(channel=channel, guild=guild, send=channel.send if channel else None)
        if match_id:
            ctx._verified_tournament = True
            ctx._lane_performance = game.get("_lane_performance")
        if not await record_tournament_result(ctx, winner, current, match_id):
            raise riot.RiotError("Match history unavailable or match identity changed. Result deferred.")


async def record_tournament_result(ctx, winner, game, match_id=None):
    state = game["snapshot"]
    def lineup(players):
        return [(p["discord_id"], p.get("assigned_role")) for p in players]

    if (not ctx.guild or state.get("guild_id") != ctx.guild.id
            or state.get("channel_id") != last_teams_channel_id
            or lineup(state.get("blue", [])) != lineup(last_blue_team)
            or lineup(state.get("red", [])) != lineup(last_red_team)
            or state.get("teams_message_id") != last_teams_message_id
            or winner.lower() not in ("blue", "red") or not await check_result_channel(ctx)):
        return False
    with connect() as conn:
        if not conn.execute("""UPDATE riot_games SET status='processing', riot_match_id=%s
                WHERE code=%s AND status='pending'""", (match_id, game["code"])).rowcount:
            return False
    ctx.tournament_code = game["code"]
    try:
        if not await apply_result(ctx, winner):
            riot.set_status(game["code"], "needs_review")
            return False
    except Exception:
        # A delivery error after commit must never reopen a completed Riot match.
        with connect() as conn:
            conn.execute("UPDATE riot_games SET status='needs_review' WHERE code=%s AND status='processing'",
                         (game["code"],))
        raise
    return True


@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    if native_tickets is not None:
        try:
            await native_tickets.submit_message(message)
            if native_tickets.sandbox is not None:
                await native_tickets.sandbox.submit(message)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            native_tickets.error_message(exc)

    lowered_content = message.content.lower()

    for trigger, gif in TRIGGER_GIFS.items():
        if trigger not in lowered_content:
            continue
        try:
            if isinstance(gif, Path):
                attachment = discord.File(gif)
                try:
                    await message.reply(file=attachment, mention_author=False)
                finally:
                    attachment.close()
            else:
                await message.channel.send(gif)
        except (OSError, discord.HTTPException) as exc:
            logging.warning("Could not send chat GIF (%s)", type(exc).__name__)
        break

    await bot.process_commands(message)


async def open_signup(interaction, player_id, can_continue=None, *, test_save=None, initial=None, test_check=None):
    if interaction.user.id != player_id:
        await interaction.response.send_message("Only the intended player can sign up here.", ephemeral=True)
        return

    if test_save is None and awaiting_return(player_id, interaction.user):
        if native_tickets is None or interaction.guild_id != native_tickets.config.guild_id:
            await interaction.response.send_message("Contact PCL staff to review your return.", ephemeral=True)
        else:
            async def route(click):
                return await native_tickets.create(click, returning=True)
            await native_tickets.run_action(interaction, route)
        return

    embed = discord.Embed(
        title="League 5v5 Queue Role Signup",
        description=(
            "Choose three different roles in preference order.\n\n"
            "Staff will set your rank and ratings."
        ),
        color=COLOR_SUCCESS
    )

    embed.add_field(
        name="Roles",
        value=(
            f"{role_emoji('Top')} **Top**\n"
            f"{role_emoji('Jungle')} **Jungle**\n"
            f"{role_emoji('Mid')} **Mid**\n"
            f"{role_emoji('ADC')} **Bot**\n"
            f"{role_emoji('Support')} **Support**\n"
            f"{role_emoji('Fill')} **Fill**"
        ),
        inline=True
    )

    embed.add_field(
        name="How It Works",
        value=(
            "We strongly prioritize your first two roles.\n"
            "Your third role is a backup. Selecting Fill allows all five roles.\n"
            "All three roles count toward your Elo (50% / 40% / 10%)."
        ),
        inline=False
    )

    if test_save is not None:
        embed.title = "TEST MODE — " + embed.title
        embed.set_footer(text="Changes are saved only to this test session.")
    view = SignupView(player_id, can_continue, test_save=test_save, initial=initial, test_check=test_check)
    await interaction.response.send_message(ephemeral=True, **pcl_ui.card(embed=embed,
        view=view))


class SignupButton(discord.ui.Button):
    """Launch signup for a known player from a containing Discord view."""

    def __init__(self, player_id, *, can_continue=None):
        super().__init__(label="Sign Up", style=discord.ButtonStyle.primary)
        self.player_id = player_id
        self.can_continue = can_continue

    async def callback(self, interaction):
        await open_signup(interaction, self.player_id, self.can_continue)


@bot.hybrid_command(name="signup")
async def signup(ctx):
    if ctx.interaction:
        await open_signup(ctx.interaction, ctx.interaction.user.id)
    else:
        await ctx.send(
            "Use the Discord slash command `/signup` from the command popup to open the private role signup menu."
        )


@bot.hybrid_command(name="changeroles")
async def changeroles(ctx):
    player = get_player(ctx.author.id)

    if not player:
        await send_embed(
            ctx,
            "Profile Not Found",
            "You need to use `/signup` before changing roles.",
            COLOR_ERROR
        )
        return

    embed = discord.Embed(
        title="Change Role Preferences",
        description=(
            "Reorder your roles, then save. Fill allows every lane.\n\n"
            "**All three roles count toward your Elo (50% / 40% / 10%). Lane ratings and history are preserved.**"
        ),
        color=COLOR_PROFILE
    )

    embed.add_field(
        name="Current Roles",
        value=(
            f"Primary: {role_emoji(player['primary_role'])} **{role_display_name(player['primary_role'])}**\n"
            f"Secondary: {role_emoji(player['secondary_role'])} **{role_display_name(player['secondary_role'])}**\n"
            f"Third: **{player.get('third_role') or 'Choose at JOIN'}**"
        ),
        inline=False
    )

    if ctx.interaction:
        await ctx.interaction.response.send_message(ephemeral=True, **pcl_ui.card(embed=embed,
            view=RoleChangeView(player)))
    else:
        await ctx.send(**pcl_ui.card(embed=embed,
            view=RoleChangeView(player)))


@bot.command()
@commands.guild_only()
async def twitch(ctx):
    """Show generic Twitch links. The website authenticates each visitor separately."""
    from profile_card import twitch_buttons

    origin = getattr(tournament_service, "live_origin", None)
    if not origin:
        await ctx.send(**pcl_ui.card(content="PCL Live is currently unavailable."))
        return
    view = discord.ui.View(timeout=300)
    for button in twitch_buttons(origin):
        view.add_item(button)
    await ctx.send(**pcl_ui.card(
        content="### PCL Live\nSign in with your verified Discord account and choose **Connect Twitch** "
                "in your PCL profile. You can share on the website, in Discord, or both.",
        view=view,
    ))


@bot.command()
async def profile(ctx, member: discord.Member = None):
    member = member or ctx.author
    player = await asyncio.to_thread(get_player, member.id)

    if not player:
        await send_embed(ctx, "Profile Not Found", f"{member.display_name} has not signed up yet. Use `/signup`.", COLOR_ERROR)
        return

    view = await build_player_analytics(member, player, ctx.author.id)
    await send_analytics(ctx, view)


async def send_analytics(ctx, view):
    if isinstance(view, discord.ui.LayoutView):
        view.render()
        view.message = await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())
    else:
        view.message = await ctx.send(**pcl_ui.card(view.render(), view))


async def build_player_analytics(member, player, actor_id, *, initial="Overview"):
    import logging
    import captain_standings
    from profile_card import ProfileCard
    from seasonal_title_discord import profile_text
    lazy = initial in ("Synergy & Rivals", "Seasonal Titles")
    records = [] if lazy else await asyncio.to_thread(load_player_matches, member.id, member.display_name, player.get("name"))
    mayram = None
    if not lazy:
        try:
            mayram = await asyncio.to_thread(mayram_ratings.get_rating, member.id)
        except Exception:
            logging.warning("Mayrams profile lookup unavailable")
    try:
        url = await asyncio.to_thread(approved_profile_url, member.id)
    except (psycopg.Error, RuntimeError):
        url = None
    honours = None if initial == "Seasonal Titles" else await profile_text(member.id, getattr(member, "guild", None))
    try:
        player = dict(player, captain=await asyncio.to_thread(captain_standings.profile, member.id))
    except Exception:
        logging.warning("Captain profile unavailable")
    return ProfileCard(actor_id, member, player=player, records=records, mayram=mayram,
                       live_origin=getattr(globals().get("tournament_service"), "live_origin", None),
                       rank_icon=rank_emoji, role_icon=role_emoji, role_label=role_display_name,
                       url=url, honours=honours, lookup=approved_profile_url,
                       load_records=load_player_matches if lazy else None,
                       load_mayram=mayram_ratings.get_rating if lazy else None)


async def open_player_card(ctx, member, tab, board="Overview"):
    """Single-player shortcut commands keep the selected page and the full profile menu."""
    player = await asyncio.to_thread(get_player, member.id)
    if not player:
        return False
    view = await build_player_analytics(member, player, ctx.author.id, initial=tab)
    view.switch(tab)
    view.state.board = board
    if tab == "Synergy & Rivals":
        await view.relationships()
    else:
        view.report(view.header(), await seasonal_title_discord.collection(view.state))
    view.message = await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())
    return True



@profile.error
async def profile_error(ctx, error):
    original = getattr(error, "original", error)
    logging.error("Profile command failed: %s", original, exc_info=(type(original),original,original.__traceback__))
    if isinstance(error, commands.MemberNotFound):
        await ctx.send("I couldn't find that member. Try `!profile` or `!profile @player`.")
    elif isinstance(original, discord.Forbidden):
        try:
            await ctx.send("I need Send Messages and Embed Links permissions in this channel to display profiles.")
        except discord.Forbidden:
            pass
    else:
        await ctx.send("Couldn't load the profile. Staff can check the Railway logs for 'Profile command failed'.")


@bot.command()
async def queuepost(ctx, duration: str = None):
    duration_seconds = parse_queue_duration(duration)

    if duration and (duration_seconds is None or duration_seconds <= 0):
        await send_embed(
            ctx,
            "Invalid Queue Time",
            "Use a time like `30m`, `90m`, `2h`, or a plain number of minutes.",
            COLOR_ERROR
        )
        return

    try:
        async with result_lock, team_generation_lock:
            if not await create_queue_message(ctx.channel, replace_existing=True, duration_seconds=duration_seconds):
                return await ctx.send("Use the current ready check, draft or game. Start the next signup from #queues.")

        import staff_audit
        await staff_audit.observed(ctx.guild.id, ctx.author.id, "Queue", "Queue published", key=ctx.message.id)
        duration_text = (
            f"This queue is set for **{format_queue_duration(duration_seconds)}** and also expires after 1 hour without signup activity."
            if duration_seconds
            else "This queue expires after 1 hour without signup activity."
        )

        await ctx.send(delete_after=8, **pcl_ui.card(embed=discord.Embed(title='Queue Post Refreshed', description=f'A fresh queue post has been created. Any old queue post was removed if it still existed.\n\n{duration_text}', color=COLOR_SUCCESS)))
    except Exception as e:
        print(f"Queuepost error: {e}")

        await ctx.send(**pcl_ui.card(embed=discord.Embed(title='Queue Post Error', description='The bot could not create the queue post. Check that it has permission to send messages, embed links, and read message history in this channel.', color=COLOR_ERROR)))


@bot.command()
async def setqueuetime(ctx, duration: str):
    global queue_expire_at

    if not await require_admin(ctx):
        return

    if queue_message_id is None:
        await send_embed(ctx, "No Active Queue", "There is no active queue post to time.", COLOR_WARNING)
        return

    if pending_team_post or last_teams_message_id:
        return await ctx.send("The teams are already locked for this game.")
    duration_seconds = parse_queue_duration(duration)

    if duration_seconds is None or duration_seconds <= 0:
        await send_embed(
            ctx,
            "Invalid Queue Time",
            "Use a time like `30m`, `90m`, `2h`, or a plain number of minutes.",
            COLOR_ERROR
        )
        return

    cancel_ready_check()
    queue_expire_at = datetime.now() + timedelta(seconds=duration_seconds)
    restart_queue_expire_task()
    await update_queue_message()

    await staff_audit.observed(ctx.guild.id, ctx.author.id, "Queue", "Queue timer updated",
                               key=ctx.message.id, resulting={"seconds": duration_seconds})
    await send_embed(
        ctx,
        "Queue Timer Updated",
        f"The current queue will expire in **{format_queue_duration(duration_seconds)}** or after 1 hour without signup activity.",
        COLOR_SUCCESS
    )


@bot.command(name="queue")
async def show_queue(ctx):
    if not queue_message_id or not ctx.guild:
        return await ctx.send("No active signup here. Check the game launcher in the server.")
    link = f"https://discord.com/channels/{ctx.guild.id}/{queue_channel_id}/{queue_message_id}"
    await ctx.send(**pcl_ui.card(build_queue_embed(await panel_ranks(player_queue.values())), content=f"[Open live signup]({link})"))


@bot.command()
async def waitlist(ctx):
    if not waitlist_queue:
        await send_embed(ctx, "Waitlist", "No players are currently waiting.", COLOR_QUEUE)
        return

    panel = queue_message_id

    async def build(page):
        players = list(waitlist_queue.values())
        offset = (page-1)*10
        if panel != queue_message_id or offset >= len(players):
            return None
        lines = [clean_waitlist_line(n, player)
                 for n, player in enumerate(players[offset:offset+10], offset+1)]
        return discord.Embed(title=f"Waitlist • {len(players)} waiting • Page {page}",
                             description="\n".join(lines), colour=pcl_ui.TEAL)
    view = pcl_ui.Pager(ctx.author.id, 1, build) if len(waitlist_queue) > 10 else None
    message = await ctx.send(**pcl_ui.card(await build(1), view))
    if view:
        view.message = message


@bot.command()
async def clearqueue(ctx):
    if not await require_admin(ctx):
        return

    import staff_audit
    reply = getattr(getattr(ctx.message, "reference", None), "message_id", None)
    selection = queue_message_id, last_teams_message_id, match_revision
    async with result_lock, team_generation_lock:
        if reply and other_game and reply == other_game["history_message"]:
            if (ctx.channel.id != other_game["history_channel"] or not match_posts.allowed(ctx.guild, ctx.channel)
                    or other_game.get("committed_result")):
                return await match_posts.private(ctx, "Check the match status in #match-history.")
            match, number = other_game["teams_message"], other_game["game_number"]
            await refund_active_betting("Match cancelled.", other=other_game)
            cancelled = discord.Embed(title=f"Game #{number} cancelled", color=COLOR_WARNING)
            cancelled.set_footer(text=f"Cancelled by <@{ctx.author.id}>")
            await finish_match(ctx.guild, cancelled, other=other_game)
            await staff_audit.observed(ctx.guild.id, ctx.author.id, "Matches", "Match cancelled",
                                       key=ctx.message.id, game=match)
            return await ctx.send(f"Game #{number} cancelled. The other signup or match is unchanged.")
        if (selection != (queue_message_id, last_teams_message_id, match_revision)
                or (reply and reply not in (queue_message_id, last_match_history_message_id))
                or committed_match or (other_game and not queue_message_id)):
            return await ctx.send("Check the current signup or reply to the exact match in #match-history.")
        previous_game = last_teams_message_id
        refunded_bets = await clear_5v5_queue_state_unlocked("Queue was cleared.")
        await delete_queue_message()
        await update_queue_message()
        await ensure_queue_launcher(repost=True)
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "Matches" if previous_game else "Queue",
                               "Match cancelled" if previous_game else "Queue cleared",
                               key=ctx.message.id, game=previous_game)

    await send_embed(
        ctx,
        "Queue Cleared",
        (
            "The League 5v5 queue and waitlist have been reset. The old queue post was removed.\n"
            f"Refunded active bets: **{refunded_bets}**"
        ),
        COLOR_SUCCESS
    )


@bot.command()
async def addtestplayers(ctx):
    if not await require_admin(ctx):
        return

    if queue_locked or not queue_message_id:
        return await send_embed(ctx, "Test Players", "Open a signup before adding test players.", COLOR_WARNING)
    added = fill_queue_with_test_players()
    await update_queue_message()
    await send_embed(ctx, "Test Players Added", f"Added **{added}** test players. This queue is now in test mode and will not count results.", COLOR_SUCCESS)


def refill_active_queue_from_waitlist():
    """
    Promotes waitlisted players until the active queue is full again.
    """
    import draft_departure
    if draft_departure.waiting_for_sub(globals()):
        return draft_departure.refill(player_queue, waitlist_queue, promotion_eligible, bot.draft_priority)
    result = recovery.recover(player_queue, waitlist_queue, player_queue, promotion_eligible)
    player_queue.update(result.players)
    waitlist_queue.clear()
    waitlist_queue.update(result.waiting)
    return [player_queue[uid] for uid in result.promoted]


def clear_completed_game_players():
    """
    Removes the 10 players who just played from the active queue.
    Waitlisted players are promoted separately after result handling.
    """
    played_ids = set()

    for player in last_blue_team + last_red_team:
        played_ids.add(player["discord_id"])

    for discord_id in played_ids:
        player_queue.pop(discord_id, None)


def lane_balance_stats(blue_assigned, red_assigned):
    """
    Measures how fair each same-role lane matchup is after roles are assigned.
    """
    lane_diff = 0
    max_lane_diff = 0
    over_cap_total = 0
    over_cap_roles = []

    cap = blue_assigned[0].get("lane_cap", MAX_LANE_RATING_DIFF)
    for role in ROLES:
        blue_player = next(p for p in blue_assigned if p["assigned_role"] == role)
        red_player = next(p for p in red_assigned if p["assigned_role"] == role)

        diff = abs(role_rating(blue_player, role) - role_rating(red_player, role))

        lane_diff += diff
        max_lane_diff = max(max_lane_diff, diff)

        if diff > cap:
            over_by = diff - cap
            over_cap_total += over_by
            over_cap_roles.append(f"{role}: {diff}")

    return lane_diff, max_lane_diff, over_cap_total, over_cap_roles


def find_balanced_teams(players):
    from three_roles import balance
    return balance(players)


async def player_editor(ctx, member):
    if ctx.author.id != member.id:
        return ctx.author if await require_admin(ctx) else None
    if ctx.guild and member.guild.id == ctx.guild.id:
        actor = await ctx.guild.fetch_member(ctx.author.id)
        if actor.id == member.id and self_mgmt.grant(ctx.guild, actor):
            return actor
    await ctx.send("Administrative self-management requires an administrator.")
    return None


def apply_player_edit(guild, actor, uid, event_id, action, update, *values, recalculate=False, reason=None):
    """Commit the edit, derived overall and private self-audit together."""
    if not self_mgmt.allowed(guild, actor, uid, is_admin_member):
        raise TicketError("You cannot manage this player.")
    with connect() as db:
        if not db.execute("SELECT 1 FROM players WHERE discord_id=%s FOR UPDATE", (uid,)).fetchone():
            return None
        if db.execute("SELECT 1 FROM pcl_audit_events WHERE guild=%s AND request=%s",
                      (guild.id, event_id)).fetchone():
            return None
        event_key = f"player-edit:{guild.id}:{event_id}"
        if actor.id == uid and db.execute("SELECT 1 FROM ticket_activity WHERE event_key=%s", (event_key,)).fetchone():
            return None
        before = get_player(uid, transaction=db)
        if not update(uid, *values, transaction=db):
            return None
        if recalculate:
            update_overall_rating_from_selected_roles(uid, transaction=db)
        after = get_player(uid, transaction=db)
        staff_audit.edited(db, guild.id, actor.id, uid, event_id, action, before, after, reason)
        if actor.id == uid:
            changes = self_mgmt.audit(actor.id, uid)
            for key in ("rating", "rank", "primary_role", "secondary_role", "third_role", "role_ratings"):
                if before.get(key) != after.get(key):
                    changes[key.replace("_", " ").title()] = f"{before.get(key)} → {after.get(key)}"
            record_event(db, event_key, guild.id, action, changes)
    bot.leaderboard_post.request()
    return after


@bot.command()
async def edit(ctx, member: discord.Member):
    actor = await player_editor(ctx, member)
    if not actor:
        return

    player = get_player(member.id)

    if not player:
        await send_embed(
            ctx,
            "Player Not Found",
            f"{member.display_name} has not signed up yet. They need to use `/signup` first.",
            COLOR_ERROR
        )
        return

    await ctx.send(**pcl_ui.card(embed=build_edit_ratings_embed(member, player),
        view=EditRatingsView(member)))



@bot.command()
async def setrank(ctx, member: discord.Member, *, rank: str):
    actor = await player_editor(ctx, member)
    if not actor:
        return

    player = get_player(member.id)

    if not player:
        await send_embed(
            ctx,
            "Player Not Found",
            f"{member.display_name} has not signed up yet. They need to use `/signup` first.",
            COLOR_ERROR
        )
        return

    normalized_rank = normalize_rank(rank)

    if not normalized_rank:
        valid_ranks = ", ".join(RANK_RATINGS.keys())
        await send_embed(
            ctx,
            "Invalid Rank",
            f"Valid ranks are: {valid_ranks}",
            COLOR_ERROR
        )
        return

    new_rating = RANK_RATINGS[normalized_rank]
    updated = apply_player_edit(ctx.guild, actor, member.id, ctx.message.id, "Rank updated",
                                update_player_rank_manual, normalized_rank, new_rating)

    if not updated:
        await send_embed(ctx, "Update Failed", "Could not update that player's rank.", COLOR_ERROR)
        return

    refresh_player_in_queues(member.id)
    await update_queue_message()

    await send_embed(
        ctx,
        "Rank Updated",
        f"{rank_emoji(normalized_rank)} **{member.display_name}** is now **{normalized_rank}** with **{new_rating}** overall rating.",
        COLOR_SUCCESS
    )


@bot.command()
async def setrating(ctx, member: discord.Member, rating: int):
    actor = await player_editor(ctx, member)
    if not actor:
        return

    player = get_player(member.id)

    if not player:
        await send_embed(
            ctx,
            "Player Not Found",
            f"{member.display_name} has not signed up yet. They need to use `/signup` first.",
            COLOR_ERROR
        )
        return

    if rating < 0:
        await send_embed(ctx, "Invalid Rating", "Rating must be 0 or higher.", COLOR_ERROR)
        return

    updated = apply_player_edit(ctx.guild, actor, member.id, ctx.message.id, "Rating updated",
                                update_player_rating_manual, rating)

    if not updated:
        await send_embed(ctx, "Update Failed", "Could not update that player's rating.", COLOR_ERROR)
        return

    refresh_player_in_queues(member.id)
    await update_queue_message()

    await send_embed(
        ctx,
        "Rating Updated",
        f"**{member.display_name}** now has **{rating}** overall rating.",
        COLOR_SUCCESS
    )


def can_set_roles(guild, actor):
    from pcl_roles import ADMIN_ROLE_NAME

    return (guild is not None and guild.id == (membership_guild_id() or 1515283503657259108)
            and not actor.bot and actor.guild.id == guild.id
            and (actor.id == guild.owner_id or actor.guild_permissions.administrator
                 or any(r.name == ADMIN_ROLE_NAME and r.id != guild.id for r in actor.roles)))


@bot.command(aliases=["editroles"])
@commands.guild_only()
@commands.check(lambda ctx: can_set_roles(ctx.guild, ctx.author))
async def setroles(ctx, member: discord.Member, *roles: str):
    """Set a registered player's three PCL preferences in priority order."""
    import three_roles
    from pcl_ratings import normalized_preference

    guild = ctx.guild
    if not guild or member.guild.id != guild.id or not can_set_roles(guild, ctx.author):
        return await ctx.send("Use this command in the PCL server.")
    choices = tuple(normalized_preference(role) for role in roles)
    if len(choices) != 3 or not three_roles.registered(dict(zip(three_roles.KEYS, choices))):
        return await ctx.send("Use `!setroles @player Mid Jungle Top`. Pick three different roles in order "
                              "from Top, Jungle, Mid, Bot (ADC), Support and Fill.")

    async with signup_locks.setdefault(member.id, asyncio.Lock()):
        # Recheck privileges after waiting for any in-flight signup. Staff includes moderators.
        try:
            target = await guild.fetch_member(member.id)
            actor = await guild.fetch_member(ctx.author.id)
        except discord.HTTPException:
            return await ctx.send("I couldn't verify both server members. No roles changed.")
        if actor.id != ctx.author.id or not can_set_roles(guild, actor):
            return await ctx.send("Only PCL admins can edit another player's roles.")
        if target.id != member.id or target.guild.id != guild.id or target.bot:
            return await ctx.send("Choose a PCL player in this server.")
        if awaiting_return(target.id, target):
            return await ctx.send("Complete the player's return review before changing roles.")
        updated = apply_player_edit(guild, actor, target.id, ctx.message.id, "Role preferences updated",
                                    update_player_role_preferences_manual, *choices, recalculate=True)
        if not updated:
            return await ctx.send("No change saved. Check the player's signup and whether this request already ran.")

        refresh_player_in_queues(target.id)
        rank_ok = await sync_member_rank_role(target, updated["rating"])
        primary_ok = await sync_member_primary_queue_role(target, choices[0])
        queue_ok = await update_queue_message()

    summary = " → ".join(map(role_display_name, choices))
    message = f"Saved <@{target.id}>’s PCL roles in order **{summary}**."
    if not rank_ok or not primary_ok:
        message += " Discord role sync needs review. Check my role permissions."
    if queue_ok is False:
        message += " The queue display is still pending."
    await ctx.send(message, allowed_mentions=discord.AllowedMentions.none())


@setroles.error
async def setroles_error(ctx, error):
    if isinstance(error, commands.UserInputError):
        return await ctx.send("Mention a server member and three roles, for example `!setroles @player Mid Jungle Top`.")
    if isinstance(error, commands.NoPrivateMessage):
        return await ctx.send("Use this command in the PCL server.")
    if isinstance(error, commands.CheckFailure):
        return await ctx.send("Only PCL admins can edit another player's roles.")
    logging.error("PCL preference edit failed", exc_info=error)
    await ctx.send("I couldn't finish syncing. Check the player's saved roles before retrying.")


@bot.command()
async def setrolerating(ctx, member: discord.Member, role: str, rating: int):
    actor = await player_editor(ctx, member)
    if not actor:
        return

    player = get_player(member.id)

    if not player:
        await send_embed(
            ctx,
            "Player Not Found",
            f"{member.display_name} has not signed up yet. They need to use `/signup` first.",
            COLOR_ERROR
        )
        return

    normalized_role = normalize_role(role)

    if not normalized_role:
        await send_embed(
            ctx,
            "Invalid Role",
            f"Valid roles are: {valid_role_names()}",
            COLOR_ERROR
        )
        return

    if rating < 0:
        await send_embed(ctx, "Invalid Rating", "Rating must be 0 or higher.", COLOR_ERROR)
        return

    updated = apply_player_edit(ctx.guild, actor, member.id, ctx.message.id, "Role rating updated",
                                update_player_role_rating_manual, normalized_role, rating, recalculate=True)

    if not updated:
        await send_embed(ctx, "Update Failed", "Could not update that player's role rating.", COLOR_ERROR)
        return

    new_overall = updated["rating"]
    await sync_member_rank_role(member, new_overall)

    refresh_player_in_queues(member.id)
    await update_queue_message()

    await send_embed(
        ctx,
        "Role Rating Updated",
        (
            f"{role_emoji(normalized_role)} **{member.display_name}'s {role_display_name(normalized_role)}** rating is now **{rating}**.\n"
            f"Overall rating is now **{new_overall}** "
            f"({rank_emoji(rank_for_rating(new_overall))} **{rank_for_rating(new_overall)}**)."
        ),
        COLOR_SUCCESS
    )


@bot.command()
async def resetplayer(ctx, member: discord.Member):
    if not await require_admin(ctx):
        return

    player = get_player(member.id)

    if not player:
        await send_embed(
            ctx,
            "Player Not Found",
            f"{member.display_name} has not signed up yet.",
            COLOR_ERROR
        )
        return

    updated = reset_player_ratings_manual(member.id)

    if not updated:
        await send_embed(ctx, "Reset Failed", "Could not reset that player's ratings.", COLOR_ERROR)
        return

    import staff_audit
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "Players", "Player reset", target=member.id, key=ctx.message.id)
    new_overall = update_overall_rating_from_selected_roles(member.id)
    await sync_member_rank_role(member, new_overall)

    refresh_player_in_queues(member.id)
    await update_queue_message()

    normalized_rank = normalize_rank(player["rank"])
    base_rating = RANK_RATINGS[normalized_rank]

    await send_embed(
        ctx,
        "Player Reset",
        (
            f"{rank_emoji(normalized_rank)} **{member.display_name}** has been reset to **{normalized_rank}**.\n"
            f"Overall rating reset to **{base_rating}**.\n"
            "Role ratings, wins, and losses were reset. Signup choices were kept."
        ),
        COLOR_SUCCESS
    )


@bot.command()
async def clearhistory(ctx):
    if not await require_admin(ctx):
        return
    if globals().get("other_game"):
        return await ctx.send("Finish the concurrent matches before resetting shared data.")

    deleted_matches = clear_match_history_manual()
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "System", "Match history cleared", key=ctx.message.id)

    await send_embed(
        ctx,
        "Match History Cleared",
        f"Deleted **{deleted_matches}** match history entries. Player profiles and ratings were not changed.",
        COLOR_SUCCESS
    )


@bot.command()
async def resetallratings(ctx):
    if not await require_admin(ctx):
        return
    if globals().get("other_game"):
        return await ctx.send("Finish the concurrent matches before resetting shared data.")

    reset_count = reset_all_players_ratings_manual()
    bot.leaderboard_post.request()
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "System", "All ratings reset", key=ctx.message.id)

    player_queue.clear()
    waitlist_queue.clear()
    await update_queue_message()

    await send_embed(
        ctx,
        "All Ratings Reset",
        (
            f"Reset ratings, role ratings, wins, and losses for **{reset_count}** players.\n"
            "Player signup profiles were kept."
        ),
        COLOR_SUCCESS
    )


@bot.command()
async def convertratingscale(ctx, confirmation: str = None):
    if not await require_admin(ctx):
        return
    if globals().get("other_game"):
        return await ctx.send("Finish the concurrent matches before resetting shared data.")

    if confirmation != "CONFIRM":
        await send_embed(
            ctx,
            "Rating Scale Conversion Requires Confirmation",
            (
                "This converts all saved 5v5 overall and role ratings from the old scale "
                "to the new division scale.\n\n"
                "To continue, run `!convertratingscale CONFIRM`."
            ),
            COLOR_WARNING
        )
        return

    updated_count = convert_all_players_to_new_rating_scale()
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "System", "Rating scale converted", key=ctx.message.id)
    cancel_ready_check()
    player_queue.clear()
    waitlist_queue.clear()
    save_queue_snapshot()

    synced_count = 0
    conn = connect()
    cursor = conn.cursor()
    cursor.execute("SELECT discord_id FROM players")
    rows = cursor.fetchall()
    conn.close()

    for (discord_id,) in rows:
        player = get_player(discord_id)
        member = ctx.guild.get_member(discord_id) if ctx.guild else None

        if player and member:
            await sync_member_rank_role(member, player["rating"])
            synced_count += 1

    await update_queue_message()
    await update_winrate_channel(ctx.guild)

    await send_embed(
        ctx,
        "Rating Scale Converted",
        (
            f"Converted **{updated_count}** players to the new MMR scale.\n"
            f"Synced rank roles for **{synced_count}** players.\n\n"
            "The active queue and waitlist were cleared so everyone is using refreshed ratings."
        ),
        COLOR_SUCCESS
    )


@bot.command()
async def factoryreset(ctx, confirmation: str = None):
    global voice_game
    global queue_locked, last_blue_team, last_red_team, last_teams_message_id, last_teams_channel_id
    global last_match_history_message_id, last_match_history_channel_id, last_result_rollback
    global queue_test_mode, active_betting_id, pending_team_post

    if not await require_admin(ctx):
        return
    if globals().get("other_game"):
        return await ctx.send("Finish the concurrent matches before resetting shared data.")

    if confirmation != "CONFIRM":
        await send_embed(
            ctx,
            "Factory Reset Requires Confirmation",
            (
                "This permanently deletes all saved signups, ratings, coins, match history, "
                "season archives, and betting records.\n\n"
                "To continue, run `!factoryreset CONFIRM`."
            ),
            COLOR_WARNING
        )
        return

    counts = factory_reset_all_data()
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "System", "Factory reset", key=ctx.message.id)

    player_queue.clear()
    waitlist_queue.clear()

    queue_locked = False
    queue_test_mode = False

    last_blue_team = []
    last_red_team = []
    last_teams_message_id = None
    last_teams_channel_id = None
    last_match_history_message_id = None
    last_match_history_channel_id = None
    last_result_rollback = None
    active_betting_id = None
    voice_game = pending_team_post = None

    await delete_queue_message()
    await update_winrate_channel(ctx.guild)

    deleted_total = sum(counts.values())

    await send_embed(
        ctx,
        "Factory Reset Complete",
        (
            f"Deleted **{deleted_total}** saved records.\n\n"
            f"5v5 signups removed: **{counts['players']}**\n"
            f"5v5 matches removed: **{counts['matches']}**\n"
            f"Season archive records removed: **{counts['season_player_history'] + counts['season_match_history']}**\n"
            f"Betting records removed: **{counts['betting_matches'] + counts['bets'] + counts['betting_payouts']}**\n\n"
            "All players will need to use `/signup` again before joining the 5v5 queue."
        ),
        COLOR_SUCCESS
    )


@bot.command()
async def syncrankroles(ctx):
    if not await require_admin(ctx):
        return

    synced_count = 0

    conn = connect()
    cursor = conn.cursor()
    cursor.execute("SELECT discord_id FROM players")
    rows = cursor.fetchall()
    conn.close()

    for (discord_id,) in rows:
        new_overall = update_overall_rating_from_selected_roles(discord_id)
        member = ctx.guild.get_member(discord_id) if ctx.guild else None

        if member and new_overall is not None:
            await sync_member_rank_role(member, new_overall)
            synced_count += 1

    bot.leaderboard_post.request()
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "System", "Rank role maintenance",
                               outcome="recorded", key=ctx.message.id, resulting={"processed": synced_count})
    await send_embed(
        ctx,
        "Rank Roles Synced",
        f"Updated rank roles for **{synced_count}** players.",
        COLOR_SUCCESS
    )


@bot.command(aliases=["syncprimaryroles"])
async def syncqueueroles(ctx):
    if not await require_admin(ctx):
        return

    synced_count = 0
    missing_member_count = 0
    failed_players = []

    for discord_id in get_all_player_ids():
        player = get_player(discord_id)
        member = ctx.guild.get_member(discord_id) if ctx.guild else None

        if member is None:
            missing_member_count += 1
            continue

        if not player or not player.get("primary_role"):
            failed_players.append(str(discord_id))
            continue

        if await sync_member_primary_queue_role(member, player["primary_role"]):
            synced_count += 1
        else:
            failed_players.append(player.get("name", member.display_name))

    failed_text = ""
    if failed_players:
        preview = ", ".join(failed_players[:10])
        extra = "" if len(failed_players) <= 10 else f" and {len(failed_players) - 10} more"
        failed_text = f"\nCould not update: **{preview}{extra}**"

    await staff_audit.observed(ctx.guild.id, ctx.author.id, "System", "Queue role maintenance",
                               outcome="recorded", key=ctx.message.id, resulting={"processed": synced_count})
    await send_embed(
        ctx,
        "Queue Roles Synced",
        (
            f"Updated primary Discord queue roles for **{synced_count}** signed-up players.\n"
            f"Skipped **{missing_member_count}** signed-up players who are not currently in this server."
            f"{failed_text}"
        ),
        COLOR_SUCCESS if not failed_players else COLOR_WARNING
    )




@bot.command(aliases=["cleanupverified", "removeunverified"])
async def removeunverifiedsignups(ctx):
    if not await require_admin(ctx):
        return

    verified_role = discord.utils.get(ctx.guild.roles, name=VERIFIED_ROLE_NAME) if ctx.guild else None

    if verified_role is None:
        await send_embed(
            ctx,
            "Verified Role Missing",
            f"I could not find a role named `{VERIFIED_ROLE_NAME}`.",
            COLOR_ERROR
        )
        return

    signed_up_ids = set(get_all_player_ids())
    removed_count = 0
    skipped_count = 0
    failed_members = []

    async for member in ctx.guild.fetch_members(limit=None):
        if member.bot or verified_role not in member.roles:
            continue

        if member.id in signed_up_ids:
            skipped_count += 1
            continue

        try:
            await member.remove_roles(
                verified_role,
                reason="League bot signup verification cleanup"
            )
            import staff_audit
            await staff_audit.observed(ctx.guild.id, ctx.author.id, "Players", "Verification removed", target=member.id,
                                        key=f"remove-verified:{ctx.message.id}:{member.id}")
            removed_count += 1
        except discord.Forbidden:
            failed_members.append(member.display_name)
        except Exception as e:
            print(f"Could not remove Verified from {member} ({member.id}): {e}")
            failed_members.append(member.display_name)

    failed_text = ""
    if failed_members:
        preview = ", ".join(failed_members[:10])
        extra = "" if len(failed_members) <= 10 else f" and {len(failed_members) - 10} more"
        failed_text = f"\nFailed to update: **{preview}{extra}**"

    await send_embed(
        ctx,
        "Verified Role Cleanup Complete",
        (
            f"Removed `{VERIFIED_ROLE_NAME}` from **{removed_count}** members who have not used `/signup`.\n"
            f"Kept `{VERIFIED_ROLE_NAME}` on **{skipped_count}** signed-up members."
            f"{failed_text}"
        ),
        COLOR_SUCCESS if not failed_members else COLOR_WARNING
    )


@bot.command()
async def removeplayer(ctx, *, target: str):
    if not await require_admin(ctx):
        return

    player = find_player_for_removal(target)

    if not player:
        await send_embed(
            ctx,
            "Player Not Found",
            f"No saved player found for `{target}`. Use a mention, Discord ID, or exact saved player name.",
            COLOR_ERROR
        )
        return

    discord_id = player["discord_id"]
    display_name = player["name"]

    if in_active_game(discord_id):
        return await send_embed(ctx, "Player In Game", "Finish or clear the active game before removing this player.", COLOR_ERROR)

    removed = remove_player_from_database(discord_id)

    if not removed:
        await send_embed(
            ctx,
            "Remove Failed",
            f"Could not remove **{display_name}** from the database.",
            COLOR_ERROR
        )
        return

    import staff_audit
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "Players", "Player deleted", target=discord_id, key=ctx.message.id)
    player_queue.pop(discord_id, None)
    waitlist_queue.pop(discord_id, None)
    if not queue_locked:
        refill_active_queue_from_waitlist()
    await update_queue_message()
    await update_winrate_channel(ctx.guild)

    await send_embed(
        ctx,
        "Player Removed",
        (
            f"Removed **{display_name}** from the database.\n"
            "They will need to use `/signup` again if they want to play."
        ),
        COLOR_SUCCESS
    )


@bot.command()
async def removeplayerid(ctx, discord_id: int):
    if not await require_admin(ctx):
        return

    player = get_player(discord_id)

    if not player:
        await send_embed(
            ctx,
            "Player Not Found",
            f"No player found with ID `{discord_id}`.",
            COLOR_ERROR
        )
        return

    if in_active_game(discord_id):
        return await send_embed(ctx, "Player In Game", "Finish or clear the active game before removing this player.", COLOR_ERROR)

    removed = remove_player_from_database(discord_id)

    if not removed:
        await send_embed(
            ctx,
            "Remove Failed",
            f"Could not remove **{player['name']}** from the database.",
            COLOR_ERROR
        )
        return

    import staff_audit
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "Players", "Player deleted", target=discord_id, key=ctx.message.id)
    player_queue.pop(discord_id, None)
    waitlist_queue.pop(discord_id, None)
    if not queue_locked:
        refill_active_queue_from_waitlist()
    await update_queue_message()
    await update_winrate_channel(ctx.guild)

    await send_embed(
        ctx,
        "Player Removed",
        (
            f"Removed **{player['name']}** from the database.\n"
            "They will need to use `/signup` again if they want to play."
        ),
        COLOR_SUCCESS
    )

@bot.command()
async def lockqueue(ctx):
    global queue_locked

    if not await require_admin(ctx):
        return

    queue_locked = True
    stop_queue_expire_task()
    await update_queue_message()
    import staff_audit
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "Queue", "Queue locked", key=ctx.message.id)
    await send_embed(ctx, "Queue Locked", "The active queue is now locked. New players will be placed on the waitlist.", COLOR_WARNING)


@bot.command()
async def unlockqueue(ctx):
    global queue_locked

    if not await require_admin(ctx):
        return

    if last_teams_message_id or pending_team_post:
        return await ctx.send("Finish the active match in #match-history or cancel it before unlocking.")
    queue_locked = False
    touch_queue_activity()
    promoted = refill_active_queue_from_waitlist()
    await update_queue_message()

    import staff_audit
    await staff_audit.observed(ctx.guild.id, ctx.author.id, "Queue", "Queue unlocked", key=ctx.message.id)
    if promoted:
        promoted_names = ", ".join(player["name"] for player in promoted)
        await send_embed(ctx, "Queue Unlocked", f"The queue is open again. Promoted from waitlist: {promoted_names}", COLOR_SUCCESS)
    else:
        await send_embed(ctx, "Queue Unlocked", "The queue is open again.", COLOR_SUCCESS)



class ManageOPGGModal(discord.ui.Modal, title="Approve public OP.GG profile"):
    def __init__(self, member, staff_id, current_url):
        super().__init__(timeout=300)
        self.member = member
        self.staff_id = staff_id
        self.current_url = current_url
        self.url = discord.ui.TextInput(label="Staff-reviewed OP.GG URL", default=current_url, max_length=500,
                                       placeholder="Highest qualifying Solo/Duo account for this player")
        self.add_item(self.url)

    async def on_submit(self, interaction):
        if (interaction.user.id != self.staff_id or interaction.guild is None
                or interaction.guild.id != self.member.guild.id):
            await interaction.response.send_message("This account review is no longer available to you.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            actor = await interaction.guild.fetch_member(interaction.user.id)
            if (actor.id != self.staff_id or not self_mgmt.allowed(
                    interaction.guild, actor, self.member.id, is_admin_member)):
                await interaction.followup.send("Only authorized staff can approve public OP.GG profiles.", ephemeral=True)
                return
            await interaction.guild.fetch_member(self.member.id)
            url = approve_profile(self.member.id, actor.id, self.url.value, self.current_url,
                                  guild_id=interaction.guild.id, proof=self_mgmt.grant(interaction.guild, actor))
        except ProfileLinkError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        except (discord.HTTPException, psycopg.Error) as exc:
            logging.warning("Public OP.GG profile approval failed (%s)", type(exc).__name__)
            await interaction.followup.send("Could not save the approved profile. Check that both members are in the server and retry.", ephemeral=True)
            return
        await interaction.followup.send(f"Approved public OP.GG profile for <@{self.member.id}>: <{url}>.",
                                        ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def sync_return(member, actor_id, player):
    from pcl_ratings import normalized_preference

    import return_roles

    return_roles.required(member.guild, player)
    primary = normalized_preference(player["primary_role"])
    if not await sync_member_rank_role(member, player["rating"]):
        raise TicketError("Rank role sync failed. Check role hierarchy and Manage Roles.")
    if not await sync_member_primary_queue_role(member, primary):
        raise TicketError("Queue role sync failed. Check role hierarchy and Manage Roles.")
    fresh = await member.guild.fetch_member(member.id)
    return_roles.confirm(fresh, player, verified=False)
    if fresh.id != member.id or fresh.joined_at != member.joined_at or fresh.is_timed_out():
        raise TicketError("Membership changed.")
    await assign_verified(fresh, actor_id)


async def refresh_return(guild):
    if membership_monitor:
        membership_monitor.refresh_pending = True
        await membership_monitor.flush(guild)


async def assign_verified(member, actor_id):
    role = discord.utils.get(member.guild.roles, name=VERIFIED_ROLE_NAME)
    if role is None:
        raise TicketError("Verified role missing. Check server role configuration.")
    if role in member.roles:
        return False
    await member.add_roles(role, reason=f"League verification by staff {actor_id}")
    return True


def rating_service(guild_id, target, *, editor_message=None):
    editor = editor_message is not None
    if native_tickets is None and os.getenv("NATIVE_TICKETS_ENABLED", "").lower() == "true":
        raise TicketError("Restore native tickets before approving ratings so evidence can be checked.")

    async def refresh(member):
        refresh_player_in_queues(member.id)
        if editor:
            try:
                await editor_message.edit(**pcl_ui.card(embed=build_edit_ratings_embed(member, get_player(member.id)),
                    view=EditRatingsView(member),
                    edit=True))
            except (discord.HTTPException, psycopg.Error) as exc:
                logging.warning("Reopen editor for current ratings (%s)", type(exc).__name__)
        try:
            await update_queue_message()
            await refresh_membership_boards(member.guild)
        except (discord.HTTPException, psycopg.Error) as exc:
            logging.warning("Rating display refresh pending (%s)", type(exc).__name__)

    return RatingApplication(guild_id, target, native_tickets,
                             is_admin_member if editor else native_tickets.is_staff,
                             sync_member_rank_role, assign_verified, refresh, editor=editor, approve_check=is_admin_member)


class EditRatingsView(pcl_ui.View):
    def __init__(self, target_member):
        super().__init__(timeout=300)
        self.target_member = target_member
        self.selected_roles = {}
        self.selected_ratings = {}
        self.reasons = {}

    @discord.ui.button(label="Rating reason", row=3)
    async def rating_reason(self, interaction, button):
        editor = self
        owner = interaction.user.id

        def allowed(i):
            return (i.guild and i.guild.id == editor.target_member.guild.id and i.user.id == owner
                    and not editor.is_finished()
                    and self_mgmt.allowed(i.guild, i.user, editor.target_member.id, is_admin_member))

        class Reason(discord.ui.Modal, title="Next role rating adjustment"):
            note = discord.ui.TextInput(label="Optional reason", required=False, max_length=120)

            async def on_submit(self, i):
                if not allowed(i):
                    return await i.response.send_message("Editor access required.", ephemeral=True)
                editor.reasons[owner] = self.note.value
                await i.response.send_message("Applies to your next role rating change here.", ephemeral=True)

        if not allowed(interaction):
            return await interaction.response.send_message("Editor access required.", ephemeral=True)
        await interaction.response.send_modal(Reason())

    async def set_role_rating(self, interaction: discord.Interaction, role: str, rating: int):
        guild = interaction.guild
        actor = await guild.fetch_member(interaction.user.id) if guild and guild.id == self.target_member.guild.id else None
        if (not actor or actor.id != interaction.user.id
                or not self_mgmt.allowed(guild, actor, self.target_member.id, is_admin_member)):
            await interaction.response.send_message(
                "Staff access required. Self-management requires an administrator.",
                ephemeral=True
            )
            return

        player = get_player(self.target_member.id)

        if not player:
            await interaction.response.send_message(
                "That player is not in the database yet. Have them use `/signup` first.",
                ephemeral=True
            )
            return

        updated = apply_player_edit(guild, actor, self.target_member.id, interaction.id, "Role rating updated",
                                    update_player_role_rating_manual, role, rating, recalculate=True,
                                    reason=self.reasons.pop(actor.id, None))

        if not updated:
            await interaction.response.send_message(
                f"Could not update {self.target_member.display_name}'s {role} rating.",
                ephemeral=True
            )
            return

        new_overall = updated["rating"]
        await sync_member_rank_role(self.target_member, new_overall)

        refresh_player_in_queues(self.target_member.id)
        await update_queue_message()

        updated_player = get_player(self.target_member.id)
        embed = build_edit_ratings_embed(self.target_member, updated_player)

        await interaction.response.edit_message(**pcl_ui.card(embed=embed,
            view=self,
            edit=True))

    @discord.ui.select(
        placeholder="Choose role to edit",
        options=[
            role_option("Top"),
            role_option("Jungle"),
            role_option("Mid"),
            role_option("ADC"),
            role_option("Support")
        ],
        row=0
    )
    async def role_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if (not interaction.guild or interaction.guild.id != self.target_member.guild.id
                or not self_mgmt.allowed(interaction.guild, interaction.user, self.target_member.id, is_admin_member)):
            await interaction.response.send_message(
                "Staff access required. Self-management requires an administrator.",
                ephemeral=True
            )
            return

        self.selected_roles[interaction.user.id] = select.values[0]

        await interaction.response.send_message(
            f"Selected role: **{role_display_name(self.selected_roles[interaction.user.id])}**.",
            ephemeral=True
        )

    @discord.ui.select(
        placeholder="Choose new rating",
        options=rating_select_options(),
        row=1
    )
    async def rating_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if (not interaction.guild or interaction.guild.id != self.target_member.guild.id
                or not self_mgmt.allowed(interaction.guild, interaction.user, self.target_member.id, is_admin_member)):
            await interaction.response.send_message(
                "Staff access required. Self-management requires an administrator.",
                ephemeral=True
            )
            return

        rating = self.selected_ratings[interaction.user.id] = int(select.values[0])

        await interaction.response.send_message(
            f"Selected rating: **{rank_for_rating(rating)} - {rating}**.",
            ephemeral=True
        )

    @discord.ui.button(label="Apply Rating", style=discord.ButtonStyle.primary, row=2)
    async def apply_rating_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = self.selected_roles.get(interaction.user.id)
        rating = self.selected_ratings.get(interaction.user.id)
        if role is None or rating is None:
            await interaction.response.send_message(
                "Choose both a role and a rating first.",
                ephemeral=True
            )
            return

        await self.set_role_rating(interaction, role, rating)

    @discord.ui.button(label="Set Peak Rank", style=discord.ButtonStyle.secondary, row=2)
    async def peak_button(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            service = rating_service(self.target_member.guild.id, self.target_member.id,
                                     editor_message=interaction.message)
            ticket = service.active()
            context = await service.peak_context(interaction, ticket)
            await open_peak_rating(interaction, service, ticket, context)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            await interaction.followup.send(TicketService.error_message(exc), ephemeral=True)

    @discord.ui.button(label="Assign Verified", style=discord.ButtonStyle.success, row=2)
    async def assign_verified_button(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            service = rating_service(self.target_member.guild.id, self.target_member.id,
                                     editor_message=interaction.message)
            await service.verify_only(interaction)
            message = f"Verified confirmed for <@{self.target_member.id}>."
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            message = TicketService.error_message(exc)
        await interaction.followup.send(message, ephemeral=True)

    @discord.ui.button(label="Check Ranked History", style=discord.ButtonStyle.secondary, row=3)
    async def history_button(self, interaction, button):
        # Use the same private staff authorization and evidence snapshot as the calculator.
        await self.peak_button.callback(interaction)

    @discord.ui.button(label="Manage OP.GG", emoji="🔗", style=discord.ButtonStyle.secondary, row=2)
    async def manage_opgg(self, interaction, button):
        if (interaction.guild is None or interaction.guild.id != self.target_member.guild.id
                or not self_mgmt.allowed(interaction.guild, interaction.user, self.target_member.id, is_admin_member)):
            await interaction.response.send_message("Staff access required. Self-approval requires an administrator.", ephemeral=True)
            return
        current_url = approved_profile_url(self.target_member.id)
        await interaction.response.send_modal(ManageOPGGModal(self.target_member, interaction.user.id, current_url))



class InteractionResultContext:
    """
    Adapt the signup panel to the existing team generation command.
    """
    def __init__(self, interaction):
        self.interaction = interaction
        self.author = interaction.user
        self.guild = interaction.guild
        self.channel = interaction.channel
        self.message = interaction.message

    async def send(self, *args, **kwargs):
        return await self.interaction.followup.send(*args, **kwargs)


@bot.command()
async def teams(ctx):
    if not ctx.guild or ctx.channel.id != queue_channel_id or ctx.channel.name != GAMETIME_CHANNEL_NAME:
        return await ctx.send("Generate teams from the current signup in #queues.")
    async with team_generation_lock:
        if getattr(ctx, "interaction", None) and ctx.message.id != queue_message_id:
            return await ctx.send("Use the current signup in #queues.")
        await generate_teams(ctx)


async def generate_teams(ctx, drafted=None, *, open_vote=None):
    """
    Lock the lineup and publish separate team and result surfaces.
    """
    global pending_team_post, last_blue_team, last_red_team, queue_locked
    global last_match_history_message_id, last_match_history_channel_id, match_revision
    global last_teams_embed_title, last_teams_embed_description
    global active_queue_type, captain_draft

    if queue_locked:
        await send_embed(ctx, "Game Already Started", "Teams have already been generated.", COLOR_WARNING)
        return

    if open_vote is not None:
        # Use the exact displayed plan only inside a validated confirmation or
        # one-click admin action. Never add synthetic Yes votes to the ballot.
        import draft_vote
        if (drafted is not None or open_vote is not captain_draft or not open_vote.vote_current()
                or not open_vote.format_vote.confirming):
            return False
        admin = getattr(ctx, "vote_admin", None)
        if admin is not None:
            if open_vote.format_vote.passed or not draft_vote.is_vote_admin(admin, open_vote.channel.guild):
                return False
        elif not open_vote.format_vote.passed or open_vote.format_vote.yes < draft_vote.NEEDED:
            return False
    elif active_queue_type == "captains" and drafted is None and captain_draft is not None:
        await ctx.send("Captains are drafting. Finish the draft and assign roles first.")
        return
    if open_vote is None and not queue_test_mode and len(player_queue) == MAX_QUEUE_SIZE and drafted is None:
        if ready_check is None or not ready_check.get("passed") or not check_current(ready_check):
            await start_ready_check(ctx.channel)
            return

    cap = None
    signup_mode = active_queue_type
    if len(player_queue) < MAX_QUEUE_SIZE:
        await send_embed(
            ctx,
            "Not Enough Active Players",
            f"Need exactly {MAX_QUEUE_SIZE} active players. Current active queue: **{len(player_queue)}/{MAX_QUEUE_SIZE}**.",
            COLOR_WARNING
        )
        return

    if active_queue_type == "captains" and drafted is None and open_vote is None:
        confirmed_ids = None if queue_test_mode else (ready_check or {}).get("players")
        await start_captain_draft(ctx.channel, confirmed_ids=confirmed_ids)
        return

    players = list(player_queue.values())[:MAX_QUEUE_SIZE]
    if open_vote is not None:
        plan = open_vote.format_vote.offer
        best_blue, best_red = [[dict(p, queue_opened_as_captains=True) for p in team]
                               for team in (plan.blue, plan.red)]
        for player in best_blue + best_red:
            player.pop("draft_captain", None)
            player.pop("captain_price", None)
    elif drafted is not None:
        if not all(drafted.confirmed):
            await ctx.send("Both captains must confirm their teams first.")
            return
        if drafted is not captain_draft or set(player_queue) != set(drafted.roster):
            await ctx.send("The queue changed. Start a new ready check before drafting again.")
            return
        if (not queue_test_mode and globals().get("membership_monitor") is not None
                and any(queued_return(uid) for uid in player_queue)):
            await ctx.send("A player is unavailable. Ask staff to review the roster before confirming.")
            return False
        import three_roles
        if (not all(len(x) == 5 for x in drafted.assignments)
                or not three_roles.possible(player_queue, drafted.teams, drafted.assignments)):
            await ctx.send("The selected roles cannot complete both teams. Review assignments.")
            return False
        best_blue, best_red = [[dict(player_queue[assignment[role]],assigned_role=role) for role in ROLES] for assignment in drafted.assignments]
        # Copy the final captains onto match rosters only, after all replacements.
        for team, captain in zip((best_blue, best_red), drafted.captains):
            for player in team:
                player["draft_captain"] = player["discord_id"] == captain
        if getattr(drafted, "auction", None) and drafted.auction["bids"]:
            uid, price = drafted.auction["bids"][-1]
            if uid in drafted.captains:
                next(p for p in best_blue + best_red if p["discord_id"] == uid)["captain_price"] = price
    elif active_queue_type == "mayram":
        if not queue_test_mode:
            players = [dict(p, **mayram_ratings.get_rating(p["discord_id"])) for p in players]
        total = sum(p["rating"] for p in players)
        indices = min(itertools.combinations(range(len(players)),5), key=lambda ids:abs(total - 2*sum(players[i]["rating"] for i in ids)))
        best_blue = [dict(p) for i,p in enumerate(players) if i in indices]
        best_red = [dict(p) for i,p in enumerate(players) if i not in indices]
    else:
        import queue_substitution
        cap = (queue_substitution.exception_cap(signup_sync.app)
               if getattr(globals().get("bot"), "substitution_exception", None) else None)
        if (ready_check or {}).get("gap_plan"):
            # Materialize only the reviewed pairing, never a blanket wider cap.
            # The ordinary check_current guard below binds the exact ratings.
            plan = ready_check["gap_plan"]
            sides = [[dict(player_queue[p["discord_id"]], assigned_role=p["assigned_role"],
                           lane_cap=p["lane_cap"]) for p in side] for side in plan[:2]]
            plan = (*sides, *plan[2:])
        elif cap is None:
            plan = await asyncio.to_thread(find_balanced_teams, players)
        else:
            import three_roles
            plan = await asyncio.to_thread(three_roles.balance, players, substitution_cap=cap)
            if cap != queue_substitution.exception_cap(signup_sync.app):
                return False
        if not plan or players != list(player_queue.values()) or (not queue_test_mode and
                (not ready_check or not ready_check.get("passed") or not check_current(ready_check))):
            await ctx.send("Waiting for ten compatible players within the 500 MMR lane limit.")
            return False
        best_blue, best_red, rating_diff, lane_diff, role_penalty_total = plan

    import match_snapshot
    tournament_code = None
    if riot.enabled() and not queue_test_mode and active_queue_type != "mayram":
        try:
            tournament_code = await riot.create_game({
                "blue": best_blue, "red": best_red, "channel_id": ctx.channel.id,
                "guild_id": ctx.guild.id, "game_number": game_number,
                "queue_type": match_snapshot.tournament_mode(active_queue_type, best_blue + best_red)
            })
        except riot.RiotError as exc:
            await send_embed(ctx, "Tournament Setup Needed", str(exc), COLOR_WARNING)
            return False

    if open_vote is not None:
        # Never switch modes before tournament setup has succeeded. Commit
        # under the same generation lock and checkpoint as a regular match.
        if not open_vote.vote_current() or (
                admin is not None and not draft_vote.is_vote_admin(admin, open_vote.channel.guild)):
            return False
        active_queue_type = "open"
        captain_draft = None
        open_vote.completed = True
        open_vote.stop()
    if globals().get('queue_started_at') and not queue_test_mode:
        elapsed = (datetime.now() - queue_started_at).total_seconds()
        for participant in best_blue + best_red:
            participant["community_wait"] = max(0, round(elapsed))
    if not queue_test_mode and active_queue_type in match_snapshot.MODES:
        # Match-only copies keep private evidence off signups and the Riot recovery copy.
        best_blue, best_red = [dict(p) for p in best_blue], [dict(p) for p in best_red]
        if drafted is not None:
            import draft_record
            draft_record.attach(drafted, best_blue, best_red)
        match_snapshot.lock(best_blue, best_red, active_queue_type, exception_cap=cap, signup_mode=signup_mode)
    last_blue_team = best_blue
    last_red_team = best_red
    queue_locked = True
    stop_queue_expire_task()
    last_match_history_channel_id = last_match_history_message_id = None
    match_revision = globals().get("match_revision", 0) + 1
    pending_team_post = dict(panel=queue_message_id, channel=ctx.channel.id,
                             number=globals().get("game_number", 1), tournament=bool(tournament_code))
    save_queue_snapshot()
    await update_queue_message()

    last_teams_embed_title = "PCL Match Ready"
    last_teams_embed_description = (
        f"Tournament lobby code: `{tournament_code}`\nJoin using this code and keep the displayed Blue/Red teams."
        if tournament_code else None
    )
    ranks = await panel_ranks(last_blue_team + last_red_team)
    match_snapshot.panel(last_blue_team + last_red_team, ranks)
    embed = build_teams_embed(
        ranks=ranks,
        title=last_teams_embed_title,
        description=last_teams_embed_description
    )

    # Button followups are webhooks. Always use the bot-owned channel transport.
    msg = await ctx.channel.send(embed=embed, nonce=f"team:{pending_team_post['panel']}",
                                 allowed_mentions=discord.AllowedMentions.none())
    # Record Discord's ID before any other await, including the staff audit.
    checkpoint_team_post(ctx.guild.id, ctx.channel.id, msg.id, drafted)
    if (not await post_generated_teams_to_match_history(ctx.guild) and getattr(ctx, "author", None)
            and is_admin_member(ctx.author)):
        await match_posts.private(ctx)

    import staff_audit
    if not staff_audit.REQUEST.get() and getattr(getattr(ctx, "guild", None), "id", None):
        await staff_audit.observed(ctx.guild.id, getattr(getattr(ctx, "author", None), "id", None),
                                   "Matches", "Teams generated", game=last_teams_message_id)

    if not queue_test_mode and active_queue_type != "mayram":
        await open_betting_for_current_match(ctx.guild)
        predictions = globals().get("prediction_service")
        if predictions and ctx.guild.id == predictions.scope_id:
            await predictions.open(ctx.guild, msg, globals().get("game_number", 1))

    if tournament_code:
        with connect() as conn:
            conn.execute("UPDATE riot_games SET snapshot=snapshot || %s::jsonb WHERE code=%s", (
                json.dumps({"betting_id": active_betting_id, "teams_message_id": msg.id,
                            "queue_message_id": queue_message_id, "queue_channel_id": queue_channel_id,
                            "history_message_id": last_match_history_message_id,
                            "history_channel_id": last_match_history_channel_id}), tournament_code
            ))
    elif "other_game" in globals() and not other_game:
        try:
            await ensure_queue_launcher(repost=True)
        except (discord.HTTPException, psycopg.Error, OSError) as exc:
            logging.warning("Second signup launcher unavailable (%s)", type(exc).__name__)


@bot.command()
async def swap(ctx, player_one_arg: str, player_two_arg: str):
    async with result_lock:
        await swap_players(ctx, player_one_arg, player_two_arg, override_open_lanes=True)


async def swap_players(ctx, player_one_arg, player_two_arg, *, react=True, match_id=None,
                       override_open_lanes=False):
    """
    Lets staff manually adjust generated teams.
    Active bets are refunded because team membership or roles may change.
    """
    global last_teams_embed_title, last_teams_embed_description, match_revision

    if not await require_admin(ctx):
        return

    # The dashboard pins the message it reviewed. A command must identify one
    # complete pair, never combine rosters or guess between reused test IDs.
    games = []
    if queue_locked and last_teams_message_id and last_blue_team and last_red_team:
        games.append((None, last_teams_message_id))
    if other_game and other_game.get("locked") and other_game.get("teams_message"):
        games.append((other_game, other_game["teams_message"]))
    if not games:
        await send_embed(
            ctx,
            "No Active Teams",
            "Use `!teams` before swapping players.",
            COLOR_WARNING
        )
        return

    matches = []
    for game, post in games:
        if match_id is not None and post != match_id:
            continue
        first = find_player_by_swap_arg(player_one_arg, other=game)
        second = find_player_by_swap_arg(player_two_arg, other=game)
        if first and second and first[-1]["discord_id"] != second[-1]["discord_id"]:
            matches.append((game, post, first, second))
    if len(matches) != 1:
        await send_embed(
            ctx,
            "Cannot Identify One Match",
            "Use two distinct mentions, IDs or unique names from the same match. "
            "For duplicate test rosters, select the match in the staff dashboard.",
            COLOR_ERROR
        )
        return

    other, post, first, second = matches[0]
    if first[3].get("series_id"):
        await ctx.send("Rematches keep their original teams and roles.")
        return
    if ((last_result_rollback or {}).get("last_teams_message_id") == post
            or (committed_match and committed_match[0] == post) or (other or {}).get("committed_result")):
        await ctx.send("A result is already being recorded for this match.")
        return
    if other is None and (team_generation_lock.locked() or riot.pending_game()):
        await ctx.send("Teams cannot be changed during generation or while a tournament code is active.")
        return
    mode = active_queue_type if other is None else other["queue_type"]
    if mode == "mayram":
        await ctx.send("Mayrams does not use assigned roles. Swaps are unavailable.")
        return

    team_one_name, team_one, index_one, player_one = first
    team_two_name, team_two, index_two, player_two = second
    player_one_display = player_swap_display(ctx, player_one)
    player_two_display = player_swap_display(ctx, player_two)

    player_one_old_role = player_one["assigned_role"]
    player_two_old_role = player_two["assigned_role"]

    import three_roles
    # Only the staff command opts in. The numbered dashboard still checks both limits.
    bypass = override_open_lanes and mode == "open"
    if not bypass and any(
        "third_role" in p and r not in three_roles.allowed(p)
        for p, r in ((player_one, player_two_old_role), (player_two, player_one_old_role))
    ):
        return await ctx.send("Swap blocked. Both players must be eligible for their new roles.")
    if not bypass and player_one.get("lane_cap"):
        trial = [[dict(p) for p in team] for team in ((other["blue"], other["red"]) if other else (last_blue_team, last_red_team))]
        for team in trial:
            for n, p in enumerate(team):
                if p["discord_id"] == player_one["discord_id"]:
                    team[n] = dict(player_two, assigned_role=player_one_old_role)
                elif p["discord_id"] == player_two["discord_id"]:
                    team[n] = dict(player_one, assigned_role=player_two_old_role)
        if lane_balance_stats(*trial)[1] > player_one["lane_cap"]:
            return await ctx.send("Swap blocked by the lane MMR limit.")

    await refund_active_betting("Teams were adjusted.", other=other)

    if team_one_name == team_two_name:
        # Same team swap: players keep their team, but trade roles.
        team_one[index_one]["assigned_role"] = player_two_old_role
        team_two[index_two]["assigned_role"] = player_one_old_role

        swap_description = (
            f"{player_one_display} and {player_two_display} swapped roles on "
            f"**{team_one_name.capitalize()} Team**.\n"
            f"{player_one_display}: {role_emoji(player_one_old_role)} **{player_one_old_role}** "
            f"→ {role_emoji(player_two_old_role)} **{player_two_old_role}**\n"
            f"{player_two_display}: {role_emoji(player_two_old_role)} **{player_two_old_role}** "
            f"→ {role_emoji(player_one_old_role)} **{player_one_old_role}**"
        )

    else:
        # Cross-team swap: players switch teams, but the role slots stay on each side.
        # This keeps each team at one Top, one Jungle, one Mid, one Bot, and one Support.
        team_one[index_one], team_two[index_two] = team_two[index_two], team_one[index_one]

        team_one[index_one]["assigned_role"] = player_one_old_role
        team_two[index_two]["assigned_role"] = player_two_old_role

        swap_description = (
            f"{player_one_display} and {player_two_display} swapped teams.\n"
            f"{player_one_display} moved to **{team_two_name.capitalize()} Team** "
            f"as {role_emoji(player_two_old_role)} **{player_two_old_role}**.\n"
            f"{player_two_display} moved to **{team_one_name.capitalize()} Team** "
            f"as {role_emoji(player_one_old_role)} **{player_one_old_role}**."
        )

    if other is None:
        last_teams_embed_title = "PCL Match Ready"
        last_teams_embed_description = swap_description
        match_revision += 1
        voice = globals().get("voice_game")
    else:
        other["embed_description"] = swap_description
        other["revision"] = other.get("revision", 0) + 1
        voice = other.get("voice")
    import match_snapshot
    match_snapshot.note_swap((other["blue"] + other["red"]) if other else (last_blue_team + last_red_team),
                             player_one["discord_id"], player_two["discord_id"], bypass)
    # Persist both rosters and invalidate old result confirmations before
    # fetching OP.GG ranks or waiting on any Discord edit.
    save_queue_snapshot()
    updated = await update_teams_message(other=other)
    if not updated:
        logging.warning("Original team card unavailable. Retaining game identity.")
    await sync_history(ctx.guild, other=other)
    if voice:
        try:
            bot.voice_service.swapped(voice)
        except Exception as exc:
            voice_lobbies.failure("swap", exc)
    await open_betting_for_current_match(ctx.guild, other=other)
    import staff_audit
    if not staff_audit.REQUEST.get() and getattr(getattr(ctx, "guild", None), "id", None):
        await staff_audit.observed(ctx.guild.id, getattr(getattr(ctx, "author", None), "id", None),
                                   "Matches", "Players swapped", game=post)
    if updated and react:
        await ctx.message.add_reaction("✅")
    return True

def build_short_rating_formula(lobby_average, base_rating_change):
    return (
        f"**Lobby Avg:** {lobby_average}  •  "
        f"**Base:** ±{base_rating_change}  •  "
        f"**Range:** {MIN_RATING_CHANGE}-{MAX_RATING_CHANGE}"
    )


@bot.command()
async def result(ctx, winner: str):
    if not match_posts.allowed(ctx.guild, ctx.channel):
        await check_result_channel(ctx)
        return
    if not await require_admin(ctx):
        return
    generation = last_teams_message_id, match_revision
    second = globals().get("other_game")
    second_revision = second and second["revision"]
    reply = getattr(getattr(getattr(ctx, "message", None), "reference", None), "message_id", None)
    async with result_lock:
        if (generation != (last_teams_message_id, match_revision) or second is not globals().get("other_game")
                or (second and second_revision != second["revision"])):
            return await match_posts.private(ctx, "The active match changed. Review #match-history.")
        if second and ((reply and reply == second["history_message"]) or (not reply and not last_teams_message_id)):
            return await record_other_result(ctx, winner, second)
        if (second or reply) and (not reply or reply != last_match_history_message_id):
            return await match_posts.private(ctx, "Use the winner buttons or reply to the correct match card with !result blue or !result red.")
        if winner.lower() not in ("blue", "red") or not last_blue_team or not last_red_team:
            await record_result(ctx, winner)
            return
        game = riot.pending_game() if active_queue_type != "mayram" else None
        if game and game["status"] in ("processing", "needs_review"):
            await ctx.send("A previous result was interrupted. Review ratings before clearing this game.")
            return
        if game:
            await record_tournament_result(ctx, winner, game)
        else:
            await record_result(ctx, winner)


def mayram_summary(winner, changes, actor, *, other=None):
    ratings = {int(row["id"]): (row["rating"], row["change"]) for row in changes}
    return build_match_history_teams_embed(winner=winner, actor=actor, changes=ratings, other=other)


def result_summary(winner, actor, rating_changes, lobby_average, base_rating_change,
                   blue_rating, red_rating, promoted_players, demotions, *, other=None):
    embed = build_match_history_teams_embed(winner=winner, actor=actor, changes=rating_changes, other=other)
    embed.add_field(name="Match Rating Info", value=build_short_rating_formula(lobby_average, base_rating_change))
    embed.add_field(name="Team ratings", value=f"Blue {blue_rating} • Red {red_rating}")

    if promoted_players:
        promotion_lines = []

        for promotion in promoted_players:
            promotion_lines.append(
                f"<@{promotion['discord_id']}> promoted to "
                f"{rank_emoji(promotion['new_rank'])} **{promotion['new_rank']}** "
                f"on {role_emoji(promotion['role'])} **{promotion['role']}** "
                f"({promotion['old_rating']} → {promotion['new_rating']})"
            )

        embed.add_field(
            name="Rank Promotions",
            value="\n".join(promotion_lines),
            inline=False
        )

    if demotions:
        embed.add_field(name="Rank Demotions", value="\n".join(demotions), inline=False)

    return embed


async def record_result(ctx, winner: str):
    if not await check_result_channel(ctx):
        return False
    return await apply_result(ctx, winner)


async def apply_result(ctx, winner: str, *, other=None):
    """
    Records the winner, updates ratings and streaks, settles betting,
    awards coins, clears played users from queue, and prepares rollback data.
    """
    global voice_game, last_result_rollback, active_betting_id, committed_match

    if not match_posts.allowed(ctx.guild, ctx.channel):
        await match_posts.private(ctx)
        return False
    winner = winner.lower()

    if winner not in ["blue", "red"]:
        await send_embed(ctx, "Invalid Result", "Use `!result blue` or `!result red`.", COLOR_ERROR)
        return

    # Keep the selected match explicit across every Discord await. The current
    # signup, its teams and its voice rooms may belong to a different game.
    scope = {} if other is None else {"other": other}
    blue = last_blue_team if other is None else other["blue"]
    red = last_red_team if other is None else other["red"]
    mode = active_queue_type if other is None else other["queue_type"]
    teams_id = last_teams_message_id if other is None else other["teams_message"]
    testing = queue_test_mode if other is None else other.get("test_mode", False)
    voice = globals().get("voice_game") if other is None else other.get("voice")
    if other is not None and (other is not globals().get("other_game") or not other.get("locked")
                              or not teams_id or other.get("committed_result")):
        await ctx.send("This game is no longer awaiting a result.")
        return False
    if not blue or not red:
        await send_embed(ctx, "No Teams Found", "Use `!teams` before recording a result.", COLOR_WARNING)
        return

    actor = getattr(getattr(ctx, "author", None), "id", None)
    if testing:
        last_result_rollback = None
        await refund_active_betting("Test result ignored.", **scope)
        embed = build_match_history_teams_embed(winner=winner, actor=actor, **scope)
        if voice and voice.get("test_mode") and voice["id"] == teams_id:
            try:
                deadline = bot.voice_service.result(voice)
                if deadline:
                    # No competitive result exists for the recovery worker to query.
                    for key, end in list(test_voice_recalls.items()):
                        if end <= time.time():
                            del test_voice_recalls[key]
                    test_voice_recalls[str(voice["id"])] = deadline
                    embed.add_field(name=voice_lobbies.FIELD,
                                    value=f"Voice rooms close and players return to General <t:{deadline}:R>", inline=False)
            except Exception as exc:
                voice_lobbies.failure("test_result", exc)
        if other is None:
            voice_game = None
        else:
            other["voice"] = None
        await finish_match(ctx.guild, embed, **scope)
        return True

    series = (rematch_discord.options(sys.modules[__name__], ctx, other, teams_id, mode, blue, red, winner)
              if globals().get("rematch_service") else None)
    if mode == "mayram":
        try:
            changes = mayram_ratings.record(teams_id,
                [p["discord_id"] for p in blue], [p["discord_id"] for p in red],
                winner, calculate_streak_rating_change, guild=ctx.guild.id,
                community_roster=blue + red, actor=actor, **({"series": series} if series else {}))
        except ValueError as exc:
            await ctx.send(str(exc))
            return False
        last_result_rollback = None
        await finish_match(ctx.guild, mayram_summary(winner, changes, actor, **scope), **scope)
        return True

    # Save the current match and queue state so !rollback can undo a wrong result.
    pending_rollback = {
        "game_number": other["game_number"] if other else globals().get("game_number", 1),
        "mode": mode,
        "winner": winner,
        "other": copy.deepcopy(other),
        "blue_team": copy.deepcopy(blue),
        "red_team": copy.deepcopy(red),
        "player_queue": copy.deepcopy(player_queue if other is None else other["players"]),
        "waitlist_queue": copy.deepcopy(waitlist_queue if other is None else other.get("waitlist", {})),
        "queue_locked": queue_locked if other is None else other["locked"],
        "queue_channel_id": queue_channel_id if other is None else other["channel_id"],
        "queue_message_id": queue_message_id if other is None else other["message_id"],
        "last_teams_message_id": teams_id,
        "last_teams_channel_id": last_teams_channel_id if other is None else other["teams_channel"],
        "last_match_history_message_id": last_match_history_message_id if other is None else other["history_message"],
        "last_match_history_channel_id": last_match_history_channel_id if other is None else other["history_channel"],
        "player_changes": [],
        "match_id": None,
        "betting_id": active_betting_id if other is None else other.get("active_betting_id"),
        "coin_rewards": []
    }

    blue_rating = sum(role_rating(p, p["assigned_role"]) for p in blue)
    red_rating = sum(role_rating(p, p["assigned_role"]) for p in red)

    lobby_players = blue + red
    lobby_average = round(
        sum(role_rating(p, p["assigned_role"]) for p in lobby_players) / len(lobby_players)
    )

    base_rating_change = BASE_RATING_CHANGE

    if winner == "blue":
        winning_team = blue
        losing_team = red
    else:
        winning_team = red
        losing_team = blue

    rating_changes = {}
    promoted_players = []
    demotions = []

    blue_names = [f"{role_emoji(p['assigned_role'])} {role_display_name(p['assigned_role'])}: {p['name']}" for p in blue]
    red_names = [f"{role_emoji(p['assigned_role'])} {role_display_name(p['assigned_role'])}: {p['name']}" for p in red]

    if len({p["discord_id"] for p in lobby_players}) != len(lobby_players):
        await ctx.send("A player appears twice in the roster. No result was recorded.")
        return

    # Commit the result and counters together. Capture prior streaks while rows are locked.
    # Do not await Discord or change the previous rollback slot inside this transaction.
    sync = []
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(737015204303)")
        import match_snapshot
        saved_match_id = save_match(
            teams_message_id=teams_id, result_source=match_snapshot.classify(ctx, teams_id, winner),
            measurements=getattr(ctx, "_lane_performance", None),
            assignments=lobby_players, mode=mode, game_number=pending_rollback["game_number"],
            history_message_id=pending_rollback["last_match_history_message_id"],
            winner=winner, blue_team=blue_names, red_team=red_names, blue_rating=blue_rating,
            red_rating=red_rating, rating_change=base_rating_change, transaction=conn,
            result_message_id=teams_id or pending_rollback["last_match_history_message_id"],
        )
        if saved_match_id is not None:
            if series:
                rematch_store.record(conn, **series)
            import captain_auction as auction
            if auction.enabled() or any("captain_price" in p for p in lobby_players):
                auction.settle(conn, ctx.guild.id, saved_match_id, lobby_players,
                               {p["discord_id"] for p in winning_team})
                pending_rollback["captain_coins"] = True
                if globals().get("prediction_service") and teams_id:
                    import coin_pools
                    pending_rollback["predictions"] = coin_pools.finish(
                        conn, ctx.guild.id, teams_id, winner, saved_match_id)
            import community_store
            community_store.game(conn, ctx.guild.id, saved_match_id, mode, winner,
                                 lobby_players, blue_rating, red_rating, blue[0].get("lane_cap", MAX_LANE_RATING_DIFF))
            observations = wrapped_store.before_result(conn, lobby_players)
            for team, won in ((winning_team, True), (losing_team, False)):
                for player in team:
                    uid, role = player["discord_id"], player["assigned_role"]
                    change = dict(discord_id=uid, assigned_role=role,
                                  wins_delta=-int(won), losses_delta=-int(not won))
                    delta, _ = update_player_after_match(uid, role, won=won, transaction=conn, previous=change)
                    change["role_rating_delta"] = -delta
                    pending_rollback["player_changes"].append(change)
                    if won:
                        promotion = check_role_promotion(player, role, delta)
                        if promotion:
                            promoted_players.append(promotion)
                    else:
                        before = role_rating(player, role)
                        after = rank_for_rating(before + delta)
                        if delta < 0 and after != rank_for_rating(before):
                            demotions.append(f"<@{uid}> • {role_display_name(role)} → {after}")
                    rating_changes[uid] = (None, delta)
                    sync.append((uid, update_overall_rating_from_selected_roles(uid, transaction=conn)))

            wrapped_store.after_result(conn, observations, saved_match_id)
            import result_fix
            result_fix.remember(conn, ctx.guild.id, saved_match_id, pending_rollback)
            import staff_audit
            staff_audit.record(conn, getattr(ctx.guild, "id", None), getattr(getattr(ctx, "author", None), "id", None),
                               "Matches", "Match result", game=saved_match_id, resulting={"winner": winner},
                               key=f"result:{saved_match_id}")

            embed = result_summary(winner, actor, rating_changes, lobby_average,
                                   base_rating_change, blue_rating, red_rating, promoted_players, demotions, **scope)
            # Embed.to_dict shares the field list with the live card. Keep the
            # recovery checkpoint stable when voice and betting fields are added.
            committed_card = copy.deepcopy(embed.to_dict())
            if queue_snapshot_restored:
                # A crash before Discord delivery must not restore a writable game.
                state = queue_snapshot()
                if other is None:
                    state["committed_result"] = committed_card
                else:
                    # queue_snapshot may share the live dict. Publish the marker
                    # in memory only after PostgreSQL commits the transaction.
                    state["other_game"] = dict(other, committed_result=committed_card)
                conn.execute("INSERT INTO bot_queue_state (id,payload) VALUES (1,%s) "
                             "ON CONFLICT (id) DO UPDATE SET payload=EXCLUDED.payload", (json.dumps(state),))
            if getattr(ctx, "tournament_code", None):
                conn.execute("UPDATE riot_games SET status='completed', winner=%s, local_match_id=%s "
                             "WHERE code=%s AND status='processing'", (winner, saved_match_id, ctx.tournament_code))

    if saved_match_id is None:
        await ctx.send("That result has already been recorded.")
        return
    global last_queue_snapshot
    if queue_snapshot_restored:
        last_queue_snapshot = json.dumps(state)
    if other is None:
        committed_match = (teams_id, committed_card)
    else:
        other["committed_result"] = committed_card
    bot.leaderboard_post.request(result=True)
    if teams_id and getattr(bot, "duels", None) and ctx.guild.id == bot.duels.guild:
        asyncio.create_task(bot.duels.offer(
            teams_id, pending_rollback["game_number"], [p["discord_id"] for p in lobby_players]))
    # Only after the official result transaction commits. No voice I/O on this path.
    recall_at = None
    if voice and voice.get("id") == teams_id:
        try:
            recall_at = bot.voice_service.result(voice)
        except Exception as exc:
            voice_lobbies.failure("result", exc)
        if other is None:
            voice_game = None
        else:
            other["voice"] = None
    pending_rollback["match_id"] = saved_match_id
    last_result_rollback = pending_rollback
    if pending_rollback.get("predictions"):
        asyncio.create_task(prediction_service.refresh(teams_id))
    betting_result = await settle_active_betting(winner, **scope)

    if betting_result and betting_result.get("settled"):
        embed.add_field(
            name="Betting",
            value=(
                f"Total Pot: **{format_coins(betting_result.get('total_pool', 0))}** coins\n"
                f"Winner Pool: **{format_coins(betting_result.get('winning_pool', 0))}** coins\n"
                f"Payouts: **{len(betting_result.get('payouts', []))}**"
            ),
            inline=False
        )

    if other is None:
        active_betting_id = None
    else:
        other["active_betting_id"] = None

    if recall_at:
        embed.add_field(name="🔊 Voice lobbies", value=f"Voice rooms close and players return to General <t:{recall_at}:R>", inline=False)
    await finish_match(ctx.guild, embed, rollback=pending_rollback, **scope)
    for uid, overall in sync:
        await sync_member_rank_role(ctx.guild.get_member(uid) if ctx.guild else None, overall)
    await update_winrate_channel(ctx.guild)
    return True


@bot.command()
async def fixresult(ctx, number: str = "", winner: str = "", *, extra: str = ""):
    """Reply to the latest completed match in #match-history for a private review."""
    import result_fix_discord
    await result_fix_discord.request(sys.modules[__name__], ctx, number, winner, extra)


@bot.command()
async def rollback(ctx):
    async with result_lock:
        await rollback_latest(ctx)


async def rollback_latest(ctx):
    """
    Reverses the most recent result recorded during this bot process.
    Restores teams/queue state, rating changes, match history, betting, and coin rewards.
    """
    global queue_locked, last_blue_team, last_red_team, last_teams_message_id, last_teams_channel_id
    global last_match_history_message_id, last_match_history_channel_id
    global player_queue, waitlist_queue, last_result_rollback, active_betting_id
    global last_teams_embed_title, last_teams_embed_description

    if not await require_admin(ctx):
        return

    if last_result_rollback is None:
        await send_embed(
            ctx,
            "No Rollback Available",
            "There is no recorded result available to rollback. Rollback only works for the most recent result since the last bot restart.",
            COLOR_WARNING
        )
        return

    global match_revision
    if (globals().get("other_game") or (last_result_rollback.get("other") and queue_message_id)
            or last_teams_message_id and last_teams_message_id != last_result_rollback["last_teams_message_id"]
            or ready_check or captain_draft
            or last_result_rollback.get("successor") != (queue_message_id, tuple(player_queue), tuple(waitlist_queue))):
        return await ctx.send("The signup or game has changed. Rollback unavailable.")
    match_revision += 1
    rollback_data = last_result_rollback
    rollback_data["rollback_started"] = True
    sync_after_restore = []

    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(737015204303)")
        deleted_match = conn.execute("""DELETE FROM matches WHERE id=%s
            AND result_message_id IS NOT DISTINCT FROM %s AND id=(SELECT max(id) FROM matches)""",
            (rollback_data["match_id"], rollback_data["last_teams_message_id"] or
             rollback_data["last_match_history_message_id"])).rowcount == 1
        if deleted_match:
            if globals().get("rematch_service"):
                rematch_store.rollback(conn, ctx.guild.id, rollback_data["last_teams_message_id"])
            import community_store
            if rollback_data.get("captain_coins"):
                conn.execute("DELETE FROM pcl_captain_coins WHERE guild=%s AND game=%s",
                             (ctx.guild.id, rollback_data["match_id"]))
            if rollback_data.get("predictions"):
                import coin_pools
                coin_pools.reverse(conn, ctx.guild.id, rollback_data["match_id"])
            community_store.rollback(conn, ctx.guild.id, rollback_data["match_id"])
            wrapped_store.rollback(conn, rollback_data["match_id"])
            import staff_audit
            staff_audit.record(conn, getattr(ctx.guild, "id", None), getattr(getattr(ctx, "author", None), "id", None),
                               "Matches", "Match rollback", game=rollback_data["match_id"],
                               key=f"rollback:{rollback_data['match_id']}")
            for change in rollback_data["player_changes"]:
                rollback_player_match_update(conn, **change)
                uid = change["discord_id"]
                member = ctx.guild.get_member(uid) if ctx.guild else None
                sync_after_restore.append((member, update_overall_rating_from_selected_roles(uid, transaction=conn)))
    if not deleted_match:
        await ctx.send("The latest result changed or was already reversed.")
        return

    bot.leaderboard_post.request(result=True)
    if rollback_data.get("predictions") and globals().get("prediction_service"):
        asyncio.create_task(prediction_service.refresh(rollback_data["last_teams_message_id"]))
    # Undo betting settlement and coin rewards.
    rollback_betting_id = rollback_data.get("betting_id")

    if rollback_betting_id is not None:
        rollback_betting_settlement(rollback_betting_id)
        active_betting_id = rollback_betting_id

    for discord_id, reward_amount in rollback_data.get("coin_rewards", []):
        add_coins(discord_id, -reward_amount)

    # Restore teams and queue state so the correct winner can be selected.
    global game_number
    game_number = rollback_data.get("game_number", globals().get("game_number", 1))
    last_blue_team = copy.deepcopy(rollback_data["blue_team"])
    last_red_team = copy.deepcopy(rollback_data["red_team"])
    player_queue = copy.deepcopy(rollback_data["player_queue"])
    waitlist_queue = copy.deepcopy(rollback_data["waitlist_queue"])
    queue_locked = True

    global voice_game
    voice_game = None
    global active_queue_type
    active_queue_type = rollback_data["mode"]
    last_teams_message_id = rollback_data.get("last_teams_message_id")
    pending_results.pop(str(last_teams_message_id), None)
    last_teams_channel_id = rollback_data.get("last_teams_channel_id")
    last_match_history_message_id = rollback_data.get("last_match_history_message_id")
    last_match_history_channel_id = rollback_data.get("last_match_history_channel_id")

    # Delete the post-result queue message, then recreate the pre-result locked queue.
    old_queue_channel = bot.get_channel(rollback_data.get("queue_channel_id")) if rollback_data.get("queue_channel_id") else ctx.channel
    await delete_queue_message()
    async with queue_creation_lock:
        if queue_message_id is None:
            await create_queue_message_unlocked(old_queue_channel, replace_existing=False)
    await update_queue_message()
    for member, overall in sync_after_restore:
        await sync_member_rank_role(member, overall)
    if rollback_betting_id is not None:
        await update_betting_message(rollback_betting_id)

    last_teams_embed_title = "PCL Match Ready"
    last_teams_embed_description = None
    main_embed = build_teams_embed(
        ranks=await panel_ranks(last_blue_team + last_red_team),
        title=last_teams_embed_title,
        description=last_teams_embed_description
    )

    await update_teams_message(main_embed)

    await update_match_history_teams_message()

    await update_winrate_channel(ctx.guild)

    with connect() as conn:
        conn.execute("UPDATE riot_games SET status='rolled_back' WHERE local_match_id=%s AND status='completed'",
                     (rollback_data.get("match_id"),))
    last_result_rollback = None

    save_queue_snapshot()
    if match_posts.allowed(ctx.guild, ctx.channel):
        await ctx.send("Rollback complete. Review the restored teams before recording the corrected result.")
    else:
        await match_posts.private(ctx)


@bot.command()
async def coins(ctx, member: discord.Member = None):
    member = member or ctx.author
    player = get_player(member.id)

    if not player:
        await send_embed(
            ctx,
            "No Coin Balance",
            f"{member.display_name} has not signed up yet.",
            COLOR_WARNING
        )
        return

    await send_embed(
        ctx,
        "Coin Balance",
        f"**{member.display_name}** has **{format_coins(player.get('coins', 0))}** coins.",
        COLOR_SUCCESS
    )


@bot.command()
async def resetcoins(ctx):
    if not await require_admin(ctx):
        return
    if globals().get("other_game"):
        return await ctx.send("Finish the concurrent matches before resetting shared data.")

    refunded_5v5 = await refund_active_betting("Coin balances were reset.")
    reset_count = reset_all_player_coins()

    await send_embed(
        ctx,
        "Coins Reset",
        (
            f"Reset coin balances for **{reset_count}** players.\n"
            f"Refunded active bets: **{refunded_5v5}**"
        ),
        COLOR_SUCCESS
    )


@bot.command()
async def coinleaderboard(ctx, page: int = 1):
    if page < 1:
        page = 1

    per_page = 10
    offset = (page - 1) * per_page
    rows = get_coin_leaderboard(per_page, offset)

    if not rows:
        await send_embed(ctx, "Coin Leaderboard", f"No players found on page {page}.", COLOR_WARNING)
        return

    lines = []

    for index, (name, coins_amount) in enumerate(rows, start=offset + 1):
        medal = "🥇" if index == 1 else "🥈" if index == 2 else "🥉" if index == 3 else f"**#{index}**"
        lines.append(f"{medal} **{name}** — {format_coins(coins_amount)} coins")

    embed = discord.Embed(
        title=f"Coin Leaderboard — Page {page}",
        description="\n".join(lines),
        color=COLOR_SUCCESS
    )

    embed.set_footer(text=f"Use !coinleaderboard {page + 1} for the next page.")
    await ctx.send(**pcl_ui.card(embed=embed))


@bot.command()
async def bethistory(ctx):
    rows = get_bet_history(ctx.author.id, limit=10)

    if not rows:
        await send_embed(ctx, "Bet History", "You do not have any recent bets.", COLOR_WARNING)
        return

    lines = []

    for match_id, status, winner, side, amount, created_at in rows:
        result_text = ""
        if winner:
            result_text = f" • winner: {winner}"

        lines.append(
            f"**Match #{match_id}** — {side.capitalize()} — {format_coins(amount)} coins • {status}{result_text}"
        )

    embed = discord.Embed(
        title="Your Bet History",
        description="\n".join(lines),
        color=COLOR_PROFILE
    )

    await ctx.send(**pcl_ui.card(embed=embed))







async def send_player_match_history(ctx, member, page=1):
    player = await asyncio.to_thread(get_player, member.id)
    if player:
        view = await build_player_analytics(member, player, ctx.author.id)
        view.switch("Match History")
    else:
        from profile_card import ProfileCard
        records = await asyncio.to_thread(load_player_matches, member.id, member.display_name)
        view = ProfileCard(ctx.author.id, member, records=records, role_icon=role_emoji, role_label=role_display_name)
        view.switch("Match History")
    view.state.page = max(0, page - 1)
    await send_analytics(ctx, view)


@bot.command()
async def myhistory(ctx, page: int = 1):
    await send_player_match_history(ctx, ctx.author, page=page)


@bot.command()
async def playerhistory(ctx, member: discord.Member, page: int = 1):
    await send_player_match_history(ctx, member, page=page)


MIN_WINRATE_GAMES = 5
WINRATE_AUTOUPDATE_PAGES = 3
WINRATE_PLAYERS_PER_PAGE = 10


def seasonal_scope():
    gid = membership_guild_id() or 1515283503657259108
    return gid, gid, seasonal_title_discord.members(bot.get_guild(gid))


def get_winrate_page(limit=10, offset=0):
    scope = seasonal_scope()
    conn = connect()
    cursor = conn.cursor()

    cursor.execute(f"""
        SELECT name, rank, rating, primary_role, secondary_role, wins, losses, season_rating_change, p.discord_id
        FROM players p
        WHERE {SEASONAL_PLAYER} AND (wins + losses) >= %s
        ORDER BY
            (wins::float / NULLIF((wins + losses), 0)) DESC,
            (wins + losses) DESC,
            rating DESC
        LIMIT %s OFFSET %s
    """, (*scope, MIN_WINRATE_GAMES, limit, offset))

    rows = cursor.fetchall()
    conn.close()

    return rows


def format_winrate_medal(position):
    if position == 1:
        return "🥇"
    if position == 2:
        return "🥈"
    if position == 3:
        return "🥉"
    return f"`#{position}`"


def format_season_rating_change(change):
    if change > 0:
        return f"+{change}"
    return str(change)


def add_winrate_rows_to_embed(embed, rows, offset, *, link_names=False):
    profiles = {}
    if link_names:
        try:
            profiles = approved_profile_urls([row[-1] for row in rows])
        except (psycopg.Error, RuntimeError):
            logging.warning("Could not load approved #winrates OP.GG links", exc_info=True)
    linked_fields = []
    for index, row in enumerate(rows, start=offset + 1):
        name, stored_rank, rating, primary_role, secondary_role, wins, losses, season_rating_change, uid = row
        games_played = wins + losses
        winrate_percent = round((wins / games_played) * 100, 1)

        current_rank = rank_for_rating(rating)
        medal = format_winrate_medal(index)

        if link_names:
            name = " ".join(name.split())
            if len(name) > 96:
                name = name[:95] + "…"
            name = re.sub(r"([\\\[\]*_`~|<>])", r"\\\1", discord.utils.escape_mentions(name))
        prefix = f"{medal} {rank_emoji(current_rank)}"
        stats = (
            f"`{winrate_percent}% WR`  •  `{wins}W - {losses}L`  •  `{games_played} GP`\n"
            f"{role_emoji(primary_role)} {role_display_name(primary_role)} / "
            f"{role_emoji(secondary_role)} {role_display_name(secondary_role)}  •  `{rating}` rating"
            f"  •  `{format_season_rating_change(season_rating_change)}` season"
        )
        if url := profiles.get(uid):
            linked_fields.append((len(embed.fields), f"{prefix} **[{name}]({url})**\n{stats}"))
        embed.add_field(
            name=f"{prefix} {name}",
            value=stats,
            inline=False
        )
    # Reserve space for all standings before adding links. Discord's field
    # values support masked links and its total limit includes URL characters.
    for index, value in linked_fields:
        field = embed.fields[index]
        size = len(embed) - len(field.name) - len(field.value) + len(value) + 1
        if len(value) <= 1024 and size <= 6000:
            embed.set_field_at(index, name="\u200b", value=value, inline=False)


def build_winrate_embed(page=1, compact_top_10=False, auto_page=None):
    per_page = WINRATE_PLAYERS_PER_PAGE

    if page < 1:
        page = 1

    if auto_page is not None:
        page = auto_page

    offset = (page - 1) * per_page
    rows = get_winrate_page(per_page, offset)

    if compact_top_10:
        title = f"🏆 Top Winrates — Page {page}/3"
        description = f"Auto-updated after each result. Minimum **{MIN_WINRATE_GAMES} games played** required."
    else:
        title = f"🏆 Winrate Leaderboard — Page {page}"
        description = f"Only players with at least **{MIN_WINRATE_GAMES} games played** are shown."

    embed = discord.Embed(
        title=title,
        description=description,
        color=COLOR_PROFILE
    )

    if compact_top_10:
        embed.set_footer(text="This #winrates message auto-updates after every !result.")
    else:
        embed.set_footer(text=f"Use !winrate {page + 1} for the next page.")

    if not rows:
        embed.add_field(
            name="No eligible players yet",
            value=f"Players need at least **{MIN_WINRATE_GAMES} games played** to appear.",
            inline=False
        )
    else:
        add_winrate_rows_to_embed(embed, rows, offset, link_names=compact_top_10)

    return embed


async def winrate_page(ctx, page=1):
    try:
        embed = build_winrate_embed(page=page, compact_top_10=False)
    except seasonal_title_discord.store.Changed:
        return await ctx.send("Standings paused until the PCL member list and Verified role are available.")

    if embed.fields and embed.fields[0].name == "No eligible players yet":
        await send_embed(
            ctx,
            "Winrate Leaderboard",
            f"No eligible players found for page **{page}**.\n\nPlayers need at least **{MIN_WINRATE_GAMES} games played** to appear.",
            COLOR_WARNING
        )
        return

    async def build(target):
        return build_winrate_embed(page=target)
    embed.remove_footer()
    view = pcl_ui.Pager(ctx.author.id, max(page, 1), build)
    view.message = await ctx.send(**pcl_ui.card(embed, view))


async def update_winrate_channel(guild):
    """
    Keeps exactly three bot winrate messages in #winrates.
    They show players 1-10, 11-20, and 21-30, and update after every result.
    """
    global winrate_message_id

    if guild is None:
        return

    if getattr(bot, "leaderboard_post", None):
        bot.leaderboard_post.request()
    channel = discord.utils.get(guild.text_channels, name=WINRATE_CHANNEL_NAME)

    if channel is None:
        print(f"Could not find #{WINRATE_CHANNEL_NAME} channel.")
        return

    try:
        embeds = [
            build_winrate_embed(page=page, compact_top_10=True, auto_page=page)
            for page in range(1, WINRATE_AUTOUPDATE_PAGES + 1)
        ]
    except seasonal_title_discord.store.Changed:
        logging.warning("Winrate refresh deferred until PCL membership is available")
        return False

    try:
        existing_messages = []

        async for message in channel.history(limit=75):
            if message.author != bot.user:
                continue
            legacy = message.embeds and (message.embeds[0].title or "")
            if ((legacy and "Top Winrates" in legacy) or
                    pcl_ui.marked(message, "PCL winrate standings")):
                existing_messages.append(message)

        existing_messages.reverse()
        for index, embed in enumerate(embeds):
            payload = pcl_ui.card(embed, marker="PCL winrate standings")
            if index < len(existing_messages):
                post = existing_messages[index]
                if not pcl_ui.current(post, payload["view"]):
                    await post.edit(embed=None, content=None, **payload)
            else:
                existing_messages.append(await channel.send(**payload))

        if existing_messages:
            winrate_message_id = existing_messages[0].id
            return True

    except discord.Forbidden:
        print(f"Could not update #{WINRATE_CHANNEL_NAME}: missing permissions.")
        return False
    except Exception as e:
        print(f"Could not update winrate channel: {e}")
        return False


@bot.command()
async def winrate(ctx, page: int = 1):
    await winrate_page(ctx, page=page)


def get_leaderboard_page(limit=10, offset=0):
    scope = seasonal_scope()
    conn = connect()
    cursor = conn.cursor()

    cursor.execute(f"""
        SELECT name, rank, rating, primary_role, secondary_role, wins, losses
        FROM players p
        WHERE {SEASONAL_PLAYER} AND (wins + losses) >= %s
        ORDER BY rating DESC
        LIMIT %s OFFSET %s
    """, (*scope, MIN_LEADERBOARD_GAMES, limit, offset))

    rows = cursor.fetchall()
    conn.close()

    return rows


async def leaderboard_page(ctx, page=1):
    await interactive_board.send(ctx, page, seasonal_scope)


@bot.command()
async def leaderboard(ctx, page: int = 1):
    await leaderboard_page(ctx, page=page)


@bot.command()
async def leaderboard2(ctx):
    await leaderboard_page(ctx, page=2)


@bot.command()
async def leaderboard3(ctx):
    await leaderboard_page(ctx, page=3)

@bot.command()
async def matches(ctx, *, player: str = ""):
    """Browse completed PCL games by season, player and date."""
    from match_explorer import open_matches
    await open_matches(ctx, player, match_guild_id())


@bot.command()
async def history(ctx, member: discord.Member = None):
    if member is not None:
        await send_player_match_history(ctx, member)
    else:
        await send_analytics(ctx, AnalyticsView(ctx.author.id))


@bot.command()
async def ping(ctx):
    await send_embed(ctx, "Pong", "The bot is online and responding.", COLOR_SUCCESS)


season_standings_board = None
bot.leaderboard_post = leaderboard_post.Publisher(bot, seasonal_scope)


@bot.command(name="standingspost")
async def standingspost(ctx):
    if not await require_admin(ctx):
        return
    if season_standings_board is not None:
        updated = await season_standings_board.update()
        await ctx.send("Seasonal titles refreshed in #standings." if updated else "Standings unavailable.")


native_tickets = None
membership_monitor = None


async def refresh_membership_boards(guild):
    from draft_departure import protected
    for uid in list(waitlist_queue) + ([] if queue_locked else list(player_queue)):
        if not protected(globals(), uid) and awaiting_return(uid):
            await website_leave_queue(uid)
    winrates_updated = await update_winrate_channel(guild)
    if season_standings_board is not None:
        await season_standings_board.update()
    return winrates_updated


def start_membership_monitor():
    global membership_monitor
    guild_id = membership_guild_id()
    if guild_id and membership_monitor is None:
        with connect() as conn:
            setup_activity(conn)
        membership_monitor = MembershipMonitor(bot, guild_id, lambda: native_tickets, refresh_membership_boards)
        membership_monitor.task = asyncio.create_task(membership_monitor.run())


@bot.listen("on_member_ban")
async def note_ban(guild, user):
    if guild.id == membership_guild_id():
        with connect() as conn:
            return_state.signal(conn, guild.id, user.id, "Discord ban")


@bot.listen("on_member_update")
async def note_timeout(before, after):
    if after.guild.id == membership_guild_id() and after.is_timed_out() and not before.is_timed_out():
        with connect() as conn:
            return_state.signal(conn, after.guild.id, after.id, "Discord timeout")


@bot.listen("on_raw_member_remove")
async def check_departed_member(payload):
    if membership_monitor is not None and payload.guild_id == membership_monitor.guild_id:
        guild = bot.get_guild(payload.guild_id)
        await membership_monitor.check(guild, payload.user.id, removed=payload.user)
        if guild is not None and not guild.unavailable:
            await membership_monitor.flush(guild)


@bot.listen("on_member_join")
async def check_returning_member(member):
    if membership_monitor is not None and member.guild.id == membership_monitor.guild_id:
        await membership_monitor.check(member.guild, member.id, live_join=True)
        await membership_monitor.flush(member.guild)


@bot.listen("on_raw_message_edit")
async def check_ticket_submission_edit(payload):
    if native_tickets is None or "content" not in payload.data:
        return
    try:
        if not native_tickets.open_ticket_for_channel(payload.guild_id, payload.channel_id):
            return
        channel = await bot.fetch_channel(payload.channel_id)
        message = await channel.fetch_message(payload.message_id)
        await native_tickets.submit_message(message, edited=True)
    except (TicketError, discord.HTTPException, psycopg.Error) as exc:
        native_tickets.error_message(exc)


@bot.listen("on_raw_message_delete")
@bot.listen("on_raw_bulk_message_delete")
async def check_ticket_submission_delete(payload):
    if native_tickets is None:
        return
    try:
        ids = payload.message_ids if hasattr(payload, "message_ids") else (payload.message_id,)
        await native_tickets.submission_deleted(payload.guild_id, payload.channel_id, ids)
    except (TicketError, discord.HTTPException, psycopg.Error) as exc:
        native_tickets.error_message(exc)


@bot.listen("on_ticket_verified")
async def update_ticket_verified(guild_id, owner_id, actor_id):
    if native_tickets is not None:
        await native_tickets.verification_completed(guild_id, owner_id, actor_id)


def start_native_tickets():
    global native_tickets
    if native_tickets is not None:
        return
    try:
        config = TicketConfig.from_env()
        if config is not None:
            service = TicketService(bot, config, SignupButton)
            service.return_sync = sync_return
            service.return_refresh = refresh_return
            service.role_emoji = role_emoji
            service.rating_factory = lambda ticket: rating_service(ticket.guild_id, ticket.owner_id)
            service.start()
            native_tickets = service
            try:
                sandbox = SignupSandbox(service, open_signup)
                sandbox.start()
                service.sandbox = sandbox
            except psycopg.Error as exc:
                logging.warning("Test signup startup failed (%s)", type(exc).__name__)
    except (TicketError, psycopg.Error) as exc:
        logging.warning("Native ticket startup failed (%s)", type(exc).__name__)


@bot.listen("on_signup_saved")
async def update_native_ticket_signup(owner_id):
    if native_tickets is not None:
        await native_tickets.signup_saved(owner_id)


@bot.command()
@commands.guild_only()
@commands.has_guild_permissions(administrator=True)
async def ticketpanel(ctx, action="publish"):
    if native_tickets is None:
        await ctx.send("Native tickets are disabled or their configuration could not be loaded.")
        return
    if action not in ("publish", "disable"):
        await ctx.send("Use `!ticketpanel publish` or `!ticketpanel disable`.")
        return
    try:
        result = await native_tickets.manage_panel(ctx, action)
        await staff_audit.observed(ctx.guild.id, ctx.author.id, "System",
                                   "Ticket panel " + ("disabled" if action=="disable" else "published"), key=ctx.message.id)
    except (TicketError, discord.HTTPException, psycopg.Error) as exc:
        result = native_tickets.error_message(exc)
    await ctx.send(result, allowed_mentions=discord.AllowedMentions.none())


@bot.command()
@commands.guild_only()
@commands.has_guild_permissions(administrator=True)
async def testsignup(ctx, *arguments):
    if native_tickets is None or ctx.guild.id != native_tickets.config.guild_id:
        await ctx.send("Native ticket testing is unavailable here.")
        return
    sandbox = native_tickets.sandbox
    if sandbox is None:
        await ctx.send("Test signup storage is unavailable.")
        return
    try:
        actor = await sandbox.administrator(ctx.guild, ctx.author.id)
        action, scenario = parse_test_scenario(arguments, normalize_role)
        if action == "help":
            await ctx.send(sandbox.usage, delete_after=45)
        elif action == "clear":
            await sandbox.clear(ctx.guild, actor.id)
            try:
                await ctx.send("Your test signup session was cleared.", delete_after=15)
            except discord.NotFound:
                # The command can be invoked inside the channel it just removed.
                pass
        else:
            channel = await sandbox.open(ctx.guild, actor, scenario)
            try:
                await actor.send(f"Your test signup ticket: <#{channel.id}>.")
            except discord.Forbidden:
                await ctx.send("Your test signup ticket is ready. Find it in the configured Tickets category.",
                               delete_after=15)
    except (TicketError, discord.HTTPException, psycopg.Error) as exc:
        await ctx.send(native_tickets.error_message(exc), delete_after=30)


for removed_command in ("coins", "resetcoins", "coinleaderboard", "bethistory"):
    bot.remove_command(removed_command)

register_relationships(bot, open_player_card)
register_history(bot)
bot.seasonal_standings_service = lambda: season_standings_board
seasonal_title_discord.register(bot, open_player_card)
staff_dashboard.register(bot, sys.modules[__name__])
voice_controls.register(bot, sys.modules[__name__])
queue_commands.register(bot, is_admin_member, admission_status)
register_opgg_commands(bot, is_admin_member, VERIFIED_ROLE_NAME)
role_sync.register(bot, sys.modules[__name__])
wrapped_discord.register(bot)
travo_vote.register(bot, sys.modules[__name__])
import season_center
season_center.register(bot, sys.modules[__name__])
command_directory.register(bot, sys.modules[__name__])
bot.run(TOKEN)
