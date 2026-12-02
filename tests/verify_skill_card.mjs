// 验收：官方 @skill 前台展示诉求（用户截图"已加载xx技能，等描述"）。
// 调研结论（2026-10-19，对照 app bundle 取证）：官方机制 = use_skill 工具卡（genie-chat-ui
// SkillCompactRenderer / skill-compact 类）。但本地离线重建前端的助手消息渲染槽 cr-agent__content
// 仅 [状态折叠][markdown]，无工具卡槽（已用 Playwright 抓 DOM 证实：tool_call 事件正确下发但
// 卡片永不渲染）。故本 build 以 markdown 引用块承载「已加载技能 + 描述」作为前台可见兜底，
// 语义对齐官方"已加载xx技能"展示。
//
// 本测试走 history replay / jsonl 下载路径（确定性，不依赖在线 LLM），用预置会话
// stub_chat/20835792401363755.json(.jsonl)（用户消息带 skills 字段）。
// 断言：
//  1) 左侧会话列表出现含 "zimage-yaoguang" 的会话标题
//  2) 打开后助手帧(.cr-frame--left)的 markdown 渲染出「已加载技能」引用块（前台可见兜底）
//  3) 该引用块含技能名 "zimage-yaoguang"（与描述）
//  4) 用户气泡(.cr-frame--right)与助手气泡均渲染（无回归）
//  5) 全程无未捕获 JS 错误（过滤 oneid/entitlement/bridge 离线噪声）
import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const SKILL = 'zimage-yaoguang'
const NOTICE = '已加载技能'
const assert = (c, m) => { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const log = (...a) => console.log(...a)

const isNoise = (s) => /oneid|utoken|Failed to load resource|status of 4\d\d|400 \(Bad Request\)|403|entitlement|ERR_BAD_REQUEST|AxiosError|wb\.invoke requires bridge|CreateWorkbuddySDKParams|WBError|Request failed with status code/.test(s)

const browser = await chromium.launch()
let code = 0
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', e => { const s = String(e && e.message ? e.message : e); if (!isNoise(s)) errs.push(s) })
  page.on('console', m => { if (m.type() === 'error') { const s = m.text(); if (!isNoise(s)) errs.push('console.error: ' + s) } })

  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(1500)

  // 1) 找到预置会话（离线偶发 list 合并延迟，最多重试 3 次打开）
  const titleLoc = page.locator('._titleStatic_1ufy3_120', { hasText: SKILL }).first()
  assert(await titleLoc.count(), '未找到含 ' + SKILL + ' 的会话标题（list 合并/标题生成可能异常）')
  const convTitle = await titleLoc.textContent()
  log('命中会话标题:', JSON.stringify(convTitle))

  let snap = { found: false, right: 0, left: 0 }
  let noticeText = ''
  for (let attempt = 0; attempt < 3; attempt++) {
    try { await titleLoc.click({ timeout: 5000, force: true }) } catch (e) { throw new Error('点击会话失败: ' + e.message) }
    try { await page.waitForSelector('.cr-message-list__content', { timeout: 15000 }) } catch {}
    // 轮询等待助手帧渲染出「已加载技能」引用块（SSE replay / jsonl 异步）
    for (let i = 0; i < 24; i++) {
      const r = await page.evaluate((skill) => {
        const list = document.querySelector('.cr-message-list__content')
        if (!list) return { found: false, right: 0, left: 0, notice: '' }
        const frames = Array.from(list.querySelectorAll('.cr-frame'))
        const right = frames.filter(f => f.className.toString().includes('--right')).length
        const left = frames.filter(f => f.className.toString().includes('--left')).length
        // 在助手帧(.cr-frame--left)内查找含「已加载技能」的 markdown 文本
        let notice = ''
        for (const f of frames) {
          if (!f.className.toString().includes('--left')) continue
          const md = f.querySelector('.cr-markdown') || f
          const t = md.textContent || ''
          if (t.includes('已加载技能')) { notice = t; break }
        }
        return { found: true, right, left, notice }
      }, SKILL)
      snap = r
      if (r.found && r.left >= 1 && r.notice) break
      await page.waitForTimeout(500)
    }
    if (snap.found && snap.left >= 1 && snap.notice) break
    await page.waitForTimeout(800)  // 离线偶发卡顿，重试打开
  }
  log('气泡统计:', JSON.stringify(snap))
  log('命中「已加载技能」引用块文本片段:', JSON.stringify(snap.notice.slice(0, 160)))

  // 2)+3) 前台可见「已加载技能」引用块断言
  assert(snap.found && snap.left >= 1, `助手气泡未渲染（left=${snap.left}）`)
  assert(snap.notice.length > 0, '助手帧未渲染「已加载技能」引用块（replay/jsonl 未注入技能通告）')
  assert(snap.notice.includes(NOTICE), `引用块未含"${NOTICE}"（实际=${snap.notice.slice(0, 80)}）`)
  assert(snap.notice.includes(SKILL), `引用块未含技能名 ${SKILL}（实际=${snap.notice.slice(0, 80)}）`)

  // 4) 用户气泡无回归
  assert(snap.right >= 1, `用户气泡未渲染（right=${snap.right}）`)

  // 5) 无 JS 错误
  assert(errs.length === 0, '存在 JS 错误: ' + errs.join(' | '))

  log('✓ 通过：官方"已加载xx技能"前台展示诉求已满足（markdown 引用块兜底渲染「' + NOTICE + ' · ' + SKILL + '」），气泡无回归、无 JS 错误')
  await ctx.close()
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
process.exit(code)
