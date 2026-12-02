import { chromium } from 'playwright'
import { existsSync, readFileSync } from 'fs'

const APP = 'http://127.0.0.1:8900/app'
const CID = '20835799900000001' // 空会话（无消息），标题应显示默认占位而非字面 new conversation
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
let jsErr = 0
page.on('pageerror', e => { jsErr++; console.log('PAGEERR', String(e.message).slice(0, 160)) })
const log = (...a) => console.log('[UI]', ...a)
try {
  // ---- Bug3: 打开空会话，读取标题 ----
  await page.goto(APP + '/conversation/' + CID, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForTimeout(4000)
  const titleInfo = await page.evaluate((cid) => {
    const all = Array.from(document.querySelectorAll('._titleStatic_1ufy3_120')).map(e => (e.textContent || '').trim())
    // 尝试定位聊天主区标题（排除侧栏列表项：侧栏项文本通常含"前/分钟"等时间后缀）
    const chatTitles = Array.from(document.querySelectorAll('._titleStatic_1ufy3_120'))
      .filter(e => !/分钟前|小时前|天前/.test(e.textContent || ''))
      .map(e => (e.textContent || '').trim())
    return { allTitles: all, chatTitles }
  }, CID)
  log('Bug3 全部 _titleStatic:', JSON.stringify(titleInfo.allTitles))
  log('Bug3 聊天区标题候选:', JSON.stringify(titleInfo.chatTitles))
  const shown = titleInfo.chatTitles[0] || titleInfo.allTitles.find(t => !/分钟前|小时前/.test(t)) || ''
  const bug3fixed = !/^new conversation$/i.test(shown)
  log('Bug3 标题显示:', JSON.stringify(shown), '->', bug3fixed ? '已修复(非字面new conversation)✅' : '仍异常❌')

  // ---- 发送长提示，细粒度观测流式(Bug2) + 推理卡(Bug1) ----
  await page.waitForSelector('[contenteditable="true"]', { timeout: 15000 })
  const composer = page.locator('[contenteditable="true"]').first()
  await composer.click({ timeout: 8000 })
  await page.keyboard.type('请详细写一篇关于“春天”的散文，至少包含四个自然段，描绘春风、春雨、春草与春花，语言优美。', { delay: 15 })
  const sendBtn = page.locator('button[aria-label*="发送"], button[title*="发送"], [role="button"][aria-label*="发送"]').first()
  if (await sendBtn.count() > 0) { await sendBtn.click({ timeout: 5000 }); log('点击发送') } else { await page.keyboard.press('Enter'); log('Enter 发送') }
  await page.waitForTimeout(400)

  // 细粒度采样最后一条助手消息长度
  const sampleLen = async () => page.evaluate(() => {
    const list = document.querySelector('.cr-message-list__content')
    if (!list) return { len: -1, cards: 0 }
    const agents = Array.from(list.querySelectorAll('.cr-agent'))
    let len = -1
    if (agents.length) len = (agents[agents.length - 1].innerText || '').length
    return { len, cards: list.querySelectorAll('.cr-reasoning').length }
  })
  let samples = []
  for (let i = 0; i < 40; i++) {
    const s = await sampleLen()
    samples.push(s.len)
    if (i % 4 === 0) log('  t=%dms len=%s cards=%s', (i + 1) * 300, s.len, s.cards)
    await page.waitForTimeout(300)
  }
  const finalS = await sampleLen()
  const maxLen = Math.max(...samples.filter(x => x >= 0))
  const earlyLen = samples.find(x => x > 0) ?? 0
  const grew = maxLen > earlyLen + 20
  log('Bug2 流式: 早期长度=%s 峰值长度=%s 是否增长=%s', earlyLen, maxLen, grew)
  log('Bug1 推理卡(最终):', finalS.cards, finalS.cards <= 1 ? '✅ 无重复(单源)' : '❌ 疑似重复')

  // 读持久化 JSON 判断模型是否返回 reasoning（用于解读 Bug1 的卡片数）
  const jsonPath = 'workbuddy_ui/app/stub_chat/' + CID + '.json'
  let hasReasoning = false
  if (existsSync(jsonPath)) {
    try {
      const j = JSON.parse(readFileSync(jsonPath, 'utf-8'))
      const am = (j.messages || []).filter(m => m.role === 'assistant')
      hasReasoning = am.some(m => m.reasoning)
      log('持久化助手消息数=%s 含reasoning=%s', am.length, hasReasoning)
    } catch (e) { log('读JSON失败', e.message) }
  }

  await page.screenshot({ path: 'tests/_ui_fix_v2.png', fullPage: false })
  log('截图 tests/_ui_fix_v2.png')
  console.log('SUMMARY', JSON.stringify({ bug3fixed, streamed: grew, maxLen, reasoningCards: finalS.cards, modelReturnedReasoning: hasReasoning, jsErr }))
} catch (e) {
  console.error('ERR', e.message)
} finally {
  await browser.close()
}
