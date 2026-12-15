"""Versioned cosmetic definitions. Secret criteria never enter the public catalog."""

from dataclasses import dataclass
import re

VERSION = 1
RARITIES = ("Common", "Uncommon", "Rare", "Epic", "Legendary", "Mythic")
ICONS = "⚪🟢🔵🟣🟠🔴"
ROLES = ("Top", "Jungle", "Mid", "ADC", "Support")
DEFERRED = (
    "Bronze",
    "Silver",
    "Gold",
    "Platinum",
    "Emerald",
    "Diamond",
    "Master",
    "Grandmaster",
    "Challenger",
    "Climbing",
    "Going Places",
    "The Grind",
    "Comeback Kid",
    "From The Ashes",
    "Season Champion",
    "Top Ten",
)
ORDERED = {
    "run",
    "five",
    "shared_run",
    "rival_run",
    "revenge",
    "even",
    "power",
    "repeat",
    "mirror",
    "circle",
    "arc",
    "chosen",
    "loyal",
    "world",
    "balanced",
    "sweep",
    "rematch",
    "switch",
    "trio",
}
METRICS = ORDERED | {
    "games",
    "wins",
    "roles",
    "role_wins",
    "shared",
    "duo",
    "friends",
    "winning_friends",
    "meet",
    "beat",
    "foes",
    "beaten",
    "seasons",
    "consistent",
    "frenemies",
    "blue",
    "red",
    "both",
    "all_sides",
    "season_games",
    "season_wins",
    "season_roles",
    "season_friends",
    "season_foes",
    "season_duo",
    *ROLES,
}


@dataclass(frozen=True)
class Award:
    id: str
    name: str
    category: str
    rarity: int
    description: str
    metric: str
    goal: int
    title: str = ""
    secret: bool = False
    seasonal: bool = False
    version: int = VERSION
    requires: tuple = ()

    @property
    def source(self):
        if self.metric in ORDERED:
            return "Ordered"
        if self.metric in (*ROLES, "roles", "role_wins", "season_roles", "all_sides"):
            return "Assigned roles"
        return "Eligible games"


definitions = []
titles = {}


def series(category, metric, template, rows):
    for goal, name, rarity, title in rows:
        if title:
            titles[title] = max(titles.get(title, 0), rarity)
        description = template.format(goal)
        if goal == 1:
            description = description.replace("1 PCL games", "a PCL game").replace("1 games", "one game")
        definitions.append(
            Award(
                f"{metric}_{goal}",
                name,
                category,
                rarity,
                description,
                metric,
                goal,
                title,
                category == "Secrets",
                metric.startswith("season_"),
            )
        )


series(
    "Participation",
    "games",
    "Complete {} PCL games.",
    [
        (1, "First Steps", 0, "The Newcomer"),
        (5, "Getting Comfortable", 0, ""),
        (10, "Regular", 1, "The Regular"),
        (25, "Familiar Face", 1, "Local Legend"),
        (50, "Dedicated", 2, "The Dedicated"),
        (100, "Centurion", 3, "The Centurion"),
        (250, "PCL Veteran", 3, "PCL Veteran"),
        (500, "No Life, No Problem", 4, "Terminally Online"),
        (1000, "Part of the Furniture", 5, "The Institution"),
        (2000, "Still Here", 5, "Last One Online"),
    ],
)
series(
    "Victories",
    "wins",
    "Win {} PCL games.",
    [
        (1, "First Blood", 0, "The Victor"),
        (5, "Finding Your Feet", 0, ""),
        (10, "Proven Competitor", 1, "Proven Competitor"),
        (25, "Victorious", 2, "Victorious"),
        (50, "Battle Hardened", 2, "Battle Hardened"),
        (100, "Conqueror", 3, "The Conqueror"),
        (250, "Relentless", 4, "The Relentless"),
        (500, "Unstoppable Force", 4, "Force of Nature"),
        (1000, "The Champion", 5, "The Champion"),
    ],
)
series(
    "Winning Streaks",
    "run",
    "Win {} consecutive personal games.",
    [
        (3, "Heating Up", 1, "Heating Up"),
        (5, "On Fire", 2, "On Fire"),
        (7, "Untouchable", 3, "Untouchable"),
        (10, "Unstoppable", 4, "The Unstoppable"),
        (15, "Absolute Cinema", 5, "Absolute Cinema"),
        (20, "The Final Boss", 5, "The Final Boss"),
    ],
)
for role, names, rewards in [
    (
        "Top",
        "Solo Landing|Island Time|Leave Me Weakside|Baron Lane Bully|No Ganks Needed|The Mountain",
        "The Island|Baron Lane Bully|The Unbreakable|Lord of Top Lane",
    ),
    (
        "Jungle",
        "First Clear|Crab Collector|Path of Least Resistance|Smite Secured|Own Both Jungles|Fog of War",
        "The Pathfinder|Jungle Diff|The Apex Predator|King of the Jungle",
    ),
    (
        "Mid",
        "Centre Stage|Mid Priority|Roam Sweet Roam|Main Character Energy|Map Pressure|Throne of Mid",
        "Main Character|Mid Diff|The Playmaker|Emperor of Mid",
    ),
    (
        "ADC",
        "Last Hit|Two Item Spike|Just Peel Me|Front to Back|Six Slots|One More Auto",
        "The Marksman|Glass Cannon|The Hypercarry|The Win Condition",
    ),
    (
        "Support",
        "First Ward|Vision Quest|Save the Carry|Behind Every Ace|Peel Perfection|No One Left Behind",
        "The Babysitter|Unsung Hero|The Guardian|Guardian Angel",
    ),
]:
    series(
        "Role Mastery",
        role,
        "Win {} games as " + role + ".",
        list(
            zip(
                (1, 10, 25, 50, 100, 250),
                names.split("|"),
                (0, 1, 2, 3, 4, 5),
                ["", *rewards.split("|")[:2], "", *rewards.split("|")[2:]],
            )
        ),
    )

