const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');

test('Twitch sharing is private until saved and a late response cannot survive sign-out', async () => {
  class Element {
    constructor(tag) { this.tag = tag; this.children = []; }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    setAttribute() {}
    addEventListener(event, fn) { this[event] = fn; }
    querySelectorAll(tags) {
      return this.children.flatMap(child => child instanceof Element
        ? [...(tags.split(',').includes(child.tag) ? [child] : []), ...child.querySelectorAll(tags)] : []);
    }
  }
  const root = new Element('section');
  const dialog = {open: false};
  const reset = {disabled: true};
  const nodes = {'pcl-live-link': root, 'profile-dialog': dialog, 'profile-reset': reset};
  const calls = [];
  let sync, resolve, refreshes = 0;
  const fetch = (url, options) => {
    calls.push({url, options});
    return new Promise(done => { resolve = data => done({ok: true, json: async () => data}); });
  };
  const flush = () => new Promise(done => setImmediate(done));
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../website/static/live-link.js'), 'utf8'), {
    URL, AbortSignal, fetch, location: {href: 'https://example.test/#profile'},
    window: {pclLive: {sharingChanged() { refreshes++; }}},
    document: {getElementById: id => nodes[id], createElement: tag => new Element(tag)},
    MutationObserver: class { constructor(fn) { sync = fn; } observe() {} }
  });
  dialog.open = true;
  sync();
  assert.equal(calls.length, 0);
  reset.disabled = false;
  sync();
  assert.equal(calls[0].url, '/api/live/me');
  const profile = {verified: true, linked: true, login: 'player', website: false, discord: false};
  resolve(profile);
  await flush();
  assert.deepEqual(root.querySelectorAll('input').map(box => box.checked), [false, false]);
  root.querySelectorAll('input')[0].checked = true;
  assert.equal(calls.length, 1);
  root.querySelectorAll('button').find(b => b.textContent === 'Save sharing').click();
  assert.equal(calls[1].url, '/api/live/preferences');
  assert.deepEqual(JSON.parse(calls[1].options.body), {website: true, discord: false});
  resolve({...profile, website: true, match: {number: 7, id: 'seat'}});
  await flush();
  assert.equal(refreshes, 1);
  root.querySelectorAll('button').find(b => b.textContent.includes('#7')).click();
  assert.equal(calls[2].url, '/api/live/match');
  assert.deepEqual(JSON.parse(calls[2].options.body), {match_id: 'seat'});
  reset.disabled = true;
  sync();
  resolve(profile);
  await flush();
  assert.equal(refreshes, 2);
  assert.equal(root.hidden, true);
  assert.equal(root.children.length, 0);
});
