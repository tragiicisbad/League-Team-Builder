"""Administrator-only onboarding sessions, stored outside player and ticket records."""

import pcl_ui
import asyncio
from dataclasses import dataclass, replace
import json
import logging
import re
from secrets import token_hex

import discord
import psycopg

from database import connect
from opgg_profiles import parse_profile, profiles_from_message
from pcl_ratings import ROLES
from rating_review import changes, checklist, missing_evidence, validate_review, validate_verification
from ticketing import (
    NO_MENTIONS, TicketError, add_account_links, channels_with_marker, open_peak_rating, profile_links, ticket_overwrites,
)

DEFAULT_ROLES = ("Mid", "ADC", "Jungle")
ROLE_KEYS = ("primary_role", "secondary_role", "third_role")
EXAMPLE = "https://op.gg/lol/summoners/na/PCL%20Sandbox%20Fixture-TEST"
SECOND_EXAMPLE = "https://op.gg/lol/summoners/euw/PCL%20Sandbox%20Alternate-TEST"
RETURN_SCENARIOS = {
    "returning": "30 days away · approved profile · check moderation history",
    "returning90": "90 days away · rank reassessment required",
    "returningreview": "45 days away · prior suspension · manual rationale required",
    "returningmissing": "20 days away · no approved profile · check evidence or override",
    "returningunknown": "Departure unavailable · manual review required",
}
HISTORY_SCENARIOS = ("peak", "partial", "decay", "master", "providerdown")
USAGE = (
    "`!testsignup` opens the default test. Use `!testsignup <primary> <secondary> <third>` "
    "for custom roles (for example `!testsignup top jungle support`). "
    "Scenarios are `fresh`, `fill`, `unranked`, `multiple`, and `noopgg`. "
    "Return examples: returning, returning90, returningreview, returningmissing, returningunknown. "
    "Ranked history fixtures: `peak`, `partial`, `decay`, `master`, and `providerdown`. "
    "Use `!testsignup clear` to delete your own test session or `!testsignup help` for usage."
)


def parse_test_scenario(arguments, normalize_role):
    args = tuple(arg.lower() for arg in arguments)
    if args in (("help",), ("clear",)):
        return args[0], None
    supported = ("fresh", "fill", "unranked", "multiple", "noopgg", *HISTORY_SCENARIOS, *RETURN_SCENARIOS)
    if not args or (len(args) == 1 and args[0] in supported):
        name = args[0] if args else "default"
        roles = None if name == "fresh" else (("Mid", "Fill", "Jungle") if name == "fill" else DEFAULT_ROLES)
    elif len(args) == 3:
        name = "custom"
        aliases = {"fill": "Fill", "none": "None"}
        roles = tuple(aliases[arg] if arg in aliases else normalize_role(arg) for arg in args)
        if (any(role not in (*ROLES, "Fill") for role in roles[:2]) or roles[0] == roles[1]
                or roles[2] not in (*ROLES, "Fill") or roles[2] in roles[:2]):
            raise TicketError(USAGE)
    else:
        raise TicketError(USAGE)
    if name == "noopgg":
        roles = ("Support", "ADC", "Mid")
    urls = () if name in ("fresh", "noopgg", "returningmissing") else ((EXAMPLE, SECOND_EXAMPLE) if name == "multiple" else (EXAMPLE,))
    profiles, _ = profiles_from_message(" ".join(urls))
    return "open", {"name": name, "roles": roles, "profiles": profile_rows(profiles),
                    "claimed": False, "signup_revision": 0}


def profile_rows(profiles):
    return {profile.identity: [profile.url, profile.region, profile.name, profile.tag] for profile in profiles}


def review_reasons(state):
    reasons = []
    if state["name"] == "unranked":
        reasons.append("No qualifying Solo/Duo history (simulated unranked player)")
    profiles = state["profiles"].values()
    if sum(row[2] is not None for row in profiles) > 1:
        reasons.append("Multiple distinct accounts")
    if any(row[2] is None for row in profiles):
        reasons.append("Account identity could not be read from the link")
    return tuple(reasons)


