// 创意工坊「创作工作台」迁移验收（2026-10-18）
// 目标：工作台 Tab 由自研 Workbench.vue 换成 WorkBuddy 本地版官方前端 iframe。
// 前置：8099（web_app）+ 7788（backend）已启动；8900 由 web_app 自动拉起。
// 判定：iframe 存在且指向 8900/app、内容真实渲染（#root 有子节点 + 正文非空）、
//       全出血布局、切 Tab 往返不丢失、无未捕获 JS 错误。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }
const log = (...a) => console.log(...a)

// 0) 健康端点
const st = await (await fetch(BASE + '/api/workbuddy-ui/status')).json()
assert(st.ok && st.running, `status 端点未就绪: ${JSON.stringify(st)}`)
log(`✓ status: running=${st.running} app_url=${st.app_url}`)

const browser = await chromium.launch()
let code = 0
try {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const pageErrors = []
  const consoleErrors = []
  page.on('pageerror', (e) => pageErrors.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()) })

  // iframe 内 WorkBuddy 存在长连接/轮询，networkidle 不会触发；用 domcontentloaded + 显式等待
  await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.locator('.workbench-pane').waitFor({ state: 'visible', timeout: 30000 })
  await page.waitForTimeout(500)

  // 1) 工作台 Tab 默认可见
  assert(await page.locator('.workbench-pane').isVisible(), 'workbench-pane 不可见（默认 Tab 不是创作工作台？）')
  log('✓ 默认 Tab = 创作工作台')

  // 2) iframe 存在且指向 WorkBuddy
  const frameEl = page.locator('.workbench-pane iframe')
  await frameEl.waitFor({ state: 'visible', timeout: 20000 })
  const src = await frameEl.getAttribute('src')
  assert(/127\.0\.0\.1:8900\/app/.test(src || ''), `iframe src 非预期: ${src}`)
  log(`✓ iframe src = ${src}`)

  // 3) 全出血布局（.page 24px padding 被负 margin 抵消；宽度对齐内容区而非整个视口）
  const box = await frameEl.boundingBox()
  const paneBox = await page.locator('.workbench-pane').boundingBox()
  assert(box && paneBox && Math.abs(box.width - paneBox.width) <= 2,
    `iframe 未铺满内容区: iframe=${box && box.width} pane=${paneBox && paneBox.width}`)
  assert(box && box.height >= 500, `iframe 高度过小: ${box && box.height}`)
  log(`✓ 布局铺满内容区: ${Math.round(box.width)}x${Math.round(box.height)} @ (${Math.round(box.x)},${Math.round(box.y)})`)

  // 4) 官方前端真实渲染（骨架屏约 56 字符，须等正式首页出现）
  const frame = page.frameLocator('.workbench-pane iframe')
  await frame.locator('#root').waitFor({ timeout: 30000 })
  // 用文本定位做稳定等待（比反复 innerText 轮询可靠；首页输入区文案）
  await frame.getByText('今天帮你做些什么').first().waitFor({ timeout: 90000 }).catch(() => {})
  const kids = await frame.locator('#root > *').count()
  assert(kids > 0, '#root 无子节点（官方前端未挂载）')
  const text = (await frame.locator('body').innerText()).trim()
  assert(text.length > 200, `正文过短(${text.length})，疑似停留在骨架屏`)
  assert(/WorkBuddy|今天帮你做些什么|新建任务/.test(text), '未出现 WorkBuddy 首页标识文案')
  log(`✓ 官方前端已挂载: #root 子节点=${kids}, 正文=${text.length} 字符, 首屏="${text.slice(0, 40).replace(/\n/g, ' ')}"`)

  // 5) 切走再切回：v-show 保活，iframe 不重建
  await page.locator('.tab', { hasText: '词典浏览' }).click()
  await page.waitForTimeout(500)
  await page.locator('.tab', { hasText: '创作工作台' }).click()
  await page.waitForTimeout(800)
  assert(await page.locator('.workbench-pane iframe').isVisible(), '切回工作台后 iframe 不可见')
  const kids2 = await page.frameLocator('.workbench-pane iframe').locator('#root > *').count()
  assert(kids2 > 0, '切回后 iframe 内容丢失（被重建/销毁）')
  log(`✓ 切 Tab 往返保活: #root 子节点=${kids2}`)

  await page.screenshot({ path: '.tmp/workbuddy_frame.png' })
  log('✓ 截图 .tmp/workbuddy_frame.png')

  assert(pageErrors.length === 0, '页面存在未捕获 JS 错误: ' + pageErrors.join(' | '))
  log(`✓ 0 未捕获 JS 错误（console.error=${consoleErrors.length} 条，仅记录）`)
  if (consoleErrors.length) console.log('  console.error 样本:', consoleErrors.slice(0, 3))
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
process.exit(code)
