const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
class Element {
  constructor(tag) {this.tag = tag; this.dataset = {}; this.children = []; this.style = {setProperty(){}}; this.classList = {toggle(){return false},add(){},remove(){}}; this.value = ''; this.hidden = false;}
  set textContent(value) {this.text = String(value); this.children = [];}
  get textContent() {return (this.text || '') + this.children.map(x => x.textContent).join(' ');}
  append(...items) {this.children.push(...items);}
  replaceChildren(...items) {this.text = ''; this.children = items;}
  addEventListener() {}
  setAttribute() {}
  querySelector() {return new Element('source');}
  querySelectorAll() {return [];}
  pause() {}
}
const ids = new Map();
const document = {
  getElementById(id) {if (!ids.has(id)) ids.set(id, new Element('div')); return ids.get(id);},
  createElement(tag) {return new Element(tag);},
  querySelectorAll() {return [];},
  querySelector() {return new Element('h3');},
  addEventListener() {},
  documentElement: {style: {setProperty(){}}, scrollHeight: 1000},
  hidden: false
};
const location = {hash:'#home', pathname:'/'};
const context = vm.createContext({document, location, window: {
  addEventListener(){}, scrollTo(){}, matchMedia(){return {matches:true}}
}, fetch: async () => ({ok:false}), AbortSignal, setInterval(){}, console, innerHeight:800, scrollY:0});
vm.runInContext(fs.readFileSync('website/static/season.js','utf8'), context);
vm.runInContext(fs.readFileSync('website/static/league.js','utf8'), context);
vm.runInContext(fs.readFileSync('website/static/app.js','utf8'), context);
const run = code => vm.runInContext(code, context);
run('renderVoice({channels:[{name:"General", members:[{name:"Alice",avatar_url:null}]}],queue:{state:"Queue open",capacity:10,players:[{name:"Alice",rank:"Gold IV"}],waitlist:[{name:"Bob",rank:"Silver I"}]}})');
assert.match(ids.get('voice-channels').textContent, /Alice/);
assert.match(ids.get('queue-display').textContent, /Gold IV/);
assert.match(ids.get('queue-display').textContent, /Bob/);
assert.match(ids.get('queue-display').textContent, /9 spots open/);
run('renderVoice({channels:[],queue:{state:"Ready check",capacity:10,players:[],waitlist:[]}})');
assert.equal(ids.get('queue-state').textContent, 'Ready check');
const row = {name:'Alice',rank:'Gold IV',rating:1200,role:'Overall',wins:2,losses:1,games:3,
  season_key:'a'.repeat(32),preferred_roles:['Top','Mid','Jungle'],opgg_url:'https://op.gg/lol/summoners/na/Example-NA1',solo_rank:'Diamond III'};
