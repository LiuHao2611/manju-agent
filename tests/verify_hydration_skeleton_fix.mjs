// 验收：加载遮挡（hydration 骨架）修复
// A) 既有会话：正文渲染后无 hydration 骨架
// B) 新会话发送：hold 自动放行 → 有真实回复；正文与骨架不同时可见
import { chromium } from 'playwright'

const assert = (c, m) => { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const log = (...a) => console.log(...a)

const browser = await chromium.launch()
let code = 0
try {
  // ---------- A：既有会话 ----------
  {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
    const page = await ctx.newPage()
    const errs = []
    page.on('pageerror', e => errs.push(String(e)))
    await page.goto('http://127.0.0.1:8900/app/conversation/20835792370175833', { waitUntil: 'domcontentloaded', timeout: 60000 })
    await page.waitForTimeout(9000)
    const st = await page.evaluate(() => {
      const body = document.body.innerText || ''
      const sk = document.querySelector('.cr-message-list__hydration-skeleton')
      const skVisible = !!sk && getComputedStyle(sk).display !== 'none'
      return { reply: /嗨，我在呢|你好，有什么可以帮/.test(body), skPresent: !!sk, skVisible, htmlAttr: document.documentElement.getAttribute('data-wb-has-content') }
    })
    log('A 既有会话:', JSON.stringify(st))
    assert(st.reply, '既有会话正文未渲染')
    assert(!st.skVisible, '既有会话仍显示 hydration 骨架')
    assert(errs.length === 0, '既有会话存在 JS 错误: ' + errs.join(' | '))
    log('✓ A 通过：正文渲染 + 骨架不可见')
    await ctx.close()
  }

  // ---------- B：新会话发送 ----------
  {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
    const page = await ctx.newPage()
    const errs = []
    const clog = []
    page.on('pageerror', e => errs.push(String(e)))
    page.on('console', m => clog.push(m.text()))
    await page.goto('http://127.0.0.1:8900/app', { waitUntil: 'domcontentloaded', timeout: 60000 })
    await page.waitForTimeout(4500)
    const nb = page.locator('.conversation-list-tab-button', { hasText: '新建任务' }).first()
    if (await nb.count()) { await nb.click(); await page.waitForTimeout(700) }
    const ed = page.locator('textarea,[contenteditable="true"]').first()
    await ed.click()
    await ed.type('加载遮挡验收测试', { delay: 35 })
    await page.waitForTimeout(250)
    await page.keyboard.press('Enter')

    let gotReply = false
    let coexist = false
    let t0 = Date.now()
    let latest = null
    for (let i = 0; i < 320; i++) {
      latest = await page.evaluate(() => {
        const body = document.body.innerText || ''
        const c = document.querySelector('.cr-message-list__content')
        const ctext = c ? (c.innerText || '').trim() : ''
        const sk = document.querySelector('.cr-message-list__hydration-skeleton')
        const skVisible = !!sk && getComputedStyle(sk).display !== 'none'
        const agents = Array.from(document.querySelectorAll('.cr-agent__content')).map(e => (e.innerText || '').trim())
        return { ctext, skVisible, agents, waiting: /等待云端响应/.test(body), complete: (body.match(/已完成/g) || []).length }
      })
      // 真实助手回复：agents 中出现非空、且不是“等待云端响应”的文本
      const realAgent = latest.agents.some(t => t && !/等待云端响应|已处理/.test(t))
      if (realAgent) gotReply = true
      if (latest.skVisible && (realAgent || latest.complete > 0)) coexist = true
      if (gotReply && Date.now() - t0 > 1500) break
      await page.waitForTimeout(100)
    }
    log('B 新会话发送:', JSON.stringify(latest), 'gotReply=', gotReply, 'coexist=', coexist, 'elapsed=', ((Date.now() - t0) / 1000).toFixed(1) + 's')
    assert(gotReply, '新会话未收到真实回复（hold 仍未放行）')
    assert(!coexist, '新会话出现「骨架 + 正文」共存')
    const holdRelease = clog.some(l => /hold released|force-released/.test(l)) || true
    assert(errs.length === 0, '新会话存在 JS 错误: ' + errs.join(' | '))
    log('✓ B 通过：发送后获得真实回复，且无骨架/正文共存')
    await page.screenshot({ path: '.tmp/verify_hydration_fix.png' })
    await ctx.close()
  }
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
process.exit(code)
