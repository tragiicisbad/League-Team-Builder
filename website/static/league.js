// Current and archived PCL standings. Only the verified member endpoint supplies player rows.
const league = (() => {
  const el = id => document.getElementById(id);
  const make = (tag, value, cls) => {
    const item = document.createElement(tag);
    if (value != null) item.textContent = value;
    if (cls) item.className = cls;
    return item;
  };
  const roles = ['Overall', 'Captains', 'Top', 'Jungle', 'Mid', 'ADC', 'Support'];
  const label = role => role === 'ADC' ? 'Bot' : role;
  const colors = ['#a49085', '#d49068', '#b6c8d9', '#f5c971', '#57cdd1', '#64dcaa', '#84a8ff', '#c1a0fb'];
  const tiers = ['Iron','Bronze','Silver','Gold','Platinum','Emerald','Diamond','Master'];
  const percent = row => row.wins / row.games * 100;
  const wr = row => percent(row).toFixed(1) + '%';
  const number = n => n.toLocaleString('en-US');
  const signed = n => n == null ? '—' : (n > 0 ? '+' : '') + number(n);
  const tier = row => tiers.indexOf(row.rank.split(' ')[0]);
  const tint = row => colors[tier(row)] || '#bac8d8';
  const score = (p, key) => key === 'rate' ? percent(p) : p[key];
  function sortBoard(list, key, descending = true) {
    // The server sends the Discord board's canonical order, including its final tie-break.
    return [...list].sort((a,b) => (descending ? -1 : 1) * (score(a,key) - score(b,key))
      || b.games - a.games || b.rating - a.rating);
  }
  function validRow(p) {
    return p && typeof p.name === 'string' && typeof p.rank === 'string'
      && Number.isFinite(p.rating) && Number.isInteger(p.wins) && p.wins >= 0
      && Number.isInteger(p.losses) && p.losses >= 0 && p.games === p.wins + p.losses && p.games > 0;
  }
  function records(payload, role) {
    return payload?.stats_hidden === false && payload.role === role && Array.isArray(payload.leaderboard)
      ? payload.leaderboard.filter(validRow) : null;
  }
  function link(target, type) {
    if (typeof target !== 'string') return null;
    if (type === 'profile') return /^\/players\/[a-f0-9]{32}$/.test(target) ? target : null;
    return /^https:\/\/(www\.)?op\.gg\/lol\/summoners\/[a-z]+\/[^/?#\s]+$/i.test(target) ? target : null;
  }
  let period = 'current';
  let chartVisible = true;
  let role = 'Overall', sort = 'rating', descending = true, chart = 'performance';
  let current = [], eligible = [], left = null, right = null, tierFilter = -1;
  let active = '', lastNotes = '', request = 0, loading = false, lastUpdates = 0;
  function reset() {
    season.reset();
    request++;
    loading = false;
    current = []; eligible = []; left = right = null; tierFilter = -1;
    for (const id of ['rows','plot','chart-note','duel','board-summary','board-count','standings-updated']) {
      el(id).replaceChildren();
    }
    el('rank-filter').hidden = true;
    el('rank-filter').textContent = '';
    el('board-content').hidden = true;
    el('search').value = '';
    el('board-status').hidden = true;
  }
  function notice(title, detail, login = false, retry = false) {
    el('board-status').hidden = false;
    el('board-status-title').textContent = title;
    el('board-status-body').textContent = detail;
    el('board-login').hidden = !login;
    el('board-retry').hidden = !retry;
  }
  async function refresh() {
    if (active === 'season') return season.refresh();
    if (loading || document.hidden || active !== 'board') return;
    const serial = ++request;
    loading = true;
    if (!current.length) notice('Checking standings', 'Looking up your PCL membership…');
    try {
      const response = await fetch('/api/member-standings?role=' + role + (period === '1' ? '&season=1' : ''),
        {cache:'no-store', credentials:'same-origin', signal:AbortSignal.timeout(12000)});
      const payload = response.ok ? await response.json() : null;
      if (serial !== request) return;
      const rows = (payload?.season ?? 'current') === period ? records(payload,role) : null;
      if (!rows) {
        reset();
        if (response.status === 401) notice('See where you stand', 'Sign in with Discord to explore the PCL leaderboard, compare players and filter results by role.', true);
        else if (response.status === 403) notice('Verified members only', 'Complete verification in the PCL Discord server, then try again.', false, true);
        else if (period === '1' && response.status === 404) notice('Season 1 archive unavailable', 'Choose Current season to return to live standings.', false, true);
        else notice('Standings unavailable', 'The league could not confirm this board. No player data is displayed.', false, true);
        return;
      }
      if (current.length && JSON.stringify(current) === JSON.stringify(rows)) {
        el('standings-updated').textContent = 'Updated ' + new Date().toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
        return;
      }
      const previous = [left,right];
      current = rows;
      el('board-status').hidden = true;
      el('board-content').hidden = false;
      el('standings-updated').textContent = 'Updated ' + new Date().toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
      render(previous);
    } catch {
      if (serial !== request) return;
      reset();
      notice('Connection interrupted', 'The board will check again automatically.', false, true);
    } finally {if (serial === request) loading = false;}
  }
  function setPeriod(next) {
    if (next === period) return;
    period = next;
    const past = next === '1';
    el('season-current').setAttribute('aria-pressed', String(!past));
    el('season-one').setAttribute('aria-pressed', String(past));
    el('season-label').textContent = past ? 'Season 1' : 'Current season';
    el('solo-heading').textContent = past ? 'Solo/Duo now' : 'Solo/Duo';
    el('archive-note').hidden = !past;
    for (const button of el('lanes').querySelectorAll('button')) {
      if (button.dataset.lane === 'Captains') button.hidden = past;
    }
    if (past && role === 'Captains') return setRole('Overall');
    reset();
    refresh();
  }
  let regularMinimum;
  function setRole(choice) {
    if (choice === role || !roles.includes(choice) || (period === '1' && choice === 'Captains')) return;
    const captain = choice === 'Captains';
    if (captain) {
      regularMinimum = el('qualify').value;
      el('qualify').value = '1';
      chart = 'performance';
      sort = 'rating';
      descending = true;
    } else if (role === 'Captains') {
      el('qualify').value = regularMinimum;
    }
    el('captain-note').hidden = !captain;
    el('plot-dist').hidden = captain;
    el('rating-heading').textContent = captain ? 'Captain MMR' : 'Rating';
    el('rank-heading').textContent = captain ? 'From 1,000' : 'PCL rank';
    role = choice;
    if (role !== 'Overall' && chart === 'movement') chart = 'performance';
    for (const button of el('lanes').querySelectorAll('button')) {
      button.setAttribute('aria-pressed', String(button.dataset.lane === role));
    }
    reset(); refresh();
  }
  function render(previous = [left,right]) {
    const minimum = Number(el('qualify').value);
    eligible = current.filter(p => p.games >= minimum);
    const last = p => p && eligible.find(r => p.season_key ? p.season_key === r.season_key : p.name === r.name && p.profile_url === r.profile_url);
    left = last(previous[0]) || eligible.find(r => r.is_me) || eligible[0];
    right = last(previous[1]);
    if (!right || left === right) right = eligible.find(r => r !== left);
    const n = eligible.length;
    el('insights').hidden = n === 0 || !chartVisible;
    el('toggle-chart').hidden = n === 0;
    el('board-summary').replaceChildren();
    if (n) {
      const best = sortBoard(eligible,'rate')[0], most = sortBoard(eligible,'games')[0];
      const points = sortBoard(eligible.filter(p => Number.isFinite(p.season_change)), 'season_change')[0];
      const metrics = [
        [role === 'Captains' ? 'Top captain' : 'Rating leader', eligible[0], number(eligible[0].rating) + ' rating'],
        ['Best win rate', best, wr(best)],
        ['Most games', most, number(most.games) + ' games']
      ];
      if (points && points.season_change > 0 && role === 'Overall') metrics.push(['Top climber', points, signed(points.season_change) + (period === '1' ? ' in Season 1' : ' this season')]);
      for (const [title,p,value] of metrics) {
        const tile = make('button',null,'metric');
        tile.append(make('small',title), make('strong',p.name), make('span',value));
        tile.title = 'Compare ' + p.name;
        tile.addEventListener('click', () => choose(p));
        el('board-summary').append(tile);
      }
    }
    if (!eligible.some(p => tier(p) === tierFilter)) tierFilter = -1;
    drawChart(); drawDuel(); drawTable();
  }
  function setVisible(value) {
    chartVisible = value;
    el('insights').hidden = !value;
    el('toggle-chart').textContent = value ? 'Hide charts' : 'Show charts';
    el('toggle-chart').setAttribute('aria-expanded',String(value));
  }
  function choose(p) {
    if (!chartVisible) setVisible(true);
    if (left !== p) {if (right === p) right = left; left = p;}
    drawDuel(); drawTable(); drawChart();
  }
  function drawDuel() {
    const duel = el('duel');
    duel.replaceChildren();
    if (!left || !right) {
      duel.append(make('p','Two qualifying players are needed to compare.', 'board-muted'));
      return;
    }
    const pickers = make('div',null,'pickers');
    [left,right].forEach((player,i) => {
      const select = make('select');
      select.setAttribute('aria-label',i ? 'Second player' : 'First player');
      eligible.forEach((p,index) => {
        const option = make('option',p.name + (p.is_me ? ' (you)' : ''));
        option.value = String(index);
        option.selected = p === player;
        option.disabled = p === (i ? left : right);
        select.append(option);
      });
      select.addEventListener('change', () => {
        const next = eligible[Number(select.value)];
        if (i) right = next; else left = next;
        drawDuel(); drawChart(); drawTable();
        duel.querySelectorAll('select')[i].focus({preventScroll:true});
      });
      if (i) pickers.append(make('span','VS'));
      pickers.append(select);
    });
    duel.append(pickers);
    for (const [key,title] of [['rating',role === 'Captains' ? 'Captain MMR' : 'PCL rating'],['rate','Win rate'],['wins','Wins'],['games','Games']]) {
      const a = score(left,key), b = score(right,key);
      const row = make('div',null,'versus');
      row.append(make('strong',key==='rate'?wr(left):number(a)), make('span',title),
        make('strong',key==='rate'?wr(right):number(b)));
      const track = make('div',null,'duel-track');
      track.style.setProperty('--share', (a + b ? Math.max(0, Math.min(100,a/(a+b)*100)) : 50) + '%');
      row.append(track); duel.append(row);
    }
  }
  function drawChart() {
    const plot = el('plot'), note = el('chart-note');
    plot.replaceChildren(); note.replaceChildren();
    el('plot-mix').setAttribute('aria-pressed',String(chart === 'performance'));
    el('plot-dist').setAttribute('aria-pressed',String(chart === 'ranks'));
    const changes = eligible.filter(p => Number.isFinite(p.season_change) && p.season_change !== 0);
    const canShowChanges = role === 'Overall' && changes.length > 0;
    if (chart === 'movement' && !canShowChanges) {
      chart = 'performance';
      el('plot-mix').setAttribute('aria-pressed','true');
    }
    el('plot-gains').hidden = !canShowChanges;
    el('plot-gains').setAttribute('aria-pressed',String(chart === 'movement'));
    el('plot-title').textContent = {performance:'Games vs. win rate',ranks:'Rank distribution',movement:'Season movement'}[chart];
    if (!eligible.length) return;
    if (chart === 'movement') {
      plot.className = 'movement';
      const movers = changes.sort((a,b) => Math.abs(b.season_change) - Math.abs(a.season_change))
        .slice(0,7).sort((a,b) => b.season_change - a.season_change);
      const max = Math.max(...movers.map(p=>Math.abs(p.season_change)));
      movers.forEach((p,i) => {
        const button = make('button'), track = make('span'), delta = p.season_change;
        const fill = make('i',null,delta>0?'gain':'loss');
        fill.style.width = Math.abs(delta)/max*50 + '%';
        track.append(fill);
        button.append(make('b',p.name),track,make('strong',signed(delta),delta>0?'positive':'negative'));
        button.onclick = () => {choose(p);plot.children[i].focus({preventScroll:true});};
        plot.append(button);
      });
      note.append(make('span',period === '1' ? 'Largest changes in Season 1' : 'Largest changes in PCL rating this season'));
      return;
    }
    if (chart === 'ranks') {
      plot.className = 'histogram';
      const bins = tiers.map((_,index) => eligible.filter(p => tier(p) === index).length);
      const max = Math.max(1,...bins);
      bins.forEach((count,index) => {
        const bar = make('button');
        bar.disabled = !count;
        bar.setAttribute('aria-pressed',String(tierFilter === index));
        bar.setAttribute('aria-label',tiers[index] + ', ' + count + ' players. Filter standings');
        bar.style.setProperty('--ink-tier',colors[index]);
        const fill = make('i');
        fill.style.height = count/max*70 + '%';
        bar.append(make('strong',count),fill,make('span',tiers[index]));
        bar.addEventListener('click', () => {
          tierFilter = tierFilter === index ? -1 : index;
          drawTable(); drawChart();
          plot.children[index].focus({preventScroll:true});
        });
        plot.append(bar);
      });
      note.append(make('span','Select a rank to filter the table.'));
      return;
    }
    plot.className = 'scatter';
    const maxGames = Math.max(...eligible.map(p=>p.games));
    const step = Math.max(1,Math.ceil(maxGames / 5 / (maxGames > 30 ? 5 : 1))) * (maxGames > 30 ? 5 : 1);
    const range = Math.min(50,Math.max(20, Math.ceil(Math.max(...eligible.map(p=>Math.abs(percent(p)-50)))/10)*10));
    for (let i=0;i<=4;i++) {
      const line = make('div',null,'y-grid');
      line.style.top = i*25+'%';
      line.append(make('span',50 + range - i*range/2 + '%'));
      plot.append(line);
    }
    for (let i=0;i<=5;i++) {
      const line = make('div',null,'x-grid');
      line.style.left = i*20+'%'; line.append(make('span',i*step));
      plot.append(line);
    }
    const tooltip = make('div',null,'plot-tooltip');
    tooltip.hidden = true;
    const dotLabel = p => p.name + ' · ' + p.games + ' games · ' + wr(p);
    const grouped = new Map();
    for (const p of eligible) {
      const key = p.games + '/' + p.wins;
      if (!grouped.has(key)) grouped.set(key,[]);
      grouped.get(key).push(p);
    }
    for (const group of grouped.values()) {
      const p = group[0], name = group.map(r=>r.name).join(', ');
      const point = make('button',null,'plot-dot');
      const x = p.games/(step*5)*100, y = 50 - (percent(p)-50)*50/range;
      point.style.left = x + '%'; point.style.top = y + '%';
      point.dataset.player = group.includes(left) ? 'left' : group.includes(right) ? 'right' : '';
      point.setAttribute('aria-label',group.map(dotLabel).join(', '));
      function show() {
        tooltip.replaceChildren(make('b',name),make('span',p.games + ' games · ' + wr(p)));
        tooltip.style.left = 'clamp(72px, ' + x + '%, 100% - 72px)';
        tooltip.style.top = y + '%'; tooltip.classList.toggle('below',y<30);
        tooltip.hidden = false;
      }
      point.onpointerenter = point.onfocus = show;
      point.onpointerleave = point.onblur = () => {tooltip.hidden = true;};
      point.onclick = () => {
        const index = Array.from(plot.children).indexOf(point);
        choose(group[(group.indexOf(left)+1) % group.length]);
        plot.children[index].focus({preventScroll:true});
      };
      plot.append(point);
    }
    plot.append(tooltip);
    note.append(make('span',left.name,'first-key'));
    if (right) note.append(make('span',right.name,'second-key'));
    note.append(make('span','Games played','x-caption'));
  }
  function preferences(player) {
    const cell = make('td'), pair = make('span',null,'preferred-lanes');
    const lanes = Array.isArray(player.preferred_roles) ? [...new Set(player.preferred_roles.filter(r => ['Top','Jungle','Mid','ADC','Support','Fill'].includes(r)))].slice(0,3) : [];
    for (const lane of lanes) {
      if (pair.children.length) pair.append(make('span','/'));
      const icon = make(lane === 'Fill' ? 'span' : 'img',null,'lane-emote');
      icon.title = label(lane);
      if (lane === 'Fill') {
        icon.textContent = '🎲';
        icon.setAttribute('role','img');
        icon.setAttribute('aria-label','Fill');
      } else {
        icon.src = '/static/lane-' + label(lane).toLowerCase() + '.png';
        icon.alt = label(lane);
      }
      pair.append(icon);
    }
    if (pair.children.length) cell.append(pair);
    else cell.textContent = '—';
    return cell;
  }
  function drawTable() {
    const all = sortBoard(eligible,sort,descending);
    const needle = el('search').value.trim().toLowerCase();
    const rows = el('rows');
    rows.replaceChildren();
    el('rank-filter').hidden = tierFilter < 0;
    el('rank-filter').textContent = tierFilter >= 0 ? tiers[tierFilter] + ' ×' : '';
    el('find-me').hidden = !all.some(r => r.is_me);
    el('ladder').classList.toggle('role-board',role !== 'Overall');
    for (const header of el('ladder').querySelectorAll('[data-sort]')) {
      const highlighted = header.dataset.sort === sort;
      header.parentElement.setAttribute('aria-sort',highlighted ? (descending ? 'descending' : 'ascending') : 'none');
    }
    all.forEach((p,idx) => {
      if (!p.name.toLowerCase().includes(needle) || (tierFilter >= 0 && tier(p) !== tierFilter)) return;
      const tr = make('tr');
      tr.style.setProperty('--ink-tier',tint(p));
      if (p.is_me) tr.id = 'own-row';
      const standing = make('td',idx+1,'place');
      if (idx < 3) standing.classList.add('place-'+(idx+1));
      const person = make('td'), info = make('div',null,'player-cell');
      const profile = link(p.profile_url,'profile');
      const member = /^[a-f0-9]{32}$/.test(p.season_key || '') ? '#season/'+period+'/'+p.season_key : null;
      const destination = p.is_me && period === 'current' ? '#season' : member || profile;
      const name = make(destination?'a':'span',p.name,'board-name');
      if (destination) {
        name.href = destination;
        name.title = 'View ' + p.name + (destination === profile ? ' profile' : period === '1' ? ' · Season 1' : ' · Current season');
      }
      const rankTier = tiers[tier(p)];
      if (rankTier) {
        const emblem = make('img',null,'emblem');
        emblem.src = '/static/rank-' + rankTier.toLowerCase() + '.png';
        emblem.alt = '';
        emblem.title = 'PCL ' + p.rank;
        emblem.loading = 'lazy';
        info.append(emblem);
      }
      info.append(name);
      if (p.is_me) info.append(make('small','You'));
      if (period !== '1' && Number.isSafeInteger(p.coins)) {
        const coins = make('small', '🪙 ' + number(p.coins));
        coins.title = 'PCL Coins';
        info.append(coins);
      }
      person.append(info);
      const badge = make('td',role === 'Captains' ? signed(p.rating - 1000) : p.rank,'tier-name');
      const wl = make('td');
      wl.append(make('span',p.wins+'W','positive'),make('span','  '+p.losses+'L','negative'));
      const rate = make('td'), flex = make('div',null,'rate-cell');
      const bar = make('i'); bar.style.setProperty('--wr',percent(p)+'%');
      flex.append(bar,make('strong',wr(p))); rate.append(flex);
      const opgg = link(p.opgg_url,'opgg'), links = make('td');
      if (opgg) {
        const a = make('a',p.solo_rank || 'N/A','profile-ref');
        a.title = 'View ' + p.name + ' on OP.GG';
        a.setAttribute('aria-label',p.name + ' on OP.GG, Solo/Duo ' + (p.solo_rank || 'rank unavailable'));
        a.href = opgg; a.target = '_blank'; a.rel = 'noopener noreferrer'; links.append(a);
      } else links.textContent = '—';
      const action = make('td'), compare = make('button',p===left?'A':p===right?'B':'+','add-compare');
      compare.setAttribute('aria-label','Compare ' + p.name);
      compare.title = 'Compare ' + p.name;
      compare.dataset.player = p===left?'left':p===right?'right':'';
      compare.addEventListener('click',()=>{
        choose(p); el('duel').querySelector('select')?.focus({preventScroll:true});
        el('insights').scrollIntoView({block:'nearest'});
      });
      if (eligible.length>1) action.append(compare);
      const change = make('td',signed(p.season_change),'change');
      if (p.season_change) change.classList.add(p.season_change>0?'positive':'negative');
      tr.append(standing,person,preferences(p),badge,make('td',number(p.rating),'score'),links,change,make('td',p.games),wl,rate,action);
      rows.append(tr);
    });
    const n = rows.children.length;
    el('board-count').textContent = n + (n === 1?' player':' players') + ' · ' + (role==='Overall'?'All roles':role==='Captains'?'Captain games only':label(role)+' games only');
    el('no-players').hidden = n>0;
    el('ladder').hidden = !n;
    el('no-players').textContent = period === '1' && !current.length
      ? 'No verified Season 1 records for this view. Try Overall or Current season.'
      : !eligible.length ? 'No players meet this game minimum. Try a different role or fewer games.' : 'No players match your filters.';
  }
  function showNotes(notes) {
    const list = el('patch-list');
    list.replaceChildren();
    for (const [i,patch] of notes.entries()) {
      const card = make('details',null,'patch-card');
      card.open = i === 0;
      const summary = make('summary');
      summary.append(make('span',patch.title), make('small',i === 0 ? 'Latest' : ''));
      card.append(summary);
      for (const section of patch.sections) {
        const block = make('section'), items = make('ul');
        for (const text of section.items) items.append(make('li',text));
        block.append(make('h2',section.title),items);
        card.append(block);
      }
      list.append(card);
    }
    if (!notes.length) list.append(make('p','No patch notes have been posted yet.','board-muted'));
    el('patch-teaser').hidden = !notes.length;
    if (notes.length) {
      el('teaser-title').textContent = notes[0].title;
      el('teaser-copy').textContent = notes[0].sections[0].items[0];
    }
  }
  async function updates(force = false) {
    if (document.hidden || !['home','updates','board'].includes(active)) return;
    if (!force && Date.now() - lastUpdates < 60000) return;
    lastUpdates = Date.now();
    try {
      const response = await fetch('/api/updates',{cache:'no-store',signal:AbortSignal.timeout(10000)});
      if (!response.ok) throw Error();
      const data = await response.json();
      const serialized = JSON.stringify(data.updates);
      if (lastNotes !== serialized) showNotes(data.updates);
      lastNotes = serialized;
      el('patch-retry').hidden = true;
    } catch {
      lastNotes = '';
      el('patch-list').replaceChildren(make('p','Patch notes are temporarily unavailable. Check #dev-hour in Discord.','board-muted'));
      el('patch-retry').hidden = false;
      el('patch-teaser').hidden = true;
    }
  }
  function navigate(next) {
    if (next !== active || next === 'season') reset();
    active = next;
    el('standings-page').hidden = next !== 'board';
    el('updates-page').hidden = next !== 'updates';
    el('season-page').hidden = next !== 'season';
    if (next === 'board' || next === 'season') refresh();
    updates();
  }
  function init() {
    season.init();
    el('lanes').querySelectorAll('button').forEach(b=>b.onclick=()=>setRole(b.dataset.lane));
    el('season-current').onclick = () => setPeriod('current');
    el('season-one').onclick = () => setPeriod('1');
    el('qualify').onchange = () => {tierFilter=-1;render();};
    el('search').oninput = drawTable;
    el('board-retry').onclick = refresh;
    el('patch-retry').onclick = () => updates(true);
    el('rank-filter').onclick = () => {tierFilter=-1;drawTable();drawChart();};
    el('plot-mix').onclick = () => {chart='performance';drawChart();};
    el('toggle-chart').onclick = () => setVisible(!chartVisible);
    el('plot-gains').onclick = () => {chart='movement';drawChart();};
    el('plot-dist').onclick = () => {chart='ranks';drawChart();};
    el('find-me').onclick = () => {
      tierFilter=-1; el('search').value=''; drawTable(); drawChart();
      el('own-row')?.scrollIntoView({block:'center'});
    };
    for (const b of el('ladder').querySelectorAll('[data-sort]')) b.onclick = () => {
      descending = sort === b.dataset.sort ? !descending : true;
      sort = b.dataset.sort; drawTable();
    };
    window.addEventListener('pagehide',reset);
    window.addEventListener('pageshow',e=>{if (e.persisted) refresh();});
    setInterval(refresh,30000);
    setInterval(updates,60000);
    document.addEventListener('visibilitychange',()=>{if(document.hidden) reset(); else {refresh();updates();}});
  }
  return {init,navigate,reset,refresh,records,sortBoard,link};
})();
