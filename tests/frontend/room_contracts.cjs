/* D3 only: actual forms and downloads, isolated loopback server. */
const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.RM_D3_URL,out=process.env.RM_D3_EVIDENCE;
if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(base||'')||!out)throw Error('Explicit isolated URL and evidence directory required');
(async()=>{
 fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-gpu']});
 const ctx=await browser.newContext({viewport:{width:1280,height:900},acceptDownloads:true});
 const assets=process.env.RM_LAYOUT_BOOTSTRAP_DIR;
 if(assets)await ctx.route('https://cdn.jsdelivr.net/npm/bootstrap@5.3.7/dist/**',r=>r.fulfill({path:path.join(assets,r.request().url().endsWith('.css')?'bootstrap.min.css':'bootstrap.bundle.min.js'),contentType:r.request().url().endsWith('.css')?'text/css':'application/javascript'}));
 const page=await ctx.newPage(),errors=[],violations=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.exposeFunction('captureCsp',d=>violations.push(d));
 await page.addInitScript(()=>document.addEventListener('securitypolicyviolation',e=>window.captureCsp(e.violatedDirective)));
 const visit=async u=>{await page.goto(base+u);await page.waitForLoadState('networkidle');};
 await visit('/rooms/1');
 await page.locator('.booking-link[data-booking-id="1"]').first().click();
 await page.locator('#bookingContractLink').waitFor({state:'visible'});
 await Promise.all([page.waitForURL(/\/room-contracts\/booking\/1$/),page.locator('#bookingContractLink').click()]);
 await page.waitForLoadState('networkidle');
 assert.equal(await page.locator('[name="value.tenant.name"]').inputValue(),'Inquilina Sintética D3');
 assert.equal(await page.locator('[name="value.terms.rent"]').inputValue(),'600.00');
 await page.screenshot({path:path.join(out,'generador-escritorio.png'),fullPage:true});
 const measurements=[];
 for(const width of [360,390,430,768,1280]){
  await page.setViewportSize({width,height:900});
  const m=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));measurements.push(m);assert.ok(m.scroll<=width+1);
  if(width==390)await page.screenshot({path:path.join(out,'generador-movil.png'),fullPage:true});
 }
 await page.locator('[name=monthly_clause]').scrollIntoViewIfNeeded();
 await page.screenshot({path:path.join(out,'clausulas-escritorio.png')});
 await page.setViewportSize({width:390,height:844});
 await page.locator('[name=monthly_clause]').scrollIntoViewIfNeeded();
 await page.screenshot({path:path.join(out,'clausulas-movil.png')});
 await page.setViewportSize({width:1280,height:900});
 const previews=[];
 for(const mode of ['con-empadronamiento','sin-empadronamiento','giro-recibos']){
  await visit('/room-contracts/booking/1');
  await page.locator('[name="value.landlord.name"]').fill('Arrendador Sintético D3');
  await page.locator('[name="value.landlord.email"]').fill('privacidad@example.invalid');
  await page.locator('[name="value.signed.date"]').fill('2027-01-01');
  await page.locator('[name="value.signed.place"]').fill('Ciudad Sintética');
  if(mode==='sin-empadronamiento'){
   await page.locator('[name="include.c06"]').uncheck();await page.locator('[name="value.conditions.registration"]').selectOption('false');
  }
  if(mode==='giro-recibos'){
   await page.locator('[name="monthly_clause"]').selectOption('c09');await page.locator('[name="value.payment.monthly"]').selectOption('direct_debit');
  }
  await page.locator('[name=reviewed]').check();
  await Promise.all([page.waitForURL(/\/room-contracts\/preview\//),page.getByRole('button',{name:'Vista previa y DOCX'}).click()]);
  previews.push(page.url());
  const headings=await page.locator('.contract-preview h2').allTextContents();
  assert.equal(headings.some(x=>x.includes('Empadronamiento')),mode!=='sin-empadronamiento');
  headings.forEach((s,i)=>assert.ok(s.startsWith(`${i+1}. `)));
  await page.screenshot({path:path.join(out,`preview-${mode}.png`),fullPage:true});
  const [download]=await Promise.all([page.waitForEvent('download'),page.getByRole('link',{name:'Descargar DOCX de revisión'}).click()]);
  await download.saveAs(path.join(out,`browser-${mode}.docx`));
 }
 await visit('/room-contracts/booking/1');
 const edit=await page.locator('a[href^="/documents/versions/new?copy="]').first().getAttribute('href');
 await visit(edit);
 const old=await page.locator('[name=body]').inputValue();assert.ok(old.length>20);
 await page.locator('[name=body]').fill(old+'\n\nNOTA SINTÉTICA DE REVISIÓN D3 SIN VALIDEZ CONTRACTUAL.');
 await Promise.all([page.waitForURL(/\/documents\/versions\/\d+$/),page.getByRole('button',{name:'Guardar nueva versión borrador'}).click()]);
 assert.match(await page.locator('.document-workspace').innerText(),/versión 2/);
 assert.equal(await page.getByRole('button',{name:'Aprobar versión sintética'}).count(),0);
 await page.screenshot({path:path.join(out,'biblioteca-nueva-version.png'),fullPage:true});
 await page.setViewportSize({width:390,height:844});await page.goto(previews[0]);await page.waitForLoadState('networkidle');
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
 await page.screenshot({path:path.join(out,'preview-movil.png'),fullPage:true});
 const storage=await page.evaluate(async()=>({local:localStorage.length,session:sessionStorage.length,caches:await caches.keys(),idb:await indexedDB.databases(),sw:(await navigator.serviceWorker.getRegistrations()).length}));
 assert.deepEqual(storage,{local:0,session:0,caches:[],idb:[],sw:0});
 assert.deepEqual(errors,[]);assert.deepEqual(violations,[]);
 fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({forms:3,downloads:3,libraryEdit:true,measurements,errors,violations,storage,previews},null,2));
 await browser.close();console.log('D3 browser workflows passed');
})().catch(e=>{console.error(e);process.exit(1)});
