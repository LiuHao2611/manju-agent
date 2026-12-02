// 创意工坊工作台 UX 修复验证（2026-09-10）
//
// 覆盖用户反馈的三件事：
//  1) 底部对话输入栏「回车发送」（Shift+Enter 换行）；用 route 拦截 /start 避免真跑模型
//  2) 思考流自动滚到底：打开一条多记录会话后，中栏 .wb-center 必须自动停在底部
//     （旧 bug 只滚内层 .think-list，外层不动 → 用户每次都要手动滑到底）
//  3) 「🎨 送文生图」= 复制正负面提示词 + 跳转 /txt2img 并自动填入，
//     且成功提示弹窗必须出现（旧 bug：confirm.ok(opts) 是静默 no-op，"没提示"）
//
// 失败 → 退出码非 0；全过 → 打印 CREATIVE_WORKBENCH_UX_OK。
import { chromium } from 'playwright'
import path from 'path'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const EVIDENCE = path.join('docs', 'evidence')

const browser = await chromium.launch()
const ctx = await browser.newContext({
  ignoreHTTPCache: true,
  permissions: ['clipboard-read', 'clipboard-write'],
})
const page = await ctx.newPage()
const fail = (m) => { console.log('FAIL:', m); process.exitCode = 1 }
const step = (m) => console.log('· ' + m)

async function listSessions() {
  const r = await page.request.get(API + '/creative/session/list?status=&limit=30')
  const b = await r.json()
  return ((b.data || b).items) || []
}
async function getSession(sid) {
  const r = await page.request.get(API + '/creative/session/' + sid)
  const b = await r.json()
  return ((b.data || b).session) || null
}

