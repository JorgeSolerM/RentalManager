const {chromium}=require('playwright'),fs=require('fs'),path=require('path'),assert=require('assert/strict');
(async()=>{
 const [base,bid,pid,out]=process.argv.slice(2);assert.equal(new URL(base).hostname,'127.0.0.1');fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-gpu']});const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
 if(process.env.RM_TEST_BOOTSTRAP)await page.route('https://cdn.jsdelivr.net/**',route=>{const f=path.join(process.env.RM_TEST_BOOTSTRAP,new URL(route.request().url()).pathname.split('/').pop());return fs.existsSync(f)?route.fulfill({path:f,contentType:f.endsWith('.css')?'text/css':'application/javascript'}):route.abort()});
 async function operation(kind,amount){
  await page.goto(`${base}/bookings/${bid}/finance/operations/new?kind=${kind}`);let form=page.locator('form[action$="/operations/review"]');
  if(kind==='extraordinary')await form.locator('[name=concept]').fill('SYNTHETIC EXTRA 100');else await form.locator('[name=source_allocation_id]').selectOption({index:1});
  if(['apply','refund'].includes(kind))await form.locator('[name=parent_id]').selectOption({index:1});
  if(kind==='apply')await form.locator('[name=target_charge_id]').selectOption({index:1});
  for(const [name,value] of [['amount',amount],['effective_date','2026-01-02'],['reason','Synthetic audited decision'],['evidence','SYN-ONLY']])await form.locator(`[name=${name}]`).fill(value);
  await Promise.all([page.waitForURL('**/operations/review'),form.getByRole('button',{name:'Revisar operación'}).click()]);
  form=page.locator('form[action$="/operations/confirm"]');await form.locator('[name=confirmed]').check();if(kind==='refund')await form.locator('[name=money_moved]').check();
  await Promise.all([page.waitForURL('**/finance*'),form.getByRole('button',{name:'Confirmar operación'}).click()]);assert(!page.url().includes('/operations/confirm'));
 }
 await operation('extraordinary','100');await operation('retain','100');await operation('apply','40');await operation('apply','60');await operation('authorize_refund','200');await operation('refund','100');await operation('refund','100');
 await page.screenshot({path:path.join(out,'deposit-mobile.png'),fullPage:true});
 await page.goto(base+'/settlements/new?month=2026-01');let form=page.locator('#property-settlement-selection');await form.locator(`[name=property_id][value="${pid}"]`).check();
 await Promise.all([page.waitForURL('**/settlements/preview'),form.locator('button[type=submit],button:not([type])').last().click()]);
 form=page.locator('form[action="/settlements/drafts"]');await Promise.all([page.waitForURL('**/settlements/drafts'),form.locator('button').click()]);
 const ids=await page.locator('a[href^="/settlements/"]').evaluateAll(a=>a.map(x=>x.getAttribute('href')).filter(x=>/^\/settlements\/\d+$/.test(x)));
 assert.equal(ids.length,2);
 for(const url of ids){await page.goto(base+url);form=page.locator('form[action$="/close"]');await Promise.all([page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/close')),form.locator('button').click()]);await page.waitForLoadState('networkidle')}
 await page.setViewportSize({width:1280,height:850});
 for(const [index,url] of ids.entries())for(const amount of index===0?['20','15']:['35']){
  await page.goto(base+url+'/payout/review');form=page.locator('form[action$="/payout/preview"]');await form.locator('[name=bank_account_id]').selectOption({index:1});
  for(const [name,value] of [['amount',amount],['effective_date','2026-02-02'],['reference',`SYN-${index}-${amount}`],['reason','Synthetic transfer, no bank operation']])await form.locator(`[name=${name}]`).fill(value);
  await form.locator('[name=paid]').check();await Promise.all([page.waitForURL('**/payout/preview'),form.getByRole('button',{name:'Revisar pago',exact:true}).click()]);
  form=page.locator('form[action$="/payout/confirm"]');await form.locator('[name=paid]').check();await form.locator('[name=confirmed]').check();await Promise.all([page.waitForURL(base+url),form.getByRole('button',{name:'Registrar pago confirmado'}).click()]);
  assert(!(await page.textContent('body')).includes('Hay devoluciones pendientes de liquidar'));
 }
 await page.screenshot({path:path.join(out,'paid-desktop.png'),fullPage:true});assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({deposit:300,applied:100,returned:200,expenses:20,fees:10,owner_payouts:[20,15,35],native_forms:true,errors},null,2));await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
