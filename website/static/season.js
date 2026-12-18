// Member season links are scoped to the signed-in viewer and selected season.
const season = (() => {
  const byId = id => document.getElementById(id);
  const roleLabel = role => role === 'ADC' ? 'Bot' : role || 'Unassigned';
  const rate = (n,total) => total ? (100*n/total).toFixed(1) + '%' : '—';
  const signed = n => n > 0 ? '+' + n : String(n);
  const lane = () => byId('season-lane').value;
  const text = (tag,value,cls) => {
    const node = document.createElement(tag);
    if (value != null) node.textContent = value;
    if (cls) node.className = cls;
    return node;
  };
  const describe = game => [game.day, roleLabel(game.role), game.side==='blue'?'Blue':'Red', game.won?'Win':'Loss'].join(' · ');
  let session = 0, source = null, busy = false, limit = 0, metric = 'rate';
  function breakdown(games) {
    const wins = games.filter(g=>g.won).length;
    let run = 0, best = 0, losses = 0;
    for (const g of games) {
      run = g.won ? Math.max(0,run)+1 : Math.min(0,run)-1;
      best = Math.max(run,best);
      losses = Math.max(-run,losses);
    }
    return {wins, games:games.length, losses:games.length-wins, best, worst:losses, run};
  }
  function series(games, key) {
    let wins = 0, recent = 0;
    return games.map((g,i) => {
      wins += Number(g.won);
      recent += Number(g.won) - (i>=10 ? Number(games[i-10].won) : 0);
      return key === 'rate' ? 100*recent/Math.min(i+1,10) : 2*wins-i-1;
    });
  }
  const target = () => /^#season\/(current|1)\/([0-9a-f]{32})$/.exec(location.hash);
  function heading(data) {
    const selected = target();
    byId('season-title').textContent = selected ? data?.player_name || 'Player season' : 'My season';
    byId('season-kicker').textContent = selected
      ? 'PCL   /   ' + (selected[1] === '1' ? 'Season 1' : 'Current season') + '   /   Player analytics'
      : 'PCL   /   Player analytics';
    byId('season-links').hidden = !selected;
    const profile = byId('season-public');
    profile.hidden = true;
    profile.href = '';
    if (selected && /^\/players\/[a-f0-9]{32}$/.test(data?.profile_url || '')) {
      profile.href = data.profile_url;
      profile.hidden = false;
    }
  }
  function reset() {
    heading(null);
    session++; busy = false; source = null; resetExplorer();
    for (const id of ['season-captain','season-metrics','trend-chart','trend-value','season-roles','season-sides',
      'season-recent','connections','coverage','trend-caption']) byId(id).replaceChildren();
    byId('season-content').hidden = true;
    byId('season-status').hidden = false;
    byId('season-login').hidden = byId('season-retry').hidden = true;
    byId('season-notice').textContent = 'Checking your membership…';
  }
  async function refresh() {
    if (busy || document.hidden || byId('season-page').hidden) return;
    const serial = ++session;
    busy = true;
    try {
      const selected = target();
      const url = selected ? '/api/player-season?season='+selected[1]+'&member='+selected[2] : '/api/my-season';
      const response = await fetch(url,{cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(15000)});
      const data = response.ok ? await response.json() : null;
      if (serial !== session) return;
      if (data?.stats_hidden !== false || !Array.isArray(data.matches) || (selected && (!data.player_name || data.season !== selected[1]))) {
        reset();
        const login = response.status === 401;
        byId('season-login').hidden = !login;
        byId('season-retry').hidden = login;
        byId('season-notice').textContent = login ? 'Sign in to see form, lane records and matchups.' :
          response.status === 403 ? 'A verified PCL membership is required for player analytics.' : 'Season unavailable. Return to standings and select a player again.';
        return;
      }
      if (JSON.stringify(data) === JSON.stringify(source)) return;
      // Directory indexes are specific to a single response.
      picked = null;
      source = data;
      heading(data);
      byId('season-status').hidden = true;
      byId('season-content').hidden = false;
      render();
    } catch {
      if (serial !== session) return;
      reset(); byId('season-retry').hidden = false;
      byId('season-notice').textContent = 'We could not load this season. Try again shortly.';
    } finally {
      if (serial === session) busy = false;
    }
  }
  function summary(games) {
    const totals = breakdown(games), role = lane();
    const record = role === 'Overall' ? source.overall : source.roles.find(r=>r.role===role);
    const change = record?.season_change;
    const cards = [
      [role==='Overall'?'PCL rating':roleLabel(role)+' rating', record?.rating?.toLocaleString('en-US') ?? '—',
        change == null ? source.season === '1' ? 'Final rating' : 'Current rating' : signed(change)+(source.season === '1' ? ' in Season 1' : ' this season')],
      ['Record',totals.wins+'W   '+totals.losses+'L', totals.games+' confirmed games'],
      ['Win rate',rate(totals.wins,totals.games),limit?'Last '+totals.games+' games':'Confirmed results'],
      ['Best win streak',totals.games ? totals.best+'W':'—',totals.games ? 'Longest loss streak · '+totals.worst+'L':'No results yet']
    ];
    const c = source.captain;
    const captain = byId('season-captain');
    captain.hidden = !c;
    captain.textContent = c ? 'Captain MMR · ' + c.rating.toLocaleString('en-US') +
      '   /   Full season · ' + c.wins + 'W ' + c.losses + 'L' +
      (c.games ? ' · ' + c.rate + '% win rate · ' + Math.abs(c.streak) + (c.streak > 0 ? 'W' : 'L') + ' streak' : ' · No captain games yet') : '';
    byId('season-metrics').replaceChildren(...cards.map(([title,value,sub])=>{
      const block = text('div',null,'metric');
      block.append(text('small',title),text('strong',value),text('span',sub));
      return block;
    }));
  }
  function sideComparison(games) {
    const container = byId('season-sides');
    container.replaceChildren();
    const {blue,red} = source.sides;
    for (const side of ['blue','red']) {
      const {games:n,wins,losses}=breakdown(games.filter(g=>g.side===side));
      const group = text('div',null,'side-split '+side);
      const header = text('div',null,'section-top');
      header.append(text('b',side==='blue'?'Blue side':'Red side'),text('strong',rate(wins,n)));
      const rail = text('div',null,'side-rail');
      const fill = text('i'); fill.style.width = n ? rate(wins,n) : '0%';
      rail.append(fill);
      const baseline = rate(source.sides[side],blue+red);
      if (blue+red) {
        const mark = text('i'); mark.style.left = baseline; rail.append(mark);
      }
      const details = text('div',null,'section-top');
      details.append(text('span',wins+'W · '+losses+'L'),text('span','League '+baseline));
      group.append(header,rail,details); container.append(group);
    }
    container.append(text('p','League reference · '+(blue+red)+' confirmed games','board-muted'));
  }
  function roles() {
    const list = byId('season-roles');
    list.replaceChildren();
    for (const row of source.roles) {
      const button = text('button');
      button.setAttribute('aria-pressed',String(lane()===row.role));
      const block = text('span');
      block.append(text('strong',roleLabel(row.role)),text('small',row.rating == null ? 'Unrated' : row.rating.toLocaleString('en-US')+' rating'));
      const rail = text('i');
      if (row.games) rail.style.setProperty('--wins',rate(row.wins,row.games));
      else rail.className = 'unused';
      button.append(block,rail,text('span',row.wins+'W  '+row.losses+'L'),text('b',rate(row.wins,row.games)));
      button.onclick = () => {
        byId('season-lane').value = lane()===row.role ? 'Overall' : row.role;
        render(); byId('season-lane').focus({preventScroll:true});
        byId('season-metrics').scrollIntoView({block:'start'});
      };
      list.append(button);
    }
  }
  let picked = null, sorted = false, allEnemies = false, query = '';
  function resetExplorer() {
    picked = null; sorted = allEnemies = false; query = '';
  }
  function pairs() {
    const root = byId('connections'), role = lane(), bucket = source.pairs?.[role];
    root.replaceChildren();
    if (!bucket) return;
    const profiles = source.profiles || [], friends = bucket.teammates;
    const roles = source.roles.filter(r=>role==='Overall'||r.role===role);
    const context = role==='Overall'?'All roles':roleLabel(role);
    const record = r => r.wins+'W '+(r.games-r.wins)+'L';
    const pct = r => Math.round(100*r.wins/r.games)+'%';
    const tone = r => r.wins*2>r.games?'positive':r.wins*2===r.games?'even':'negative';
    const action = (label,fn,cls) => {
      const b = text('button',label,cls);
      b.type='button'; b.onclick=fn; return b;
    };
    const dialog=text('dialog',null,'net-profile');
    dialog.setAttribute('aria-labelledby','matchup-player');
    dialog.onclose=()=>dialog.replaceChildren();
    function compare(index) {
      const player=profiles[index];
      dialog.replaceChildren();
      const title=text('h2',player.name);title.id='matchup-player';
      const close=action('Close',()=>dialog.close(),'net-close');
      dialog.append(close,text('small',source.player_name ? 'WITH ' + source.player_name : 'YOUR SEASON TOGETHER'),title);
      const split=(side,label,key='Overall')=>{
        const row=source.pairs[key][side].find(r=>r.profile===index);
        if(!row && key!=='Overall') return false;
        const line=text('div',null,'net-comparison');
        line.append(text('span',label),text('b',row?record(row):'No games'),
          text('strong',row?rate(row.wins,row.games):'—',row?tone(row):''));
        dialog.append(line);
        return Boolean(row);
      };
      split('teammates','On the same team');
      split('opponents','On the other team');
      dialog.append(text('h3','Direct lane matchups'));
      let lanes=0;
      for(const r of source.roles) if(split('opponents',roleLabel(r.role),r.role)) lanes++;
      if(!lanes) dialog.append(text('p','No confirmed games in the same lane against this player.','net-sub'));
      if (/^\/players\/[0-9a-f]{32}$/.test(player.url)) {
        const full=text('a','Open shared PCL profile','net-link');
        full.href=player.url; full.target='_blank';full.rel='noopener noreferrer';
        dialog.append(full);
      } else {
        dialog.append(text('p','Member matchup only · No public profile available.','net-sub'));
      }
      dialog.showModal();
    }
    function profile(index, label) {
      const p = profiles[index];
      if (!p) return text('span',label);
      const link=action(label,()=>compare(index),'net-link');
      link.title='Compare results with '+p.name;
      link.setAttribute('aria-haspopup','dialog');
      return link;
    }
    function panel(title,sub) {
      const el = text('section',null,'board-panel');
      el.append(text('h2',title),text('p',sub,'net-sub'));
      return el;
    }
    function message(el,title,desc) {
      const hint=text('div',null,'net-empty');
      hint.append(text('b',title),text('p',desc)); el.append(hint);
    }
    const head=text('div',null,'net-head'), heading=text('div');
    heading.append(text('small',(source.season === '1' ? 'SEASON 1' : 'CURRENT SEASON')+'   /   '+context.toUpperCase()),text('h2','Player connections'));
    const directory=text('details',null,'net-directory');
    directory.append(text('summary','Find players  ·  '+profiles.length));
    const search=text('input'), results=text('div');
    search.type='search'; search.placeholder='Find a player'; search.setAttribute('aria-label','Find a player');
    search.value=query;
    function find() {
      query=search.value;
      results.replaceChildren();
      profiles.forEach((p,i)=>{
        if (p.name.toLowerCase().includes(query.trim().toLowerCase())) results.append(profile(i,p.name));
      });
      if (!results.childElementCount) results.append(text('p',profiles.length?'No matching profiles.':'No eligible players yet.'));
    }
    search.oninput=find;
    directory.ontoggle=()=>{if(directory.open){find();search.focus();}};
    directory.append(search,results);head.append(heading,directory);root.append(head,dialog);
    const tabs=text('div',null,'net-tabs');
    for (const id of ['Overall',...source.roles.map(r=>r.role)]) {
      const b=action(id==='Overall'?'All roles':roleLabel(id),()=>{
        byId('season-lane').value=id; picked=null; render();
        byId('connections').querySelector('.net-tabs [aria-pressed=true]').focus({preventScroll:true});
        byId('connections').scrollIntoView({block:'start'});
      });
      b.setAttribute('aria-pressed',String(role===id));tabs.append(b);
    }
    root.append(tabs);
    const grid=text('div',null,'season-pairs'), map=panel('Teammate network','Select a player to see the shared record.'),
          roster=panel('Played together','Results with each teammate in '+context.toLowerCase()+'.');
    root.append(grid);grid.append(map,roster);
    const games=bucket.games;
    const total=r=>r.games+' game'+(r.games===1?'':'s');
    const noNames='Only current verified PCL members appear in matchup records.';
    const rows=[...friends];
    if(sorted) rows.sort((a,b)=>b.wins/b.games-a.wins/a.games||b.games-a.games);
    function table(item, isFriend) {
      const row=text('div',null,'net-row'), name=text('div');
      if (isFriend) {
        const b=action(item.name,()=>{picked=item.profile;pairs();
          const target=root.querySelector('.net-detail');
          target.focus({preventScroll:true}); target.scrollIntoView({block:'nearest'});
        },'net-name');
        b.title='Inspect '+item.name; name.append(b);
      } else {
        name.append(profile(item.profile,item.name));
      }
      name.append(text('small',(item.lane?roleLabel(item.lane)+' · ':'')+total(item)));
      const rail=text('span',null,'net-rail'), bar=text('i');
      bar.style.width=pct(item);rail.append(bar);
      row.append(name,rail,text('span',record(item)),text('b',pct(item),tone(item)));
      return row;
    }
    if (friends.length) {
      const selected=friends.find(r=>r.profile===picked)||friends[0];
      const nodes=friends.slice(0,6);
      if(!nodes.includes(selected)) nodes[nodes.length-1]=selected;
      const web=text('div',null,'net-web'), core=text('div',null,'net-core');
      core.append(text('b',source.player_name || 'You'),text('small',record(bucket)));web.append(core);
      const count=nodes.length;
      nodes.forEach((r,i)=>{
        const angle=count===1?-Math.PI/2:2*Math.PI*i/count+(count===2?0:-Math.PI/2);
        const x=Math.cos(angle)*36,y=Math.sin(angle)*37;
        const edge=text('i',null,'net-edge '+tone(r));
        edge.style.transform='rotate('+Math.atan2(y*.66,x)+'rad)';
        edge.style.width=Math.hypot(x,y*.66)+'%';
        edge.style.height=(1+4*r.games/friends[0].games)+'px';
        const b=action(null,()=>{picked=r.profile;pairs();root.querySelector('.net-node[aria-pressed=true]').focus({preventScroll:true});},'net-node '+tone(r));
        b.style.left=(50+x)+'%';b.style.top=(50+y)+'%';
        b.append(text('b',r.name),text('span',pct(r)+' · '+total(r)));
        b.setAttribute('aria-pressed',String(r===selected));b.title=r.name+' · '+record(r);
        web.append(edge,b);
      });
      const detail=text('div',null,'net-detail');detail.tabIndex=-1;
      detail.append(profile(selected.profile,selected.name),text('span',record(selected)),text('b',rate(selected.wins,selected.games),tone(selected)));
      map.append(web,detail,text('p','Thicker lines mean more games together. Select a name in the list to bring it into view.','net-sub'));
      const sort=text('div',null,'net-tabs');
      for(const [flag,label] of [[false,'Most games'],[true,'Win rate']]) {
        const b=action(label,()=>{sorted=flag;pairs();root.querySelector('.net-sort [aria-pressed=true]').focus({preventScroll:true});});
        b.setAttribute('aria-pressed',String(flag===sorted));sort.append(b);
      }
      sort.classList.add('net-sort');roster.append(sort);
      const list=text('div',null,'net-list');list.append(...rows.map(r=>table(r,true)));roster.append(list);
      const eligible=rows.filter(r=>r.games>=3).sort((a,b)=>b.wins/b.games-a.wins/a.games||b.games-a.games);
      if(eligible.length){
        const best=eligible[0];
        roster.append(text('p','Highest win rate together (3+ games) · '+best.name+' · '+record(best)+' · '+pct(best),'net-note'));
      } else roster.append(text('p','Early results · No teammate has three games together yet.','net-sub'));
    } else {
      map.querySelector('p').textContent=context+' · '+games+' confirmed '+(games===1?'game':'games');
      message(map,games?'No eligible teammates':'No games in this selection',games?noNames:'Choose another role to see games.');
      roster.replaceChildren(text('h2','Team results'));
      if(games) {
        roster.append(text('strong',record(bucket)+'  ·  '+rate(bucket.wins,games),'net-total'));
        const strip=text('div',null,'net-strip');
        for(const g of source.matches.filter(g=>role==='Overall'||g.role===role).slice(-20)){
          const tick=text('span',g.won?'W':'L',g.won?'positive':'negative'); tick.title=describe(g);strip.append(tick);
        }
        roster.append(strip,text('p','Dated results · Up to 20 recent games, oldest first.','net-sub'));
      } else message(roster,'No team results yet','The record will appear after a confirmed game.');
    }
    const opponents=panel('Lane matchups','Game results against the player in the same lane.');
    opponents.classList.add('net-lanes');root.append(opponents);
    const rivalRows=[];
    if(role==='Overall') {
      const toggle=action(allEnemies?'Show direct lanes':'Show all opponents',()=>{allEnemies=!allEnemies;pairs();root.querySelector('.net-toggle').focus({preventScroll:true});},'net-toggle');
      opponents.append(toggle);
    }
    if(role==='Overall'&&allEnemies){
      opponents.querySelector('h2').textContent='All opponents';
      opponents.querySelector('p').textContent='Includes every position on the opposing team.';
      rivalRows.push(...bucket.opponents);
    } else {
      const lanes=text('div',null,'net-splits');
      for(const r of roles) {
        const section=source.pairs[r.role], button=action(null,()=>tabs.children[source.roles.indexOf(r)+1].click());
        const icon=text('img');icon.src='/static/lane-'+roleLabel(r.role).toLowerCase()+'.png';icon.alt='';
        const title=text('span');title.append(icon,roleLabel(r.role));
        button.append(title,text('b',r.games?record(r):'No games'),text('small',section.lane_games+' matched · '+section.opponents.reduce((n,v)=>n+v.games,0)+' named'));
        lanes.append(button);
        for(const v of section.opponents)rivalRows.push({...v,lane:r.role});
      }
      opponents.append(lanes);
    }
    const rivals=text('div',null,'net-list');
    rivalRows.sort((a,b)=>b.games-a.games).forEach(r=>rivals.append(table(r,false)));
    if(!rivalRows.length) {
      const matched=role==='Overall'&&allEnemies?games:roles.reduce((n,r)=>n+source.pairs[r.role].lane_games,0);
      message(rivals,!games?'No games in this selection':matched?'No eligible opponents':'No confirmed lane pairings',
        !games?'Try another role.':matched?noNames:'Direct matchups need one confirmed player in the role on each side.');
    }
    opponents.append(rivals);
  }

  function trend(games) {
    const wrap=byId('trend-chart'), value=byId('trend-value'), recent=byId('season-recent');
    wrap.replaceChildren(); value.replaceChildren(); recent.replaceChildren();
    const isRate = metric === 'rate';
    byId('show-rate').setAttribute('aria-pressed',String(isRate));
    byId('show-net').setAttribute('aria-pressed',String(!isRate));
    byId('trend-caption').textContent = isRate ? 'Rolling win rate · up to 10 games within this selection' : 'Cumulative wins minus losses · starts at zero for each selection';
    if (!games.length) {
      wrap.append(text('p','No confirmed games in this selection.','board-muted'));
      recent.append(text('p','Try another role or play a match to get started.','board-muted'));
      return;
    }
    const points=series(games,metric);
    const low=isRate ? 0 : Math.min(0,...points), high=isRate ? 100 : Math.max(0,...points);
    const span=Math.max(1,high-low), axisStep=isRate ? 25 : Math.ceil(span/4);
    const x=i=>points.length===1?50:i*100/(points.length-1);
    const y=v=>100-(v-low)*100/span;
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 1000 200'); svg.setAttribute('preserveAspectRatio','none');
    svg.setAttribute('aria-hidden','true');
    const path = points.map((v,i)=>[10*x(i),2*y(v)].join(',')).join(' ');
    const line = document.createElementNS(svg.namespaceURI,'polyline');
    line.setAttribute('points',path);
    const area = document.createElementNS(svg.namespaceURI,'polygon');
    area.setAttribute('points','0,200 '+path+' 1000,200');
    if (points.length>1) svg.append(area,line);
    wrap.append(svg);
    for (let v=low;v<=high;v+=axisStep) {
      const tick=text('div',null,'y-grid');tick.style.top=y(v)+'%';
      tick.append(text('span',v+(isRate?'%':'')));wrap.append(tick);
    }
    const cursor=text('div',null,'chart-cursor'),marker=text('i');cursor.append(marker);
    const slider=text('input');
    slider.type='range';slider.min=0;slider.max=games.length-1;slider.step=1;
    slider.setAttribute('aria-label','Inspect a match on the trend');
    const dates=text('div',null,'trend-dates');
    dates.append(text('span',games[0].day),text('span',games.length>1 ? games[games.length-1].day : ''));
    wrap.append(cursor,slider,dates);
    const outcomes=text('div',null,'outcome-grid');
    const buttons=games.map((game,i)=>{
      const b=text('button',game.won?'W':'L',game.won?'won':'lost');
      b.setAttribute('aria-label','Game '+(i+1)+' · '+describe(game));
      b.title=describe(game);b.onclick=()=>inspect(i);
      return b;
    });
    outcomes.append(...buttons);
    const detail=text('p',null,'board-muted');
    recent.append(outcomes,detail);
    let selected = null;
    function inspect(i) {
      if (selected === i) return;
      if (selected!=null) buttons[selected].removeAttribute('aria-current');
      selected=i;buttons[i].setAttribute('aria-current','true');
      cursor.style.left=x(i)+'%'; marker.style.top=y(points[i])+'%';
      slider.value=String(i);
      const info=describe(games[i]);
      const measure=isRate ? points[i].toFixed(1)+'%' : signed(points[i])+(Math.abs(points[i])===1?' net win':' net wins');
      slider.setAttribute('aria-valuetext',info+' · '+measure);
      value.replaceChildren(text('b',measure),text('span',info));
      detail.textContent='Game '+(i+1)+' of '+games.length+' · '+info;
    }
    slider.oninput=()=>inspect(Number(slider.value));
    slider.onpointermove = event => {
      if (event.pointerType !== 'mouse') return;
      const bounds=slider.getBoundingClientRect();
      inspect(Math.round(Math.min(1,Math.max(0,(event.clientX-bounds.left)/bounds.width))*(games.length-1)));
    };
    inspect(games.length-1);
  }
  function render() {
    if (!source) return;
    const filtered=source.matches.filter(g=>lane()==='Overall'||g.role===lane());
    const games=limit ? filtered.slice(-limit) : filtered;
    summary(games);trend(games);roles();sideComparison(games);pairs();
    byId('coverage').textContent = source.matches.length+' confirmed results in the charts · '+source.overall.games+
      ' games in the official record. Unresolved games are excluded. Role and matchup records cover the full season. Verified members can see their results with each other. Public profiles are optional.';
  }
  function init() {
    byId('season-retry').onclick=refresh;
    byId('season-lane').onchange=render;
    byId('show-rate').onclick=()=>{metric='rate';render();};
    byId('show-net').onclick=()=>{metric='net';render();};
    const buttons=document.querySelectorAll('[data-window]');
    buttons.forEach(button=>button.onclick=()=>{
      limit=Number(button.dataset.window);
      buttons.forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
      render();
    });
  }
  return {init,reset,refresh,series,breakdown,target};
})();
