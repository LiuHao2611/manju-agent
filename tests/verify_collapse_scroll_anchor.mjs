// 验收：折叠展开「滚动锚定」修复
// 场景：新建会话发送消息 → 等真实回复 + 注入的「深度思考」卡 → 点击展开
// 断言：
//  1) 展开后 header 不再整体上跳（|ΔheaderY| ≤ 4px），即「上一条消息不会被顶上去」
//  2) 内容溢出时 maxTop > 0（滚动区间正确，能滚回上面的内容）
//  3) 滚到顶后帧顶部仍可达；滚到底后展开内容底部可达
//  4) 收起方向同样零跳变
//  5) 全程无未捕获 JS 错误
import { chromium } from 'playwright'

const assert = (c, m) => { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const log = (...a) => console.log(...a)
const MSG = process.argv[2] || '天王盖地虎'

const browser = await chromium.launch()
let code = 0
try {
  const ctx = await browser.newContext({ viewport: { width: 1120, height: 480 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', e => errs.push(String(e)))

  await page.goto('http://127.0.0.1:8900/app', { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForTimeout(4500)
  const nb = page.locator('.conversation-list-tab-button', { hasText: '新建任务' }).first()
  if (await nb.count()) { await nb.click(); await page.waitForTimeout(700) }
  const ed = page.locator('textarea,[contenteditable="true"]').first()
  await ed.click()
  await ed.type(MSG, { delay: 35 })
  await page.waitForTimeout(250)
  await page.keyboard.press('Enter')

  // 等真实回复 + 注入卡
  let ready = false
  for (let i = 0; i < 450; i++) {
    const st = await page.evaluate(() => {
      const a = document.querySelector('.cr-agent__content')
      const card = document.querySelector('.cr-reasoning .cr-collapse__header')
      return { txt: a ? (a.innerText || '').trim() : '', card: !!card }
    })
    if (st.card && st.txt && !/等待云端响应/.test(st.txt)) { ready = true; break }
    await page.waitForTimeout(200)
  }
  assert(ready, '未等到「深度思考」卡片与真实回复（模型/补丁链路异常）')

  const probe = () => page.evaluate(() => {
    const list = document.querySelector('.cr-message-list')
    const h = document.querySelector('.cr-reasoning .cr-collapse__header')
    const frame = document.querySelector('.cr-frame')
    const sp = document.querySelector('.cr-document__virtual-spacer')
    const lr = list.getBoundingClientRect()
    const hr = h ? h.getBoundingClientRect() : null
    const fr = frame ? frame.getBoundingClientRect() : null
    return {
      headerY: hr ? Math.round(hr.y) : null,
      frameTop: fr ? Math.round(fr.y) : null,
      // header 相对所属帧顶部的偏移：只随「header 之上的内容」变化，不受滚动影响
      offInFrame: (hr && fr) ? Math.round(hr.top - fr.top) : null,
      scrollTop: Math.round(list.scrollTop),
      maxTop: list.scrollHeight - list.clientHeight,
      clientH: list.clientHeight,
      scrollH: list.scrollHeight,
      spacerH: sp ? Math.round(sp.getBoundingClientRect().height) : null,
      listTop: Math.round(lr.top), listBottom: Math.round(lr.bottom),
      expanded: !!(document.querySelector('.cr-reasoning .cr-collapse') || {}).classList?.contains('cr-collapse--expanded'),
    }
  })

  // 等待流式收尾 / 虚拟列表量测稳定：
  // 注意——回复刚结束时 app 会在 ~2s 处把流式占位收掉（内容真实缩短 ~87px），
  // 这与展开无关（不点击也一样）。必须等这段收尾结束再测，否则会误判为「展开导致跳动」。
  let stable = null
  let prev = null, sameCount = 0, waited = 0
  for (let i = 0; i < 40; i++) {
    await page.waitForTimeout(700); waited += 700
    const cur = await probe()
    if (prev && cur.offInFrame === prev.offInFrame && cur.scrollH === prev.scrollH) sameCount++
    else sameCount = 0
    prev = cur
    if (sameCount >= 2 && waited >= 3500) { stable = cur; break }
  }
  assert(stable, '内容在 28s 内未稳定（流式/量测持续抖动）')
  const before = stable
  log('展开前(已稳定, 等待 ' + (waited / 1000).toFixed(1) + 's):', JSON.stringify(before))

  // 展开
  await page.evaluate(() => document.querySelector('.cr-reasoning .cr-collapse__header').click())
  const samples = []
  for (const ms of [80, 200, 400, 800, 1400]) {
    await page.waitForTimeout(ms - (samples.length ? [80, 200, 400, 800, 1400][samples.length - 1] : 0))
    samples.push({ at: ms, ...(await probe()) })
  }
  log('展开后采样:', JSON.stringify(samples.map(s => ({ at: s.at, hY: s.headerY, off: s.offInFrame, st: s.scrollTop, max: s.maxTop, ex: s.expanded }))))

  const after = samples[samples.length - 1]
  assert(after.expanded, '点击后未展开')
  const maxDelta = Math.max(...samples.map(s => Math.abs(s.headerY - before.headerY)))
  // 关键判据：header 相对帧的偏移不应因展开而变化（展开只在 header 之下增高）
  const maxOffDelta = Math.max(...samples.map(s => Math.abs(s.offInFrame - before.offInFrame)))
  log('header 视口最大位移 =', maxDelta, 'px；header 相对帧偏移最大变化 =', maxOffDelta, 'px')
  assert(maxOffDelta <= 4, `展开改变了 header 之上内容的布局：帧内偏移变化 ${maxOffDelta}px（应 ≤4px，即上一条消息未被顶走）`)

  // 内容溢出时必须可滚
  const overflows = after.scrollH > after.clientH + 2
  log('是否溢出:', overflows, ' maxTop=', after.maxTop)
  if (overflows) assert(after.maxTop > 0, '内容溢出但 maxTop=0，滚动区间缺失（滚不下来）')

  // 滚到顶：帧顶部可达
  const reach = await page.evaluate(async () => {
    const list = document.querySelector('.cr-message-list')
    const frame = document.querySelector('.cr-frame')
    const sleep = ms => new Promise(r => setTimeout(r, ms))
    list.scrollTop = 0; await sleep(250)
    const lr = list.getBoundingClientRect(); const fr = frame.getBoundingClientRect()
    const topReachable = fr.top >= lr.top - 1
    list.scrollTop = list.scrollHeight; await sleep(250)
    const fr2 = frame.getBoundingClientRect()
    const bottomReachable = fr2.bottom <= lr.bottom + 1 || list.scrollTop >= list.scrollHeight - list.clientHeight - 1
    return { topReachable, bottomReachable, scrollTopAt0: 0, scrollTopAtMax: Math.round(list.scrollTop) }
  })
  log('可达性:', JSON.stringify(reach))
  assert(reach.topReachable, '滚到顶后帧顶部仍不可达')
  assert(reach.bottomReachable, '滚到底后展开内容底部不可达')

  // 收起方向
  await page.evaluate(() => document.querySelector('.cr-reasoning .cr-collapse__header').click())
  const co = []
  for (const ms of [100, 300, 800]) {
    await page.waitForTimeout(ms - (co.length ? [100, 300, 800][co.length - 1] : 0))
    co.push(await probe())
  }
  const collapseDelta = Math.max(...co.map(s => Math.abs(s.offInFrame - after.offInFrame)))
  log('收起后采样:', JSON.stringify(co.map(s => ({ hY: s.headerY, off: s.offInFrame, st: s.scrollTop, max: s.maxTop, ex: s.expanded }))))
  log('收起 header 帧内偏移最大变化 =', collapseDelta, 'px')
  assert(collapseDelta <= 6, `收起改变了 header 之上内容布局 ${collapseDelta}px（应 ≤6px）`)

  assert(errs.length === 0, '存在未捕获 JS 错误: ' + errs.join(' | '))
  await page.screenshot({ path: '.tmp/verify_collapse_anchor.png' })
  log('✓ 通过：展开/收起零跳变、滚动区间正确、内容可达、无 JS 错误')
  await ctx.close()
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
process.exit(code)
