// 验收脚本：i2i 顶栏「本地/在线」玻璃滑块 + 页面固定布局
// （标题/侧边栏固定，仅生成结果/历史/回收站可滚动），对齐文生图页面。
// 机器判定：断言失败抛错并以非零退出码结束；仅做只读验证，不改任何业务代码。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })

  // 1) 生成方式玻璃滑块：2 个按钮 + 滑块本体 .segment-pill
  const methodBtns = await page.$$eval('.segment-tabs.gen-method button', (els) => els.map((e) => e.textContent.trim()))
  assert(methodBtns.includes('本地 ComfyUI'), '缺少「本地 ComfyUI」按钮: ' + JSON.stringify(methodBtns))
  assert(methodBtns.includes('在线平台'), '缺少「在线平台」按钮: ' + JSON.stringify(methodBtns))
  const methodPill = await page.$('.segment-tabs.gen-method .segment-pill')
  assert(methodPill, 'gen-method 缺少玻璃滑块 .segment-pill')

  // 2) 模式玻璃滑块：8 个按钮 + 滑块本体
  const modeBtns = await page.$$eval('.segment-tabs.mode-tabs button', (els) => els.map((e) => e.textContent.trim()))
  assert(modeBtns.length === 8, '模式 tab 应为 8 个，实际 ' + modeBtns.length + ' -> ' + JSON.stringify(modeBtns))
  const modePill = await page.$('.segment-tabs.mode-tabs .segment-pill')
  assert(modePill, 'mode-tabs 缺少 .segment-pill')

  // 3) 固定布局：整页 100vh、不整体滚动；右结果面板可滚
  const pageH = await page.$eval('.i2i.page', (el) => el.getBoundingClientRect().height)
  const vpH = await page.evaluate(() => window.innerHeight)
  assert(pageH > 600 && pageH <= vpH + 1, 'i2i.page 应填满内容区且不溢出视口(固定布局)，实际 ' + pageH + ' vs vpH=' + vpH)
  const pageOverflow = await page.$eval('.i2i.page', (el) => getComputedStyle(el).overflowY)
  assert(pageOverflow === 'hidden', '整页不应整体滚动(overflow hidden)，实际 ' + pageOverflow)
  const headPosition = await page.$eval('.i2i.page .page-head', (el) => getComputedStyle(el).position)
  assert(headPosition === 'relative' || headPosition === 'sticky', 'page-head 应固定，实际 position=' + headPosition)
  const rightOverflow = await page.$eval('.i2i .panel.right', (el) => getComputedStyle(el).overflowY)
  assert(rightOverflow === 'auto' || rightOverflow === 'scroll', '右结果面板应可滚动，实际 overflowY=' + rightOverflow)
  const leftOverflow = await page.$eval('.i2i .panel:not(.right)', (el) => getComputedStyle(el).overflowY)
  assert(leftOverflow === 'auto' || leftOverflow === 'scroll', '左源图面板应可滚动(安全网)，实际 overflowY=' + leftOverflow)

  await page.screenshot({ path: SHOT + '/i2i_layout_local.png' })

  // 记录本地模式下标题位置（用于验证切换模式时标题不位移 = 固定）
  const headTop1 = await page.$eval('.i2i.page .page-head', (el) => el.getBoundingClientRect().top)

  // 4) 切到在线平台：左面板出现在线表单（平台/模型名/重绘幅度），且标题仍固定
  await page.click('.segment-tabs.gen-method button:has-text("在线平台")')
  await page.waitForSelector('.panel .param-group', { timeout: 5000 })
  await page.waitForTimeout(400)
  const groups = await page.$$eval('.panel .g-title', (els) => els.map((e) => e.textContent.trim()))
  assert(groups.some((g) => g.includes('平台')), '在线模式缺少「平台」表单组: ' + JSON.stringify(groups))
  assert(groups.some((g) => g.includes('模型名')), '在线模式缺少「模型名」表单组: ' + JSON.stringify(groups))
  assert(groups.some((g) => g.includes('重绘幅度')), '在线模式缺少「重绘幅度」表单组: ' + JSON.stringify(groups))
  const headTop2 = await page.$eval('.i2i.page .page-head', (el) => el.getBoundingClientRect().top)
  assert(Math.abs(headTop2 - headTop1) < 2, '切换模式时 page-head 不应位移(固定布局)，本地top=' + headTop1 + ' 在线top=' + headTop2)

  await page.screenshot({ path: SHOT + '/i2i_layout_online.png' })

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('I2I_LAYOUT_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await browser.close()
  process.exit(1)
}
await browser.close()
