'use strict';
// Kept in this tab. No draft actions, storage or API requests from these previews.
const draftTools = (() => {
  let mode='', pair=[], lane='Top', trials=[], swap=[];
  const player=id=>state.players[id];
  function reset() {
    mode=''; pair=[]; trials=[]; swap=[]; lane='Top';
  }
  function open(next) {
    mode=mode===next?'':next;
    selected=null;
    if (mode==='compare' && filter) lane=filter;
    draw();
  }
  function selector(label,ids,value,change) {
    const select=node('select');
    select.setAttribute('aria-label',label);
    select.add(new Option(label,''));
    for (const id of ids) select.add(new Option(player(id).name,id));
    select.value=String(value??'');
    select.onchange=()=>{change(select.value===''?null:Number(select.value));draw()};
    return select;
  }
  function duel(a,b) {
    const group=div('versus');
    if (!player(a).opponents || !player(b).opponents) {
      group.append(note('Head-to-head history unavailable.'));
      return group;
    }
    const [left,right]=player(a).opponents[b]?.[lane]||[0,0];
    const total=left+right;
    if (!total) {
      group.append(note('No recorded '+lane+' matchups between these players this season.'));
      return group;
    }
    const percent=Math.round(100*left/total);
    const label=(id,n,pct)=>node('strong','',player(id).name+' · '+pct+'% · '+n+(n===1?' win':' wins'));
    const bar=div('duelbar');
    bar.style.width=(100*left/total)+'%';
    group.append(div('row',label(a,left,percent),node('b','',lane+' vs '+lane+' · '+total+(total===1?' game':' games')),
      label(b,right,100-percent)),div('dueltrack',bar),
      note('This season · Team wins when facing each other in '+lane+'.'));
    return group;
  }
  function card(id) {
    const p=player(id), s=stats(p,lane), recent=p.recent?.[lane]||[];
    const pref=['Primary','Secondary','Third'][p.prefs.indexOf(lane)] ||
      (p.allowed.includes(lane)?'Fill':'Outside current roles');
    const title=div('row',div('inline',rank(p),node('h2','',p.name)),solo(p));
    if (p.season) title.append(link('View season ↗','/#season/current/'+p.season));
    const metric=(key,v)=>div('',node('small','',key),node('strong','',v));
    const result=div('compare-card',title,note(pref+' · '+lane),
      div('measures',metric('ELO',fmt(s.rating)),metric('WIN RATE',s.rate),metric('RECORD',s.record)),
      div('history',node('b','','Last 5 · '+lane),...recent.map(x=>node('b',x,x))),
      node('small','','ROLE ELO · PREFERENCE ORDER'));
    if (!recent.length) result.querySelector('.history').append('—');
    const max=Math.max(2500,...pair.flatMap(i=>Object.values(player(i).ratings).filter(Number.isFinite)));
    const ordered=[...new Set([...p.prefs,...p.allowed])].filter(r=>p.allowed.includes(r));
    for (const r of ordered) {
      const val=p.ratings[r], meter=node('meter');
      meter.max=max; meter.value=val??0;
      meter.setAttribute('aria-label',r+' Elo');
      result.append(div('lane-bar'+(r===lane?' focus-lane':''),icon(r),r,meter,node('b','',fmt(val))));
    }
    return result;
  }
  function compare() {
    const ids=state.players.map((_,i)=>i);
    const box=div('compare-view');
    const selectors=[0,1].map(i=>selector('Choose player '+(i+1),ids.filter(id=>id!==pair[1-i]),pair[i],v=>pair[i]=v));
    box.append(div('duo',...selectors),div('tool-buttons',...roles.map(r=>
      button('',r,()=>{lane=r;draw()},lane===r))));
    if (pair[0]!=null && pair[1]!=null) {
      box.append(duel(...pair),div('duo',...pair.map(card)));
      const [a,b]=pair.map(player);
      const delta=a.ratings[lane]-b.ratings[lane];
      if ([a,b].every(p=>Number.isFinite(p.ratings[lane]))) {
        box.append(note(delta?(delta>0?a:b).name+' has '+fmt(Math.abs(delta))+' more '+lane+' Elo.':'Equal '+lane+' Elo.'));
      }
    } else box.append(note('Choose any two players in this draft to compare their lane records.'));
    return box;
  }

  // Skip slots already consumed by automatic picks, just like three_roles.slots.
  function pending() {
    const used=state.teams.map(team=>team.length-1);
    return state.order.map((side,i)=>({side,i})).filter(({side})=>used[side]--<=0);
  }
  function simulate(items) {
    const plan={...pins}, extra=[];
    for (const [id,r] of items) {
      if (extra.some(([,u])=>u===id)) return null;
      plan[id]=r;
      extra.push([state.side,id]);
    }
    return draftPlan.possible(state,plan,extra)?{plan,extra}:null;
  }
  function planner() {
    const box=div('duo'), left=div(''), right=div('compare-card');
    box.append(left,right);
    const slots=pending(), own=slots[0]?.side===state.side;
    const limit=slots[1]?.side===state.side?2:1;
    if (!own) return note('Trial picks open on your turn. You can still plan roles and compare players.');
    left.append(node('h3','',limit===2?'Plan two consecutive picks':'Try your next pick'),
      note('Tap a lane to try a player. Tap again to remove.'));
    for (const id of state.remaining) {
      const p=player(id), found=trials.findIndex(([u])=>u===id);
      const actions=div('trial-lanes');
      for (const r of p.allowed) {
        const active=found>=0 && trials[found][1]===r;
        const next=trials.slice();
        if (active) next.splice(found,1);
        else next[found<0?next.length:found]=[id,r];
        const pick=button('choice',icon(r),()=>{trials=next;draw()},active);
        pick.title='Try '+p.name+' at '+r;
        pick.setAttribute('aria-label',pick.title);
        pick.disabled=!active && (next.length>limit || !state.moves[id] || !simulate(next) ||
          (next.length===2 && state.moves[next[0][0]].filter(([t])=>t===state.side).length>1));
        actions.append(pick);
      }
      left.append(div('try-row',node('b','',p.name),actions));
    }
    right.append(node('h3','','Your private plan'));
    for (const id of state.teams[state.side]) right.append(note(player(id).name+' · '+(pins[id]||'Unassigned')));
    for (const [i,[id,r]] of trials.entries()) {
      right.append(div('trial',icon(r),'#'+(slots[i].i+1)+' · '+player(id).name+' · '+r+' · '+fmt(player(id).ratings[r])+' Elo'));
    }
    const trial=simulate(trials);
    if (!trial) right.append(note('Change your pinned roles to complete both teams.'));
    else {
      const rest=slots.slice(trials.length);
      const gap=rest.findIndex(slot=>slot.side===state.side);
      if (gap>0) right.append(note(colors[1-state.side]+' has '+gap+(gap===1?' pick':' picks')+
        ' before your next turn, unless a pick is automatic.'));
      right.append(node('small','','REMAINING LANES'));
      for (const r of roles.filter(r=>!Object.values(trial.plan).includes(r))) {
        const options=[...state.teams[state.side],...state.remaining].filter(id=>
          !trial.plan[id] && fits(id,r,trial.plan,trial.extra));
        right.append(node('p',options.length===1?'warn':'',r+' · '+(options.length===1?
          'Only '+player(options[0]).name:options.length+' options')));
      }
    }
    if (trials.length) {
      const first=trials[0][0];
      for (const [side,id] of state.moves[first]||[]) if (id!==first)
        right.append(note(colors[side]+' automatically gets '+player(id).name+' on the first pick.'));
      const review=button('','Review pick '+(slots[0].i+1),()=>{
        filter=''; selected=first; mode=''; draw();
        document.querySelector('.detail').scrollIntoView({block:'nearest'});
      });
      review.disabled=!trial || !state.moves[first];
      right.append(note('Review and confirm one pick at a time.'),
        div('tool-buttons',button('','Clear plan',()=>{trials=[];draw()}),review));
    }
    return box;
  }
  const signed=n=>n>0?'+'+fmt(n):fmt(n);
  function swapView() {
    const box=div('swap-view');
    const valid=roles.every(r=>lineup[r]!=null);
    if (!valid) return note('Assign all five roles to preview a swap.');
    const lanes=div('tool-buttons');
    for (const r of roles) {
      const pick=button('',r+' · '+player(lineup[r]).name,()=>{
        swap=swap.includes(r)?swap.filter(x=>x!==r):[...swap.slice(-1),r];draw();
      },swap.includes(r));
      pick.disabled=state.fixed.includes(r);
      lanes.append(pick);
    }
    box.append(note('Select two unlocked players. Nothing changes in Discord until you save.'),lanes);
    if (swap.length!==2) return box;
    const [a,b]=swap, next={...lineup,[a]:lineup[b],[b]:lineup[a]};
    const eligible=swap.every(r=>!state.fixed.includes(r) && player(next[r]).allowed.includes(r));
    const value=(team,r)=>player(team[r]).ratings[r];
    const total=team=>roles.every(r=>Number.isFinite(value(team,r)))?
      roles.reduce((n,r)=>n+value(team,r),0):null;
    const before=total(lineup), after=total(next);
    const delta=(x,y)=>Number.isFinite(x)&&Number.isFinite(y)?signed(y-x):'—';
    box.append(node('h3','','Team Elo　'+fmt(before)+' → '+fmt(after)+'　('+delta(before,after)+')'));
    for (const r of roles) {
      const current=value(lineup,r), future=value(next,r);
      box.append(div('swap-row'+(swap.includes(r)?' changed':''),div('inline',icon(r),r),
        node('span','',player(lineup[r]).name+' · '+fmt(current)), '→',
        node('span','',player(next[r]).name+' · '+fmt(future)),
        node('b',future>current?'tip':future<current?'warn':'',delta(current,future))));
    }
    const apply=button('','Apply swap',()=>{lineup=next; swap=[];mode='';draw()});
    apply.disabled=!eligible;
    box.append(note(eligible?'Both players eligible. Review before saving.':'This swap is outside the players’ eligible roles.'),
      div('tool-buttons',button('','Keep original',()=>{swap=[];mode='';draw()}),apply));
    return box;
  }

  function render(drafting) {
    const tools=node('section','draft-tools');
    const bar=div('tool-buttons',node('small','tip','PRIVATE · ONLY YOU'));
    const add=(key,text)=>bar.append(button('',text,()=>open(key),mode===key));
    add('compare','Compare players');
    if (drafting) add('plan','Plan picks');
    else if (!state.confirmed[state.side]) add('swap','Preview swap');
    tools.append(bar);
    if (mode==='compare') tools.append(compare());
    if (mode==='plan' && drafting) tools.append(planner());
    if (mode==='swap' && !drafting && !state.confirmed[state.side]) tools.append(swapView());
    return tools;
  }
  function advance(data) {
    // Keep only a captain's actual selections when Discord advances the turn.
    if (state.turn!==data.turn) {
      for (const [id,r] of trials.slice(0,1)) {
        if (data.teams[data.side].includes(id) && data.players[id].allowed.includes(r) &&
            !Object.values(pins).includes(r) && draftPlan.possible(data,{...pins,[id]:r})) pins[id]=r;
      }
      trials=trials.filter(([id])=>data.remaining.includes(id));
      if (data.order[data.turn]!==data.side) trials=[];
      if (!data.remaining.length) mode='';
    }
    if (data.revision!==state.revision) swap=[];
  }
  return {render,reset,advance,clearTrials(){trials=[]},clearSwap(){swap=[]}};
})();
