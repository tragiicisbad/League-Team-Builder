(() => {
  const root = document.getElementById('pcl-live-link');
  const dialog = document.getElementById('profile-dialog');
  const reset = document.getElementById('profile-reset');
  if (!root || !dialog || !reset) return;

  let generation = 0;
  let visible = false;
  const results = {
    linked: 'Account connected. Choose where to share your stream below.',
    conflict: 'Account already linked. Unlink the previous account first.',
    cancelled: 'Twitch linking cancelled.',
    expired: 'Link expired. Try connecting again.',
    failed: 'Twitch could not confirm your account. Please retry.'
  };
  const url = new URL(location.href);
  const outcome = url.searchParams.get('twitch');
  let notice = Object.hasOwn(results, outcome) ? results[outcome] : '';
  if (notice) {
    url.searchParams.delete('twitch');
    history.replaceState(history.state, '', url);
  }
  const el = (tag, text) => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  function button(text, action, primary = false) {
    const node = el('button', text);
    node.type = 'button';
    node.className = primary ? 'button live-connect' : 'button button--ghost';
    node.addEventListener('click', action);
    return node;
  }
  function render(data, message) {
    root.hidden = false;
    root.replaceChildren(el('h3', data.linked ? 'Twitch · ' + data.login : 'PCL Live'));
    const status = el('p', message);
    status.setAttribute('role', 'status');
    root.append(status);
    if (!data.linked) {
      root.append(el('p', data.verified
        ? 'Connect Twitch privately. Sharing stays off until you enable it.'
        : 'Get Verified in Discord to connect Twitch.'));
      if (data.verified) root.append(button('Connect Twitch', () => request('link', {}), true));
      return;
    }
    const actions = el('div', '');
    actions.className = 'live-link-actions';
    if (data.verified) {
      const option = (checked, text) => {
        const label = el('label', '');
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.checked = checked;
        label.append(box, text);
        root.append(label);
        return box;
      };
      const site = option(data.website, 'Show my live stream on the PCL website, including my role and match number during PCL games');
      const discord = option(data.discord, 'Show my live role and voice channel notices in Discord');
      actions.append(button('Save sharing', () => request('preferences', {
        website: site.checked, discord: discord.checked
      }), true));
      if (data.match) {
        const name = data.match.number != null ? 'match #' + data.match.number : 'this match';
        root.append(el('p', 'Confirm only if you’re broadcasting this match. This adds your stream to the match group and shows your team. Leaving the group keeps your role and match number on your card.'));
        root.append(button((data.confirmed ? 'Leave stream group for ' : 'Confirm I’m streaming ') + name,
          () => request('match', {match_id: data.confirmed ? null : data.match.id})));
      }
    } else {
      root.append(el('p', 'Verified membership is required for promotion.'));
      actions.append(button('Disable sharing', () => request('preferences', {website: false, discord: false})));
    }
    actions.append(button('Unlink Twitch', () => {
      if (window.confirm('Unlink Twitch and stop sharing on PCL?')) request('unlink', {});
    }));
    root.append(actions);
  }

  async function request(path, body) {
    const id = ++generation;
    root.querySelectorAll('button,input').forEach(node => { node.disabled = true; });
    try {
      const options = {credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(12000)};
      if (body) Object.assign(options, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
      });
      const response = await fetch('/api/live/' + path, options);
      if (response.ok && body && path !== 'link') {
        window.pclLive?.sharingChanged?.();
      }
      if (id !== generation) return;
      if (response.status === 401 || response.status === 404) {
        root.hidden = true;
        root.replaceChildren();
        return;
      }
      if (!response.ok) throw Error();
      const data = await response.json();
      if (id !== generation) return;
      if (path === 'link') {
        const target = new URL(data.url);
        if (target.origin !== 'https://id.twitch.tv' || target.pathname !== '/oauth2/authorize') throw Error();
        location.assign(target.href);
        return;
      }
      render(data, body ? (path === 'unlink' ? 'Twitch unlinked.' : 'Sharing updated.') : notice);
      if (notice) root.scrollIntoView({block: 'nearest'});
      notice = '';
    } catch {
      if (id !== generation) return;
      root.hidden = false;
      root.replaceChildren(el('p', 'Could not refresh Twitch sharing. Check your current settings.'),
        button('Reload settings', () => request('me')));
    }
  }
  function sync() {
    const show = dialog.open && !reset.disabled;
    if (show === visible) return;
    visible = show;
    if (show) request('me');
    else {
      generation++;
      root.hidden = true;
      root.replaceChildren();
    }
  }
  const observer = new MutationObserver(sync);
  observer.observe(dialog, {attributes: true, attributeFilter: ['open']});
  observer.observe(reset, {attributes: true, attributeFilter: ['disabled']});
  sync();
})();
