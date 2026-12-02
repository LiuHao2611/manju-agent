// 验收：历史 replay 路径「深度思考卡内容 + 真实耗时」修复（fix④，2026-10-19）
// 修复点：
//  A) server.py _acp_replay_events：每轮收尾事件补 params._meta.timestamp（与实时路径一致，
//     SDK 提升为事件顶层 timestamp）→ 耗时不再恒 "<1s"（本会话真实 3199ms≈"3s"）。
//  B) index.html 思考卡补丁：首次轮询即把全部历史 reasoning 注入 known，历史 reload 也插入
//     "深度思考"折叠卡（旧实现刻意跳过，导致刷新后卡片空白）。
// 验证对象：stub_chat/20835792379023453.json（user"hi" ts=1792379041778，assistant"你好，有什么
//          可以帮你？" ts=1792379044977，reasoning 真实文本，真实耗时=3199ms≈"3s"）
// 断言：
//  1) 打开「hi」会话：助手正文"你好，有什么可以帮你？"正常渲染（回复关联无回归）
//  2) 「深度思考」折叠卡存在（.cr-reasoning≥1）且展开/隐藏文本含真实 reasoning（"我们需要回答用户"）
//  3) 耗时文案含真实 "3s" 且不含 "<1s"
//  4) 全程无与修复相关的未捕获 JS 错误（oneid/400 网络噪声已过滤）
import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const CID_TITLE = 'hi'
const REASON_SNIP = '我们需要回答用户'
const REPLY_SNIP = '你好，有什么可以帮你'
const assert = (c, m) => { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const log = (...a) => console.log(...a)
// 过滤与本次修复无关的环境噪声：本地 stub 无真实账号（oneid/utoken 必 400/403）、entitlement
// 端点本就返回 403、独立 iframe 无宿主 bridge（wb.invoke requires bridge / CreateWorkbuddySDKParams）
const isNoise = (s) => /oneid|utoken|Failed to load resource|status of 4\d\d|400 \(Bad Request\)|403|entitlement|ERR_BAD_REQUEST|AxiosError|wb\.invoke requires bridge|CreateWorkbuddySDKParams|WBError|Request failed with status code/.test(s)

const browser = await chromium.launch()
let code = 0
try {
  const ctx = await browser.newContext({ viewport: { width: 1120, height: 760 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', e => { const s = String(e && e.message ? e.message : e); if (!isNoise(s)) errs.push('pageerror: ' + s) })
  page.on('console', m => { if (m.type() === 'error') { const s = m.text(); if (!isNoise(s)) errs.push('console.error: ' + s) } })

  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(1500)

  const titleLoc = page.locator('._titleStatic_1ufy3_120', { hasText: CID_TITLE }).first()
  assert(await titleLoc.count(), '未找到「hi」会话标题')
  try { await titleLoc.click({ timeout: 4000, force: true }) } catch (e) { throw new Error('点击会话失败: ' + e.message) }
  try { await page.waitForSelector('.cr-message-list__content', { timeout: 12000 }) } catch {}
  // 等待 SSE replay 渲染 + 思考卡补丁（2s 轮询 + MutationObserver）插入卡片
  await page.waitForTimeout(7000)

  const snap = () => page.evaluate(({ REASON_SNIP, REPLY_SNIP }) => {
    const list = document.querySelector('.cr-message-list__content')
    const body = document.body.innerHTML
    const frames = list ? Array.from(list.querySelectorAll('.cr-frame')) : []
    const left = frames.filter(f => f.className.toString().includes('--left'))
    const reasonCards = Array.from(document.querySelectorAll('.cr-reasoning'))
    let reasonText = ''
    reasonCards.forEach(c => { reasonText += (c.textContent || '') + ' ' })
    const durMatch = body.match(/(已完成|已处理)\s*([0-9]+s|&lt;1s|<1s)/)
    return {
      hasList: !!list,
      left: left.length,
      bodyHasReply: body.includes(REPLY_SNIP),
      reasonCardCount: reasonCards.length,
      bodyHasReason: body.includes(REASON_SNIP),
      reasonTextSample: reasonText.replace(/\s+/g, ' ').slice(0, 100),
      bodyHasLt1s: body.includes('<1s') || body.includes('&lt;1s'),
      durText: durMatch ? durMatch[0] : null,
    }
  }, { REASON_SNIP, REPLY_SNIP })

  const s = await snap()
  log('replay 打开后快照:', JSON.stringify(s))
  assert(s.hasList, '消息列表未渲染')
  assert(s.left >= 1, `助手气泡未渲染（left=${s.left}）`)
  assert(s.bodyHasReply, '助手正文「你好，有什么可以帮你？」缺失（回复关联可能回归）')
  assert(s.reasonCardCount >= 1, `「深度思考」折叠卡未渲染（reasonCardCount=${s.reasonCardCount}）`)
  assert(s.bodyHasReason, '「深度思考」折叠卡无真实 reasoning 文本（刷新后空白未修复）')
  assert(!s.bodyHasLt1s, '耗时仍显示 "<1s"（时间戳未生效）')
  assert(s.durText && /[0-9]+s/.test(s.durText) && !s.durText.includes('<1s'), `耗时文案异常: ${s.durText}`)
  assert(errs.length === 0, '存在未捕获 JS 错误: ' + errs.join(' | '))

  await page.screenshot({ path: 'tests/artifacts/replay_thought_duration.png', fullPage: false })
  log('✓ 通过：replay 思考卡有真实内容、耗时显示 ' + s.durText + '（非 <1s）、回复关联无回归、无 JS 错误')
  await ctx.close()
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
  try { await page.screenshot({ path: 'tests/artifacts/replay_thought_duration_FAIL.png', fullPage: false }) } catch {}
} finally {
  await browser.close()
}
process.exit(code)
