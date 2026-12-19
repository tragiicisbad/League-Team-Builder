'use strict';
window.pclLive = (() => {
  const byId = id => document.getElementById(id);
  const directory = byId('live-directory');
  const home = byId('live-home-list');
  const matchId = new URLSearchParams(location.search).get('match');
  const make = (tag, cls, label = '') => {
    const el = document.createElement(tag);
    el.className = cls;
    el.textContent = label;
    return el;
  };
  const stage = make('section', 'broadcast-stage');
  stage.tabIndex = -1;
  const angles = make('div', 'broadcast-angles');
  let page, watching, loading = false, enabled = false, available = null, streams = [];
  let revision = 0;

  function close() {
    watching = null;
    stage.remove();
    stage.replaceChildren();
  }

  function twitch(s, label, cls) {
    const link = make('a', cls, label);
    link.href = 'https://www.twitch.tv/' + s.login;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  }

  function watch(link, s) {
    link.onclick = event => {
      const list = page === 'live' ? directory : home;
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey ||
          location.protocol !== 'https:' || list.clientWidth < 400) return;
      event.preventDefault();
      close();
      watching = s.login;
      const frame = make('iframe', 'broadcast-player');
      frame.title = s.display_name + ' on Twitch';
      frame.src = 'https://player.twitch.tv/?' + new URLSearchParams({
        parent: location.hostname, channel: s.login, autoplay: 'false'
      });
      frame.referrerPolicy = 'origin';
      frame.allowFullscreen = true;
      const bar = make('div', 'broadcast-heading');
      const stop = make('button', 'button button--ghost', 'Close player');
      stop.type = 'button';
      stop.onclick = () => { close(); list.querySelector('a')?.focus(); };
      bar.append(twitch(s, s.display_name + ' on Twitch ↗', 'text-link'), stop);
      stage.append(bar, frame, angles);
      list.before(stage);
      updateAngles(s);
      stage.focus({preventScroll:true});
      stage.scrollIntoView({block:'start'});
    };
    return link;
  }

  function updateAngles(current) {
    angles.replaceChildren();
    if (!current.match) return;
    for (const s of streams) {
      if (s.match?.id !== current.match.id) continue;
      const link = watch(twitch(s, perspective(s) + ' · ' + s.display_name, 'broadcast-angle'), s);
      if (s.login === watching) link.setAttribute('aria-current', 'true');
      angles.append(link);
    }
  }

  function perspective(s) {
    return [s.match.side === 'blue' ? 'Blue' : 'Red', s.match.role].filter(Boolean).join(' ');
  }

  function card(s) {
    const link = watch(twitch(s, '', 'broadcast-card'), s);
    const preview = make('span', 'broadcast-preview');
    if (/^https:\/\/static-cdn\.jtvnw\.net\//.test(s.thumbnail_url)) {
      const image = make('img', '');
      image.alt = '';
      image.loading = 'lazy';
      image.referrerPolicy = 'no-referrer';
      image.onerror = () => image.remove();
      image.src = s.thumbnail_url.replace('{width}', '640').replace('{height}', '360');
      preview.append(image);
    }
    preview.append(make('span', 'broadcast-pill', 'LIVE'),
      make('span', 'broadcast-viewers', s.viewer_count.toLocaleString() + (s.viewer_count === 1 ? ' viewer' : ' viewers')));
    const game = s.match || s.active_game;
    const meta = game && Number.isSafeInteger(game.number) && game.number > 0
      ? [s.match ? perspective(s) : game.role, 'Match #' + game.number].filter(Boolean).join(' · ')
      : s.game_name;
    link.append(preview, make('strong', '', s.display_name), make('span', 'broadcast-title', s.title),
      make('span', 'broadcast-meta', meta || 'Twitch'), make('span', 'broadcast-watch', '▶ Watch stream'));
    return link;
  }

  function grid(list) {
    const container = make('div', 'broadcast-grid');
    container.append(...list.map(card));
    return container;
  }

  function render() {
    byId('live-link').hidden = !enabled;
    const count = byId('pcl-live-count');
    count.hidden = !streams.length;
    count.textContent = String(streams.length);
    const featured = streams.filter(s => s.game_name === 'League of Legends');
    byId('live-home').hidden = page !== 'home' || !featured.length;
    home.replaceChildren();
    directory.replaceChildren();
    if (watching) {
      const current = (page === 'home' ? featured : streams).find(s => s.login === watching);
      if (current) updateAngles(current);
      else close();
    }
    if (page === 'home' && featured.length) {
      // Give each channel the lead slot for five minutes, independent of audience.
      featured.sort((a,b) => a.login.localeCompare(b.login));
      const offset = Math.floor(Date.now() / 300000) % featured.length;
      home.append(grid(featured.slice(offset).concat(featured.slice(0,offset)).slice(0,3)));
    }
    if (page !== 'live') return;
    const status = byId('live-status');
    status.textContent = available === null ? 'Checking Twitch…' :
      !available ? 'Twitch status unavailable. Retrying shortly.' :
      !enabled ? 'PCL Live is currently disabled.' :
      !streams.length ? 'Nobody is streaming right now. Check back on game night.' :
      streams.length + (streams.length === 1 ? ' streamer live' : ' streamers live');
    if (!streams.length) return;
    const groups = new Map();
    for (const s of streams) {
      const id = s.match?.id || '';
      if (!groups.has(id)) groups.set(id, []);
      groups.get(id).push(s);
    }
    if (matchId && !groups.has(matchId)) status.textContent = 'That match has no live perspectives. Other streams are below.';
    const ids = [...groups.keys()].filter(Boolean);
    if (matchId && groups.has(matchId)) ids.unshift(...ids.splice(ids.indexOf(matchId),1));
    if (groups.has('')) ids.push('');
    for (const id of ids) {
      const list = groups.get(id);
      const m = list[0].match;
      const title = m ? m.mode.toUpperCase() + ' · Match #' + m.number + ' · ' + list.length +
        (list.length === 1 ? ' POV' : ' POVs') : 'Community streams';
      directory.append(make('h2', 'broadcast-group', title), grid(list));
    }
  }

  async function refresh() {
    if (document.hidden || loading) return;
    const started = revision;
    loading = true;
    try {
      const response = await fetch('/api/live', {cache:'no-store', credentials:'omit', signal:AbortSignal.timeout(10000)});
      if (!response.ok) throw new Error('Live unavailable');
      const body = await response.json();
      if (started !== revision) return;
      if (!Array.isArray(body.streams)) throw new Error('Invalid list');
      enabled = body.enabled === true;
      available = true;
      streams = enabled ? body.streams.filter(s => s && /^[a-zA-Z0-9_]{1,25}$/.test(s.login) &&
        typeof s.login === 'string' && typeof s.display_name === 'string' && Number.isInteger(s.viewer_count) &&
        (!s.match || (typeof s.match.mode === 'string' && /^[a-f0-9]{20}$/.test(s.match.id)))) : [];
    } catch {
      if (started !== revision) return;
      available = false;
      streams = [];
    } finally {
      if (started === revision) loading = false;
    }
    render();
  }

  function sharingChanged() {
    // Do not let a response started before an opt-out reopen the old player.
    revision++;
    loading = false;
    return refresh();
  }

  function navigate(next) {
    if (page !== next) close();
    page = next;
    byId('live-page').hidden = page !== 'live';
    render();
    refresh();
  }
  window.addEventListener('resize', () => {
    if (watching && stage.clientWidth < 400) close();
  });
  document.addEventListener('visibilitychange', refresh);
  setInterval(refresh, 30000);
  return {navigate, sharingChanged};
})();
