"""Direct and post-match Discord duels. Operates only in the configured guild's #1v1."""
import asyncio
import json
import logging
import time

import discord

import coin_pools as coins
import duel_store as store
from database import connect

log = logging.getLogger(__name__)
quiet = discord.AllowedMentions.none()


def transaction(fn, *args):
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(737015204303)")
        return fn(db, *args)


async def run(fn,*args):
    return await asyncio.to_thread(transaction,fn,*args)


def active(db,guild):
    return db.execute("""SELECT post FROM pcl_duels WHERE guild=%s AND
        (dirty>0 OR (state NOT IN ('void','done') AND deadline<=%s))""",(guild,time.time())).fetchall()


def snapshot(db,guild,post):
    d=store.load(db,guild,post)
    store.tick(db,d)
    return d,store.rating(db,guild,d.a),store.rating(db,guild,d.b),coins.get(db,-post)


def standings(db,guild):
    return db.execute("""SELECT uid,elo,wins,losses FROM duel_ranks WHERE guild=%s
        ORDER BY elo DESC,wins DESC,uid""",(guild,)).fetchall()


def verified(member):
    return member and not member.bot and any(r.name=='Verified' for r in member.roles)


def name(guild,uid):
    m=guild.get_member(uid)
    return m.display_name[:35] if m else 'Former player'


def reserves(snapshot,uid):
    return sum(p.get('captain_price',0)
               for g in (snapshot,snapshot.get('other_game') or {})
               if g.get('locked') and not g.get('committed_result')
               for side in coins.SIDES for p in g.get(side,[]) if p['discord_id']==uid)


def waiting_card(players, deadline):
    count = len(players)
    card = discord.Embed(title="⚔️ 1v1 Queue", color=0x45C998,
        description=f"**Registration open · Closes <t:{int(deadline)}:R>**")
    if count == 1:
        card.description += "\n🟩🟩🟩🟩🟩⬛⬛⬛⬛⬛  1/2 registered"
    else:
        card.description += f"\n{count} waiting · Searching for eligible opponents"
    lines = [f"`{pos:02}` <@{uid}> · **{elo:,}** Elo · Joined <t:{int(joined)}:R>"
             for pos, (uid, joined, elo) in enumerate(players[:12], 1)]
    if count == 1:
        lines.append("`02` Available")
    elif count > 12:
        lines.append(f"+ {count - 12} more in order")
    card.add_field(name="Players", value="\n".join(lines), inline=False)
    card.set_footer(text="Joins and departures reset the one-hour timer. Both players must click Ready.")
    return card


def rules(count=0):
    embed = discord.Embed(title="⚔️ Ranked 1v1s", color=0x8097FF,
                          description=f"**{count} waiting · Open queue**\nJoin the queue for the next eligible opponent "
                                      "or challenge a verified player by name. No 5v5 required.")
    embed.add_field(name="1　Choose an opponent", inline=False,
        value="Use **Join queue** or **Leave queue**. For a specific opponent, use "
              "**Challenge a player**. Invitations expire in 2 minutes. "
              "Both players must click **Ready** within 2 minutes before predictions open. "
              "One ranked result per pair every 24 hours, including post-game challenges. "
              "The waiting list clears after one hour without signup activity.")
    embed.add_field(name="2　Wait for predictions to lock", inline=False,
        value="Verified spectators have 2 minutes to back either side with PCL Coins. "
              "Duelists can’t bet. Unmatched coins return automatically. Maximum total return is 3×.")
    embed.add_field(name="3　Play on Howling Abyss", inline=False,
        value="Create a custom lobby. First kill, first tower or 100 CS wins. Take a screenshot.")
    embed.add_field(name="4　Report the winner", inline=False,
        value="Both players select the winner and confirm. Send disputes to staff. "
              "Unresolved duels are refunded 45 minutes after lock.")
    embed.set_footer(text="1,000 starting Elo · Separate from 5v5 and Captain MMR")
    return embed


