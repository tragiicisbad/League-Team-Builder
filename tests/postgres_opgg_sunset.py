"""Run the cutoff against isolated PostgreSQL with simulated Discord resources."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import discord
import psycopg

import database
import opgg_sunset as sunset
import role_sync
import riot_integration
from ticketing import TicketStore


async def stream(items):
    for item in items:
        yield item


async def exercise():
    database.setup_database()
    riot_integration.setup()
    marker = NS(id=7, name="Missing OP.GG")
    verified = NS(id=8, name="Verified")
    panel = NS(id=9, author=NS(id=99), marker=sunset.PANEL_MARK)
    signup = NS(author=panel.author, marker=sunset.PANEL_MARKER)
    messages = [panel, NS(id=10)]
    channel = NS(name=sunset.PANEL_NAME, threads=[], delete=AsyncMock(),
                 history=lambda **kw: stream(messages), archived_threads=lambda **kw: stream([]))
    public = NS(fetch_message=AsyncMock(return_value=signup),
                permissions_for=lambda role: NS(view_channel=True, read_message_history=True))
    members = {}
    guild = NS(id=42, unavailable=False, default_role=None, channels=[],
               fetch_channel=AsyncMock(side_effect={50: public, 51: channel}.__getitem__),
               fetch_roles=AsyncMock(return_value=[marker, verified]),
               fetch_members=lambda **kw: stream(members.values()),
               fetch_member=AsyncMock(side_effect=members.__getitem__))
    store = TicketStore()
    store.setup()
    store.panel = lambda gid: 10
    app = NS(bot=NS(get_guild=lambda gid: guild, user=panel.author), VERIFIED_ROLE_NAME="Verified",
             native_tickets=NS(store=store, config=NS(guild_id=42, panel_id=50)),
             queue_snapshot_restored=True, queue_locked=True, player_queue={1: {}},
             other_game=None, refresh_return=AsyncMock())
    for uid in range(1, 6):
        database.save_player(uid, f"Fixture{uid}", "Silver IV", 800, "Mid", "ADC", third_role="Top")
        roles = [verified, marker] if uid != 5 else [verified]
        members[uid] = NS(id=uid, guild=guild, bot=False, roles=roles, joined_at=datetime.now(timezone.utc),
                          remove_roles=AsyncMock(side_effect=lambda role, roles=roles, **kw: roles.remove(role)))
    with database.connect() as db:
        originals = db.execute("SELECT * FROM players ORDER BY discord_id").fetchall()
        db.execute("""INSERT INTO opgg_submission_panels(guild_id,enabled,role_id,channel_id,review_id,message_id)
                      VALUES (42,TRUE,7,51,52,9)""")
        for uid, status in enumerate(("rejected", "pending", "approved"), 2):
            db.execute("""INSERT INTO opgg_player_submissions(guild_id,player_id,url,account_key,consent,status)
                          VALUES (42,%s,'fixture',%s,TRUE,%s)""", (uid, str(uid), status))
    with (patch.object(sunset, "membership_guild_id", return_value=42),
          patch.object(discord, "TextChannel", NS),
          patch.object(sunset.pcl_ui, "marked", side_effect=lambda msg, label: msg.marker == label)):
        assert not await sunset.retire(app)
        assert members[1].roles == [verified, marker]
        assert members[2].roles == []
        assert all(members[n].roles == [verified] for n in (3, 4, 5))
        app.queue_locked = False
        assert not await sunset.retire(app)
        channel.delete.assert_not_awaited()
        messages.pop()
        assert await sunset.retire(app)
        assert await sunset.retire(app)
        channel.delete.assert_awaited_once()
    with database.connect() as db:
        assert db.execute("SELECT * FROM players ORDER BY discord_id").fetchall() == originals
        assert db.execute("SELECT discord_id,status FROM pcl_return_reviews ORDER BY discord_id").fetchall() == [
            (1, "pending"), (2, "pending")]
        assert db.execute("SELECT enabled FROM opgg_submission_panels").fetchone() == (False,)
        assert db.execute("SELECT count(*) FROM opgg_player_submissions").fetchone() == (3,)
    states = role_sync.evidence(42, [1, 2, 3, 4, 5, 6])
    assert states[1].retired and states[2].review == "pending"
    assert states[3].submission == "pending" and states[4].submission == "approved"
    assert states[5].finished and states[5].marker_id == 7 and not states[6].registered
    # Recreate a previously Verified signup with private staff evidence only.
    member = members[1]
    with database.connect() as db:
        ticket = db.execute("""INSERT INTO native_tickets(guild_id,owner_id,kind,status,created_at)
                            VALUES(42,1,'signup','closed',%s) RETURNING id""", (member.joined_at,)).fetchone()[0]
        db.execute("INSERT INTO ticket_intake(ticket_id,verified_by) VALUES(%s,99)", (ticket,))
        url = "https://op.gg/lol/summoners/na/Fixture-NA1"
        db.execute("""INSERT INTO ticket_profiles(ticket_id,identity,original_url,profile_url,region,
                   game_name,tag_line,message_id,submitted_at) VALUES(%s,'test',%s,%s,'na','Fixture','NA1',70,%s)""",
                   (ticket, url, url, member.joined_at))
        db.execute("""INSERT INTO staff_opgg_evidence(player_id,ticket_scope,identity,original_url,
                   profile_url,region,game_name,tag_line,submitted_by,submitted_at)
                   VALUES(1,%s,'test',%s,%s,'na','Fixture','NA1',99,%s),
                         (2,0,'rejected',%s,%s,'na','Rejected','NA1',99,%s)""",
                   (ticket, url, url, member.joined_at, url, url, members[2].joined_at))
    states = role_sync.evidence(42, [1, 2])
    cycle = states[1].recovery_cycle
    assert cycle and not states[2].recovery_cycle
    assert role_sync.decision(member, states[1], verified, marker)[0] == ("restore",)
    assert not role_sync.complete_recovery(42, 1, 99, cycle, member, (verified, marker))
    with database.connect() as db:
        db.execute("UPDATE staff_opgg_evidence SET submitted_at=now() WHERE player_id=1")
    assert not role_sync.evidence(42, [1])[1].recovery_cycle
    with database.connect() as db:
        db.execute("UPDATE staff_opgg_evidence SET submitted_at=%s,ticket_scope=0 WHERE player_id=1",
                   (member.joined_at,))
        db.execute("UPDATE pcl_return_reviews SET version=1 WHERE cycle=%s", (cycle,))
    assert not role_sync.evidence(42, [1])[1].recovery_cycle
    with database.connect() as db:
        db.execute("UPDATE pcl_return_reviews SET version=0 WHERE cycle=%s", (cycle,))
    member.roles.append(verified)
    assert role_sync.complete_recovery(42, 1, 99, cycle, member, (verified, marker))
    assert not role_sync.complete_recovery(42, 1, 99, cycle, member, (verified, marker))
    after = role_sync.evidence(42, [1, 2])
    assert not after[1].retired and after[1].review == "approved" and after[2].retired
    assert role_sync.decision(member, after[1], verified, marker)[0] == ()
    with database.connect() as db:
        assert not db.execute("SELECT 1 FROM approved_opgg_profiles").fetchone()
        assert db.execute("SELECT * FROM players ORDER BY discord_id").fetchall() == originals
    print("Staff recovery, rejection protection, stable repeat and private evidence passed")
    print("OP.GG retirement cutoff, access, preserved data, safe deletion and retry passed")


if __name__ == "__main__":
    schema = "sunset_" + uuid4().hex
    local = "host=127.0.0.1 port=55479 dbname=postgres user=opgg"
    with psycopg.connect(local, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