series(
    "Versatility",
    "roles",
    "Play {} games in each role.",
    [(1, "Flexible", 1, "The Flexible"), (25, "Master of None", 3, "Autofill Protected")],
)
series(
    "Versatility",
    "role_wins",
    "Win {} games in each role.",
    [
        (1, "Jack of All Trades", 2, "Jack of All Trades"),
        (5, "True Flex", 2, "The Wildcard"),
        (10, "Role Specialist", 3, "Role Specialist"),
        (25, "Master of All", 3, "Master of All"),
        (50, "Swiss Army Knife", 4, "The Swiss Army Knife"),
        (100, "The Complete Player", 5, "The Complete Player"),
    ],
)
series(
    "Synergy",
    "duo",
    "Win {} games with one teammate.",
    [
        (5, "Dynamic Duo", 1, "Double Trouble"),
        (10, "Better Together", 2, "Better Together"),
        (25, "Unbreakable Bond", 3, "Ride or Die"),
    ],
)
series(
    "Synergy",
    "shared",
    "Share a team {} times with one player.",
    [(50, "Partner in Crime", 3, "Partner in Crime"), (100, "Inseparable", 4, "Inseparable")],
)
series(
    "Synergy",
    "friends",
    "Play with {} distinct teammates.",
    [
        (25, "Social Butterfly", 1, "The Social Butterfly"),
        (50, "Networking", 2, "Well Connected"),
        (100, "Everybody Knows Me", 3, "Household Name"),
    ],
)
series(
    "Rivalries",
    "meet",
    "Face one opponent {} times.",
    [(5, "Face Off", 1, ""), (10, "Familiar Enemy", 1, "Familiar Enemy")],
)
series(
    "Rivalries",
    "beat",
    "Defeat one opponent {} times.",
    [
        (10, "Nemesis", 2, "The Nemesis"),
        (25, "Arch Nemesis", 3, "The Rival"),
        (50, "Personal Vendetta", 4, "The Duelist"),
    ],
)
series(
    "Seasonal",
    "season_games",
    "Complete {} games in one season.",
    [
        (1, "Season Debut", 0, "Opening Act"),
        (25, "Season Regular", 1, "The Regular"),
        (100, "Season Veteran", 3, "Season Veteran"),
        (250, "Season Grinder", 4, "The Marathoner"),
    ],
)
series(
    "Seasonal",
    "seasons",
    "Play in {} seasons.",
    [(3, "Returning Veteran", 2, "Repeat Customer"), (5, "Old Guard", 3, "Old Guard")],
)
series(
    "Seasonal",
    "season_wins",
    "Win {} games in one season.",
    [(25, "In the Race", 2, "In Contention"), (75, "Victory Lap", 3, "Seasoned Victor")],
)

