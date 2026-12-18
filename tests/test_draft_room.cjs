// Offline browser integration. Supply Playwright and optionally a Chromium executable.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const roles=['Top','Jungle','Mid','ADC','Support'];
async function run(browser,width,side) {
  const page=await browser.newPage({viewport:{width,height:1040},hasTouch:width<600});
  const errors=[],posts=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(4000);
  const players=Array.from({length:10},(_,id)=>({
    name:'Player '+id,prefs:['Top','Mid','Fill'],allowed:roles,rank:'diamond',
    rating:1800+id,ratings:Object.fromEntries(roles.map(r=>[r,2000-id])),
    record:{Top:[2,3],Overall:[5,5]},solo:'Diamond II',opgg:'https://op.gg/lol/summoners/na/P-NA1'
  }));
  const state={room:'test',revision:1,game:42,side,turn:0,order:[side,1-side,1-side,side,side,1-side,1-side,side],
    discord:'https://discord.com/channels/1/2/3',teams:[[0],[1]],players,remaining:[2,3,4,5,6,7,8,9],
    assignments:[{},{}],confirmed:[false,false],moves:{2:[[side,2],[1-side,3]]},fixed:[]};
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url());
    assert.equal(url.host,'fixture.test');
    if (url.pathname==='/api/draft') {
      if (req.method()==='GET') return route.fulfill({json:state});
      const body=req.postDataJSON();
      posts.push(body);
      state.revision++;
      if(body.action==='pick'){
        state.teams[side]=[side,2,4,6,8];
        state.teams[1-side]=[1-side,3,5,7,9];
        const roster=[
          ['cole',['Mid','Top','Support']],
          ['TestSupport',['Support','Jungle','Top']],
          ['TestADC',['ADC','Support','Top']],
          ['TestTop',['Top','Mid','Jungle']],
          ['TestFill4',['Fill','Top','Jungle']]
        ];
        state.teams[side].forEach((id,i)=>{
          const [name,prefs]=roster[i];
          Object.assign(players[id],{name,prefs,allowed:i===4?roles:prefs,
            solo:['Diamond IV','Platinum II','Emerald III','Gold II','Unranked'][i],
            ratings:{Top:1750,Jungle:1835,Mid:2108,ADC:1960,Support:1620}});
          if(width===810 && i===1) Object.assign(players[id],{solo:null,opgg:null,ratings:{Support:null}});
          if(width===810 && i===2) Object.assign(players[id],{solo:null,ratings:{ADC:0}});
          if(width===320 && i===3) players[id].name='LongSummonerNameForSmallScreens';
        });
        state.turn=8;state.remaining=[];state.moves={};
      } else if(body.action==='lineup') state.assignments[side]=body.lineup;
      return route.fulfill({json:{done:body.action==='confirm'}});
    }
    const file=url.pathname==='/draft'?'website/draft.html':'website'+url.pathname;
    if (!fs.existsSync(file)) return route.abort();
    return route.fulfill({path:file});
  });
  await page.goto('https://fixture.test/draft');
  const tap=l=>width<600?l.tap():l.click();
  const slot=i=>page.locator('.slot').nth(i);
  const names=page.locator('.table .name');
  await names.first().waitFor();
  assert.equal(await names.count(),8);
  assert.equal(await names.first().innerText(),'Player 9');
  const pin=page.getByTitle('Plan Player '+side+' for Mid');
  await tap(pin);
  for (let i=0;i<5;i++) {
    await tap(slot(i));
    assert.equal(await page.locator('.pool h2').innerText(),roles[i]+' comparison');
    assert.equal(await names.first().innerText(),'Player 2');
    await tap(slot(i));
    assert.equal(await names.first().innerText(),'Player 9');
  }
  await tap(slot(0));await tap(slot(4));await tap(page.locator('.all-players'));
  assert.equal(await pin.getAttribute('aria-pressed'),'true');
  await tap(page.getByText('Hide plan'));
  assert.equal(await page.locator('.pin').count(),0);
  await tap(page.getByText('Show private plan'));
  await tap(names.last());
  assert.equal(posts.length,0);
  assert.match(await page.locator('.detail').innerText(),/automatically gets Player 3/);
  assert.equal(await page.evaluate(()=>document.body.scrollWidth),width);
  await tap(page.locator('.commit'));
  await page.locator('.seat').first().waitFor();
  assert.deepEqual(posts[0],{room:'test',revision:1,action:'pick',player:2});
  const row=i=>page.locator('.seat').nth(i);
  const choice=(i,r)=>row(i).locator('button').filter({has:page.locator('img[alt="'+r+'"]')});
  for(let i=0;i<5;i++) assert.deepEqual(await row(i).locator('img').evaluateAll(xs=>xs.map(x=>x.alt)),players[state.teams[side][i]].allowed);
  const save=page.getByText('Save roles to Discord');
  const elo=i=>row(i).locator('.lane-elo');
  assert.equal(await elo(0).count(),0);
  assert.equal(await row(0).locator('a').innerText(),'Diamond IV');
  assert.equal(await row(0).locator('a').getAttribute('href'),players[side].opgg);
  await tap(page.getByText('Use my private plan'));
  assert.equal(await elo(0).innerText(),'2,108 Elo');
  assert.equal(await choice(0,'Mid').getAttribute('aria-pressed'),'true');
  await tap(choice(0,'Top'));
  assert.equal(await elo(0).innerText(),'1,750 Elo');
  assert.equal(await choice(3,'Top').isDisabled(),true);
  await tap(choice(0,'Top'));
  assert.equal(await elo(0).count(),0);
  assert.equal(await choice(3,'Top').isDisabled(),false);
  // The ADC needs Support when Jungle, Top and ADC are taken.
  await tap(choice(4,'Support'));
  await tap(choice(1,'Top'));
  assert.equal(await choice(3,'Jungle').isDisabled(),false);
  assert.equal(await choice(4,'ADC').isDisabled(),false);
  await tap(choice(1,'Top'));
  await tap(choice(4,'Support'));
  await tap(choice(1,'Jungle'));
  await tap(choice(3,'Top'));
  assert.equal(await choice(4,'ADC').isDisabled(),false);
  await tap(choice(4,'ADC'));
  assert.equal(await choice(0,'Support').isDisabled(),true);
  await tap(choice(4,'ADC'));
  await tap(choice(3,'Top'));
  await tap(choice(1,'Jungle'));
  const picks=['Mid','Support','ADC','Top','Jungle'];
  for(let i=0;i<5;i++){
    assert.equal(await save.isDisabled(),true);
    await tap(choice(i,picks[i]));
  }
  assert.equal(await page.evaluate(()=>document.body.scrollWidth),width);
  assert.equal(await elo(4).innerText(),'1,835 Elo');
  if(width===810){
    assert.equal(await elo(1).innerText(),'Elo unavailable');
    assert.equal(await row(1).locator('a').count(),0);
    assert.equal(await elo(2).innerText(),'0 Elo');
    assert.equal(await row(2).locator('a').innerText(),'View OP.GG');
  }
  assert.equal(posts.length,1);
  assert.equal(await page.locator('.commit').isDisabled(),true);
  await tap(page.getByText('Save roles to Discord'));
  await page.waitForFunction(()=>!document.querySelector('.commit').disabled);
  assert.deepEqual(posts[1].lineup,{Top:6,Jungle:8,Mid:side,ADC:4,Support:2});
  await tap(page.locator('.commit'));
  await page.getByText(/Both teams confirmed/).waitFor();
  assert.deepEqual(posts.map(p=>p.action),['pick','lineup','confirm']);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log(width,'passed');
}
(async()=>{
 const b=await chromium.launch({executablePath:process.argv[2]});
 try {await run(b,1360,0);await run(b,390,1);await run(b,810,0);await run(b,320,1)} finally {await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