@dataclass(frozen=True)
class TestSession:
    guild_id: int
    administrator_id: int
    token: str
    channel_id: int | None
    welcome_id: int | None
    generation: int
    closing: bool
    original: dict
    state: dict

    @property
    def owner_id(self):
        # The shared calculator accepts a player ID. Zero cannot identify a Discord member.
        return 0

    @property
    def marker(self):
        return f"PCL TEST SIGNUP {self.token}"

    @property
    def welcome_marker(self):
        return f"{self.marker} / attempt {self.generation}"


class SandboxStore:
    columns = "guild_id, administrator_id, token, channel_id, welcome_id, generation, closing, original, state"

    def setup(self):
        with connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS signup_test_sessions (
                guild_id BIGINT NOT NULL, administrator_id BIGINT NOT NULL, token TEXT NOT NULL UNIQUE,
                channel_id BIGINT UNIQUE, welcome_id BIGINT UNIQUE, generation INTEGER NOT NULL DEFAULT 0,
                closing BOOLEAN NOT NULL DEFAULT FALSE, original TEXT NOT NULL, state TEXT NOT NULL,
                PRIMARY KEY (guild_id, administrator_id)
            )""")

    @staticmethod
    def session(row):
        return TestSession(*row[:-2], *map(json.loads, row[-2:])) if row else None

    def find(self, guild_id, administrator_id):
        with connect() as conn:
            return self.session(conn.execute(
                f"SELECT {self.columns} FROM signup_test_sessions WHERE guild_id = %s AND administrator_id = %s",
                (guild_id, administrator_id)).fetchone())

    def reserve(self, guild_id, administrator_id, scenario):
        state = json.dumps(scenario)
        with connect() as conn:
            return self.session(conn.execute(f"""INSERT INTO signup_test_sessions
                (guild_id, administrator_id, token, original, state) VALUES (%s, %s, %s, %s, %s)
                RETURNING {self.columns}""", (guild_id, administrator_id, token_hex(16), state, state)).fetchone())

    def save(self, session):
        with connect() as conn:
            conn.execute("""UPDATE signup_test_sessions SET channel_id = %s, welcome_id = %s,
                generation = %s, closing = %s, state = %s WHERE token = %s""",
                         (session.channel_id, session.welcome_id, session.generation, session.closing,
                          json.dumps(session.state), session.token))
        return session

    def delete(self, session):
        with connect() as conn:
            conn.execute("DELETE FROM signup_test_sessions WHERE token = %s", (session.token,))

    def owners(self, guild_id):
        with connect() as conn:
            return [row[0] for row in conn.execute("SELECT administrator_id FROM signup_test_sessions WHERE guild_id = %s",
                                                   (guild_id,)).fetchall()]


class SandboxView(discord.ui.View):
    def __init__(self, sandbox):
        super().__init__(timeout=None)
        self.sandbox = sandbox

    @discord.ui.button(label="Sign Up", emoji="📝", style=discord.ButtonStyle.primary,
                       custom_id="pcl:signup-test:signup")
    async def signup(self, interaction, button):
        try:
            session = await self.sandbox.editable_session(interaction)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            await interaction.response.send_message(self.sandbox.error_message(exc), ephemeral=True)
            return
        await self.sandbox.signup_launcher(
            interaction, session.administrator_id,
            test_save=self.sandbox.signup_callback(session),
            initial=dict(zip(ROLE_KEYS, session.state["roles"] or ())),
            test_check=lambda click: self.sandbox.check_signup(click, session),
        )

    @discord.ui.button(label="Set Peak Rank", emoji="📊", style=discord.ButtonStyle.secondary,
                       custom_id="pcl:signup-test:peak")
    async def peak(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            session = await self.sandbox.current(interaction)
            context = await self.sandbox.peak_context(interaction, session)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            await interaction.followup.send(self.sandbox.error_message(exc), ephemeral=True)
            return
        await open_peak_rating(interaction, self.sandbox, session, context, test=True)

    @discord.ui.button(label="Claim Test", style=discord.ButtonStyle.secondary, custom_id="pcl:signup-test:claim")
    async def claim(self, interaction, button):
        await self.sandbox.action(interaction, "claim")

    @discord.ui.button(label="Reset Test", style=discord.ButtonStyle.secondary, custom_id="pcl:signup-test:reset")
    async def reset(self, interaction, button):
        await self.sandbox.action(interaction, "reset")

    @discord.ui.button(label="Close Test", emoji="🔒", style=discord.ButtonStyle.danger,
                       custom_id="pcl:signup-test:close")
    async def close(self, interaction, button):
        try:
            session = await self.sandbox.current(interaction)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            await interaction.response.send_message(self.sandbox.error_message(exc), ephemeral=True)
            return
        await interaction.response.send_message(ephemeral=True, **pcl_ui.card(content='Delete this test channel and its temporary data?',
            view=SandboxClose(self.sandbox, session)))


class SandboxClose(pcl_ui.View):
    def __init__(self, sandbox, session):
        super().__init__(timeout=120)
        self.sandbox = sandbox
        self.session = session

    @discord.ui.button(label="Confirm Close Test", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        await self.sandbox.action(interaction, "close", self.session)
        self.stop()


class SignupSandbox:
    usage = USAGE

    def __init__(self, tickets, signup_launcher, store=None):
        self.tickets = tickets
        self.bot = tickets.bot
        self.store = store if store is not None else SandboxStore()
        self.signup_launcher = signup_launcher

    def start(self):
        self.store.setup()
        self.bot.add_view(SandboxView(self))
        self.recovery_task = asyncio.create_task(self.recover())

    @staticmethod
    def error_message(exc):
        if isinstance(exc, TicketError):
            return str(exc)
        logging.getLogger(__name__).warning("Test signup operation failed (%s)", type(exc).__name__)
        return "The test signup operation could not finish. Check bot permissions and retry !testsignup or !testsignup clear."

    async def administrator(self, guild, uid):
        if guild is None or guild.id != self.tickets.config.guild_id:
            raise TicketError("Test signup is unavailable here.")
        actor = await guild.fetch_member(uid)
        if not actor.guild_permissions.administrator:
            raise TicketError("Only a server administrator can use test signup.")
        return actor

    async def managed_channel(self, guild, session):
        if session.channel_id is None:
            matches = await channels_with_marker(guild, session.marker)
            if len(matches) > 1:
                raise TicketError("Multiple channels match this test session. Staff must review them before cleanup.")
            return matches[0] if matches else None
        try:
            channel = await self.tickets.channel(guild, session.channel_id, discord.TextChannel)
        except discord.NotFound:
            return None
        if channel.topic != session.marker:
            raise TicketError("The channel's test marker does not match. Restore the original topic before retrying.")
        return channel

    async def open(self, guild, actor, scenario):
        actor = await self.administrator(guild, actor.id)
        with self.tickets.store.guard(actor.id):
            session = self.store.find(guild.id, actor.id)
            if session and session.closing:
                await self.remove(guild, session)
                session = None
            if session and session.channel_id and await self.managed_channel(guild, session) is None:
                self.store.delete(session)
                session = None
            if session is None:
                session = self.store.reserve(guild.id, actor.id, scenario)
            return await self.restore(guild, session, actor)

    async def restore(self, guild, session, actor=None):
        channel = await self.managed_channel(guild, session)
        if channel is None and actor is None:
            if session.channel_id is not None:
                self.store.delete(session)
            return None
        if channel is None:
            category = await self.tickets.channel(guild, self.tickets.config.category_id, discord.CategoryChannel)
            name = re.sub(r"[^a-z0-9_-]+", "-", actor.name.lower()).strip("-") or str(actor.id)
            channel = await guild.create_text_channel(
                f"test-signup-{name}"[:100], category=category, topic=session.marker,
                overwrites=ticket_overwrites(guild, actor, ()), reason="PCL administrator signup test",
            )
        if channel.id != session.channel_id:
            session = self.store.save(replace(session, channel_id=channel.id))
        await self.render(channel, session)
        return channel

    async def render(self, channel, session):
        message = await self.tickets.find_message(channel, session.welcome_id, session.welcome_marker)
        view = SandboxView(self)
        rows = session.state["profiles"].values()
        add_account_links(view, next((row[0] for row in rows), None))
        view.signup.label = "Edit Test Signup" if session.state["roles"] else "Sign Up"
        view.claim.disabled = session.state["claimed"]
        view.signup.disabled = view.peak.disabled = bool(session.state.get("verified"))
        embed = self.embed(session)
        if message is None:
            message = await channel.send(**pcl_ui.card(embed, view, marker=session.welcome_marker))
        else:
            await message.edit(**pcl_ui.card(embed, view, marker=session.welcome_marker, edit=True))
        if not message.pinned:
            await message.pin(reason="PCL test signup controls")
        if session.welcome_id != message.id:
            self.store.save(replace(session, welcome_id=message.id))

    @staticmethod
    def embed(session):
        state = session.state
        rows = list(state["profiles"].values())
        embed = discord.Embed(title="🧪 TEST MODE — Player Verification", color=discord.Color.blue(),
                              description="Player: **TestPlayer** (fictional). All actions here use simulated data.")
        if state["name"] in RETURN_SCENARIOS:
            embed.add_field(name="Welcome Back · fictional return review", inline=False,
                            value=RETURN_SCENARIOS[state["name"]] + "\nStaff approval required. "
                                  "The controls below simulate rating changes only.")
        if state["roles"]:
            embed.add_field(name="Test Signup", inline=False, value="\n".join(
                f"{label} — {'Bot' if role == 'ADC' else role}"
                for label, role in zip(("Primary", "Secondary", "Third"), state["roles"])))
        if state.get("override"):
            opgg = "⚠️ OP.GG requirement overridden by staff"
        else:
            opgg = ("✅" if any(row[2] for row in rows) else "⬜") + " OP.GG received"
            if state.get("staff_profiles"):
                opgg += " — Staff submitted"
        embed.add_field(name="Verification Progress", inline=False, value=(
            f"{'✅' if state['roles'] else '⬜'} Signup completed\n{opgg}\n"
            + checklist(state.get("peak"), state.get("ratings"), state.get("verified"), override=state.get("override", False))
        ))
        if state.get("ratings"):
            embed.add_field(name="Simulated ratings", value=changes({}, state["ratings"]), inline=False)
        if state.get("verified"):
            embed.title = "🧪 TEST MODE — Verification Complete"
        if rows:
            links = profile_links(rows)
            if len(links) > 1024:
                links = links[:1000].rsplit("\n", 1)[0] + "\nAdditional profiles recorded."
            embed.add_field(name="Simulated OP.GG Evidence", value=links, inline=False)
        reasons = review_reasons(state)
        if reasons and not state.get('ratings'):
            embed.add_field(name="Manual Review Required", value="\n".join(reasons), inline=False)
        if state["claimed"]:
            embed.add_field(name="Test Claim", value=f"<@{session.administrator_id}>")
        if not state["roles"] or not rows:
            embed.add_field(name="Next Step", value=("Click Sign Up to set simulated roles." if not state["roles"]
                                                    else "Paste a fictional OP.GG profile link here."), inline=False)
        embed.set_footer(text=session.welcome_marker)
        return embed

    async def current(self, interaction, expected=None):
        actor = await self.administrator(interaction.guild, interaction.user.id)
        session = self.store.find(interaction.guild.id, actor.id)
        if not session or session.closing or interaction.channel_id != session.channel_id:
            raise TicketError("This control is only available in your own active test signup ticket.")
        if expected is None:
            matches = interaction.message is not None and interaction.message.id == session.welcome_id
        else:
            matches = (expected.token, expected.generation, expected.welcome_id) == (
                session.token, session.generation, session.welcome_id)
        if not matches or await self.managed_channel(interaction.guild, session) is None:
            raise TicketError("This test control is stale. Use the current pinned message.")
        # Repeat the durable state check after Discord I/O, including when a different worker reset it.
        latest = self.store.find(session.guild_id, actor.id)
        if latest != session:
            raise TicketError("The test session changed. Open the control again.")
        return session

    @staticmethod
    def context(session):
        state = session.state
        preferences = dict(zip(ROLE_KEYS, state["roles"])) if state["roles"] else None
        if preferences and state.get("ratings"):
            preferences.update(role_ratings=state["ratings"], rating=state["overall"])
        if preferences and state.get("staff_profiles"):
            preferences["staff_profiles"] = state["staff_profiles"]
        # Tied to the original sample account, and discarded for changed or
        # multiple identities. Live contexts cannot produce fixture evidence.
        if (preferences and state["name"] in HISTORY_SCENARIOS
                and list(state["profiles"].values()) == [[EXAMPLE, "na", "PCL Sandbox Fixture", "TEST"]]):
            preferences["history_fixture"] = state["name"]
        return preferences, tuple(state["profiles"].values()), review_reasons(state), (
            session.token, session.generation, state["signup_revision"])

    async def editable_session(self, interaction, original=None):
        current = await self.current(interaction, original)
        if current.state.get("verified"):
            raise TicketError("Reset this completed test before starting again.")
        return current

    async def peak_context(self, interaction, session):
        return self.context(await self.editable_session(interaction, session))

    async def apply(self, interaction, original, expected, proposal, ratings, review, verify, *, override=False):
        with self.tickets.store.guard(interaction.user.id):
            session = await self.current(interaction, original)
            context = self.context(session)
            if context != expected or session.state.get("verified"):
                raise TicketError("The test changed. Reopen the preview.")
            total = validate_review(context, session.owner_id, proposal, ratings, review)
            if verify:
                validate_verification(context, override)
            state = dict(session.state, ratings=ratings, overall=total, peak=proposal.peak_rank,
                         verified=verify, override=bool(verify and missing_evidence(context)), signup_revision=session.state["signup_revision"] + 1)
            saved = self.store.save(replace(session, state=state))
            await self.render(interaction.channel, saved)
        return "TEST MODE — Simulated ratings saved" + (" and verification complete." if verify else ".")

    async def submit_opgg(self, interaction, original, expected, url):
        profile = parse_profile(url.strip())
        if not profile or not profile.name:
            raise TicketError("Enter an OP.GG League of Legends profile with a Riot ID and tagline.")
        with self.tickets.store.guard(interaction.user.id):
            session = await self.editable_session(interaction, original)
            if self.context(session) != expected:
                raise TicketError("The test changed. Reopen the preview.")
            state = session.state
            if profile.identity not in state["profiles"]:
                state = dict(state, profiles=state["profiles"] | profile_rows((profile,)),
                             staff_profiles=[*state.get("staff_profiles", []), profile.url])
                session = self.store.save(replace(session, state=state))
                await self.render(interaction.channel, session)
            return self.context(session)

    async def check_signup(self, interaction, original):
        try:
            await self.editable_session(interaction, original)
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            await interaction.response.send_message(self.error_message(exc), ephemeral=True)
            return False
        return True

    def signup_callback(self, original):
        revision = original.state["signup_revision"]

        async def save(interaction, primary, secondary, third):
            nonlocal revision
            try:
                with self.tickets.store.guard(interaction.user.id):
                    session = await self.editable_session(interaction, original)
                    if session.state["signup_revision"] != revision:
                        raise TicketError("Another menu edited these test roles. Open Edit Test Signup again.")
                    if (primary not in (*ROLES, "Fill") or secondary not in (*ROLES, "Fill")
                            or len({primary,secondary,third}) != 3 or third not in (*ROLES, "Fill")):
                        raise TicketError("Select valid test signup roles.")
                    revision += 1
                    state = dict(session.state, roles=[primary, secondary, third], signup_revision=revision)
                    session = self.store.save(replace(session, state=state))
                    await self.render(interaction.channel, session)
                result = "Test signup saved."
            except (TicketError, discord.HTTPException, psycopg.Error) as exc:
                result = self.error_message(exc)
            await interaction.followup.send(result, ephemeral=True)
        return save

    async def action(self, interaction, action, expected=None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            with self.tickets.store.guard(interaction.user.id):
                session = await self.current(interaction, expected)
                if action == "close":
                    await self.remove(interaction.guild, session)
                    result = "Test session removed."
                elif action == "claim":
                    session = self.store.save(replace(session, state=dict(session.state, claimed=True)))
                    await self.render(interaction.channel, session)
                    result = "Test ticket claimed."
                else:
                    old_message = interaction.message
                    session = self.store.save(replace(session, state=session.original,
                                                      welcome_id=None, generation=session.generation + 1))
                    await self.render(interaction.channel, session)
                    if old_message is not None:
                        try:
                            await old_message.delete()
                        except discord.NotFound:
                            pass
                    result = "Test reset to its starting scenario."
        except (TicketError, discord.HTTPException, psycopg.Error) as exc:
            result = self.error_message(exc)
        try:
            await interaction.followup.send(result, ephemeral=True)
        except discord.NotFound:
            if action != "close" or result != "Test session removed.":
                raise

    async def remove(self, guild, session):
        channel = await self.managed_channel(guild, session)
        self.store.save(replace(session, closing=True))
        if channel is not None:
            try:
                await channel.delete(reason="PCL administrator signup test cleanup")
            except discord.NotFound:
                pass
        self.store.delete(session)

    async def clear(self, guild, uid):
        await self.administrator(guild, uid)
        with self.tickets.store.guard(uid):
            session = self.store.find(guild.id, uid)
            if session:
                await self.remove(guild, session)

    async def submit(self, message):
        guild = message.guild
        if guild is None or guild.id != self.tickets.config.guild_id or message.author.bot:
            return
        profiles, invalid = profiles_from_message(message.content)
        if not profiles and not invalid:
            return
        uid = message.author.id
        existing = self.store.find(guild.id, uid)
        if not existing or existing.channel_id != message.channel.id or existing.closing or existing.state.get("verified"):
            return
        await self.administrator(guild, uid)
        with self.tickets.store.guard(uid):
            session = self.store.find(guild.id, uid)
            if (not session or session.state.get("verified") or session.token != existing.token or session.generation != existing.generation
                    or session.closing or not session.welcome_id or message.id <= session.welcome_id
                    or await self.managed_channel(guild, session) is None):
                return
            rows = profile_rows(profiles) | session.state["profiles"]
            if rows != session.state["profiles"]:
                session = self.store.save(replace(session, state=dict(session.state, profiles=rows)))
                await self.render(message.channel, session)
        if invalid and not profiles:
            await message.reply("TEST MODE — Use an OP.GG League of Legends profile URL.", mention_author=False)

    async def recover(self):
        await self.bot.wait_until_ready()
        guild = self.bot.get_guild(self.tickets.config.guild_id)
        if guild is None or guild.unavailable:
            return
        try:
            for uid in self.store.owners(guild.id):
                try:
                    with self.tickets.store.guard(uid):
                        session = self.store.find(guild.id, uid)
                        if session and session.closing:
                            await self.remove(guild, session)
                        elif session:
                            await self.restore(guild, session)
                except (TicketError, discord.HTTPException, psycopg.Error) as exc:
                    self.error_message(exc)
        except psycopg.Error as exc:
            self.error_message(exc)
