(() => {
  const get = id => document.getElementById(id);
  let account = null;
  let sessionLoading = null;
  const modButton = document.createElement('button');
  modButton.type = 'button'; modButton.textContent = 'Moderator'; modButton.hidden = true;
  document.getElementById('nav-links').append(modButton);
  const modDialog = document.createElement('main');
  modDialog.id = 'moderator-page'; modDialog.hidden = true;
  modDialog.className = 'mod-dashboard mod-page';
  const make = (tag, text) => {const el = document.createElement(tag); if (text) el.textContent = text; return el;};
  const modHeader = make('div'); modHeader.className = 'profile-heading';
  const modClose = make('button', 'Back to home'); modClose.type = 'button';
  modHeader.append(make('h2','Moderator dashboard'), modClose);
  modClose.addEventListener('click',()=>{location.hash = 'home';});
  const modStatus = make('p'); modStatus.setAttribute('role','status');
  const modActions = make('div'); modActions.className = 'mod-actions';
  const searchLabel = make('label','Find player'); searchLabel.className = 'profile-field';
  const search = make('input'); search.type = 'search'; searchLabel.append(search);
  const playerLabel = make('label','Player'); playerLabel.className = 'profile-field';
  const playerSelect = make('select'); playerLabel.append(playerSelect);
  const ratingForm = make('form');
  const ratingFields = make('div'); ratingFields.className = 'mod-ratings';
  const inputs = {};
  const fineRatings = {};
  ['Top','Jungle','Mid','ADC','Support'].forEach(role=>{
    const label = make('label',role === 'ADC' ? 'Bot' : role); label.className = 'profile-field';
    const input = make('select'); input.required = true;
    const fine = make('input'); fine.type = 'number'; fine.min = '0'; fine.max = '10000'; fine.step = '1'; fine.required = true;
    fine.setAttribute('aria-label', (role === 'ADC' ? 'Bot' : role) + ' exact rating');
    input.addEventListener('change',()=>{fine.value = input.value;});
    fine.addEventListener('input',()=>{input.value = [...input.options].some(option=>option.value === fine.value) ? fine.value : '';});
    input.required = false;
    fineRatings[role] = fine;
    inputs[role] = input; label.append(input, fine); ratingFields.append(label);
  });
  const saveRatings = make('button','Save ratings'); saveRatings.type = 'submit'; saveRatings.className = 'button button--primary';
  ratingForm.append(ratingFields, saveRatings);
  const queueSection = make('section');
  queueSection.append(make('h3','Active queue'), modActions);
  const modQueueList = make('div'); queueSection.append(modQueueList);
  const recovery = make('div'); recovery.hidden = true;
  const recoveryStatus = make('p'); recoveryStatus.setAttribute('role','status');
  const teams = make('div');
  const review = make('button','Review Game #80');
  const record = make('button','Record Blue win for Game #80');
  review.type = record.type = 'button';
  review.className = 'button'; record.className = 'button button--primary';
  record.hidden = true;
  recovery.append(make('h4','Cleared match'),review,recoveryStatus,teams,record);
  queueSection.append(recovery);
  let snapshot80 = null;
  function resetRecovery() {
    recovery.hidden = true;
    record.hidden = true; review.hidden = false;
    snapshot80 = null; teams.replaceChildren(); recoveryStatus.textContent = '';
  }
  async function recover80(confirmWin) {
    if (modBusy || recovery.hidden || (confirmWin && !snapshot80)) return;
    const uid = account.discord_id;
    const body = confirmWin ? {action:'recover80',snapshot:snapshot80} : {action:'review80'};
    modBusy = true;
    review.disabled = record.disabled = true;
    recoveryStatus.textContent = confirmWin ? 'Saving the result…' : 'Checking the original teams…';
    try {
      const response = await fetch('/api/mod', {method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify(body), signal:AbortSignal.timeout(30000)});
      if (response.status === 401 || response.status === 403) {
        resetRecovery();
        modStatus.textContent = 'Sign in with an administrator account to review Game #80.';
        return;
      }
      if (!response.ok) throw Error(await response.text());
      const data = await response.json();
      if (account?.discord_id !== uid || recovery.hidden) return;
      const pending = data.status === 'pending';
      if (pending && (!data.snapshot || data.blue?.length !== 5 || data.red?.length !== 5)) {
        throw Error('Incomplete roster. Review Game #80 again.');
      }
      teams.replaceChildren();
      if (pending) {
        for (const [side,players] of [['Blue',data.blue],['Red',data.red]]) {
          const list = make('ul');
          players.forEach(player=>list.append(make('li',player)));
          teams.append(make('h4',side),list);
        }
      }
      snapshot80 = pending ? data.snapshot : null;
      recoveryStatus.textContent = data.result;
      record.hidden = !pending; review.hidden = !pending;
    } catch (error) {
      if (account?.discord_id !== uid || recovery.hidden) return;
      snapshot80 = null; record.hidden = true; teams.replaceChildren();
      recoveryStatus.textContent = error.name === 'TimeoutError' || error.name === 'TypeError'
        ? 'Connection interrupted. Review Game #80 again to check its status.' : error.message;
    } finally {
      modBusy = false;
      review.disabled = record.disabled = false;
    }
  }
  review.addEventListener('click',()=>recover80(false));
  record.addEventListener('click',()=>recover80(true));
  const playerSection = make('section');
  playerSection.append(make('h3','Signup player ratings'), searchLabel, playerLabel, ratingForm);
  const modLayout = make('div'); modLayout.className = 'mod-layout'; modLayout.append(queueSection, playerSection);
  const rosterSection = make('section'); rosterSection.className = 'mod-accounts';
  const rosterHeading = make('h3','All registered players');
  const rosterSearchLabel = make('label','Search players by name or Discord ID'); rosterSearchLabel.className = 'profile-field';
  const rosterSearch = make('input'); rosterSearch.type = 'search'; rosterSearchLabel.append(rosterSearch);
  const rosterList = make('div');
  const rosterPager = make('div'); rosterPager.className = 'mod-actions';
  const previousPlayers = make('button','Previous'); previousPlayers.type = 'button'; previousPlayers.className = 'button';
  const nextPlayers = make('button','Next'); nextPlayers.type = 'button'; nextPlayers.className = 'button';
  const rosterPageLabel = make('span');
  rosterPager.append(previousPlayers,rosterPageLabel,nextPlayers);
  rosterSection.append(rosterHeading,rosterSearchLabel,rosterList,rosterPager); modLayout.append(rosterSection);
  let rosterPage = 0;
  function renderPlayers() {
    const players = modData?.players || [];
    const query = rosterSearch.value.trim().toLowerCase();
    const filtered = players.filter(p=>p.name.toLowerCase().includes(query) || p.id.includes(query));
    const pages = Math.max(1,Math.ceil(filtered.length/25));
    rosterPage = Math.min(rosterPage,pages-1);
    rosterHeading.textContent = 'All registered players (' + players.length + ')';
    rosterPageLabel.textContent = (rosterPage+1) + ' / ' + pages + ' / ' + filtered.length + ' players';
    previousPlayers.disabled = rosterPage === 0; nextPlayers.disabled = rosterPage+1 === pages;
    rosterList.replaceChildren();
    filtered.slice(rosterPage*25,rosterPage*25+25).forEach(player=>{
      const row = make('div'); row.className = 'mod-account-row';
      const identity = make('div'); identity.append(make('strong',player.name),make('small',player.id),make('small',player.rank + ' / ' + player.rating + ' MMR'));
      const actions = make('div'); actions.className = 'mod-actions';
      const edit = make('button','Edit ratings'); edit.type = 'button'; edit.className = 'button';
      edit.addEventListener('click',()=>{search.value = '';filterPlayers();playerSelect.value = player.id;showPlayer();playerSection.scrollIntoView({behavior:'smooth',block:'start'});});
      const remove = make('button','Remove player'); remove.type = 'button'; remove.className = 'button mod-remove-player';
      remove.addEventListener('click',()=>{
        if (modBusy) return;
        if (!confirm('Permanently remove ' + player.name + ' (' + player.id + ') from league signup? Their normal ratings and season record will be deleted, and signup Discord roles removed. Match history, Mayrams records, and website login are kept. They can sign up again.')) return;
        modRequest({action:'delete_player',player_id:player.id,confirm_id:player.id});
      });
      actions.append(edit,remove); row.append(identity,actions); rosterList.append(row);
    });
    if (!filtered.length) rosterList.append(make('p','No matching players.'));
  }
  rosterSearch.addEventListener('input',()=>{rosterPage=0;renderPlayers();});
  previousPlayers.addEventListener('click',()=>{rosterPage--;renderPlayers();});
  nextPlayers.addEventListener('click',()=>{rosterPage++;renderPlayers();});
  const accountSection = make('section'); accountSection.className = 'mod-accounts';
  const accountHeading = make('h3','Website accounts');
  const accountSearchLabel = make('label','Find website account'); accountSearchLabel.className = 'profile-field';
  const accountSearch = make('input'); accountSearch.type = 'search'; accountSearchLabel.append(accountSearch);
  const accountList = make('div');
  accountSection.append(accountHeading, accountSearchLabel, accountList); modLayout.append(accountSection);
  function renderAccounts() {
    const accounts = modData?.accounts || [];
    accountHeading.textContent = 'Website accounts (' + accounts.length + ')';
    accountList.replaceChildren();
    const query = accountSearch.value.trim().toLowerCase();
    const matches = accounts.filter(a=>[a.name,a.id,a.signup_name || ''].some(value=>value.toLowerCase().includes(query)));
    matches.forEach(account=>{
      const row = make('div'); row.className = 'mod-account-row';
      const identity = make('div'); identity.append(make('strong',account.name),make('small',account.id));
      row.append(identity,make('span',account.signup_completed ? 'Signup complete / ' + account.signup_name : 'Website only / Signup pending'));
      accountList.append(row);
    });
    if (!matches.length) accountList.append(make('p',accounts.length ? 'No matching accounts.' : 'No website accounts yet.'));
  }
  accountSearch.addEventListener('input',renderAccounts);
  modDialog.append(modHeader, modStatus, modLayout);
  document.getElementById('homepage').before(modDialog);
  let modData = null;
  let modBusy = false;
  function renderModQueue() {
    modQueueList.replaceChildren();
    const queue = modData?.queue;
    if (!queue) return;
    [['players','Queued players'],['waitlist','Waitlist']].forEach(([key,title])=>{
      modQueueList.append(make('h4',title + ' (' + queue[key].length + ')'));
      queue[key].forEach(player=>{
        const row = make('div'); row.className = 'mod-queue-row';
        row.append(make('span',player.name + ' / ' + player.rank + (queue.deadline && key === 'players' ? player.ready ? ' / Ready' : ' / Waiting' : '')));
        const remove = make('button','Remove'); remove.type = 'button'; remove.className = 'button';
        remove.disabled = key === 'players' && queue.locked;
        remove.addEventListener('click',()=>{if (confirm('Remove ' + player.name + ' from the queue?')) modRequest({action:'remove',player_id:player.id});});
        row.append(remove); modQueueList.append(row);
      });
    });
  }
  function showPlayer() {
    const player = modData?.players.find(p=>p.id === playerSelect.value);
    Object.entries(inputs).forEach(([role,input])=>{
      input.replaceChildren();
      const current = player?.ratings[role];
      const options = modData?.rating_options || [];
      if (current != null && !options.some(option=>option.value === current)) {
        const option = make('option','Current rating - ' + current); option.value = current; input.append(option);
      }
      options.forEach(item=>{const option = make('option',item.label + ' - ' + item.value); option.value = item.value; input.append(option);});
      input.value = current ?? ''; input.disabled = !player;
      fineRatings[role].value = current ?? ''; fineRatings[role].disabled = !player;
    });
    saveRatings.disabled = !player;
  }
  function filterPlayers() {
    const previous = playerSelect.value;
    playerSelect.replaceChildren();
    (modData?.players || []).filter(p=>p.name.toLowerCase().includes(search.value.toLowerCase()) || p.id.includes(search.value)).forEach(p=>{
      const option = make('option', p.name + ' / ' + p.rank + ' / ' + p.rating); option.value = p.id; playerSelect.append(option);
    });
    if ([...playerSelect.options].some(o=>o.value === previous)) playerSelect.value = previous;
    showPlayer();
  }
  search.addEventListener('input',filterPlayers); playerSelect.addEventListener('change',showPlayer);
  async function modRequest(body) {
    if (modBusy) return;
    const uid = account?.discord_id;
    if (body?.action === 'cancel' || body?.action === 'remove') body.queue_id = modData?.queue?.queue_id;
    modBusy = true;
    modDialog.querySelectorAll('button').forEach(b=>{if (b !== modClose) b.disabled = true;});
    try {
      const response = await fetch('/api/mod', body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(20000)} : {cache:'no-store',signal:AbortSignal.timeout(20000)});
      if (response.status === 401 || response.status === 403) resetRecovery();
      if (!response.ok) throw Error(await response.text());
      const data = await response.json();
      if (!account?.authenticated || account.discord_id !== uid) return;
      modData = data; filterPlayers(); renderModQueue(); renderAccounts(); renderPlayers();
      if (modData.can_recover80 === true) recovery.hidden = false;
      else resetRecovery();
      modStatus.textContent = (body ? 'Saved. ' : '') + (modData.queue.locked ? 'Game in progress.' : modData.queue.active ? 'Queue active.' : 'No active queue.');
      modButton.hidden = false;
      if (body) await refreshQueue();
    } catch(error) {modStatus.textContent = error.message || 'Dashboard unavailable.'; if (!body) {modData = null; modButton.hidden = true; modLayout.hidden = true; resetRecovery();}}
    finally {modBusy = false; review.disabled = record.disabled = false; modActions.querySelectorAll('button').forEach(b=>b.disabled = false); showPlayer(); if (modData) renderPlayers();}
  }
  [['start','Start queue'],['cancel','Cancel queue']].forEach(([action,title])=>{
    const button = make('button',title); button.type = 'button'; button.className = 'button';
    button.addEventListener('click',()=>{
      if (action === 'cancel' && !confirm('Cancel the queue and clear every queued and waitlisted player?')) return;
      modRequest({action});
    }); modActions.append(button);
  });
  ratingForm.addEventListener('submit',event=>{
    event.preventDefault();
    if (!playerSelect.value || modBusy) return;
    modRequest({action:'rating',player_id:playerSelect.value,ratings:Object.fromEntries(Object.entries(fineRatings).map(([role,input])=>[role,Number(input.value)]))});
  });
  function routeModerator() {
    modDialog.hidden = location.hash !== '#moderator';
    if (!modDialog.hidden) {
      get('homepage').hidden = true; get('standings-page').hidden = true;
      modLayout.hidden = !modData;
      if (account?.authenticated) modRequest().then(()=>{modLayout.hidden = !modData;});
      else modStatus.textContent = 'Sign in with your moderator Discord account to access this page.';
    }
  }
  modButton.addEventListener('click',()=>{location.hash = 'moderator';});
  window.addEventListener('hashchange',routeModerator);
  setInterval(()=>{if (!modDialog.hidden && modData && !modDialog.contains(document.activeElement)) modRequest();},15000);
  const thirdField = document.createElement('label');
  thirdField.className = 'profile-field';
  thirdField.textContent = 'Third role · Fill allows all five';
  const thirdSelect = document.createElement('select');
  thirdSelect.id = 'profile-third';
  ['','Top','Jungle','Mid','Bot','Support','Fill'].forEach(role => {
    const option = document.createElement('option');
    option.value = role; option.textContent = role;
    thirdSelect.append(option);
  });
  thirdField.append(thirdSelect);
  document.querySelector('.profile-role-fields').after(thirdField);
  let queueState = null;
  let statusBusy = false;
  let actionBusy = false;
  let shownReadyDeadline = null;
  const readySound = new Audio('/static/ready-check.mp3');
  readySound.preload = 'auto';
  let pendingReadySound = false;
  async function playReadySound() {
    try {
      readySound.currentTime = 0;
      await readySound.play();
      pendingReadySound = false;
    } catch {pendingReadySound = true;}
  }
  function unlockReadySound() {
    if (pendingReadySound && queueState?.ready_check && !queueState.confirmed) {
      playReadySound();
    } else {
      pendingReadySound = false;
      readySound.muted = true;
      const playback = readySound.play();
      if (playback) playback.then(()=>{
        readySound.pause(); readySound.currentTime = 0; readySound.muted = false;
      }).catch(()=>{readySound.muted = false;});
    }
  }
  document.addEventListener('pointerdown', unlockReadySound, {once:true});
  document.addEventListener('keydown', unlockReadySound, {once:true});
  const readyDialog = document.createElement('dialog');
  readyDialog.className = 'queue-ready-dialog';
  const readyTitle = document.createElement('h2');
  readyTitle.textContent = 'Your lobby is ready';
  const readyCopy = document.createElement('p');
  readyCopy.textContent = 'All 10 players must confirm within 5 minutes or the queue is canceled.';
  const readyTimer = document.createElement('p');
  const popupReady = document.createElement('button');
  popupReady.type = 'button'; popupReady.className = 'button button--primary'; popupReady.textContent = "I'm ready";
  const dismissReady = document.createElement('button');
  dismissReady.type = 'button'; dismissReady.className = 'button'; dismissReady.textContent = 'Close';
  readyDialog.append(readyTitle, readyCopy, readyTimer, popupReady, dismissReady);
  document.body.append(readyDialog);
  popupReady.addEventListener('click', () => readyButton.click());
  dismissReady.addEventListener('click', () => readyDialog.close());
  const statusLine = document.createElement('p');
  statusLine.className = 'queue-personal-status';
  document.querySelector('.queue-panel').append(statusLine);
  const readyButton = document.createElement('button');
  readyButton.type = 'button'; readyButton.className = 'button button--primary';
  readyButton.textContent = "I'm ready"; readyButton.hidden = true;
  const queueButton = document.createElement('button');
  queueButton.type = 'button';
  queueButton.className = 'button button--primary';
  queueButton.textContent = 'Join queue';
  const queueFooter = document.querySelector('.queue-panel .panel-foot');
  queueFooter.querySelector('a').replaceWith(queueButton);
  const leaveButton = document.createElement('button');
  leaveButton.type = 'button';
  leaveButton.className = 'button';
  leaveButton.textContent = 'Leave queue';
  queueFooter.append(leaveButton);
  queueFooter.append(readyButton);
  function notify(message) {
    if ('Notification' in window && Notification.permission === 'granted') {
      try {new Notification('PCL queue', {body:message, icon:'/pcl-logo.png'});} catch {}
    }
  }
  function paintStatus() {
    const s = queueState;
    queueButton.hidden = !!(s?.queued || s?.waitlist_position);
    leaveButton.hidden = !(s?.queued || s?.waitlist_position);
    queueButton.disabled = actionBusy || (!!account?.authenticated && (!s || !s.signed_up || !s.active || s.in_other_game));
    leaveButton.disabled = actionBusy || !!(s?.queued && s.locked);
    readyButton.hidden = !s?.ready_check;
    readyButton.disabled = actionBusy || !!s?.confirmed;
    readyButton.textContent = s?.confirmed ? 'Ready confirmed' : "I'm ready";
    const deadline = s?.ready_check ? s.deadline : s?.expires;
    const seconds = deadline ? Math.max(0, Math.ceil(deadline - Date.now()/1000)) : null;
    const timer = seconds === null ? '' : ' / ' + Math.floor(seconds/60) + ':' + String(seconds%60).padStart(2,'0') + (s.ready_check ? ' to confirm' : ' until expiry');
    popupReady.disabled = actionBusy;
    readyTimer.textContent = s?.ready_check ? timer.replace(' / ', '') : '';
    if (!s?.ready_check || s.confirmed) {
      pendingReadySound = false;
      if (readyDialog.open) readyDialog.close();
    } else if (shownReadyDeadline !== s.deadline) {
      shownReadyDeadline = s.deadline;
      readyDialog.showModal();
      playReadySound();
    }
    statusLine.textContent = !account?.authenticated ? 'Sign in to join the queue.' : !s ? 'Queue connection unavailable. Retrying...' : !s.signed_up ? 'Select Create Signup Ticket in Discord and follow the prompts to get verified.' : s.in_other_game ? 'Your match is still in progress. Wait for its result before joining another queue.' : s.ready_check ? (s.confirmed ? 'You are ready.' : 'Your lobby is ready. Confirm below.') + timer : s.queued ? (s.locked ? 'You are in the game.' : "You're queued.") + timer : s.waitlist_position ? 'Waitlist position: ' + s.waitlist_position + timer : !s.active ? 'No active queue. Start one in Discord.' : 'You can join the queue.' + timer;
    if (account?.authenticated && s?.queue_notice) statusLine.textContent += " " + s.queue_notice;
    document.querySelectorAll('.queue-user').forEach(row => row.classList.remove('is-current-player'));
    const lists = document.querySelectorAll('#queue-display .queue-list');
    const row = s?.queued ? lists[0]?.children[s.player_index] : s?.waitlist_position ? lists[1]?.children[s.waitlist_position-1] : null;
    row?.classList.add('is-current-player');
  }
  async function refreshStatus() {
    if (statusBusy) return;
    if (!account?.authenticated) {queueState = null; paintStatus(); return;}
    statusBusy = true;
    try {
      const response = await fetch('/api/queue/me', {cache:'no-store', signal:AbortSignal.timeout(10000)});
      if (!response.ok) throw Error();
      const next = await response.json();
      if (queueState && queueState.check_id !== next.check_id && next.ready_check) notify('Your lobby is ready. Confirm your ready check.');
      if (queueState?.waitlist_position && next.queued) notify('You have been promoted from the waitlist.');
      queueState = next;
    } catch {queueState = null;}
    finally {statusBusy = false; paintStatus();}
  }
  readyButton.addEventListener('click', async () => {
    actionBusy = true; paintStatus();
    try {
      const response = await fetch('/api/queue/ready', {method:'POST', headers:{'X-Ready-Check':queueState?.check_id || ''}, signal:AbortSignal.timeout(10000)});
      if (!response.ok) throw Error(await response.text());
      await refreshStatus();
    } catch(error) {statusLine.textContent = error.message || 'Could not confirm. Please retry.';}
    finally {actionBusy = false; paintStatus();}
  });
  window.addEventListener('beforeunload', event => {
    if (queueState?.ready_check && !queueState.confirmed) {event.preventDefault();event.returnValue = '';}
  });
  setInterval(refreshStatus, 5000);
  setInterval(paintStatus, 1000);
  document.addEventListener('visibilitychange', () => {if (!document.hidden) refreshStatus();});
  leaveButton.addEventListener('click', async () => {
    await load();
    if (!account?.authenticated) {await open(); return;}
    actionBusy = true;
    queueButton.disabled = leaveButton.disabled = true;
    try {
      const response = await fetch('/api/queue/leave', {method:'POST'});
      if (!response.ok) throw new Error(await response.text());
      get('queue-updated').textContent = 'You have left the queue.';
      await refreshQueue();
    } catch (error) {
      get('queue-updated').textContent = error.message || 'Could not leave. Please retry.';
    } finally {actionBusy = false; paintStatus();}
  });
  async function refreshQueue() {
    try {
      const response = await fetch('/api/voice', {cache:'no-store'});
      if (response.ok && typeof renderVoice === 'function') renderVoice(await response.json());
    } catch {}
    await refreshStatus();
  }
  queueButton.addEventListener('click', async () => {
    await load();
    if (!account?.authenticated) {await open(); return;}
    actionBusy = true;
    queueButton.disabled = leaveButton.disabled = true;
    try {
      const response = await fetch('/api/queue/join', {method:'POST'});
      if (!response.ok) throw new Error(await response.text());
      const result = await response.json();
      get('queue-updated').textContent = result.position.startsWith('waitlist') ? 'You are on the waitlist.' : 'You are in the queue.';
      await refreshQueue();
    } catch (error) {
      get('queue-updated').textContent = error.message || 'Could not join. Please retry.';
    } finally {actionBusy = false; paintStatus();}
  });
  const note = document.querySelector('.profile-draft-note');
  const authLink = document.createElement('a');
  authLink.href = '/auth/discord'; authLink.className = 'button button--primary';
  authLink.textContent = 'Sign in with Discord';
  note.after(authLink);
  get('profile-reset').textContent = 'Sign out';
  const connections = document.querySelectorAll('.profile-connections span');
  function display() {
    const signedIn = !!account?.authenticated;
    const synced = !!account?.signup_completed;
    note.textContent = synced ? 'Synced with Discord. Role changes here update your signup and primary Discord role.' : signedIn ? 'Save your role preferences here. To get verified, select Create Signup Ticket in Discord and follow the prompts.' : 'Sign in with Discord to create your PCL website profile.';
    authLink.hidden = signedIn;
    authLink.textContent = account?.login_available ? 'Sign in with Discord' : 'Discord sign-in awaiting setup';
    authLink.setAttribute('aria-disabled', String(!account?.login_available));
    ['profile-primary','profile-secondary','profile-third'].forEach(id => {get(id).disabled = !signedIn;});
    get('profile-name').disabled = !signedIn || synced;
    get('profile-reset').disabled = !signedIn;
    get('profile-form').querySelector('[type="submit"]').disabled = !signedIn;
    connections[0].textContent = signedIn ? 'Linked: ' + account.identity.name : 'Not linked';
    connections[1].textContent = 'Not linked';
    const saved = account?.preferences || {};
    get('profile-name').value = saved.name || account?.identity?.name || '';
    get('profile-primary').value = saved.primary || '';
    get('profile-secondary').value = saved.secondary || '';
    get('profile-third').value = saved.third || '';
    const captain = signedIn && account.player?.captain;
    const panel = get('profile-captain');
    panel.replaceChildren();
    panel.hidden = !captain;
    if (captain) {
      const heading = make('strong', 'Captain Stats');
      heading.setAttribute('role', 'heading');
      heading.setAttribute('aria-level', '3');
      panel.append(heading, make('b', 'Captain MMR · ' + captain.rating.toLocaleString('en-US')));
      if (Number.isSafeInteger(captain.coins)) {
        panel.append(make('b', '🪙 ' + captain.coins.toLocaleString('en-US') + ' PCL Coins'));
      }
      if (captain.games) {
        const delta = captain.rating - 1000;
        const run = captain.streak;
        const streak = run ? Math.abs(run) + (run > 0 ? 'W' : 'L') : '—';
        panel.append(
          make('span', captain.games + ' GP · ' + captain.wins + 'W / ' + captain.losses + 'L · ' + captain.rate + '% WR'),
          make('span', 'Change ' + (delta >= 0 ? '+' : '') + delta + ' · Streak ' + streak)
        );
      } else {
        panel.append(make('span', 'No drafts yet'));
      }
    }
    get('saved-role-summary').textContent = signedIn
      ? (saved.primary ? 'Primary: ' + saved.primary + ' / Secondary: ' + saved.secondary + (account.player ? ' / ' + account.player.rank + ' / ' + account.player.rating + ' MMR' : '') : 'Choose your roles in My profile.')
      : 'Sign in with Discord to save your role preferences.';
    document.querySelectorAll('.role-choice').forEach(button => {
      const role = button.dataset.role;
      button.classList.toggle('is-selected', role === saved.primary);
      button.classList.toggle('is-secondary', role === saved.secondary);
      button.classList.toggle('is-third', role === saved.third);
      const preference = role === saved.primary ? 'Primary' : role === saved.secondary ? 'Secondary' : role === saved.third ? 'Third' : '';
      button.setAttribute('aria-label', role + (preference ? ': ' + preference + ' role' : ': Choose as primary role'));
    });
    document.querySelectorAll('.profile-open').forEach(button => {if (button.closest('nav')) button.textContent = signedIn ? 'My profile' : 'Sign in';});
  }
  async function loadSession() {
    try {
      const response = await fetch('/api/profile', {cache:'no-store', credentials:'same-origin', signal:AbortSignal.timeout(10000)});
      if (!response.ok) throw Error();
      const previous = account;
      account = await response.json();
      if (previous && (previous.authenticated !== account.authenticated || previous.discord_id !== account.discord_id)) {
        resetRecovery(); modData = null; modButton.hidden = true; modLayout.hidden = true;
        league.reset(); league.refresh();
      }
    } catch {
      // A temporary connection failure should not erase a known session.
      return;
    }
    display();
    await refreshStatus();
    if (account?.authenticated && !modData) await modRequest();
    if (!account?.authenticated) {modData = null; modButton.hidden = true; modLayout.hidden = true;}
    routeModerator();
  }
  function load() {
    if (!sessionLoading) sessionLoading = loadSession().finally(()=>{sessionLoading = null;});
    return sessionLoading;
  }
  setInterval(()=>{
    if (!document.hidden && !get('profile-dialog').open) load();
  },15000);
  window.addEventListener('focus',()=>{if (!get('profile-dialog').open) load();});
  window.addEventListener('online',()=>{if (!get('profile-dialog').open) load();});
  document.addEventListener('visibilitychange',()=>{
    if (!document.hidden && !get('profile-dialog').open) load();
  });
  authLink.addEventListener('click', event => {if (!account?.login_available) {event.preventDefault();get('profile-feedback').textContent = 'Discord sign-in needs to be configured on the server.';}});
  async function open(role) {
    await load(); get('profile-feedback').textContent = '';
    if (role && account?.authenticated) get('profile-primary').value = role;
    get('profile-dialog').showModal();
  }
  document.querySelectorAll('.profile-open').forEach(button => button.addEventListener('click', () => open()));
  document.querySelectorAll('.role-choice').forEach(button => button.addEventListener('click', () => open(button.dataset.role)));
  get('profile-close').addEventListener('click', () => get('profile-dialog').close());
  get('profile-form').addEventListener('submit', async event => {
    event.preventDefault();
    const preferences = {name:get('profile-name').value.trim(), primary:get('profile-primary').value, secondary:get('profile-secondary').value, third:get('profile-third').value};
    if (!preferences.name || !preferences.third || new Set([preferences.primary, preferences.secondary, preferences.third]).size !== 3) {get('profile-feedback').textContent = 'Enter a name and choose three different roles.';return;}
    try {
      const response = await fetch('/api/profile', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(preferences)});
      if (!response.ok) throw Error();
      const result = await response.json();
      await load();
      get('profile-feedback').textContent = result.discord_role_synced === false
        ? 'Roles saved, but Discord role assignment failed. Ask staff to check bot permissions.'
        : 'Role preferences saved and synced to Discord.';
      if (result.discord_role_synced !== false) get('profile-dialog').close();
    } catch {get('profile-feedback').textContent = 'Could not save. Please sign in again and retry.';}
  });
  get('profile-reset').addEventListener('click', async () => {
    try {
      const response = await fetch('/auth/logout', {method:'POST'});
      if (!response.ok) throw Error();
      league.reset(); league.refresh();
      await load();get('profile-feedback').textContent = 'Signed out.';
    } catch {get('profile-feedback').textContent = 'Could not sign out. Please retry.';}
  });
  load().then(() => {if (location.hash === '#profile') open();});
})();
