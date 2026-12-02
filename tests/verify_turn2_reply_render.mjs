// 验收：慢回复第2轮回复不渲染 BUG 的数据层证据 + 历史重放可视化回归。
// 会话 20835792403794032（真实两轮）：第1轮「严格按照技能，写两组提示词给我」→ 两组提示词；
// 第2轮「输出文件给我」→ 文件一/文件二 txt 内容（用户截图2显示为空白=实时路径渲染丢失，
// 但落库数据完整）。本测试走 history replay（hist_fresh 全量重放）打开该会话，断言：
//  1) 两轮用户气泡 + 两轮助手气泡均渲染（right>=2 且 left>=2）
//  2) 第2轮助手正文含「窗边暖光人像」与「海边黄昏人像」（证明"输出文件给我"的回复存在，不是没额度）
//  3) 全程无 JS 错误（离线噪声过滤）
import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const TITLE = '严格按照技能'
const assert = (c, m) => { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const log = (...a) => console.log(...a)
const isNoise = (s) => /oneid|utoken|Failed to load resource|status of 4\d\d|400 \(Bad Request\)|403|entitlement|ERR_BAD_REQUEST|AxiosError|wb\.invoke requires bridge|CreateWorkbuddySDKParams|WBError|Request failed with status code|trace\.qq\.com|CORS policy|Access to fetch at|signal is aborted/.test(s)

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
  assert(await titleLoc.count(), '未找到含「' + TITLE + '」的会话标题')
  log('命中会话标题:', JSON.stringify(await titleLoc.textContent()))

  let snap = { found: false, right: 0, left: 0, hasFile1: false, hasFile2: false, bodyLen: 0 }
  for (let attempt = 0; attempt < 3; attempt++) {
    try { await titleLoc.click({ timeout: 5000, force: true }) } catch (e) { throw new Error('点击会话失败: ' + e.message) }
    try { await page.waitForSelector('.cr-message-list__content', { timeout: 15000 }) } catch {}
    for (let i = 0; i < 30; i++) {
      snap = await page.evaluate(() => {
        const list = document.querySelector('.cr-message-list__content')
        if (!list) return { found: false, right: 0, left: 0, hasFile1: false, hasFile2: false, bodyLen: 0 }
        const frames = Array.from(list.querySelectorAll('.cr-frame'))
        const right = frames.filter(f => f.className.toString().includes('--right')).length
        const left = frames.filter(f => f.className.toString().includes('--left')).length
        const body = list.innerHTML
        return {
          found: true, right, left,
          hasFile1: body.includes('窗边暖光人像'),
          hasFile2: body.includes('海边黄昏人像'),
          bodyLen: body.length,
        }
      })
      if (snap.found && snap.left >= 2 && snap.hasFile1 && snap.hasFile2) break
      await page.waitForTimeout(500)
    }
    if (snap.found && snap.left >= 2 && snap.hasFile1 && snap.hasFile2) break
    await page.waitForTimeout(800)
  }
  log('快照:', JSON.stringify(snap))

  // 消息列表是虚拟化的：滚到底时首条用户气泡可能被裁出 DOM。滚到顶让全部帧渲染后再断言。
  await page.evaluate(() => {
    const el = document.querySelector('.cr-message-list') || document.querySelector('.cr-message-list__content')
    if (el) el.scrollTop = 0
    window.scrollTo(0, 0)
  })
  await page.waitForTimeout(1530)
  const full = await page.evaluate(() => {
    const list = document.querySelector('.cr-message-list__content')
    if (!list) return { right: 0, left: 0, hasStrict: false, hasOutput: false }
    const frames = Array.from(list.querySelectorAll('.cr-frame'))
    const body = list.textContent || ''
    return {
      right: frames.filter(f => f.className.toString().includes('--right')).length,
      left: frames.filter(f => f.className.toString().includes('--left')).length,
      hasStrict: body.includes('严格按照技能'),
      hasOutput: body.includes('输出文件给我'),
    }
  })
  log('滚顶后全帧:', JSON.stringify(full))

  assert(snap.found && snap.left >= 2, `两轮助手气泡未全部渲染（left=${snap.left}）`)
  assert(snap.hasFile1, '第2轮助手回复未渲染「窗边暖光人像」（输出文件给我 的回复缺失）')
  assert(snap.hasFile2, '第2轮助手回复未渲染「海边黄昏人像」')
  assert(full.right >= 2 && full.hasStrict && full.hasOutput, `两轮用户气泡未全部渲染（right=${full.right}, strict=${full.hasStrict}, output=${full.hasOutput}）`)
  assert(errs.length === 0, '存在 JS 错误: ' + errs.join(' | '))

  log('✓ 通过：两轮回复数据完整且渲染（第2轮「输出文件给我」含 文件一/文件二）→ 非额度问题')
  await ctx.close()
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
process.exit(code)
