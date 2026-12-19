// Run from repository root with Node 18+. No browser, credentials or network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.clientWidth = 790;
    this.textContent = '';
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  before(el) { this.stage = el; el.parent = this; }
  remove() { if (this.parent) this.parent.stage = null; }
  setAttribute(k,v) { this[k] = v; }
  focus() {}
  scrollIntoView() {}
}
const html = fs.readFileSync('website/index.html','utf8');
const ids = new Map([...html.matchAll(/ id="([^"]+)"/g)].map(m => [m[1],new Element('div')]));
const get = id => ids.get(id);
const document = {getElementById:get,createElement:tag=>new Element(tag),addEventListener(){}};
const window = {addEventListener(){}};
const id = 'a'.repeat(20);
const location = {hostname:'example.test',protocol:'https:',search:'?match='+id};
const match = {mode:'open',number:42,id,role:'Top',side:'blue'};
const row = {login:'alpha',display_name:'Alpha',game_name:'League of Legends',viewer_count:9,
  title:'<b>Text only</b>',thumbnail_url:'https://static-cdn.jtvnw.net/live/{width}x{height}.jpg',match};
let body = {enabled:true,streams:[
  {...row,login:'elsewhere',game_name:'Chess',match:null},
  {...row,login:'bravo',match:{...match,id:'b'.repeat(20),number:41}},
  row,{...row,login:'charlie',match:{...match,side:'red'},thumbnail_url:'https://unsafe.test/tracker'},
  {...row,login:'../invalid'}
]};
let refresh;
const fetch = async (url,options) => {
  assert.equal(url,'/api/live');
  assert.equal(options.credentials,'omit');
  return {ok:!!body,json:async()=>body};
};
const context = {document,window,location,fetch,AbortSignal,URLSearchParams,setInterval:fn=>{refresh=fn;}};
vm.runInNewContext(fs.readFileSync('website/static/live.js','utf8'), context);
const tick = () => new Promise(resolve=>setImmediate(resolve));
const home = get('live-home-list');
const directory = get('live-directory');
function click(link) {
  let intercepted = false;
  link.onclick({preventDefault(){intercepted=true;}});
  return intercepted;
}
(async () => {
  window.pclLive.navigate('home');
  await tick();
  assert.equal(get('pcl-live-count').textContent,'4');
  assert.equal(home.children[0].children.length,3);
  assert(!home.children[0].children.some(a=>a.href.includes('elsewhere')));
  assert.equal(home.stage,undefined);
  assert(click(home.children[0].children[0]));
  assert.equal(home.stage.children[1].tag,'iframe');
  window.pclLive.navigate('live');
  await tick();
  assert.equal(home.stage,null);
  assert.match(directory.children[0].textContent,/Match #42 .* 2 POVs/);
  const [alpha,charlie] = directory.children[1].children;
  assert.equal(alpha.children[3].textContent,'Blue Top · Match #42');
  assert.equal(alpha.children[2].textContent,row.title);
  assert.match(alpha.children[0].children[0].src,/640x360/);
  assert(!charlie.children[0].children.some(e=>e.tag==='img'));
  directory.clientWidth = 390;
  assert(!click(alpha));
  assert.equal(alpha.href,'https://www.twitch.tv/alpha');
  directory.clientWidth = 400;
  assert(click(alpha));
  const frame = directory.stage.children[1];
  assert.equal(frame.src,'https://player.twitch.tv/?parent=example.test&channel=alpha&autoplay=false');
  await refresh();
  assert.equal(directory.stage.children[1],frame);
  const links = directory.stage.children[2].children;
  assert.equal(links.length,2);
  assert(click(links[1]));
  assert.match(directory.stage.children[1].src,/channel=charlie/);
  // A slow request from before an opt-out cannot restore a removed channel.
  let finish;
  const previous = body;
  context.fetch = () => new Promise(done => {finish = done;});
  const inFlight = refresh();
  context.fetch = fetch;
  body = {enabled:true,streams:[row]};
  await window.pclLive.sharingChanged();
  assert.equal(directory.stage,null);
  assert.equal(get('pcl-live-count').textContent,'1');
  finish({ok:true,json:async()=>previous});
  await inFlight;
  assert.equal(get('pcl-live-count').textContent,'1');
  assert.equal(directory.children[1].children[0].href,'https://www.twitch.tv/alpha');
  const community = {...row, match:null, active_game:{number:42,role:'Mid'}};
  body = {enabled:true,streams:[community]};
  await refresh();
  assert.equal(directory.children[0].textContent,'Community streams');
  assert.equal(directory.children[1].children[0].children[3].textContent,'Mid · Match #42');
  window.pclLive.navigate('home');
  await tick();
  const label = () => home.children[0].children[0].children[3].textContent;
  assert.equal(label(),'Mid · Match #42');
  community.active_game = {number:43,role:null};
  await refresh();
  assert.equal(label(),'Match #43');
  delete community.active_game;
  await refresh();
  assert.equal(label(),'League of Legends');
  window.pclLive.navigate('live');
  await tick();
  body = {enabled:true,streams:[]};
  await refresh();
  assert.equal(directory.stage,null);
  assert.equal(get('pcl-live-count').hidden,true);
  assert.match(get('live-status').textContent,/Nobody/);
  body = null;
  await refresh();
  assert.match(get('live-status').textContent,/unavailable/);
  body = {enabled:false,streams:[row]};
  window.pclLive.navigate('home');
  await tick();
  assert.equal(get('live-home').hidden,true);
  assert.equal(get('live-link').hidden,true);
  assert.equal(home.children.length,0);
  console.log('PCL Live website checks passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