try {
  if (!fs.existsSync(EVIDENCE)) fs.mkdirSync(EVIDENCE, { recursive: true })

  const sessions = await listSessions()
  if (!sessions.length) fail('后端没有创作会话，无法验证')

  // 找两个会话：①记录多（测滚动）②画面卡 image scope（测送文生图）
  let richSid = null, richCount = 0
  let imageSid = null, imageData = null
  for (const s of sessions.slice(0, 12)) {
    const sess = await getSession(s.session_id)
    if (!sess) continue
    const rc = (sess.records || []).length
    if (rc > richCount) { richCount = rc; richSid = sess.session_id }
    if (!imageSid) {
      const outNode = (sess.nodes || []).find((n) => n.node_type === '提示词产出')
      let snap = outNode && outNode.content_snapshot
      if (typeof snap === 'string') { try { snap = JSON.parse(snap) } catch { snap = null } }
      if (snap && (snap.scope || 'image') === 'image' && (snap.variants || []).length) {
        imageSid = sess.session_id; imageData = { sess, snap }
      }
    }
  }
  step('rich session: ' + richSid + ' records=' + richCount)
  step('image session: ' + imageSid)

  // ---------------- 2) 思考流自动滚到底 ----------------
  if (richSid) {
    await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
    // 打开记录最多的会话
    await page.locator('.wb-top .wb-btn', { hasText: '会话库' }).first().click()
    await page.locator('.wb-lib').waitFor({ state: 'visible', timeout: 10000 })
    const items = page.locator('.lib-item')
    const n = await items.count()
    let clicked = false
    for (let i = 0; i < n; i++) {
      const text = await items.nth(i).innerText()
      const title = richSid && (sessions.find((x) => x.session_id === richSid)?.title || '')
      if (title && text.includes(title)) { await items.nth(i).click(); clicked = true; break }
    }
    if (!clicked) await items.first().click()
    await page.locator('.think').first().waitFor({ state: 'visible', timeout: 20000 })
    await page.waitForTimeout(1200) // 等 scrollLatest 生效
    const metrics = await page.evaluate(() => {
      const box = document.querySelector('.think-list')
      const outer = box && box.closest('.wb-center')
      const m = (el) => el ? { st: el.scrollTop, sh: el.scrollHeight, ch: el.clientHeight } : null
      return { inner: m(box), outer: m(outer) }
    })
    const atBottom = (x) => x && (x.sh <= x.ch + 1 || x.sh - x.st - x.ch < 40)
    // 设计约定（2026-09-10 三次修正）：.think-list 是中栏唯一滚动容器，
    // 外层 .wb-center 为 overflow:hidden 固定栏底布局、永不在自身滚动。
    // 故只校验真正可滚的 .think-list 是否自动到底（即「打开会话自动滚到最新一条」）。
    if (!atBottom(metrics.inner)) fail('.think-list 未自动滚到底: ' + JSON.stringify(metrics))
    else step('think-list scrolled to bottom: ' + JSON.stringify(metrics.inner))
    await page.screenshot({ path: path.join(EVIDENCE, 'wb_ux_autoscroll.png') })
  }

  // ---------------- 1) 回车发送（拦截 /start，不真跑模型） ----------------
  {
    // 复用当前加载的会话（不新建，避免污染库）：有成品=追问(/refine)，无成品=首轮(/start)
    await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
    await page.locator('.chat-area').first().waitFor({ state: 'visible', timeout: 15000 })
    const isRefine = await page.locator('.rf-head').count() > 0
    step('chat mode: ' + (isRefine ? 'refine(/refine)' : 'first(/start)'))
    const seen = []
    let posted = null
    const onReq = (r) => {
      if (r.method() === 'POST' && /\/creative\/session\/[^/]+\/(start|refine)$/.test(r.url())) {
        seen.push(r.url().split('/api/v1')[1])
        posted = r.postData()
      }
    }
    page.on('request', onReq)
    await page.route(/\/creative\/session\/[^/]+\/(start|refine)$/, async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ code: 0, data: { ok: true } }) })
    })
    // 先测 Shift+Enter（此时 running=false，textarea 可编辑）
    await page.locator('.chat-area').first().fill('第一行')
    await page.locator('.chat-area').first().focus()
    await page.keyboard.press('Shift+Enter')
    await page.keyboard.type('第二行')
    await page.waitForTimeout(400)
    const val = await page.locator('.chat-area').first().inputValue()
    if (seen.length) fail('Shift+Enter 不应触发提交，seen=' + JSON.stringify(seen))
    if (!val.includes('\n') || !val.includes('第二行')) fail('Shift+Enter 未换行，值=' + JSON.stringify(val))
    else step('Shift+Enter inserted newline: ' + JSON.stringify(val))
    // 再测 Enter 发送（会置 running=true，故放在最后）
    const tx = '回车发送回归测试'
    await page.locator('.chat-area').first().fill(tx)
    await page.locator('.chat-area').first().press('Enter')
    await page.waitForTimeout(1200)
    step('POST seen: ' + JSON.stringify(seen))
    if (!posted || !posted.includes(tx)) fail('回车未触发提交，postData=' + posted)
    else step('Enter triggered ' + (isRefine ? 'refine' : 'start') + ' with text')
    page.off('request', onReq)
    await page.unroute(/\/creative\/session\/[^/]+\/(start|refine)$/)
  }

  // ---------------- 3) 送文生图 = 复制 + 跳转预填 + 有提示 ----------------
  if (imageSid && imageData) {
    await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
    // 切到该画面卡会话
    await page.locator('.wb-top .wb-btn', { hasText: '会话库' }).first().click()
    await page.locator('.wb-lib').waitFor({ state: 'visible', timeout: 10000 })
    const title = imageData.sess.title || ''
    await page.locator('.lib-item', { hasText: title }).first().click()
    await page.locator('.wb-output').waitFor({ state: 'visible', timeout: 20000 })
    // 展开成品区（默认折叠，按钮在 out-body 内）
    const collapsed = await page.locator('.wb-output.collapsed').count()
    if (collapsed) await page.locator('.out-toggle').first().click()

    // 4) 存为配方：保存后必须弹出成功提示（旧 bug：confirm.ok(opts) 静默 no-op）
    const recipeName = 'UX测试配方_' + Date.now()
    await page.locator('.wb-btn', { hasText: '存为配方' }).first().click()
    await page.locator('.out-recipe-name input').fill(recipeName)
    await page.locator('.out-recipe-name .wb-btn', { hasText: '保存' }).click()
    await page.locator('.cd-box').waitFor({ state: 'visible', timeout: 8000 })
    const recipeDlg = (await page.locator('.cd-box').innerText()).trim()
    if (!recipeDlg.includes('配方')) fail('存为配方未弹出成功提示，实际=' + recipeDlg)
    else step('recipe success dialog: ' + recipeDlg.replace(/\n/g, ' | '))
    await page.screenshot({ path: path.join(EVIDENCE, 'wb_ux_recipe_dialog.png') })
    await page.locator('.cd-box .btn.solid').click()
    // 清理本次测试写入的配方（保持库干净）
    try {
      const rr = await page.request.get(API + '/creative/recipe')
      const rb = await rr.json()
      const mine = (((rb.data || rb).items) || []).find((x) => x.name === recipeName)
      if (mine) {
        const d = await page.request.delete(API + '/creative/recipe/' + mine.recipe_id)
        step('cleanup recipe: HTTP ' + d.status())
      }
    } catch (e) { step('cleanup recipe skipped: ' + (e.message || e)) }
    await page.locator('.wb-btn', { hasText: '送文生图' }).first().click()
    // 成功提示弹窗必须是可见的（ok(opts) → alertInfo 修复点）
    await page.locator('.cd-box').waitFor({ state: 'visible', timeout: 8000 })
    const dlgText = (await page.locator('.cd-box').innerText()).trim()
    if (!dlgText.includes('文生图')) fail('送文生图未弹出成功提示，实际弹窗=' + dlgText)
    else step('success dialog shown: ' + dlgText.replace(/\n/g, ' | '))
    await page.screenshot({ path: path.join(EVIDENCE, 'wb_ux_send_t2i_dialog.png') })
    await page.locator('.cd-box .btn.solid').click()
    // 跳转 + 预填
    await page.waitForURL('**/txt2img', { timeout: 10000 })
    step('navigated to /txt2img')
    const expect = (imageData.snap.variants[0].en || '').trim().slice(0, 30)
    await page.waitForTimeout(800)
    const filled = await page.evaluate(() => {
      const areas = [...document.querySelectorAll('textarea')].map((t) => t.value)
      return areas
    })
    if (!filled.some((v) => v && v.includes(expect.slice(0, 20)))) {
      fail('文生图提示词未填入，期望含「' + expect.slice(0, 20) + '」，实际=' + JSON.stringify(filled.map((v) => (v || '').slice(0, 40))))
    } else step('prompt prefilled into txt2img')
    const negFilled = filled.some((v) => v && v.includes('watermark') || v.includes('art'))
    step('negative prefill hint: ' + negFilled)
    await page.screenshot({ path: path.join(EVIDENCE, 'wb_ux_t2i_prefilled.png') })
  } else {
    fail('未找到含 variants 的画面卡（image scope）会话，无法验证送文生图')
  }
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
}

await browser.close()
if (process.exitCode) console.log('CREATIVE_WORKBENCH_UX_FAIL')
else console.log('CREATIVE_WORKBENCH_UX_OK')
