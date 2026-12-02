import { chromium } from 'playwright'
import { existsSync, readFileSync, rmSync, readdirSync } from 'fs'

const APP='http://127.0.0.1:8900/app', TITLE='严格按照技能', CID='20835792403794032'
const WS_BASE='D:/AI/manju_agent/workbuddy_ui/app/stub_chat/'+CID+'/workspace'
const FNAME='autorefresh_'+Date.now().toString(36)+'.txt'
const FCONTENT='autorefresh-content-'+Date.now()
const browser=await chromium.launch()
const ctx=await browser.newContext({viewport:{width:1440,height:900},ignoreHTTPCache:true})
const page=await ctx.newPage()
let jsErr=0
page.on('pageerror',e=>{jsErr++;console.log('PAGEERR',String(e.message).slice(0,160))})
const panelText=async()=>{try{return await page.evaluate(()=>{const el=document.querySelector('.sidebar-next,.detail-panel-container');return el?(el.textContent||'').replace(/\s+/g,' '):''})}catch(e){return ''}}
try{
  await page.goto(APP,{waitUntil:'domcontentloaded',timeout:60000})
  try{await page.waitForSelector('._titleStatic_1ufy3_120',{timeout:20000})}catch{}
  await page.waitForTimeout(1500)
  await page.locator('._titleStatic_1ufy3_120',{hasText:TITLE}).first().click({timeout:5000,force:true})
  try{await page.waitForSelector('.cr-message-list__content',{timeout:15000})}catch{}
  await page.waitForTimeout(8000)
  // 展开面板（落地页 → 打开右侧栏）
  await page.evaluate(()=>{const all=Array.from(document.querySelectorAll('button,[role=button]'));for(const b of all){const t=(b.getAttribute('aria-label')||b.getAttribute('title')||b.textContent||'').trim();if(t==='打开右侧栏'||t.includes('打开右侧栏')){b.click();return}}})
  await page.waitForTimeout(1500)
  // 模拟 agent 中途写入（不 reload）
  const w=await page.evaluate(async (a)=>{
    const {cid,fname,content}=a
    const r=await fetch('http://127.0.0.1:8900/v2/agentos/links/runtimes/'+cid+'/filesystem.Filesystem/WriteFile',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:'/workspace/'+fname,content:content,encoding:'utf-8'})})
    return await r.json()
  }, {cid:CID, fname:FNAME, content:FCONTENT})
  console.log('[1] WRITE resp:', JSON.stringify(w))
  console.log('[2] DISK exists:', existsSync(WS_BASE+'/'+FNAME), 'content ok:', readFileSync(WS_BASE+'/'+FNAME,'utf-8')===FCONTENT)
  // 等待自动刷新（injector 会受控 reload 并恢复面板）；容忍 reload 期间的瞬时异常
  let shown=false, last=''
  for(let i=0;i<20;i++){
    last=await panelText()
    if(last.includes(FNAME)){shown=true;break}
    await page.waitForTimeout(1000)
  }
  console.log('[3] 自动刷新后面板:', last.slice(0,160))
  console.log('[4] 未经手动 reload、面板自动出现文件名:', shown ? '是 ✅ 自动刷新生效' : '否 ❌')
  if(!shown) throw new Error('自动刷新失败：写文件后未自动展示 '+FNAME)
  console.log('✓ 自动刷新验收通过（含受控 reload 路径）')
  console.log('JS 错误数:', jsErr)
}catch(e){console.error('✗',e.message)}
finally{try{const fp=WS_BASE+'/'+FNAME;if(existsSync(fp))rmSync(fp);if(existsSync(WS_BASE)){const l=readdirSync(WS_BASE);if(!l.length)rmSync(WS_BASE,{recursive:true})}}catch{};await browser.close()}
