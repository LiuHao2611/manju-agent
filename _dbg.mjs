
import { chromium } from 'playwright'
const BASE='http://127.0.0.1:5180'
const browser=await chromium.launch({headless:true})
const page=await browser.newPage()
await page.route('**/*', r=>{const h={...r.request().headers(),'cache-control':'no-cache'};r.continue({headers:h})})
await page.goto(BASE+'/qq-bridge',{waitUntil:'networkidle',timeout:45000})
await page.waitForSelector('.qq-panel',{timeout:20000})
await page.locator('.qq-tabs button',{hasText:'任务中心'}).first().click()
await page.waitForSelector('.tc-plan-sec',{timeout:15000})
const marker='dbg2-'+Date.now()
await page.locator('.tc-submit textarea').fill(marker)
await page.locator('.tc-field:has-text("数量") input').fill('1')
await page.locator('.tc-go').click()
await page.waitForSelector('.tc-submit-msg',{timeout:15000})
console.log('submitted msg=', (await page.locator('.tc-submit-msg').textContent()).trim())
// wait up to 25s for bridge to reach a stable bucket, tracking bucket
let lastBucket=null
for(let i=0;i<12;i++){
  await page.waitForTimeout(2000)
  const b=await page.evaluate(async()=>{try{const r=await fetch('http://127.0.0.1:8080/api/qq/queue/batches');const d=await r.json();const it=(d.items||[]).find(it=>(it.name||(it.job&&it.job.prompt)||'').includes('dbg2-'));return it?{bucket:it.bucket,hasJob:!!it.job}:null}catch(e){return 'ERR '+e.message}})
  console.log('t+'+((i+1)*2)+'s bridge=', JSON.stringify(b))
  if(b&&b.bucket&&b.bucket!=='queued'){lastBucket=b.bucket;break}
}
console.log('lastBucket=', lastBucket)
// reload, go to that tab, dump names
await page.reload({waitUntil:'networkidle'})
await page.waitForSelector('.qq-panel',{timeout:20000})
await page.locator('.qq-tabs button',{hasText:'任务中心'}).first().click()
await page.waitForSelector('.tc-plan-sec',{timeout:15000})
await page.waitForTimeout(500)
for(const label of ['排队中','运行中','已完成','失败']){
  await page.locator('.tc-tabs button',{hasText:label}).first().click().catch(()=>{})
  await page.waitForTimeout(400)
  const names=await page.locator('.tc-pc-name').allTextContents()
  const hit=names.filter(t=>t.includes(marker))
  console.log(label, 'names=', names.length, 'markerHit=', hit.length, hit.slice(0,2))
}
await browser.close()