class Amount(discord.ui.Modal,title='Predict with PCL Coins'):
    amount=discord.ui.TextInput(label='Whole coins to risk',max_length=12)

    def __init__(self,service,post,side):
        super().__init__(timeout=120)
        self.service,self.post,self.side=service,post,side

    async def on_submit(self,i):
        value=str(self.amount).strip()
        await self.service.bet(i,self.post,self.side,int(value) if value.isdecimal() else 0,True)


class Service:
    def __init__(self,app):
        self.app=app
        self.bot=app.bot
        self.guild=app.membership_guild_id() or 1515283503657259108
        self.serial=asyncio.Lock()
        self.queue_lock = asyncio.Lock()
        self.queue_count = None
        self.board_snapshot = None
        self.board_check = 0
        self.board_initialized = False
        self.worker=None
        self.ready=False
        self.bot.add_view(self.buttons([
            ('join','Join queue'),('leave','Leave queue'),('ready','Ready'),
            ('direct','Challenge a player'),('challenge','Challenge'),('rank','Standings'),('accept','Accept'),('decline','Decline'),
            ('blue','Blue'),('red','Red'),('a','A wins'),('b','B wins'),('staff','Staff')]))

    def start(self):
        if not self.worker or self.worker.done():
            self.worker=asyncio.create_task(self.loop())

    def channel(self):
        guild=self.bot.get_guild(self.guild)
        rooms=[c for c in guild.text_channels if c.name=='1v1'] if guild else []
        return rooms[0] if len(rooms)==1 else None

    def buttons(self,items):
        view=discord.ui.View(timeout=None)
        for key,label in items:
            style={'join':discord.ButtonStyle.success, 'leave':discord.ButtonStyle.danger, 'ready':discord.ButtonStyle.success,
                   'decline':discord.ButtonStyle.danger, 'direct':discord.ButtonStyle.primary,'accept':discord.ButtonStyle.success,'blue':discord.ButtonStyle.primary,
                   'red':discord.ButtonStyle.danger,'challenge':discord.ButtonStyle.primary}
            control=discord.ui.Button(custom_id='pcl:duel:'+key,label=label[:80],
                                      style=style.get(key,discord.ButtonStyle.secondary))
            async def callback(i,k=key):
                await self.interact(i,k)
            control.callback=callback
            view.add_item(control)
        return view

    async def ensure_panel(self):
        room = self.channel()
        if room is None:
            return
        claim = await run(store.claim_panel, self.guild, room.id)
        if not claim:
            return
        lease, post = claim
        panel = None
        if post:
            try:
                panel = await room.fetch_message(post)
            except discord.NotFound:
                pass
        if panel is None:
            # Recover a post sent immediately before a crash during database binding.
            async for message in room.history(limit=50):
                if (message.author.id == self.bot.user.id and message.embeds
                        and message.embeds[0].title == "⚔️ Ranked 1v1s"):
                    panel = message
                    break
        count = len(await run(store.waiting, self.guild))
        card = rules(count)
        items = [('join', 'Join queue'), ('leave', 'Leave queue'),
                 ('direct', 'Challenge a player'), ('rank', '1v1 standings')]
        if panel is None:
            panel = await room.send(embed=card, view=self.buttons(items), allowed_mentions=quiet)
        elif panel.author.id != self.bot.user.id:
            raise ValueError("Invalid duel panel author")
        else:
            ids = [getattr(child, "custom_id", None)
                   for row in panel.components for child in getattr(row, "children", [])]
            if (not panel.embeds or panel.embeds[0].to_dict().get("fields") != card.to_dict()["fields"]
                    or panel.embeds[0].title != card.title or panel.embeds[0].description != card.description
                    or ids != ["pcl:duel:" + k for k, _ in items]):
                await panel.edit(embed=card, view=self.buttons(items), allowed_mentions=quiet)
        await run(store.bind_panel, self.guild, room.id, panel.id, lease)
        self.queue_count = count

    async def update_board(self, room):
        state = await run(store.board, self.guild)
        now = time.monotonic()
        if not state or (state == self.board_snapshot and now < self.board_check):
            return
        post, deadline, expired, menu, players = state
        if not players:
            if post:
                message = room.get_partial_message(post)
                try:
                    if expired:
                        link = f"https://discord.com/channels/{self.guild}/{room.id}/{menu}"
                        card = discord.Embed(title="⌛ 1v1 Queue Expired", color=0xEABA65,
                            description="No signup activity for one hour. The waiting list was cleared.\n"
                                        f"Use **Join queue** on the [Ranked 1v1s panel]({link}) to start again.")
                        await message.edit(embed=card, view=None, allowed_mentions=quiet)
                    else:
                        await message.delete()
                except discord.NotFound:
                    pass
                await run(store.bind_board, self.guild, post, None)
            self.board_snapshot = None
            return
        card = waiting_card(players, deadline)
        view = self.buttons([('join', 'Join queue'), ('leave', 'Leave queue')])
        if post:
            try:
                if state == self.board_snapshot:
                    await room.fetch_message(post)
                else:
                    await room.get_partial_message(post).edit(embed=card, view=view, allowed_mentions=quiet)
            except discord.NotFound:
                if not await run(store.bind_board, self.guild, post, None):
                    return
                post = None
        if not post:
            message = await room.send(embed=card, view=view, allowed_mentions=quiet)
            if not await run(store.bind_board, self.guild, None, message.id):
                await message.delete()
                return
            post = message.id
        self.board_snapshot = (post, deadline, expired, menu, players)
        self.board_check = now + 120

    async def match_waiting(self):
        async with self.queue_lock:
            room = self.channel()
            if not room or room.guild.unavailable:
                await run(store.expire_queue, self.guild)
                return
            ids = await run(store.waiting, self.guild)
            eligible = {uid for uid in ids if verified(room.guild.get_member(uid))}
            while ids:
                removed = set(ids) - eligible if room.guild.chunked else set()
                pair = await run(store.matchup, self.guild, eligible, removed)
                if not pair:
                    break
                msg = await room.send("Preparing a 1v1 ready check…", allowed_mentions=quiet)
                try:
                    if not all(verified(room.guild.get_member(u)) for u in pair):
                        await msg.delete()
                        return
                    await run(store.match_queue, self.guild, room.id, msg.id, pair, eligible)
                except Exception:
                    await msg.delete()
                    raise
                await self.refresh(msg.id)
                a, b = pair
                await room.send(f"<@{a}> <@{b}> · Ready check! {msg.jump_url}",
                                allowed_mentions=discord.AllowedMentions(
                                    users=[discord.Object(id=a), discord.Object(id=b)]),
                                delete_after=120)
                ids = await run(store.waiting, self.guild)
                eligible = {uid for uid in ids if verified(room.guild.get_member(uid))}
            if ids or self.board_snapshot or not self.board_initialized or self.queue_count:
                await self.update_board(room)
                self.board_initialized = True
            if len(eligible if room.guild.chunked else ids) != self.queue_count:
                await self.ensure_panel()

    async def loop(self):
        next_check = 0
        while not self.bot.is_closed():
            try:
                if not self.ready:
                    await run(store.setup)
                    self.ready=True
                if time.monotonic() >= next_check:
                    next_check = time.monotonic() + 120
                    try:
                        await self.ensure_panel()
                    except Exception:
                        log.exception("Could not maintain the 1v1 rules panel")
                for post, in await run(active,self.guild):
                    try:
                        await self.refresh(post)
                    except Exception:
                        log.exception('Duel refresh failed')
                await self.match_waiting()
            except Exception:
                log.exception('Duel worker unavailable')
            await asyncio.sleep(10)

    async def offer(self,source,number,roster):
        try:
            room=self.channel()
            if not room or not self.ready or not self.app.prediction_service:
                return
            if await run(store.window,self.guild,source,number,roster):
                card=discord.Embed(title=f'⚔️ Game #{number} · Run it back 1v1',color=0x59B8F8,
                    description=f'Challenge another player from this game. Challenges close <t:{int(time.time()+600)}:R>.')
                card.set_footer(text='One ranked duel per player per game · Separate 1v1 Elo')
                menu=await room.send(embed=card,view=self.buttons([('challenge','Choose an opponent'),
                    ('rank','1v1 standings')]),allowed_mentions=quiet)
                await run(bind,self.guild,source,menu.id)
        except Exception:
            log.exception('Could not publish optional 1v1 offer')

    def display(self,guild,d,x,y,picks):
        a,b=name(guild,d.a),name(guild,d.b)
        card=discord.Embed(title=f'⚔️ 1v1 #{d.id}',color=0x8097FF)
        card.description=f'🔵 <@{d.a}> · **{x:,}**　vs　🔴 <@{d.b}> · **{y:,}**'
        items=[]
        deadline=f'<t:{int(d.deadline)}:R>'
        if d.state=='pending':
            card.title+=' · Challenge'
            card.description+=f'\nOnly <@{d.b}> can accept. Expires {deadline}. Both players must then click Ready.'
            items=[('accept','Accept'),('decline','Decline')]
        elif d.state in store.CHECKS:
            first = store.ready_player(d)
            card.title += f' · Ready check · {int(first is not None)}/2'
            card.color = discord.Color.gold()
            card.description = '\n'.join(
                f'{side} <@{uid}> · **{elo:,}** · ' + ('✅ Ready' if first == uid else 'Waiting')
                for side, uid, elo in [('🔵', d.a, x), ('🔴', d.b, y)])
            card.description += f'\nBoth players must click **Ready**. Expires {deadline}.'
            card.description += '\nPredictions closed. A decline or timeout cancels this matchup.'
            items = [('ready', 'Ready'), ('decline', 'Decline')]
        elif d.state=='open':
            card.title+=' · Predict the winner'
            card.description+=f'\nPredictions close {deadline}. Wait for the lock to start.'
            totals=[sum(n for _,s,n in picks if s==side) for side in coins.SIDES]
            total=sum(totals)
            pct=round(100*totals[0]/total) if total else 0
            bars=round(pct/10)
            if total:
                card.description+='\n'+'🟦'*bars+'🟥'*(10-bars)
            for idx,label in enumerate((a,b)):
                share=(pct if idx==0 else 100-pct) if total else 0
                card.add_field(name=discord.utils.escape_markdown(label),
                               value=f'{totals[idx]:,} coins · {share}%')
            items=[('blue','Back '+a),('red','Back '+b)]
        elif d.state=='playing':
            card.title+=' · Predictions locked'
            card.description+=f'\nPlay now. Both players select the winner below by {deadline}.'
            if d.report_a or d.report_b:
                card.description+='\nOne result submitted. Waiting for the other player.'
            items=[('a',a+' won'),('b',b+' won')]
        elif d.state=='disputed':
            card.title+=' · Staff review required'
            card.description+=f'\nReports disagree. Provide screenshots to staff. Automatic refund {deadline}.'
        elif d.state=='done':
            card.title+=' · Final'
            card.description+=f'\n🏆 <@{d.winner}> wins · +{d.change} / −{d.change} Elo · Predictions settled.'
            card.color=discord.Color.green()
        else:
            card.title+=' · Closed without a result'
            card.description+='\nNo Elo change. Any stakes were released.'
        if d.state in ('open','playing','disputed'):
            items.append(('staff','Staff'))
        items.append(('rank','1v1 standings'))
        card.set_footer(text=('Spectators only · Unmatched coins refunded · 3× maximum return' if d.state=='open'
                              else 'Howling Abyss · First kill, first tower or 100 CS · 1v1 Elo only'))
        return card,self.buttons(items)

    async def refresh(self,post):
        async with self.serial:
            d,x,y,picks=await run(snapshot,self.guild,post)
            room=self.bot.get_channel(d.channel)
            if room is None:
                return
            card,view=self.display(room.guild,d,x,y,picks)
            try:
                await room.get_partial_message(post).edit(content=f'<@{d.b}>' if d.state=='pending' else None,embed=card,view=view,allowed_mentions=quiet)
            except discord.NotFound:
                await run(discard,self.guild,post)
                return
            await run(clean,d.id,d.dirty)

    def check(self,i,staff=False):
        room=self.channel()
        if not room or i.guild_id!=self.guild or room.id!=i.channel_id:
            raise ValueError('Use the original #1v1 message.')
        if not (self.app.is_admin_member(i.user) if staff else verified(i.user)):
            raise ValueError('You do not have access to this control.')

    async def bet(self,i,post,side,amount,preview):
        await i.response.defer(ephemeral=True,thinking=True)
        try:
            self.check(i)
            async with self.app.result_lock:
                service=self.app.prediction_service
                if not service or service.drafting(i.user.id):
                    raise ValueError('Predictions are unavailable during your draft.')
                reserved=reserves(service.snapshot(),i.user.id)
                def save(db):
                    d=store.load(db,self.guild,post)
                    return store.predict(db,d,i.user.id,side,amount,reserved,preview),d.a if side=="blue" else d.b
                (stake,used,profit),target=await run(save)
            if not preview:
                await i.followup.send(f'Backed <@{target}> with {stake:,} PCL Coins.',ephemeral=True,allowed_mentions=quiet)
                return
            view=discord.ui.View(timeout=90)
            confirm=discord.ui.Button(label='Confirm prediction',style=discord.ButtonStyle.primary)
            async def submit(event):
                await self.bet(event,post,side,stake,False)
            confirm.callback=submit
            view.add_item(confirm)
            await i.followup.send(f'Back <@{target}> for **{stake:,} coins**? If locked now: +{profit:,} on a win, '
                f'−{used:,} on a loss. Amounts can change. Up to {stake:,} at risk. One final pick.',
                view=view,ephemeral=True,allowed_mentions=quiet)
        except (ValueError,RuntimeError) as exc:
            await i.followup.send(str(exc) if isinstance(exc,ValueError) else 'Prediction unavailable.',ephemeral=True)
        except Exception:
            log.exception('Duel prediction error')
            await i.followup.send('Could not verify prediction. Check with staff.',ephemeral=True)

    async def interact(self,i,key,post=None,target=None):
        try:
            confirmed=key.startswith("confirm_")
            key=key.removeprefix("confirm_")
            staff=key in ('staff','resolve_a','resolve_b','void')
            self.check(i,staff)
            uid=i.user.id
            post=post or i.message.id
            if key in coins.SIDES:
                return await i.response.send_modal(Amount(self,post,key))
            await i.response.defer(ephemeral=True,thinking=True)
            if key=='rank':
                rows=await run(standings,self.guild)
                lines=[]
                for pos,(player,elo,w,l) in enumerate(rows,1):
                    if pos<=10 or player==uid:
                        lines.append(f'**{pos}.** <@{player}> · **{elo:,}** · {w}W {l}L · {w/(w+l):.0%}')
                card=discord.Embed(title='🏆 1v1 standings',color=0x59B8F8,
                    description='\n'.join(lines) or 'First duel still up for grabs. Everyone starts at 1,000 Elo.')
                card.set_footer(text='Top 10 and your rank · All time · Ranked 1v1s only')
                return await i.followup.send(embed=card,ephemeral=True,allowed_mentions=quiet)
            if key in ('join', 'leave'):
                status = await run(store.queue_action, self.guild, i.channel_id, post, uid, key == 'join')
                await i.followup.send(status, ephemeral=True)
                await self.match_waiting()
                return
            if key == 'direct':
                view = discord.ui.View(timeout=90)
                picker = discord.ui.UserSelect(placeholder="Search members…")
                async def pick(event):
                    await self.interact(event, 'direct_invite', post, int(event.data['values'][0]))
                picker.callback = pick
                view.add_item(picker)
                return await i.followup.send(
                    "Search for a verified player. Selecting a name sends the challenge.",
                    view=view, ephemeral=True)
            if key in ('challenge','invite'):
                source,ids=await run(roster,self.guild,post)
                if uid not in ids:
                    raise ValueError('Only players from this game can challenge.')
                opponents=[u for u in ids if u!=uid and verified(i.guild.get_member(u))]
                if not opponents:
                    raise ValueError('No verified opponents available.')
                if key=='challenge':
                    view=discord.ui.View(timeout=90)
                    select=discord.ui.Select(placeholder='Choose an opponent',options=[
                        discord.SelectOption(label=name(i.guild,u),value=str(u),
                            description='@'+i.guild.get_member(u).name[:90]) for u in opponents])
                    async def choose(event):
                        await self.interact(event,'invite',post,int(event.data['values'][0]))
                    select.callback=choose
                    view.add_item(select)
                    return await i.followup.send('Select a player to issue a ranked challenge.',view=view,ephemeral=True)
                if target not in opponents:
                    raise ValueError('Opponent unavailable.')
            if key in ('direct_invite', 'invite'):
                if target == uid or not verified(i.guild.get_member(target)):
                    raise ValueError("Choose another verified member of this server.")
                msg=await i.channel.send('Preparing a 1v1…',allowed_mentions=quiet)
                try:
                    if key == 'direct_invite':
                        await run(store.direct, self.guild, post, i.channel_id, msg.id, uid, target)
                    else:
                        await run(store.invite,self.guild,source,i.channel_id,msg.id,uid,target)
                except Exception:
                    await msg.delete()
                    raise
                post=msg.id
                try:
                    await i.channel.send(f'<@{target}> · <@{uid}> challenged you! {msg.jump_url}',
                        allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=target)]),
                        delete_after=120)
                except discord.HTTPException:
                    log.warning('Unable to notify duel opponent')
            else:
                d=await run(store.load,self.guild,post)
                if d.channel!=i.channel_id:
                    raise ValueError('Use the original challenge.')
                if key == 'ready' and not all(verified(i.guild.get_member(u)) for u in (d.a,d.b)):
                    raise ValueError('Both players must still be verified.')
                if key=='accept' and not verified(i.guild.get_member(d.a)):
                    raise ValueError('Challenger unavailable.')
                if not confirmed and key in ('staff','a','b'):
                    view=discord.ui.View(timeout=60)
                    if staff:
                        actions=['void']
                        if d.state in ('playing','disputed'):
                            actions+=['resolve_a','resolve_b']
                    else:
                        if uid not in (d.a,d.b) or d.state!='playing':
                            raise ValueError('Only duelists can report during play.')
                        actions=[key]
                    for action in actions:
                        label='Void and refund' if action=='void' else 'Winner · '+name(i.guild,getattr(d,action[-1]))
                        button=discord.ui.Button(label=label,style=discord.ButtonStyle.danger)
                        async def confirm(event,act=action):
                            await self.interact(event,'confirm_'+act,post)
                        button.callback=confirm
                        view.add_item(button)
                    return await i.followup.send('Confirm your decision. This is final.',view=view,ephemeral=True)
                if not confirmed and key not in ("accept","decline","ready"):
                    raise ValueError("Confirm your choice first.")
                def apply(db):
                    current=store.load(db,self.guild,post)
                    store.act(db,current,uid,key,staff)
                await run(apply)
                if key == 'accept':
                    await i.channel.send(f'<@{d.a}> · Challenge accepted! Both players must click Ready. {i.message.jump_url}',
                        allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=d.a)]),
                        delete_after=120)
            await i.followup.send('Saved. Check the 1v1 card for the current status.',ephemeral=True)
            await self.refresh(post)
        except Exception as exc:
            if isinstance(exc,ValueError):
                message=str(exc)
            else:
                log.exception('Duel action failed')
                message='Check the current 1v1 card or contact staff.'
            if not i.response.is_done():
                await i.response.send_message(message,ephemeral=True)
            elif not i.is_expired():
                await i.followup.send(message,ephemeral=True)


def bind(db,guild,source,menu):
    db.execute("UPDATE duel_windows SET menu=%s WHERE guild=%s AND source=%s",(menu,guild,source))


def roster(db,guild,menu):
    row=db.execute("""SELECT source,roster FROM duel_windows WHERE guild=%s AND menu=%s
                    AND deadline>%s""",(guild,menu,time.time())).fetchone()
    if not row:
        raise ValueError('Challenge window closed. Try again after your next game.')
    return row[0],json.loads(row[1])


def clean(db,id,version):
    db.execute("UPDATE pcl_duels SET dirty=0 WHERE id=%s AND dirty=%s",(id,version))


def discard(db,guild,post):
    d=store.load(db,guild,post)
    if d.state not in ('done','void'):
        coins.finish(db,guild,-post,'void')
        if d.state in store.CHECKS:
            store.release(db, d, store.ready_player(d))
        d.state='void'
        store.persist(db,d)
    clean(db,d.id,d.dirty)
