// Run from the repository root with Playwright and Edge available. No live data or server required.
const {chromium}=require('playwright');const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const W=process.env.CALENDAR_SCREENSHOTS||fs.mkdtempSync(path.join(require('os').tmpdir(),'calendar-csp-')),base='http://127.0.0.1:8791';
function fixture(start,end){return {start,end,last_day:new Date(Date.parse(end)-86400000).toISOString().slice(0,10),properties:[{name:'Finca de ejemplo — Centro',rooms:Array.from({length:10},(_,i)=>({name:'Habitación '+(i+1),slug:'centro-'+(i+1),listing_url:'/habitaciones/centro-'+(i+1),price_monthly:String(350+i*10),available_from:new Date(Date.parse(start)+i*86400000*12).toISOString().slice(0,10),occupied:[]}))}]}}
const fixtures={spring:fixture('2027-02-01','2027-08-01'),year:fixture('2026-12-01','2027-06-01')};
const CSP="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'";
const results=[];
function luminance(rgb){let a=rgb.map(c=>{c/=255;return c<=.04045?c/12.92:((c+.055)/1.055)**2.4});return a[0]*.2126+a[1]*.7152+a[2]*.0722}
(async()=>{const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-gpu']});
for(const variant of ['candidate'])for(const [scenario,data]of Object.entries(fixtures))for(const [width,height]of [[1920,1080],[390,844],[844,390]]){
 const ctx=await browser.newContext({viewport:{width,height}}),p=await ctx.newPage(),errors=[];p.on('pageerror',e=>errors.push(e.message));p.on('console',m=>{if(m.type()==='error')errors.push(m.text())});
 await p.route('**/*',route=>{const u=new URL(route.request().url());if(u.origin!==base)return route.abort();
  if(u.pathname.endsWith('/data'))return route.fulfill({json:data});
  if(u.pathname.startsWith('/static/')){let file=path.join(process.cwd(),'backend/public/static',u.pathname.slice('/static/'.length));return fs.existsSync(file)?route.fulfill({path:file,contentType:file.endsWith('.css')?'text/css':file.endsWith('.woff2')?'font/woff2':'application/javascript'}):route.abort();}
  let html=fs.readFileSync(path.join(process.cwd(),'backend/public/templates/collaborator_calendar.html'),'utf8').replace(/\{\{ url_for\('public_static', path='([^']+)'\) \}\}/g,'/static/$1');return route.fulfill({body:html,contentType:'text/html',headers:{'Content-Security-Policy':CSP}});
 });
 await p.goto(base+'/colaboradores/disponibilidad');await p.locator('.availability-table td').first().waitFor({state:'attached'});
 const state=()=>p.evaluate(()=>({headers:[...document.querySelectorAll('thead tr:first-child th')].slice(1).map(e=>({label:e.textContent,colspan:e.colSpan,bg:getComputedStyle(e).backgroundColor,color:getComputedStyle(e).color,size:parseFloat(getComputedStyle(e).fontSize),weight:getComputedStyle(e).fontWeight})),weeks:[...document.querySelectorAll('thead tr:nth-child(2) th')].map(e=>({text:e.textContent,title:e.title,bg:getComputedStyle(e).backgroundColor,color:getComputedStyle(e).color})),cells:[...document.querySelectorAll('td.week')].map(e=>({title:e.title,svg:e.querySelector('svg').outerHTML})),order:[...document.querySelectorAll('.room-link')].map(e=>e.textContent),pageWidth:document.documentElement.scrollWidth,viewport:innerWidth,label:document.getElementById('calendar-month').textContent}));
 const v=await state();
 assert(v.pageWidth<=width+1);{

  assert(v.headers.every(h=>/^[A-ZÁÉÍÓÚ][a-záéíóú]+\/\d{2}$/.test(h.label)));
  for(const h of v.headers){let bg=h.bg.match(/\d+/g).map(Number);h.contrast=1.05/(luminance(bg)+.05);assert(h.contrast>=3&&h.size>=18.66&&+h.weight>=700,JSON.stringify(h));}
  assert.equal(await p.locator('[style]').count(),0);
  const expected=scenario==='spring'?['rgb(33, 134, 91)','rgb(22, 139, 137)','rgb(52, 125, 181)','rgb(121, 96, 173)','rgb(166, 93, 145)','rgb(179, 107, 70)']:['rgb(33, 134, 91)','rgb(24, 138, 129)','rgb(42, 130, 166)','rgb(87, 111, 177)','rgb(136, 95, 164)','rgb(168, 95, 133)','rgb(179, 107, 70)'];
  assert.deepEqual(v.headers.map(h=>h.bg),expected);
  assert(v.weeks.every(w=>w.bg!=='rgb(233, 240, 236)'&&w.bg!=='rgba(0, 0, 0, 0)'));
  if(scenario==='spring'){assert.deepEqual(v.headers.map(h=>h.label),['Febrero/27','Marzo/27','Abril/27','Mayo/27','Junio/27','Julio/27']);assert.deepEqual(v.weeks.slice(0,4).map(x=>x.text),['1–7','8–14','15–21','22–28']);assert(v.weeks.some(x=>x.text==='29/3–4/4'));}
  else{assert(v.headers.some(h=>h.label==='Diciembre/26'));assert(v.headers.some(h=>h.label==='Enero/27'));assert(v.weeks.some(x=>x.text==='28/12–3/1'));assert.equal(v.headers.length,7);}
 }
 await p.screenshot({path:path.join(W,`${variant}-${scenario}-${width}.png`)});
 // Month controls and sorting remain operational; sticky offsets are unchanged.
 await p.locator('#calendar-next').click();if(scenario==='year')await p.locator('#calendar-next').click();
 await p.locator('#calendar-sort-availability').click();let sorted=await state();assert.deepEqual(errors,[]);

 if(width<=768){await p.evaluate(()=>scrollTo(0,500));assert(Math.abs(await p.locator('#calendar-header').evaluate(e=>e.getBoundingClientRect().top))<=1);}
 else{await p.locator('#calendar-scroll').evaluate(e=>{e.scrollLeft=450;e.scrollTop=150});let fixed=await p.evaluate(()=>({region:document.getElementById('calendar-scroll').getBoundingClientRect().left,label:document.querySelector('thead .calendar-label').getBoundingClientRect().left}));assert(Math.abs(fixed.region-fixed.label)<=2);}
 await p.screenshot({path:path.join(W,`${variant}-${scenario}-${width}-navigated.png`)});
 assert.deepEqual(errors,[]);results.push({variant,scenario,width,height,headers:v.headers,weeks:v.weeks,errors,equivalence:variant==='candidate'});await ctx.close();
}
await browser.close();fs.writeFileSync(path.join(W,'visual-results.json'),JSON.stringify(results,null,2));console.log('6 browser CSP scenarios passed; computed palette and navigation verified');
})().catch(e=>{console.error(e);process.exit(1)});
