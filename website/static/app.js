const $ = id => document.getElementById(id);
const node = (tag, text, className) => {
  const result = document.createElement(tag);
  if (text != null) result.textContent = text;
  if (className) result.className = className;
  return result;
};
let voiceBusy = false;
function avatar(member) {
  const wrap = node('div', null, 'avatar-wrap');
  const fallback = () => wrap.replaceChildren(node('span', (member.name || 'Player').slice(0, 2).toUpperCase(), 'avatar avatar-initials'));
  if (member.avatar_url) {
    const image = node('img', null, 'avatar');
    image.src = member.avatar_url; image.alt = ''; image.width = 32; image.height = 32;
    image.addEventListener('error', fallback, {once: true});
    wrap.append(image);
  } else fallback();
  return wrap;
}
function playerRow(member, queue = false) {
  const row = node('div', null, queue ? 'queue-user' : 'voice-user');
  row.append(avatar(member), node('strong', member.name || 'Player'));
  if (queue && member.rank) row.append(node('span', member.rank, 'rank rank--cyan'));
  return row;
}
function message(container, title, body) {
  const box = node('div', null, 'queue-message');
  box.append(node('strong', title), node('p', body));
  container.replaceChildren(box);
}
function renderVoice(payload) {
  const channels = Array.isArray(payload.channels) ? payload.channels : [];
  $('voice-channels').replaceChildren();
  let count = 0;
  [...channels].sort((a,b) => (a.position || 0) - (b.position || 0)).forEach(channel => {
    const members = Array.isArray(channel.members) ? channel.members : [];
    count += members.length;
    const title = node('div', null, 'channel-title');
    title.append(node('span', '\u266b', 'channel-symbol'), node('strong', channel.name), node('span', members.length));
    const list = node('div', null, 'voice-list');
    members.forEach(member => list.append(playerRow(typeof member === 'string' ? {name: member} : member)));
    if (!members.length) list.append(node('p', 'No one in voice', 'channel-empty'));
    $('voice-channels').append(title, list);
  });
  if (!channels.length) message($('voice-channels'), 'Voice is quiet', 'No channels are available to display.');
  $('voice-status').textContent = 'Live';
  $('voice-count').textContent = count + ' in voice';
  const queue = payload.queue;
  if (!queue) {
    message($('queue-display'), 'Queue unavailable', 'Check Discord for the current lobby.');
    $('queue-state').textContent = 'Unavailable';
    return;
  }
  const players = Array.isArray(queue.players) ? queue.players : [];
  const waitlist = Array.isArray(queue.waitlist) ? queue.waitlist : [];
  const capacity = Number(queue.capacity) || 10;
  $('queue-state').textContent = queue.state;
  const queueTitle = document.querySelector('.queue-panel h3');
  if (queueTitle) queueTitle.textContent = queue.label || "Summoner's Rift";
  const queuePanel = document.querySelector('.queue-panel');
  if (queuePanel) queuePanel.setAttribute('data-queue-type', queue.type || 'open');
  const meta = node('div', null, 'queue-meta');
  meta.append(node('span', players.length + '/' + capacity + ' players'),
    node('small', queue.state === 'Queue open' ? Math.max(0, capacity - players.length) + ' spots open' : queue.state));
  const list = node('div', null, 'queue-list');
  players.forEach(member => list.append(playerRow(member, true)));
  if (!players.length) list.append(node('p', queue.state === 'No active queue' ? 'No active queue. Start one in Discord.' : 'Be the first one in.', 'channel-empty'));
  $('queue-display').replaceChildren(meta, list);
  const wait = node('div', null, 'waitlist-heading');
  wait.append(node('strong', 'Waitlist'), node('span', waitlist.length));
  $('queue-display').append(wait);
  const waiting = node('div', null, 'queue-list');
  waitlist.forEach(member => waiting.append(playerRow(member, true)));
  if (!waitlist.length) waiting.append(node('p', 'No players waiting', 'channel-empty'));
  $('queue-display').append(waiting);
  $('queue-updated').textContent = 'Updated ' + new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
}
async function refreshVoice() {
  if (voiceBusy || document.hidden) return;
  voiceBusy = true;
  try {
    const response = await fetch('/api/voice', {cache: 'no-store', signal: AbortSignal.timeout(10000)});
    if (!response.ok) throw Error();
    renderVoice(await response.json());
  } catch {
    $('voice-status').textContent = 'Unavailable'; $('queue-state').textContent = 'Unavailable';
    message($('voice-channels'), 'Discord is temporarily unavailable', 'Open Discord to see who is in voice.');
    message($('queue-display'), 'Queue unavailable', 'Check Discord for the latest lineup.');
    $('queue-updated').textContent = 'Retrying connection...';
  } finally {voiceBusy = false;}
}
const roleName = value => value === 'ADC' ? 'Bot' : value;
let historyRequest = 0;
async function refreshHistory() {
  if (document.hidden || location.hash !== '#matches') return;
  const id = ++historyRequest;
  try {
    const response = await fetch('/api/standings', {cache:'no-store', signal:AbortSignal.timeout(10000)});
    if (!response.ok) throw Error();
    const data = await response.json();
    if (id !== historyRequest) return;
    if (data.stats_hidden !== false || !data.matches?.length) {
      message($('matches'), 'Match history coming soon', 'Public match records are paused. Check Discord for results.');
      return;
    }
    $('matches').replaceChildren();
    const matches = data.matches;
    matches.forEach(match => {
      const article = node('article', null, 'match-card live-match');
      article.append(node('h3', (match.winner === 'blue' ? 'Blue' : 'Red') + ' team wins'),
        node('time', new Date(match.date).toLocaleString()));
      const teams = node('div', null, 'live-teams');
      ['blue', 'red'].forEach(side => {
        const team = node('div');
        team.append(node('strong', side === 'blue' ? 'Blue team' : 'Red team'));
        (match[side] || []).forEach(player => team.append(node('p', player.name + ' / ' + roleName(player.role))));
        teams.append(team);
      });
      article.append(teams); $('matches').append(article);
    });

  } catch {
    if (id === historyRequest) message($('matches'), 'Match history unavailable', 'Try again shortly.');
  }
}
function route() {
  const hash = location.hash;
  const board = ['#leaderboard','#standings'].includes(hash) || (!hash && /^\/standings\/?$/.test(location.pathname));
  const pages = {'#live':'live','#matches':'history','#updates':'updates','#moderator':'moderator','#season':'season'};
  const page = board ? 'board' : season.target() ? 'season' : pages[hash] || (!hash && /^\/live\/?$/.test(location.pathname) ? 'live' : 'home');
  $('homepage').hidden = page !== 'home';
  $('history-page').hidden = page !== 'history';
  const modPage = $('moderator-page'); if (modPage) modPage.hidden = page !== 'moderator';
  for (const [id,on] of [['home-link',page==='home'],['live-link',page==='live'],['standings-link',board||page==='history'],['season-link',page==='season' && !season.target()],['updates-link',page==='updates']]) {
    $(id).classList.toggle('is-active', on);
    $(id).setAttribute('aria-current',on ? 'page' : 'false');
  }
  $('nav-links').classList.remove('is-open'); $('menu-button').setAttribute('aria-expanded', 'false');
  historyRequest++; $('matches').replaceChildren();
  league.navigate(page);
  window.pclLive?.navigate(page);
  if (page === 'history') refreshHistory();
  if (hash !== '#how-it-works') window.scrollTo({top: 0, behavior: 'instant'});
}
$('menu-button').addEventListener('click', () => {
  const open = $('nav-links').classList.toggle('is-open');
  $('menu-button').setAttribute('aria-expanded', String(open));
});
window.addEventListener('hashchange', route);
document.addEventListener('visibilitychange', () => {if (!document.hidden) {refreshVoice(); refreshHistory();}});
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
function startHero() {
  const template = $('hero-media');
  if (!template) return;
  if (reduced.matches) {
    reduced.addEventListener?.('change', startHero, {once: true});
    return;
  }

  // Opera's browser UI can cover links even when native controls are off.
  // Keep its decoder outside the document from the first frame.
  const opera = window.opr || /\b(?:OPR|Opera)\//i.test(navigator.userAgent) ||
    navigator.userAgentData?.brands?.some(({brand}) => /^Opera\b/i.test(brand));
  const video = document.importNode(template.content.firstElementChild, true);
  video.muted = true;
  const surface = opera ? document.createElement('canvas') : video;
  const ctx = opera && surface.getContext('2d', {alpha: false});
  if (opera && !ctx) return;
  if (opera) {
    surface.className = video.className;
    surface.setAttribute('aria-hidden', 'true');
    surface.hidden = true;
  }
  template.replaceWith(surface);

  let visible = !('IntersectionObserver' in window);
  let frame = null;
  function paint() {
    if (video.readyState >= 2) {
      if (surface.width !== video.videoWidth || surface.height !== video.videoHeight) {
        surface.width = video.videoWidth;
        surface.height = video.videoHeight;
      }
      ctx.drawImage(video, 0, 0);
      surface.hidden = false;
    }
    frame = video.requestVideoFrameCallback
      ? video.requestVideoFrameCallback(paint) : requestAnimationFrame(paint);
  }
  function stop() {
    video.pause();
    if (frame !== null) {
      if (video.cancelVideoFrameCallback) video.cancelVideoFrameCallback(frame);
      else cancelAnimationFrame(frame);
      frame = null;
    }
  }
  function update() {
    if (!visible || document.hidden || reduced.matches || video.error) {
      stop();
      if (reduced.matches || video.error) surface.hidden = true;
      return;
    }
    if (!opera) surface.hidden = false;
    video.play().catch(error => {
      if (error.name !== 'AbortError') {
        stop();
        surface.hidden = true;
      }
    });
    if (opera && frame === null) paint();
  }
  video.addEventListener('error', update);
  reduced.addEventListener('change', update);
  document.addEventListener('visibilitychange', update);
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      update();
    }).observe(document.querySelector('.hero'));
  } else update();
}
startHero();
league.init(); route(); refreshVoice();
setInterval(refreshVoice, 15000); setInterval(refreshHistory, 30000);
const targets = document.querySelectorAll('.section-heading,.server-cards article,.feature-copy,.role-card,.faq-list details');
if ('IntersectionObserver' in window && !reduced.matches) {
  const observer = new IntersectionObserver(entries => entries.forEach(entry => {
    if (entry.isIntersecting) {entry.target.classList.add('is-visible'); observer.unobserve(entry.target);}
  }), {threshold: 0.1});
  targets.forEach(target => {target.classList.add('cinematic-reveal'); observer.observe(target);});
}
window.addEventListener('scroll', () => {
  const max = document.documentElement.scrollHeight - innerHeight;
  document.documentElement.style.setProperty('--scroll-progress', String(max > 0 ? scrollY / max : 0));
}, {passive: true});
