// Real browser against a disposable synthetic server only. Never production.
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require('playwright');
test('remote PWA manifest, installation offer, privacy, lifecycle and Access redirects', {skip:!process.env.RM_PWA_TEST_URL,timeout:240000},async()=>{
 const server=process.env.RM_PWA_TEST_URL;assert.equal(new URL(server).hostname,'127.0.0.1');
 const authUrl=process.env.RM_PWA_AUTH_TEST_URL || 'https://127.0.0.1:18993/login';assert.equal(new URL(authUrl).hostname,'127.0.0.1');
 const out=process.env.RM_PWA_EVIDENCE_DIR;fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-gpu']});
 const results=[];
 try{
 for(const width of [360,390,430,768,1280]){
  const c=await browser.newContext({viewport:{width,height:900},hasTouch:width<1000,ignoreHTTPSErrors:true});
  if(process.env.RM_LAYOUT_BOOTSTRAP_DIR)await c.route('https://cdn.jsdelivr.net/**',r=>r.fulfill({contentType:r.request().url().endsWith('.js')?'text/javascript':'text/css',body:fs.readFileSync(process.env.RM_LAYOUT_BOOTSTRAP_DIR+'/'+(r.request().url().endsWith('.js')?'bootstrap.bundle.min.js':'bootstrap.min.css'))}));
  let allowed=true,manifestCookie=false;
  await c.addCookies([{name:'synthetic_access',value:'fixture-only',domain:'admin.example.test',path:'/',secure:true,httpOnly:true,sameSite:'Lax'}]);
  await c.route('https://admin.example.test/**',async r=>{
   const u=new URL(r.request().url()),headers=await r.request().allHeaders();
   if(u.pathname.endsWith('.webmanifest'))manifestCookie=!!headers.cookie?.includes('synthetic_access=');
   if(!allowed)return r.fulfill({status:302,headers:{location:authUrl,'cache-control':'no-store'},body:''});
   const response=await c.request.fetch(server+u.pathname+u.search,{method:r.request().method(),headers:{...headers,'x-rm-test-remote':'1'},data:r.request().postDataBuffer()||undefined,maxRedirects:0,maxRetries:2});
   await r.fulfill({response});
  });
  const p=await c.newPage(),errors=[];p.on('pageerror',e=>errors.push(e.message));p.on('console',m=>{if(m.type()==='error'&&m.text().includes('Content Security Policy'))errors.push(m.text())});
  const res=await p.goto('https://admin.example.test/gantt/');assert.equal(res.status(),200);assert.match(res.headers()['cache-control'],/no-store/);
  await p.locator('.gantt-room-link').nth(1).waitFor();
  assert.equal(await p.locator('link[rel=manifest]').getAttribute('crossorigin'),'use-credentials');
  const cdp=await c.newCDPSession(p);await cdp.send('Page.enable');
  const manifest=await cdp.send('Page.getAppManifest');assert.equal(manifest.errors.length,0);const data=JSON.parse(manifest.data);
  assert.equal(data.start_url,'/gantt/');assert.equal(data.scope,'/');assert.equal(data.orientation,'any');assert.equal(data.display,'standalone');assert.equal(data.lang,'es');assert.equal(data.name,'RentalManager');
  assert.equal(manifestCookie,true,'Manifest fetch includes authentication cookie');
  for(const icon of data.icons){const size=Number(icon.sizes.split('x')[0]);const dims=await p.evaluate(src=>new Promise((resolve,reject)=>{const i=new Image();i.onload=()=>resolve([i.naturalWidth,i.naturalHeight]);i.onerror=reject;i.src=src}),new URL(icon.src,manifest.url).href);assert.deepEqual(dims,[size,size]);}
  const installability=await cdp.send('Page.getInstallabilityErrors');results.push({width,installability,manifestCredentialed:manifestCookie});
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
  assert.equal(await p.locator('form[method=post]').count(),0);
  await p.screenshot({path:out+'/gantt-'+width+'.png'});
  if(width===390){
   // Synthetic event tests our optional UI, not an actual Android installation.
   await p.evaluate(()=>{window.promptCount=0;const e=new Event('beforeinstallprompt',{cancelable:true});e.prompt=async()=>{window.promptCount++};e.userChoice=Promise.resolve({outcome:'dismissed'});window.dispatchEvent(e)});
   await p.locator('.rm-menu-button').click();await p.locator('#rmNavigation.show').waitFor();await p.screenshot({path:out+'/install-offer.png'});
   await p.locator('#rmInstallApp').click();assert.equal(await p.evaluate(()=>window.promptCount),1);assert.equal(await p.locator('#rmInstallApp').isVisible(),false);
   await p.evaluate(()=>window.dispatchEvent(new Event('beforeinstallprompt',{cancelable:true})));assert.equal(await p.locator('#rmInstallApp').isVisible(),false);
   await p.locator('#rmNavigation [data-bs-dismiss]').click();
   const storage=await p.evaluate(async()=>({cache:await caches.keys(),idb:await indexedDB.databases(),local:Object.keys(localStorage),session:Object.keys(sessionStorage),workers:(await navigator.serviceWorker.getRegistrations()).length}));
   assert.deepEqual(storage,{cache:[],idb:[],local:[],session:[],workers:0});results.push({storage});
   await c.setOffline(true);await p.locator('.rm-pwa-message').waitFor();assert.equal(await p.locator('.gantt-room-link').count(),0);assert.equal(await p.getByText('Ana Ejemplo').count(),0);await p.screenshot({path:out+'/offline.png'});
   allowed=false;await c.setOffline(false);await p.waitForURL(authUrl);assert.equal(await p.locator('.gantt-room-link').count(),0);
   allowed=true;await p.goto('https://admin.example.test/gantt/');await p.locator('.gantt-room-link').nth(1).waitFor();
   let assetVersion=1;
   await c.route('https://admin.example.test/static/pwa/admin-pwa.js?v=1',async r=>{
    const response=await c.request.get(server+'/static/pwa/admin-pwa.js?v=1',{headers:{'x-rm-test-remote':'1'}});
    await r.fulfill({response,body:(await response.text())+';window.syntheticPwaVersion='+assetVersion+';'});
   });
   await p.reload();assert.equal(await p.evaluate(()=>window.syntheticPwaVersion),1);
   assetVersion=2;await p.reload();assert.equal(await p.evaluate(()=>window.syntheticPwaVersion),2);
   results.push({updatedAssetFetchedWithoutWorker:true});
   // Standalone lifecycle branch, explicitly emulated (not OS installation).
   await p.evaluate(()=>{const original=matchMedia;window.matchMedia=q=>q==='(display-mode: standalone)'?{matches:true}:original(q);Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'))});
   await p.locator('.rm-pwa-message').waitFor();allowed=false;
   await p.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});document.dispatchEvent(new Event('visibilitychange'))});await p.waitForURL(authUrl);
  }
  assert.deepEqual(errors,[]);await c.close();
 }
 // Local desktop must remain unchanged, without PWA installation/lifecycle code.
 const c=await browser.newContext();const p=await c.newPage();await p.goto(server+'/gantt/');assert.equal(await p.locator('link[rel=manifest]').count(),0);assert.equal(await p.locator('#rmInstallApp').count(),0);await c.close();
 fs.writeFileSync(out+'/results.json',JSON.stringify(results,null,2));
 }finally{await browser.close()}
});