const season = run('season');
const games = [false,true,true,false,false,true,true,true,true,true,true].map(won=>({won}));
assert.equal(season.series(games,'rate').at(-1),80);
assert.equal(season.series(games,'net').at(-1),5);
assert.equal(season.breakdown(games).best,6);
assert.equal(season.breakdown(games).worst,2);
assert.equal(season.breakdown([]).run,0);
const board = run('league');
const payload = {stats_hidden:false, role:'Overall',leaderboard:[row]};
assert.equal(board.records({...payload,stats_hidden:true},'Overall'),null);
assert.equal(board.records({...payload,stats_hidden:undefined},'Overall'),null);
assert.equal(board.records(payload,'Mid'),null);
assert.equal(board.records({...payload,leaderboard:[{...row,games:7}]},'Overall').length,0);
assert.equal(board.link('javascript:bad','profile'),null);
assert.equal(board.link('https://op.gg.evil.example/lol/summoners/na/x','opgg'),null);
assert.equal(board.link('https://op.gg/lol/summoners/na/Name-NA1','opgg'),'https://op.gg/lol/summoners/na/Name-NA1');
assert.equal(board.link('/players/'+'a'.repeat(32),'profile'),'/players/'+'a'.repeat(32));
assert.equal(run('roleName("ADC")'),'Bot');
const tie = {...row,season_key:'b'.repeat(32),name:'Bob',games:6,wins:4,losses:2};
assert.equal(board.sortBoard([row,tie],'rate')[0].name,'Bob');
assert.equal(board.sortBoard([tie,{...row,wins:3,losses:0}],'rate')[0].name,'Alice');
const complete = () => new Promise(resolve => setImmediate(resolve));
async function testBoard() {
  const reply = data => ({ok:true, json:async () => data});
  const html = fs.readFileSync('website/index.html','utf8');
  const options = html.split('<select id="qualify">')[1].split('</select>')[0];
  const defaults = [...options.matchAll(/<option value="(\d+)" selected>/g)];
  assert.deepEqual(defaults.map(match => match[1]), ['1']);
  ids.get('qualify').value = defaults[0][1];
  context.fetch = async () => reply({...payload,stats_hidden:true});
  run('location.hash="#leaderboard";route()');
  await complete();
  assert.equal(ids.get('board-content').hidden,true);
  assert.equal(ids.get('rows').children.length,0);
  const captain = new Element('button'), overall = new Element('button');
  captain.dataset.lane='Captains'; overall.dataset.lane='Overall';
  ids.get('lanes').querySelectorAll=()=>[captain,overall];
  board.init();
  ids.get('qualify').value='5';
  const captainRow={...row,rank:'Captain',rating:1030,wins:1,losses:0,games:1};
  context.fetch=async()=>reply({stats_hidden:false,role:'Captains',leaderboard:[captainRow]});
  captain.onclick();
  await complete();
  assert.equal(ids.get('qualify').value,'1');
  assert.equal(ids.get('rating-heading').textContent,'Captain MMR');
  assert.equal(ids.get('plot-dist').hidden,true);
  assert.match(ids.get('rows').textContent,/Alice/);
  assert.match(ids.get('rows').textContent,/\+30/);
  overall.onclick();
  await complete();
  assert.equal(ids.get('qualify').value,'5');
  assert.equal(ids.get('captain-note').hidden,true);
  ids.get('qualify').value='1';
  context.fetch = async () => reply({...payload,leaderboard:[tie,row]});
  await board.refresh();
  assert.equal(ids.get('board-content').hidden,false);
  assert.match(ids.get('rows').textContent,/Alice/);
  assert.match(ids.get('rows').textContent,/66.7%/);
  const cells = ids.get('rows').children[1].children;
  assert.equal(cells[1].children[0].children[0].src,'/static/rank-gold.png');
  const pair = cells[2].children[0].children;
  assert.equal(pair[0].alt,'Top');
  assert.equal(pair[1].textContent,'/');
  assert.equal(pair[2].alt,'Mid');
  assert.equal(pair[4].alt,'Jungle');
  assert.equal(cells[1].children[0].children[1].href,'#season/current/'+row.season_key);
  assert.equal(cells[5].children[0].textContent,'Diamond III');
  assert.equal(cells[5].children[0].href,row.opgg_url);
  assert.equal(cells[5].children[0].rel,'noopener noreferrer');
  assert.match(ids.get('duel').textContent,/Bob/);
  ids.get('search').value='bob';
  ids.get('search').oninput();
  assert.equal(ids.get('rows').children.length,1);
  ids.get('qualify').value='10';ids.get('qualify').onchange();
  assert.equal(ids.get('rows').children.length,0);
  assert.equal(ids.get('insights').hidden,true);
  ids.get('qualify').value='1';ids.get('qualify').onchange();
  let late;
  context.fetch = () => new Promise(resolve => { late = resolve; });
  const oldRequest = board.refresh();
  context.fetch = async url => {
    assert.match(url, /season=1/);
    return reply({...payload,season:'1',leaderboard:[{...row,name:'Archive'}]});
  };
  ids.get('season-one').onclick();
  await complete();
  late(reply(payload));
  await oldRequest;
  assert.equal(captain.hidden,true);
  assert.match(ids.get('rows').textContent,/Archive/);
  assert.doesNotMatch(ids.get('rows').textContent,/Alice/);
  context.fetch = async () => reply(payload);
  ids.get('season-current').onclick();
  await complete();
  assert.equal(captain.hidden,false);
  assert.match(ids.get('rows').textContent,/Alice/);
  let respond;
  context.fetch=()=>new Promise(resolve=>{respond=resolve;});
  const pending=board.refresh();
  board.reset();
  respond(reply(payload)); await pending;
  for (const id of ['rows','board-summary','plot','duel']) assert.equal(ids.get(id).children.length,0);
  context.fetch = async () => ({ok:false,status:401});
  await board.refresh();
  assert.equal(ids.get('board-login').hidden,false);
  context.fetch = async () => reply({stats_hidden:true,matches:[{winner:'blue'}]});
  run('location.hash="#matches";route()');await complete();
  assert.equal(ids.get('standings-page').hidden,true);
  assert.equal(ids.get('history-page').hidden,false);
  assert.match(ids.get('matches').textContent,/coming soon/);
  run('location.hash="#updates";route()');
  assert.equal(ids.get('updates-page').hidden,false);
  run('location.hash="#moderator";route()');
  assert.equal(ids.get('updates-page').hidden,true);
  assert.equal(ids.get('moderator-page').hidden,false);
  console.log('Frontend queue, voice, board sorting, privacy, pending responses and routing passed.');
}
testBoard().catch(error=>{console.error(error);process.exitCode=1;});
