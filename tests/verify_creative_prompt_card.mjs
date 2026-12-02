// 验证：创意工坊「画面卡（成品区）」2026-09-16 修复
//   ① 成品区默认展开（isOutputCollapsed 由 true 改为 false）——之前默认折叠，
//      用户只看到「画面卡」标题行、正文全空，误以为"没产出/没变化"。
//   ② 载入带成品的会话后，画面卡正文（中文/英文提示词 + 变体按钮）真实可见。
//   ③ 每轮新产出自动展开（watch promptNode.node_id）。
// 断言全部机器判定，非零退出码。零模型成本：直接用库里已有成品的真实会话。
import { chromium } from 'playwright'
import { readFileSync } from 'fs'

const FRONT = 'http://127.0.0.1:8099'
const BACK = 'http://127.0.0.1:7788'
// 截图那次会话（思考流「霓虹光晕/旗袍/雨夜」对应，含真实画面卡）
const SID = 'cs_5b1b89978f884056'
const SRC = 'd:/AI/manju_agent/src/components/creative/Workbench.vue'
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const src = readFileSync(SRC, 'utf8')

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))

try {
  // ---- A. 源码静态断言 ----
  assert(/class="wb-output"/.test(src), '应有成品区 .wb-output')
  assert(/const isOutputCollapsed = ref\(false\)/.test(src),
    '成品区必须默认展开（ref(false)）；之前 ref(true) 导致用户只见标题行')
  assert(/watch\(\(\) => promptNode\.value\?\.node_id/.test(src),
    '应有 watch(promptNode.node_id) 每轮新产出自动展开成品区')
  assert(/class="variants"/.test(src) && /variantList/.test(src), '应有变体切换按钮')
  assert(/v-show="!isOutputCollapsed"/.test(src), '正文需由 isOutputCollapsed 控制显隐')

  // ---- B. 行为断言（真实会话，零模型成本）----
  // 取该会话标题，用于会话库里精准点开（绝对 URL，直连后端 7788，避免相对路径解析问题）
  const title = await page.evaluate(async (arg) => {
    const url = arg.back + '/api/v1/creative/session/' + arg.sid
    const r = await fetch(url, { cache: 'no-store' })
    if (!r.ok) throw new Error('session api ' + r.status)
    const d = await r.json()
    const s = d?.data?.session
    if (!s) throw new Error('no session in payload')
    const hasPrompt = (s.nodes || []).some((n) => n.node_type === '提示词产出')
    if (!hasPrompt) throw new Error('该会话无 提示词产出 节点')
    return s.title
  }, { back: BACK, sid: SID })

  await page.goto(FRONT + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.think-list', { timeout: 15000 })

  // 打开会话库，点开目标会话
  await page.locator('button.wb-btn', { hasText: '会话库' }).first().click()
  await page.waitForSelector('.lib-item', { timeout: 10000 })
  await page.locator('.lib-item', { hasText: title }).first().click()

  // 等待画面卡出现
  await page.waitForSelector('.wb-output', { timeout: 15000 })

  // ① 成品区默认展开：不能有 collapsed 类
  const collapsed = await page.locator('.wb-output').evaluate((el) => el.classList.contains('collapsed'))
  assert(collapsed === false, '画面卡不应处于折叠状态（默认应展开）')

  // ② 正文可见（display 不为 none）
  const bodyDisp = await page.locator('.wb-output .out-body').evaluate(
    (el) => getComputedStyle(el).display)
  assert(bodyDisp !== 'none', '画面卡正文 .out-body 应可见（display !== none）')

  // ③ 英文提示词非空
  await page.waitForFunction(() => {
    const el = document.querySelector('.wb-output pre.out-en')
    return el && (el.textContent || '').trim().length > 20
  }, null, { timeout: 10000 })
  const enLen = await page.locator('.wb-output pre.out-en').evaluate((el) => (el.textContent || '').trim().length)
  assert(enLen > 20, '英文提示词应已渲染（>20 字），之前折叠导致看不见')

  // ④ 中文提示词非空
  const zhLen = await page.locator('.wb-output .out-zh').evaluate((el) => (el.textContent || '').trim().length)
  assert(zhLen > 5, '中文提示词应已渲染（>5 字）')

  // ⑤ 变体按钮存在（主图/A/B/C）
  const varCount = await page.locator('.wb-output .variants button').count()
  assert(varCount >= 1, '应至少有「主图」变体按钮')

  assert(errors.length === 0, '页面不应有 JS 错误: ' + errors.join(' | '))

  console.log(`PROMPT_CARD_OK  title=${JSON.stringify(title)} enLen=${enLen} zhLen=${zhLen} variants=${varCount}`)
  await browser.close()
} catch (e) {
  console.error('VERIFY FAIL:', e.message)
  try { await browser.close() } catch (_) {}
  process.exit(1)
}