for category, rows in {
    "Versatility": [
        (
            "five",
            5,
            "Five Point Star",
            4,
            "Win five consecutive games in five different roles.",
            "Five Star Flex",
        ),
        ("all_sides", 10, "Full Map Access", 3, "Win in all five roles on both sides.", "Side Agnostic"),
    ],
    "Victories": [
        ("blue", 25, "Blue Buff", 2, "Win 25 games on Blue.", "Blue Sentinel"),
        ("red", 25, "Red Buff", 2, "Win 25 games on Red.", "Brambleback"),
        ("both", 100, "No Side Preference", 4, "Win 100 games on each side.", "Map Mirror"),
    ],
    "Synergy": [
        (
            "shared_run",
            10,
            "Dream Team",
            4,
            "Win ten consecutive shared games with one teammate.",
            "Dream Team",
        ),
        (
            "power",
            20,
            "Power Couple",
            3,
            "Reach 75% shared wins with one teammate at or after 20 games.",
            "Power Couple",
        ),
        ("winning_friends", 50, "The Connector", 3, "Win with 50 distinct teammates.", "The Connector"),
    ],
    "Rivalries": [
        ("rival_run", 5, "Rent Free", 3, "Win five consecutive meetings against one opponent.", "Rent Free"),
        (
            "even",
            1,
            "The Rivalry",
            3,
            "Stand at 10–10 after your first 20 meetings with an opponent.",
            "The Equalizer",
        ),
        ("revenge", 1, "Revenge", 2, "Break a head-to-head losing streak of at least five.", "The Comeback"),
        ("foes", 50, "Everybody Wants a Piece", 2, "Face 50 distinct opponents.", "Everyone’s Rival"),
        ("beaten", 50, "The Gatekeeper", 3, "Defeat 50 distinct opponents.", "The Gatekeeper"),
    ],
    "Seasonal": [
        ("consistent", 2, "Consistency", 3, "Complete at least 50 games in two seasons.", "Always Around"),
        ("season_roles", 5, "Seasonal Fill", 2, "Win in every role in a season.", "Any Lane"),
        (
            "season_friends",
            40,
            "Class Reunion",
            2,
            "Play with 40 distinct teammates in one season.",
            "Lobby Host",
        ),
        (
            "season_foes",
            40,
            "Open Challenge",
            2,
            "Defeat 40 distinct opponents in one season.",
            "Challenger Accepted",
        ),
        ("season_duo", 15, "Season Tickets", 3, "Win with one teammate 15 times in a season.", "Plus One"),
    ],
    "Secrets": [
        ("repeat", 1, "Déjà Vu", 2, "Face the same five opponents in consecutive games.", "Seen This Before"),
        (
            "mirror",
            1,
            "Groundhog Day",
            3,
            "Play consecutive games with both rosters unchanged.",
            "Time Traveller",
        ),
        ("circle", 5, "Full Circle", 2, "Play all roles in five consecutive games.", "Around the Rift"),
        (
            "arc",
            1,
            "The Redemption Arc",
            4,
            "Follow five straight losses immediately with five wins.",
            "Redeemed",
        ),
        (
            "balanced",
            1,
            "Perfectly Balanced",
            3,
            "Reach 50 wins in your first 100 games.",
            "Perfectly Balanced",
        ),
        (
            "chosen",
            5,
            "The Chosen One",
            3,
            "Win in every role without losing between wins.",
            "The Chosen One",
        ),
        ("frenemies", 10, "Frenemies", 3, "Win ten with and ten against the same player.", "Friendly Fire"),
        (
            "loyal",
            10,
            "Never Alone",
            3,
            "Share a teammate across ten consecutive personal games.",
            "Never Alone",
        ),
        (
            "world",
            1,
            "Against the World",
            2,
            "Beat every member of a past opposing five in later games.",
            "World Beater",
        ),
        ("sweep", 5, "Side Quest", 3, "Win five straight while alternating sides.", "Side Quest"),
        (
            "rematch",
            1,
            "Run It Back",
            2,
            "Win an immediate rematch against the same five after a loss.",
            "Run It Back",
        ),
        (
            "switch",
            1,
            "Trading Places",
            2,
            "Win with four teammates then beat all four next game.",
            "Plot Twist",
        ),
        (
            "trio",
            3,
            "Three Act Play",
            2,
            "Win three straight in three roles with the same teammate.",
            "Triple Threat",
        ),
    ],
}.items():
    for metric, goal, name, rarity, description, reward in rows:
        series(category, metric, description, [(goal, name, rarity, reward)])


def validate(items, rewards):
    by_id = {a.id: a for a in items}
    if len(by_id) != len(items):
        raise ValueError("Duplicate achievement ID")
    done = set()

    def visit(key, path):
        if key in path or key not in by_id:
            raise ValueError("Broken prerequisite chain")
        if key in done:
            return
        a = by_id[key]
        if (
            not re.fullmatch(r"[A-Za-z0-9_]+", key)
            or not a.name.strip()
            or not a.description.strip()
            or a.metric not in METRICS
            or a.rarity not in range(6)
            or a.goal <= 0
            or a.version < 1
            or (a.title and rewards.get(a.title) not in range(6))
        ):
            raise ValueError(f"Invalid definition {key}")
        for parent in a.requires:
            visit(parent, path | {key})
        done.add(key)

    for key in by_id:
        visit(key, set())
    return by_id


CATALOG = validate(definitions, titles)
