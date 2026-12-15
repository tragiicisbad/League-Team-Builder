"""Run with PYTHONPATH=. and a disposable localhost PostgreSQL cluster on port 55479."""

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import psycopg

import database
import opgg_submissions as panel
import riot_integration
from test_opgg_setup import Server
from profile_accounts import approve_profile, approved_profile_url


async def exercise(schema):
    database.setup_database()
    riot_integration.setup()
    database.setup_database()
    server = Server()
    service, guild = server.service, server.guild
    with server.transport():
        before = await service.report(guild, "diagnose")
        assert "preflight passed" in str(before.to_dict()), before.to_dict()
        assert not panel.panels() and not server.channels
        # Isolate a read-only worker role. Never grant access outside the random test schema.
        worker = schema + "_reader"
        with database.connect() as conn:
            conn.execute(f"CREATE ROLE {worker} NOLOGIN")
            conn.execute(f"GRANT USAGE ON SCHEMA {schema} TO {worker}")
            conn.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {worker}")
        original = database.DATABASE_URL
        try:
            database.DATABASE_URL = original + f" options='-csearch_path={schema} -crole={worker}'"
            report = await service.report(guild, "diagnose")
            assert "write privileges missing" in str(report.to_dict()), report.to_dict()
            assert not server.channels
        finally:
            database.DATABASE_URL = original
            with database.connect() as conn:
                conn.execute(f"REVOKE SELECT ON ALL TABLES IN SCHEMA {schema} FROM {worker}")
                conn.execute(f"REVOKE USAGE ON SCHEMA {schema} FROM {worker}")
                conn.execute(f"DROP ROLE {worker}")
        async with panel.discord_operation(guild.id, "setup"):
            for operation in ("setup", "role sync"):
                try:
                    async with panel.discord_operation(guild.id, operation):
                        raise AssertionError("Conflicting operation admitted")
                except panel.ProfileLinkError:
                    pass
            with database.connect() as conn:
                assert conn.execute("SELECT NOT pg_try_advisory_lock(hashtextextended(%s, 0))",
                                    ("opgg:42:setup",)).fetchone()[0]
        # Simulate shutdown after sending the panel and before checkpointing its ID.
        with patch.object(panel, "execute", side_effect=psycopg.OperationalError("SECRET")):
            interaction = NS(response=AsyncMock(), followup=AsyncMock())
            await panel.ConfirmSetup(service, guild, 10).confirm.callback(interaction)
            failure = interaction.followup.send.await_args.kwargs["embed"]
            assert "Panel message persistence" in str(failure.to_dict())
        assert not panel.panels()[0].enabled and len(server.messages) == 1
        assert "disabled" in server.messages[0].embeds[0].description
        restarted = panel.SubmissionService(server.bot, None, ["Moderator"], "Verified")
        restarted.task = service.task
        assert failure.fields[-1].value in str((await restarted.report(guild, "status")).to_dict())
        await restarted.setup(guild)
        assert panel.panels()[0].enabled and panel.panels()[0].message_id == 77
        for uid in (11, 12):
            database.save_player(uid, "Fixture", "Silver IV", 800, "Mid", "ADC", "Jungle")
        link = "https://op.gg/lol/summoners/na/Fixture-NA1"
        approve_profile(11, 10, link, None, guild_id=guild.id)
        pending = panel.submit_account(guild.id, 12, link.replace("Fixture", "Second"), True)
        server.http.get_members.return_value = [server.member(uid, [43]) for uid in (11, 12)]
        await asyncio.gather(restarted.setup(guild), restarted.setup(guild))
        assert all(call.args[1] == 12 for call in server.http.add_role.await_args_list)
        assert server.http.add_role.await_count == 2
        assert approved_profile_url(11) == link
        assert panel.get_submission(guild.id, player_id=12).id == pending
        assert len(server.channels) == 2 and len(server.messages) == 1
        server.http.create_role.assert_awaited_once()
        with database.connect() as conn:
            conn.execute("ALTER TABLE opgg_player_submissions RENAME COLUMN consent TO missing")
        assert "42703" in str((await restarted.report(guild, "diagnose")).to_dict())
        with database.connect() as conn:
            conn.execute("ALTER TABLE opgg_submission_panels RENAME TO unavailable")
        assert "42P01" in str((await restarted.report(guild, "status")).to_dict())


if __name__ == "__main__":
    schema = "opgg_" + uuid4().hex
    local = "host=127.0.0.1 port=55479 dbname=postgres user=opgg"
    with psycopg.connect(local, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            asyncio.run(exercise(schema))
            print("OP.GG setup, locking, restart, approval, pending and schema checks passed")
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
