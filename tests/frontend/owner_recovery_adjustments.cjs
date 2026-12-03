const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
(async()=>{
 const [base,id,payload,out]=process.argv.slice(2),values=JSON.parse(payload);
 assert.equal(new URL(base).hostname,'127.0.0.1');fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-gpu']});const page=await browser.newPage();
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 if(process.env.RM_TEST_BOOTSTRAP) await page.route('https://cdn.jsdelivr.net/**',route=>{
  const file=path.join(process.env.RM_TEST_BOOTSTRAP,new URL(route.request().url()).pathname.split('/').pop());
  return fs.existsSync(file)?route.fulfill({path:file,contentType:file.endsWith('.css')?'text/css':'application/javascript'}):route.abort();
 });
 const url=base+'/transfer-incidents/'+id;const measurements=[];
 for(const [width,height] of [[360,800],[375,812],[390,844],[430,932],[768,1024],[1280,800],[1920,1080],[844,390]]){
  await page.setViewportSize({width,height});await page.goto(url);await page.waitForLoadState('networkidle');
  const measured=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,csrf:!!document.querySelector('#recovery-adjustment-form input[name="_rm_csrf"]')?.value}));
  assert(measured.scroll<=width+1,JSON.stringify(measured));assert(measured.csrf);measurements.push({...measured,height});
  await page.locator('#recovery-adjustments').screenshot({path:path.join(out,`decision-${width}x${height}.png`)});
 }
 await page.setViewportSize({width:390,height:844});const form=page.locator('#recovery-adjustment-form');
 for(const name of ['recovery_id','owner_id','loss_id'])await form.locator(`[name="${name}"]`).selectOption(values[name]);
 for(const [name,value]of Object.entries(values))if(!['recovery_id','owner_id','loss_id','agreement_reviewed'].includes(name))await form.locator(`[name="${name}"]`).fill(value);
 await form.locator('[name="agreement_reviewed"]').check();
 await Promise.all([page.waitForURL('**/recovery-adjustments/preview'),form.locator('button').click()]);
 assert.match(await page.locator('#recovery-adjustments').innerText(),/Pendiente restituido/);
 await page.locator('#recovery-adjustment-confirm [name="confirmed"]').check();
 await page.screenshot({path:path.join(out,'preview-mobile.png'),fullPage:true});
 await Promise.all([page.waitForURL(url+'#recovery-adjustments'),page.locator('#recovery-adjustment-confirm button').click()]);
 assert.match(await page.locator('#recovery-adjustments').innerText(),/Restitución: 10/);await page.reload();
 assert.equal(await page.locator('#recovery-adjustments article').count(),1);
 await page.locator('#recovery-adjustments').screenshot({path:path.join(out,'confirmed-mobile.png')});
 assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'browser-results.json'),JSON.stringify({measurements,errors,submitted:true,refresh:true},null,2));
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
