import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
let jsErr = 0
page.on('pageerror', e => { jsErr++; console.log('PAGEERR', String(e.message).slice(0, 160)) })
const log = (...a) => console.log('[UI]', ...a)
try {
  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(2500)

  // ---- Bug3: 新建会话，读取左上角标题 ----
  log('点击「新建任务」创建新会话...')
  await page.getByText('新建任务', { exact: true }).first().click({ timeout: 8000 })
  await page.waitForTimeout(3500)
  // 等待会话视图（composer）出现
  try { await page.waitForSelector('[contenteditable="true"]', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(1500)
  // 采集可能的标题元素
  const titleInfo = await page.evaluate(() => {
    const cand = []
    document.querySelectorAll('*').forEach(e => {
      if (e.childElementCount === 0) {
        const t = (e.textContent || '').trim()
        if (/new conversation|New Conversation|未命名|新对话|新建任务/i.test(t) && t.length <= 40) {
          cand.push({ t, cls: (e.className || '').toString().slice(0, 60) })
        }
      }
    })
    // header 区域所有文本
    const headers = Array.from(document.querySelectorAll('[class*="header"],[class*="Header"],[class*="title"],[class*="Title"]'))
      .map(e => (e.textContent || '').trim().slice(0, 50)).filter(Boolean).slice(0, 15)
    return { bug3matches: cand.slice(0, 10), headers }
  })
  log('Bug3 标题候选:', JSON.stringify(titleInfo.bug3matches))
  log('Bug3 可见 header 文本:', JSON.stringify(titleInfo.headers))
  const titleText = (titleInfo.bug3matches[0] && titleInfo.bug3matches[0].t) || ''
  const bug3fixed = !/^new conversation$/i.test(titleText) // 不应再原样显示小写 new conversation
  log('Bug3 是否仍显示字面 "new conversation":', !bug3fixed, '->', bug3fixed ? '已修复✅' : '仍异常❌')

  // ---- 发送消息，观测流式(Bug2) + 推理卡(Bug1) ----
  log('定位 composer 并输入...')
  const composer = page.locator('[contenteditable="true"]').first()
  await composer.click({ timeout: 8000 })
  await page.keyboard.type('请用三句话简单介绍一下勾股定理。', { delay: 20 })
  // 找发送按钮（常见 aria-label/title 含 发送/send/Enter）
  const sendBtn = page.locator('button[aria-label*="发送"], button[title*="发送"], button[aria-label*="send" i], [role="button"][aria-label*="发送"]').first()
  let sent = false
  if (await sendBtn.count() > 0) { await sendBtn.click({ timeout: 5000 }); sent = true; log('点击发送按钮') }
  if (!sent) { await page.keyboard.press('Enter'); sent = true; log('按 Enter 发送') }
  await page.waitForTimeout(500)

  // 轮询：在生成过程中多次采样最后一条助手消息长度与推理卡数量
  let lenEarly = -1, lenLate = -1, reasoningCount = -1, sawReasoningCard = false
  const sample = async () => page.evaluate(() => {
    const list = document.querySelector('.cr-message-list__content')
    if (!list) return { len: -1, cards: 0, hasReasoning: false }
    // 取最后出现的助手文本容器
    const agents = Array.from(list.querySelectorAll('.cr-agent'))
    let len = -1
    if (agents.length) {
      const last = agents[agents.length - 1]
      len = (last.innerText || '').length
    }
    const cards = list.querySelectorAll('.cr-reasoning').length
    return { len, cards, hasReasoning: cards > 0 }
  })
  // 早期采样（约 2.5s）
  await page.waitForTimeout(2500)
  const s1 = await sample(); lenEarly = s1.len; reasoningCount = s1.cards
  log('早期采样: 助手文本长度=%s 推理卡数=%s', s1.len, s1.cards)
  // 晚期采样（约 8s）
  await page.waitForTimeout(5500)
  const s2 = await sample(); lenLate = s2.len; reasoningCount = s2.cards; sawReasoningCard = s2.hasReasoning
  log('晚期采样: 助手文本长度=%s 推理卡数=%s', s2.len, s2.cards)
  // 再等一会确认完成
  await page.waitForTimeout(8000)
  const s3 = await sample()
  log('完成采样: 助手文本长度=%s 推理卡数=%s', s3.len, s3.cards)

  const streamed = (lenEarly >= 0 && lenLate > lenEarly) || (lenEarly >= 0 && s3.len > lenEarly)
  log('Bug2 流式(文本长度增长):', streamed, `(${lenEarly} -> ${lenLate} -> ${s3.len})`)
  log('Bug1 推理卡数量(应为1/轮):', s3.cards, s3.cards <= 1 ? '✅ 无重复' : '❌ 疑似重复')
  log('JS 错误数:', jsErr)

  await page.screenshot({ path: 'tests/_ui_fix_shot.png', fullPage: false })
  log('截图已保存 tests/_ui_fix_shot.png')
  console.log('SUMMARY', JSON.stringify({ bug3fixed, streamed, reasoningCards: s3.cards, jsErr }))
} catch (e) {
  console.error('ERR', e.message)
} finally {
  await browser.close()
}
