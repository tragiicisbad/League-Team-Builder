"""Safe OP.GG diagnostics. Never serialize exception text, requests or query data."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import re
import secrets

import discord
import psycopg

from database import connect
from profile_accounts import ProfileLinkError


class Blocked(ProfileLinkError):
    """Only static, developer-authored messages may be used here."""


DB_ACTIONS = {
    "42883": "Check PostgreSQL function signatures and version.",
    "42501": "Check worker schema, table and function privileges.",
    "42P01": "Check the database and schema selected at worker startup. Verify initialization.",
    "42703": "Check the deployed schema and complete the missing column migration.",
    "25006": "Connect the worker to a writable primary.",
    "55P03": "Wait for the conflicting database operation to finish.",
    "57014": "Check database load and timeouts before retrying.",
    "28P01": "Have an operator check the worker database credentials.",
}
API_ACTIONS = {
    30005: "Free a guild role slot before retrying.",
    30013: "Free a guild channel slot before retrying.",
    50013: "Check effective permissions and the bot's position above Missing OP.GG.",
    50001: "Check bot membership and access to the private channel.",
    50035: "Check the deployed discord.py version and the request fields for this stage.",
    10003: "Check channel deletion and visibility, then rerun diagnostics.",
    10007: "Confirm current guild membership.",
}
RESOURCE_NAMES = ("Missing OP.GG role", "Submission channel", "Review channel")


@dataclass
class Trace:
    operation: str = "setup"
    stage: str = "Administrator validation"
    reference: str = field(default_factory=lambda: "OPGG-" + secrets.token_hex(4).upper())
    created: dict = field(default_factory=lambda: dict.fromkeys(RESOURCE_NAMES, "No"))
    present: dict = field(default_factory=dict)
    connected: bool = False
    saved: str = "No"
    channel_id: int | None = None
    review_id: int | None = None
    channel_fallback: str | None = None
    completed: list = field(default_factory=list)

    def failure(self, exc):
        kind = type(exc).__name__
        if not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,63}", kind):
            kind = "Exception"
        code = None
        status = None
        retry = False
        summary = "The operation stopped unexpectedly."
        action = "Run !opggpanel diagnose and share the reference with maintenance."
        if isinstance(exc, TimeoutError):
            summary, action, retry = "The check timed out.", "Check availability and retry shortly.", True
        elif isinstance(exc, Blocked):
            summary = str(exc)
            action = "Correct the reported condition and run !opggpanel diagnose again."
        elif isinstance(exc, psycopg.Error) or self.stage == "Database connection":
            state = getattr(exc, "sqlstate", None)
            code = state if state and re.fullmatch("[A-Z0-9]{5}", state) else None
            summary = f"PostgreSQL could not complete {self.stage.lower()}."
            retry = code in ("40001", "40P01", "55P03", "57014") or (
                not code and isinstance(exc, psycopg.OperationalError))
            action = DB_ACTIONS.get(code, "Check worker connectivity, database availability and startup schema.")
        elif isinstance(exc, discord.HTTPException):
            status = exc.status if isinstance(exc.status, int) else 0
            code = exc.code if isinstance(exc.code, int) else None
            if status in (400, 403, 404):
                for resource, value in self.created.items():
                    if value == "Unknown":
                        self.created[resource] = "No"
            retry = status == 429 or status >= 500
            summary = f"Discord rejected {self.stage.lower()}."
            action = API_ACTIONS.get(code, "Retry shortly." if retry else
                                     "Check Discord access, resource limits and channel overwrites.")
        elif isinstance(exc, ProfileLinkError):
            if self.stage == "Database lock acquisition":
                summary, action, retry = "Another operation is running.", "Wait for it to finish and retry.", True
            elif self.stage == "Administrator validation":
                summary, action = "Administrator access required.", "Confirm current guild permissions."
            else:
                summary = "A resource or access check failed."
                action = "Check staff access, private overwrites, role hierarchy and saved resource IDs."
        log = dict(timestamp=datetime.now(timezone.utc).isoformat(), operation=self.operation,
                   stage=self.stage, exception=kind, code=code, http=status, reference=self.reference,
                   configuration_saved=self.saved, created=self.created, resources=self.present,
                   partial_resources=(True if any(self.present.get(k) for k in RESOURCE_NAMES)
                                      else False if all(k in self.present for k in RESOURCE_NAMES) else None),
                   completed=self.completed, channel_fallback=self.channel_fallback, retry=retry)
        logging.warning("OP.GG %s", json.dumps(log))
        return Failure(self, kind, code, status, summary, action)


@dataclass
class Failure:
    trace: Trace
    kind: str
    code: int | str | None
    status: int | None
    summary: str
    action: str

    def brief(self):
        detail = f"HTTP {self.status} · " if self.status else ""
        return f"{self.trace.stage} · {self.kind} · {detail}{self.code or '—'} · {self.trace.reference}"

    def embed(self):
        trace = self.trace
        embed = discord.Embed(title=f"❌ OP.GG {trace.operation.title()} Failed", color=discord.Color.red())
        embed.add_field(name="Failed Stage", value=trace.stage)
        embed.add_field(name="Error Type", value=self.kind)
        if self.status:
            embed.add_field(name="HTTP status", value=str(self.status))
        if self.code is not None:
            embed.add_field(name="Discord code" if self.status else "SQLSTATE", value=str(self.code))
        embed.add_field(name="Summary", value=self.summary, inline=False)
        embed.add_field(name="Recommended Action", value=self.action, inline=False)
        if trace.operation == "setup":
            resources = [f"{name}: {value}" for name, value in trace.created.items()]
            resources.append(f"Configuration saved: {trace.saved}")
            embed.add_field(name="Resources Created This Attempt", value="\n".join(resources), inline=False)
            embed.add_field(name="Completed", value=", ".join(trace.completed) or "None confirmed", inline=False)
        if trace.channel_fallback:
            embed.add_field(name="Channel compatibility fallback", value=trace.channel_fallback, inline=False)
        embed.add_field(name="Reference ID", value=trace.reference)
        return embed


def save_attempt(guild_id, when, reference, stage):
    with connect() as conn:
        conn.execute("""INSERT INTO opgg_setup_attempts (guild_id, attempted_at, reference, failed_stage)
            VALUES (%s,%s,%s,%s) ON CONFLICT (guild_id) DO UPDATE SET
            attempted_at=EXCLUDED.attempted_at, reference=EXCLUDED.reference, failed_stage=EXCLUDED.failed_stage
            WHERE opgg_setup_attempts.attempted_at <= EXCLUDED.attempted_at""",
                     (guild_id, when, reference, stage))


def read_attempt(guild_id):
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        return conn.execute("""SELECT attempted_at, reference, failed_stage FROM opgg_setup_attempts
            WHERE guild_id=%s""", (guild_id,)).fetchone()


def database_checks(guild_id, trace, checks, panel_columns, submission_columns):
    """Read-only checks, independent of the connection used for Discord serialization."""
    trace.stage = "Database connection"
    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        trace.connected = True
        checks.append("✅ Connected")
        trace.stage = "Configuration lookup"
        row = conn.execute(f"SELECT {panel_columns} FROM opgg_submission_panels WHERE guild_id=%s",
                           (guild_id,)).fetchone()
        checks.append("✅ Configuration lookup")
        trace.present["Panel configuration"] = bool(row)
        trace.stage = "Schema validation"
        conn.execute(f"""SELECT {submission_columns}, account_key, consent, notification_error
            FROM opgg_player_submissions LIMIT 0""")
        conn.execute("SELECT discord_id, rating FROM players LIMIT 0")
        conn.execute("SELECT discord_id, profile_url, game_name_key, tag_line_key, approved_by, approved_at "
                     "FROM approved_opgg_profiles LIMIT 0")
        conn.execute("SELECT discord_id, game_name, tag_line FROM riot_accounts LIMIT 0")
        conn.execute("SELECT event_key, guild_id, title, details, notify_staff FROM ticket_activity LIMIT 0")
        conn.execute("SELECT id, discord_id, approved_by, previous_url, profile_url "
                     "FROM approved_opgg_profile_audit LIMIT 0")
        checks.append("✅ Submission tables and required columns")
        for table, columns in (
            ("opgg_submission_panels", ["guild_id", "role_id", "channel_id", "review_id", "message_id"]),
            ("opgg_player_submissions", ["guild_id", "player_id", "reviewer_id", "review_channel_id", "review_message_id"]),
        ):
            count = conn.execute("""SELECT count(*) FROM pg_attribute WHERE attrelid=to_regclass(%s)
                AND attname=ANY(%s::name[]) AND atttypid='bigint'::regtype AND NOT attisdropped""",
                                 (table, columns)).fetchone()[0]
            if count != len(columns):
                raise Blocked("Submission Discord IDs must use BIGINT. Review the worker schema.")
        checks.append("✅ Discord ID storage")
        for name in ("opgg_submission_one_pending", "opgg_submission_one_pending_key", "opgg_submission_history"):
            if not conn.execute("""SELECT 1 FROM pg_index WHERE indexrelid=to_regclass(%s)
                AND indrelid='opgg_player_submissions'::regclass AND indisvalid
                AND (indisunique OR %s)""", (name, name.endswith("history"))).fetchone():
                raise Blocked("Required submission index missing or invalid. Check startup migrations.")
        checks.append("✅ Submission indexes")
        trace.stage = "Database privileges"
        if conn.execute("SELECT pg_is_in_recovery() OR current_setting('default_transaction_read_only')='on'").fetchone()[0]:
            raise Blocked("The database defaults to read-only. Check the worker connection.")
        for table in ("opgg_submission_panels", "opgg_player_submissions"):
            for privilege in ("INSERT", "UPDATE"):
                if not conn.execute("SELECT has_table_privilege(%s,%s)", (table, privilege)).fetchone()[0]:
                    raise Blocked("Submission write privileges missing. Check INSERT and UPDATE grants.")
        checks.append("✅ Submission INSERT and UPDATE grants")
        trace.stage = "Database functions"
        conn.execute("SELECT hashtextextended(%s::text, 0::bigint)", ("opgg:preflight",))
        for signature in ("pg_try_advisory_xact_lock(bigint)", "pg_advisory_xact_lock(integer,integer)"):
            if not conn.execute("SELECT has_function_privilege(%s,'EXECUTE')", (signature,)).fetchone()[0]:
                raise Blocked("Missing advisory lock function privileges. Check EXECUTE grants.")
        checks.append("✅ Hash function and advisory lock grants")
        return row
