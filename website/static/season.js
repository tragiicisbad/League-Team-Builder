// The server chooses the viewer from the Discord session. No player selector or persistent cache.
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
  function reset() {
    session++; busy = false; source = null;
    for (const id of ['season-captain','season-metrics','trend-chart','trend-value','season-roles','season-sides',
      'season-recent','season-allies','season-rivals','coverage','trend-caption']) byId(id).replaceChildren();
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
      const response = await fetch('/api/my-season',{cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(15000)});
      const data = response.ok ? await response.json() : null;
      if (serial !== session) return;
      if (data?.stats_hidden !== false || !Array.isArray(data.matches)) {
        reset();
        const login = response.status === 401;
        byId('season-login').hidden = !login;
        byId('season-retry').hidden = login;
        byId('season-notice').textContent = login ? 'Sign in to see your form, lane records and matchups.' :
          response.status === 403 ? 'A verified PCL membership is required for personal analytics.' : 'Personal records are currently unavailable.';
        return;
      }
      if (JSON.stringify(data) === JSON.stringify(source)) return;
      source = data;
      byId('season-status').hidden = true;
      byId('season-content').hidden = false;
      render();
    } catch {
      if (serial !== session) return;
      reset(); byId('season-retry').hidden = false;
      byId('season-notice').textContent = 'We could not load your season. Try again shortly.';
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
        change == null ? 'Current rating' : signed(change)+' this season'],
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
  function pairs() {
    byId('rival-title').textContent = lane()==='Overall'?'Frequent opponents':roleLabel(lane())+' lane opponents';
    const pairs = source.pairs?.[lane()];
    for (const key of ['teammates','opponents']) {
      const list = byId(key==='teammates'?'season-allies':'season-rivals');
      list.replaceChildren();
      if (!pairs?.[key]?.length) list.append(text('p','No shared matchups available here yet.','board-muted'));
      for (const {name,wins,games} of pairs?.[key] || []) {
        const line = text('div',null,'pair-row');
        line.append(text('b',name),text('span',games+' games'),text('span',wins+'W  '+(games-wins)+'L'),text('strong',rate(wins,games)));
        list.append(line);
      }
    }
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
      ' games in your official record. Unresolved games are excluded. Role and matchup tables cover the full season. Matchups only include players who share their profiles.';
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
  return {init,reset,refresh,series,breakdown};
})();
