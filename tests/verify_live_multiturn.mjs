// 实时多轮发送验收（修复⑪ 闭环）：打开真实两轮机话 20835792403794032，追加第3条消息，
// 等模型回复并确认该回复正文渲染（而非空白）。模型 timeout 110s，本测试给足等待（最长 ~100s）。
// 断言：
//  1) 打开会话后已渲染两轮助手回复（left>=2）
//  2) 实时发送第3条消息后，出现新的助手帧且含实质正文（非空白、非只技能卡）
//  3) 全程无未捕获 JS 错误（离线噪声已过滤）
import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const TITLE = '严格按照技能'
const assert = (c, m) => { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const log = (...a) => console.log(...a)
const isNoise = (s) => /oneid|utoken|Failed to load resource|status of 4\d\d|400 \(Bad Request\)|403|entitlement|ERR_BAD_REQUEST|AxiosError|wb\.invoke requires bridge|CreateWorkbuddySDKParams|WBError|Request failed with status code|trace\.qq\.com|CORS policy|Access to fetch at|signal is aborted|AbortError|The user aborted a request/.test(s)

const browser = await chromium.launch()
let code = 0
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', e => { const s = String(e && e.message ? e.message : e); if (!isNoise(s)) errs.push('pageerror: ' + s) })
  page.on('console', m => { if (m.type() === 'error') { const s = m.text(); if (!isNoise(s)) errs.push('console.error: ' + s) } })

  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(1500)

  const titleLoc = page.locator('._titleStatic_1ufy3_120', { hasText: TITLE }).first()
  assert(await titleLoc.count(), '未找到会话标题')
  try { await titleLoc.click({ timeout: 5000, force: true }) } catch (e) { throw new Error('点击会话失败: ' + e.message) }
  try { await page.waitForSelector('.cr-message-list__content', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(5000)

  const pre = await page.evaluate(() => {
    const list = document.querySelector('.cr-message-list__content')
    if (!list) return { left: 0, lastText: '' }
    const frames = Array.from(list.querySelectorAll('.cr-frame--left'))
    const last = frames[frames.length - 1]
    return { left: frames.length, lastText: last ? (last.textContent || '').replace(/\s+/g, ' ').trim() : '' }
  })
  log('发送前 left=', pre.left)
  assert(pre.left >= 2, `已有两轮助手回复未渲染（left=${pre.left}）`)
  const beforeText = pre.lastText

  // 实时发送第3条（复杂提示词，尽量拉长模型耗时以覆盖 >15s 慢回复路径）
  const input = await (async () => {
    for (const sel of ['textarea', '[contenteditable="true"]', 'div[role="textbox"]', '.cr-input textarea', 'input[type="text"]']) {
      const loc = page.locator(sel).first()
      if (await loc.count()) return loc
    }
    return null
  })()
  assert(input, '未找到输入框')
  await input.click()
  await input.type('请用瑶光风格再写一组赛博朋克城市夜景摄影写真提示词，要求包含：光的落点、环境反射、前景小物件、人物约束、负面词和留痕行，字数200字以上', { delay: 15 })
  await page.keyboard.press('Enter')

  // 轮询等待新助手回复正文渲染（最长 ~140s，模型 timeout 110s 留余量）；以"最新助手帧文本 ≠ 发送前"
  // 判定为新回复，避免累计多轮后 left 计数碰撞（测试可重复运行）
  let rendered = false, lastText = beforeText
  for (let i = 0; i < 70; i++) {
    const r = await page.evaluate(() => {
      const list = document.querySelector('.cr-message-list__content')
      if (!list) return { text: '' }
      const frames = Array.from(list.querySelectorAll('.cr-frame--left'))
      const last = frames[frames.length - 1]
      return { text: last ? (last.textContent || '').replace(/\s+/g, ' ').trim() : '' }
    })
    lastText = r.text
    // 新助手帧出现且正文较长（排除仅"已完成 / 已加载技能"的极短情况）
    if (r.text && r.text.length > 80 && r.text !== beforeText) {
      rendered = true
      log('新助手回复(节选):', r.text.slice(0, 120))
      break
    }
    await page.waitForTimeout(2000)
  }
  assert(rendered, `新一轮实时回复未渲染或正文空白（beforeTextLen=${beforeText.length}, lastTextLen=${lastText.length}）`)
  assert(errs.length === 0, '存在 JS 错误: ' + errs.join(' | '))

  log('✓ 通过：实时多轮发送（第3条）回复正文已渲染，慢回复路径无空白、无回归')
  await ctx.close()
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
process.exit(code)
