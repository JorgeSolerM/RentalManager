const test=require('node:test'),assert=require('node:assert/strict'),fs=require('fs');
const {chromium}=require('playwright');
test('mobile dashboard and room links retain desktop and remote read-only behavior', {skip:!process.env.RM_LAYOUT_TEST_URL,timeout:180000},async()=>{
 const url=process.env.RM_LAYOUT_TEST_URL;assert.equal(new URL(url).hostname,'127.0.0.1');
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-gpu']});
 try{for(const remote of [false,true])for(const width of [360,390,430,768,1280]){
  const c=await browser.newContext({viewport:{width,height:900},hasTouch:width<1000,isMobile:width<1000});
  if(process.env.RM_LAYOUT_BOOTSTRAP_DIR)await c.route('https://cdn.jsdelivr.net/**',r=>r.fulfill({contentType:r.request().url().endsWith('.js')?'text/javascript':'text/css',body:fs.readFileSync(process.env.RM_LAYOUT_BOOTSTRAP_DIR+'/'+(r.request().url().endsWith('.js')?'bootstrap.bundle.min.js':'bootstrap.min.css'))}));
  if(remote)await c.route('https://admin.example.test/**',async r=>{assert.equal(r.request().method(),'GET');const u=new URL(r.request().url());await r.fulfill({response:await c.request.get(url+u.pathname+u.search,{headers:{...await r.request().allHeaders(),'x-rm-test-remote':'1'},maxRedirects:0,maxRetries:2})});});
  const p=await c.newPage(),errors=[];p.on('pageerror',e=>errors.push(e.message));p.on('console',m=>{if(m.type()==='error')errors.push(m.text())});const base=remote?'https://admin.example.test':url;
  assert.equal((await p.goto(base+'/')).status(),200);
  const k=await p.locator('.dashboard-kpi').evaluateAll(ns=>ns.map(n=>{const r=n.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width}}));
  if(width<=430){assert.equal(k[1].y,k[2].y);assert.ok(k[2].x>k[1].x);assert.ok(k[0].w>k[1].w);assert.ok(await p.locator('.dashboard-booking-link').first().evaluate(n=>n.getBoundingClientRect().height)>=44);}
  if(width===1280)assert.equal(k[0].y,k[1].y);
  assert.equal((await p.goto(base+'/rooms/1')).status(),200);
  if(width<=768){await p.locator('.rm-menu-button').tap();await p.locator('#rmNavigation.show').waitFor();await p.locator('#rmNavigation [data-bs-dismiss=offcanvas]').tap();await p.locator('#rmNavigation.show').waitFor({state:'hidden'});for(const a of await p.locator('#reservas a').all())assert.ok(await a.evaluate(n=>n.getBoundingClientRect().height)>=44);}
  if(remote){assert.equal(await p.locator('#reservas [aria-label^="Editar"]').count(),0);assert.equal(await p.locator('form[method="post"]').count(),0);await p.locator('#reservas .booking-link').first().click();await p.locator('#rmBookingReader.show').waitFor();await p.locator('#rmBookingReaderBody a[href^="tel:"]').waitFor();assert.equal(await p.locator('#rmBookingReaderBody button').count(),0);assert.ok(await p.locator('#rmBookingReaderBody a[href^="https://wa.me/"]').count());await p.locator('#rmBookingReader .modal-footer button').click();}
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);assert.deepEqual(errors,[]);
  await p.goto(base+'/gantt/');await p.locator('.gantt-room-link').nth(1).waitFor();
  if(width<=768)assert.equal(await p.locator('.gantt-room-link').nth(1).evaluate(n=>{const r=document.createRange();r.setStart(n.firstChild,0);r.setEnd(n.firstChild,'Habitación'.length);return r.getClientRects().length;}),1,'Room name must not split inside Habitación');
  await p.goto(base+'/persons');if(width<=768){for(const a of await p.locator('.rm-person-table a').all())assert.ok(await a.evaluate(n=>n.getBoundingClientRect().height)>=44);}
  await p.goto(base+'/rooms/property/1');if(width<=768)assert.ok(await p.locator('.rm-room-table .rm-object-link').first().evaluate(n=>n.getBoundingClientRect().height)>=44);
  await c.close();
 }}finally{await browser.close();}
});
