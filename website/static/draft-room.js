'use strict';
const el = id => document.getElementById(id);
const roles = draftPlan.roles, colors = ['Blue','Red'];
const fmt = n => n == null ? '—' : n.toLocaleString('en-US');
let state, pins = {}, hidden = false, filter = '', selected = null;
let lineup = {}, busy = false, reading = false, generation = 0, timer;
function node(tag,cls,...contents) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  n.append(...contents);
  return n;
}
const div = (cls,...contents) => node('div',cls,...contents);
const note = text => node('p','',text);
function button(cls,label,click,pressed) {
  const b = node('button',cls,label);
  b.onclick = click;
  if (pressed !== undefined) b.setAttribute('aria-pressed',String(pressed));
  return b;
}
function link(label,url) {
  const a = node('a','',label);
  a.href = url;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  return a;
}
function solo(p) {
  return /^https:\/\/(www\.)?op\.gg\/lol\/summoners\/[a-z]+\/[^/?#\s]+$/i.test(p.opgg)
    ? link(p.solo || 'OP.GG ↗',p.opgg) : '—';
}
function image(file,alt) {
  const img = node('img');
  img.src = '/static/'+file+'.png';
  img.alt = alt;
  return img;
}
const rank = p => image('rank-'+p.rank,'');
const icon = r => r === 'Fill' ? node('span','','🎲') : image('lane-'+(r==='ADC'?'bot':r.toLowerCase()),r);
function lanes(id,editable=false) {
  const p = state.players[id];
  return div('lanes',...(editable && !hidden ? p.allowed : p.prefs).map(r=>{
    if (!editable || hidden) return icon(r);
    const b = button('pin',icon(r),()=>{pins=draftPlan.toggle(pins,id,r);draftTools.clearTrials();draw()},pins[id]===r);
    b.title = 'Plan '+p.name+' for '+r;
    b.setAttribute('aria-label',b.title);
    return b;
  }));
}
function team(t) {
  const ids = state.teams[t], assigned = state.assignments[t];
  const box = node('section','team '+(t?'red':''),div('row',node('h2','',colors[t]+' team'),
    state.confirmed[t]?'Confirmed':ids.length+' / 5'));
  ids.forEach((id,i)=>{
    const p = state.players[id], lane = roles.find(r=>assigned[r]===id);
    const info = div('',node('b','',p.name));
    if (!i) info.append(node('small','','CAPTAIN'));
    info.append(lanes(id,t===state.side && !!state.remaining.length));
    if (lane) info.append(node('strong','',lane));
    box.append(div('player',rank(p),info));
  });
  for (let i=ids.length;i<5;i++) box.append(div('player empty','0'+(i+1)+'　 Open slot'));
  return box;
}
function choose(r) {
  filter = filter===r ? '' : r;
  selected = null;
  draw();
}
function fits(id,r,plan=pins,extra=[]) {
  return draftPlan.possible(state,{...plan,[id]:r},[...extra,[state.side,id]]);
}
function count(r,trial=false) {
  const after = trial ? {...pins,[selected]:filter} : pins;
  return state.remaining.filter(id=>(!trial || id!==selected) && state.players[id].allowed.includes(r)
    && fits(id,r,after,trial?[[state.side,selected]]:[])).length;
}
function planBar() {
  const toggle = button('',hidden?'Show private plan':'Hide plan',()=>{
    hidden=!hidden;selected=null;filter='';draw();
  });
  if (hidden) return div('row','Plan hidden',toggle);
  const slots = div('slots');
  for (const r of roles) {
    const owner = Object.keys(pins).find(id=>pins[id]===r);
    const b = button('slot'+(owner?' covered':''),icon(r),()=>choose(r),filter===r);
    b.append(node('span','',r,node('small','',owner?state.players[owner].name:'Open · '+count(r))));
    slots.append(b);
  }
  return div('plan',div('',node('small','tip','PRIVATE PLAN  /  ONLY YOU'),
    note('Tap a role on your team to plan it.'),note('Tap the active lane again to see everyone.')),slots,toggle);
}
function coverage() {
  const open = roles.filter(r=>!Object.values(pins).includes(r));
  const trial = selected!=null && open.includes(filter) && fits(selected,filter);
  const heading = trial?'IF '+state.players[selected].name.toUpperCase()+' PLAYS '+filter.toUpperCase():'OPEN LANES';
  const choices = div('inline');
  for (const lane of open.filter(x=>!trial || x!==filter)) {
    const n = count(lane,trial);
    const b = button(n<2?'warn':'',icon(lane),()=>choose(lane));
    b.append(lane+' · '+n+(n===1?' option':' options'));
    choices.append(b);
  }
  return div('coverage',node('small','',heading),choices,div('legend',draftPlan.possible(state,pins)
    ? 'Counts preserve your plan and a full lineup for both teams. Flex players can count in multiple lanes.'
    : 'This plan needs a role change to complete both teams.'));
}
function stats(p,r) {
  const record = p.record[r||'Overall'];
  const [w,l] = record || [0,0];
  return {rating:r?p.ratings[r]:p.rating, record:record?w+'W '+l+'L':'—',
    rate:w+l?Math.round(100*w/(w+l))+'%':'—'};
}
function pool() {
  const r=filter;
  const ids = state.remaining.filter(i=>!r || state.players[i].allowed.includes(r));
  const score = id => stats(state.players[id],r).rating ?? -1;
  ids.sort((a,b)=>score(b)-score(a));
  if (!ids.includes(selected)) selected=null;
  const all = button('all-players','All players · '+state.remaining.length,()=>choose(''),!r);
  const box = node('section','pool',div('row',node('h2','',r?r+' comparison':'Available players'),all));
  box.append(div('table head',...['PLAYER','PREFS',(r||'PCL').toUpperCase()+' ↓','RECORD','WIN %',r?'CHOICE':'SOLO/DUO']
    .map(x=>node('small','',x))));
  for (const id of ids) {
    const p=state.players[id], d=stats(p,r);
    const name = node('button','name',rank(p),node('span','',p.name));
    const pref = ['Primary','Secondary','Third'][p.prefs.indexOf(r)] || 'Fill';
    const row = div('table'+(id===selected?' sel':''),name,lanes(id),node('b','rating',fmt(d.rating)),
      node('span','',d.record),node('span','',d.rate),
      node('span',r&&!fits(id,r)?'warn':'tip',r?(!fits(id,r)?'Replan':pref):solo(p)));
    row.onclick = e=>{
      if (e.target.closest('a')) return;
      selected=id; draw();
      document.querySelector('.detail').scrollIntoView({block:'nearest'});
    };
    box.append(row);
  }
  box.append(div('legend',!ids.length?'No remaining players for this lane.':r?
    'Sorted by '+r+' rating. Records reflect '+r+' games only.':'Sorted by PCL rating. Select a player to review their roles.'));
  if (!hidden) box.append(coverage());
  return box;
}
function detail() {
  const id=selected,p=state.players[id],moves=state.moves[id];
  const info = div('',node('small','','SELECTED PLAYER'),node('strong','',p.name),
    node('p','',fmt(p.rating)+' PCL · ',solo(p)));
  if (p.season) info.append(link('View season ↗','/#season/current/'+p.season));
  const split = div('stats');
  for (const r of p.allowed) {
    const s=stats(p,r);
    split.append(div(r===filter?'tip':'',div('inline',icon(r),r),node('strong','',fmt(s.rating)),note(s.record+' · '+s.rate)));
  }
  const action=div('');
  if (moves) {
    for (const [t,u] of moves) if (u!==id) action.append(note(colors[t]+' automatically gets '+state.players[u].name));
    if (moves.length===1) action.append(note('No automatic picks.'));
    action.append(button('commit','Confirm '+p.name+' for '+colors[state.side],()=>send({action:'pick',player:id})));
  } else action.append(note(state.order[state.turn]===state.side?'This pick cannot complete both teams.':'Waiting for the other captain.'));
  return node('section','detail',info,split,action);
}
function assignment() {
  const t=state.side, saved=state.assignments[t];
  const box=node('section','lineup',node('h2','','Assign roles · '+colors[t]));
  if (state.confirmed[t]) {
    box.append(note('Team confirmed. Waiting for the other captain.'));
    return box;
  }
  box.append(note('Choose one role per player. Tap again to clear.'));
  if (!hidden && Object.keys(pins).length && draftPlan.possible(state,pins)) {
    box.append(button('','Use my private plan',()=>{
      lineup={...saved};
      for (const [id,lane] of Object.entries(pins)) {
        for (const r of roles) if (lineup[r]===Number(id)) delete lineup[r];
        lineup[lane]=Number(id);
      }
      draw();
    }));
  }
  const fields=div('official');
  const planned=Object.fromEntries(roles.filter(r=>lineup[r]!=null).map(r=>[lineup[r],r]));
  const total=roles.filter(r=>lineup[r]!=null).length;
  const progress=node('strong','progress',total+' / 5 assigned');
  progress.setAttribute('role','status');
  box.firstChild.append(progress);
  for (const id of state.teams[t]) {
    const p=state.players[id], current=roles.find(r=>lineup[r]===id);
    const locked=state.fixed.includes(current);
    const choices=div('choices');
    const options=p.allowed.length===5 ? roles : p.allowed;
    for (const r of options) {
      const active=current===r, taken=!active && lineup[r]!=null;
      const pick=button('choice',icon(r),()=>{
        draftTools.clearSwap();
        if (current) delete lineup[current];
        if (!active) lineup[r]=id;
        draw();
        el('seat-'+id+'-'+r)?.focus({preventScroll:true});
      },active);
      pick.id='seat-'+id+'-'+r;
      pick.disabled=locked || state.fixed.includes(r) || taken || (!active && !fits(id,r,planned));
      pick.title=taken ? r+' · '+state.players[lineup[r]].name :
        locked ? r+' · Locked' : pick.disabled ? r+' · Change another role first' : r;
      pick.setAttribute('aria-label',p.name+' · '+pick.title);
      choices.append(pick);
    }
    const label=node('strong','',p.name);
    label.title=p.name;
    const identity=div('identity',label);
    if (current) {
      const rating=p.ratings?.[current];
      const elo=node('b','lane-elo',Number.isFinite(rating) ? fmt(rating)+' Elo' : 'Elo unavailable');
      elo.title=current+' role rating';
      identity.append(elo);
    }
    const lane=current ? (locked?'Locked · ':'✓ ')+current : options.length===5?'Fill':'Unassigned';
    const details=div('seat-details',node('span','lane-name',lane));
    const profile=solo(p);
    if (profile instanceof HTMLAnchorElement) {
      profile.textContent=p.solo || 'View OP.GG';
      profile.title='View '+p.name+' on OP.GG';
      details.append(div('solo-rank','Solo/Duo ',profile));
    }
    fields.append(div('seat'+(current?' filled':''),div('who',identity,details),choices));
  }
  const valid=roles.every(r=>lineup[r]!=null) && new Set(Object.values(lineup)).size===5;
  const dirty=roles.some(r=>lineup[r]!==saved[r]);
  const save=button('','Save roles to Discord',()=>send({action:'lineup',lineup}));
  save.disabled=!valid || !dirty;
  const confirm=button('commit','Confirm '+colors[t]+' team',()=>send({action:'confirm'}));
  confirm.disabled=!valid || dirty;
  box.append(fields,div('actions',save,confirm));
  return box;
}
function draw() {
  const drafting=state.remaining.length>0, own=state.order[state.turn]===state.side;
  const title = drafting?(own?'Your pick':'Waiting for '+colors[state.order[state.turn]]) : 'Review lineups';
  const strip=div('strip',div('',node('h2','tip',title+' · '+colors[state.side]+' team'),
    note(drafting?'Pick '+(state.turn+1)+' of '+state.order.length:'Both captains must confirm.')));
  const steps=div('steps');
  const used=state.teams.map(t=>t.length-1);
  state.order.forEach((t,i)=>{
    const done=used[t]-- > 0;
    steps.append(node('span',(t?'red ':'')+(done?'done':state.turn===i?'on':''),(done?'✓':i+1)+' '+colors[t]));
  });
  strip.append(steps);
  const board=el('board');
  board.replaceChildren(strip);
  if (drafting) board.append(planBar());
  if (!hidden) board.append(draftTools.render(drafting));
  else if (!drafting) board.append(div('row','Private tools hidden',
    button('','Show private plan',()=>{hidden=false;draw()})));
  board.append(div('grid',team(0),drafting?pool():assignment(),team(1)));
  if (drafting && selected!=null) board.append(detail());
}

function clearBoard(message) {
  draftTools.reset();
  state=null; pins={}; filter=''; selected=null; lineup={}; hidden=false;
  el('board').replaceChildren();
  el('game').textContent='PCL / CAPTAINS DRAFT';
  el('discord').hidden=true;
  el('status').textContent=message;
}
function show(data) {
  const mine=data.assignments[data.side];
  if (!state || state.room!==data.room || state.side!==data.side) {
    clearBoard('');
    lineup={...mine};
  } else {
    if (JSON.stringify(state)===JSON.stringify(data)) return;
    draftTools.advance(data);
    if (state.turn!==data.turn) selected=null;
    if ((state.remaining.length && !data.remaining.length) ||
        JSON.stringify(state.assignments[data.side])!==JSON.stringify(mine)) lineup={...mine};
  }
  state=data;
  el('game').textContent='GAME #'+data.game+' / CAPTAINS DRAFT';
  el('discord').href=data.discord;
  el('discord').hidden=false;
  draw();
}
async function refresh(message='') {
  if (reading || busy || document.hidden) return;
  const serial=++generation;
  clearTimeout(timer);
  reading=true;
  let delay=3000;
  try {
    const res=await fetch('/api/draft',{cache:'no-store',signal:AbortSignal.timeout(10000)});
    const data=res.ok?await res.json():null;
    if (serial!==generation) return;
    if (data) {
      show(data);
      el('status').textContent=message;
    } else if (res.status===401) {
      clearBoard('Sign in with Discord, then return to this tab.');
      el('status').append(link('Sign in ↗','/auth/discord'));
      delay=0;
    } else if (res.status===403 || res.status===404) {
      clearBoard(res.status===403?'Only the current captains can open this room.':
        'No active draft. Finish captain selection and side choice in Discord first.');
      delay=0;
    } else throw Error();
  } catch {
    if (serial!==generation) return;
    clearBoard('Unable to refresh the room. Retrying… You can still draft in Discord.');
    delay=6000;
  } finally {
    if (serial===generation) {
      reading=false;
      el('board').inert=false;
      if (delay) timer=setTimeout(refresh,delay);
      else el('status').append(button('','Refresh',()=>refresh()));
    }
  }
}
async function send(fields) {
  if (busy || !state) return;
  busy=true; ++generation; reading=false; clearTimeout(timer);
  el('board').inert=true;
  el('status').textContent='Saving to Discord…';
  let message='';
  try {
    const res=await fetch('/api/draft',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({room:state.room,revision:state.revision,...fields}),signal:AbortSignal.timeout(30000)});
    if (res.ok) {
      if ((await res.json()).done) {
        clearBoard('Both teams confirmed. Check Discord for the match.');
        return;
      }
    } else message='Action declined. Check the latest draft and review your selection.';
  } catch {
    message='Connection interrupted. Check the latest draft before trying again.';
  } finally {
    busy=false;
  }
  await refresh(message);
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
window.addEventListener('pagehide',()=>{++generation;reading=false;clearTimeout(timer);clearBoard('Checking draft…')});
window.addEventListener('pageshow',e=>{if(e.persisted)refresh()});
refresh();
