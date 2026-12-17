"""Render real registered callbacks against a disposable populated schema."""
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from staff_dashboard_views import Page, MODULES
from staff_dashboard_players import player
import staff_dashboard
from test_staff_dashboard import fixture
from test_staff_dashboard_lifecycle import interaction


async def exercise():
    with patch("discord.ext.commands.Bot.run"):
        import bot as app
    app.riot.setup()
    import suggestion_store
    import dev_hour_store
    suggestion_store.init()
    dev_hour_store.init()
    native = getattr(app, "achievement_admin", None)
    if native:
        native.store.setup()
    service = app.bot.staff_dashboard
    assert app.bot.get_command("staffpanel")
    assert app.bot.get_command("edit")
    assert app.bot.get_command("queuepenalties")
    _, guild, dest = fixture()
    guild.get_channel = lambda cid: None
    guild.get_member = lambda uid: None
    guild.chunked, guild.unavailable = True, False
    guild.roles.append(NS(name="Verified", members=[]))
    guild.members = []
    guild.me.guild_permissions = NS(manage_roles=False)
    guild.roles[0].name = "Moderator"
    guild.fetch_member.side_effect = lambda uid: NS(id=uid, guild=guild, bot=False, roles=[], display_name="Fictional",
        guild_permissions=NS(administrator=True))
    guild.fetch_channel.return_value = dest
    i = interaction()
    i.guild = guild
    i.channel_id = 5
    i.message.id = 8

    def check():
        kwargs = i.edit_original_response.await_args.kwargs
        view = kwargs["view"]
        assert view.has_components_v2() and len(view.children) == 1
        assert view.total_children_count <= 40 and view.content_length() <= 4000
        assert not kwargs.get("embed")
        i.edit_original_response.reset_mock()
        return view

    with (patch.object(app, "membership_guild_id", return_value=1),
          patch("database.membership_guild_id", return_value=1),
          patch.object(app.bot, "get_guild", return_value=guild),
          patch.object(app, "queue_snapshot_restored", True),
          patch.object(app, "native_tickets", NS(config=NS(guild_id=1, panel_id=2, archive_id=3, category_id=4),
                                                is_staff=lambda actor: True)),
          patch.object(staff_dashboard, "validate", return_value=dest),
          patch("history_recovery_discord.authorized", AsyncMock(return_value=True))):
        for name in dict.fromkeys((*MODULES, *service.routes)):
            await service.open(i, guild, name)
            page = check()
            if name == "Settings" and native:
                with patch.object(app.achievement_admin, "allowed", AsyncMock(return_value=True)):
                    await next(b for b in page.walk_children() if getattr(b,"label",None) == "Achievements").callback(i)
                    assert i.followup.send.await_args.kwargs["embed"].title == "Achievement administration"
            if name == "Settings" and hasattr(app.bot, "staff_dashboard_seasonal_titles"):
                with patch("database.membership_guild_id", return_value=1):
                    await next(b for b in page.walk_children() if getattr(b,"label",None) == "Seasonal titles").callback(i)
                    assert any(f.name.startswith("Evidence") for f in i.followup.send.await_args.kwargs["embed"].fields)
            if name == "Statistics":
                for label in ("Standings", "Results", "Leaderboard", "Win rate"):
                    await next(b for b in page.walk_children() if getattr(b,"label",None)==label).callback(i)
                    check()
        await player(Page(service, guild, 6, "Players"), i, 99)
        page = check()
        await next(b for b in page.walk_children() if getattr(b,"label",None)=="Ratings & peak rank").callback(i)
        assert isinstance(i.followup.send.await_args.kwargs.get("view"), app.EditRatingsView)
        print("Offline dashboard routes, navigation and rating editor passed")
