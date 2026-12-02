// 验收「历史记录列表模式」优化（文生图 + 图生图）：
//   [1] 文生图：切到列表模式后渲染高信息密度行（提示词**全文**，不再 14 字截断）
//   [2] 文生图：行内参数 chips（步数/CFG/采样器/调度/种子…）与元信息 chips（尺寸/模型/大小/耗时/平台/任务…）
//   [3] 文生图：操作按钮常显（不需要 hover 才出现）
//   [4] 加载动画：首次加载显示「几条线」动画（拦截接口延迟 1.2s 抓取），加载完动画消失
//   [5] 「加载更多」进行中：列表不消失，底部内联线条动画
//   [6] 图生图：布局切换器存在 + 列表模式行渲染（含模式角标 / 参数 chips）
// 机器判定：断言失败抛错 + 非零退出码；只读测试，不做任何写操作。

import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

async function apiItems(type) {
  const r = await fetch(BASE + '/api/v1/t2i/tasks?page=1&size=40&type=' + type)
  const j = await r.json()
  return (j && j.data && j.data.items) || []
}

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1680, height: 950 } })
const page = await ctx.newPage()
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

const LIST_BTN = '.res-tabs .layout-switcher .layout-btn >> nth=3'

try {
  // ===================== 文生图 =====================
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.t2i', { timeout: 10000 })
  await page.waitForTimeout(1200)

  const t2iItems = await apiItems('t2i_local')
  assert(t2iItems.length > 0, '文生图历史库应有数据（否则无法验收列表模式）')

  // 切到历史记录 → 列表模式
  await page.locator('.res-tabs').first().locator('span', { hasText: '历史记录' }).click()
  await page.waitForSelector('.res-tabs .layout-switcher', { timeout: 6000 })
  await page.locator(LIST_BTN).click()
  await page.waitForSelector('.hist-rows .lrow', { timeout: 8000 })

  const rows = await page.locator('.hist-rows .lrow').count()
  assert(rows > 0, '列表模式应渲染行（.lrow），实际 ' + rows)

  // [1] 提示词全文（不再被 slice(0,14) 截断）
  const promptText = (await page.locator('.hist-rows .lrow').first().locator('.lrow-prompt').innerText()).trim()
  assert(promptText.length > 30, '列表行应展示完整提示词（>30 字），实际长度 ' + promptText.length + '：' + promptText)
  assert(promptText.endsWith('…') === false || promptText.length > 60,
    '列表行提示词不应再被 14 字硬截断：' + promptText)
  const apiPrompts = t2iItems.map((i) => String(i.prompt || '').trim()).filter(Boolean)
  assert(apiPrompts.some((p) => p.startsWith(promptText.slice(0, 20))),
    '列表行提示词应为后端真实提示词（前缀匹配失败）：' + promptText.slice(0, 20))
  // 后端存在超长提示词时，列表行必须至少有一行给出全文（>60 字），证明未截断
  const longest = Math.max(0, ...apiPrompts.map((p) => p.length))
  if (longest > 60) {
    const anyLong = await page.locator('.hist-rows .lrow .lrow-prompt').evaluateAll(
      (els) => els.some((el) => (el.textContent || '').trim().length > 60)
    )
    assert(anyLong, '存在超长提示词（后端最长 ' + longest + ' 字）时，列表行应展示完整长文本')
  }

  // [2] chips：参数 + 元信息
  const chipText = await page.locator('.hist-rows .lrow').first().locator('.lrow-chips').innerText()
  const chipCount = await page.locator('.hist-rows .lrow').first().locator('.lrow-chips .lc').count()
  assert(chipCount >= 4, '列表行 chips 应 >= 4 个（参数+元信息），实际 ' + chipCount + '：' + chipText)
  for (const key of ['步数', 'CFG', '尺寸', '平台']) {
    assert(chipText.includes(key), `chips 应包含「${key}」：` + chipText)
  }
  // 时间 / 状态
  const headText = await page.locator('.hist-rows .lrow').first().locator('.lrow-head').innerText()
  assert(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(headText), '列表行应显示生成时间：' + headText)

  // [3] 操作按钮常显（可见且无需 hover）
  const acts = page.locator('.hist-rows .lrow').first().locator('.lrow-acts button')
  const actCount = await acts.count()
  assert(actCount >= 2, '列表行操作按钮应 >= 2 个，实际 ' + actCount)
  assert(await acts.first().isVisible(), '列表行操作按钮应常显（不需要 hover）')
  const actTexts = await acts.allInnerTexts()
  assert(actTexts.some((t) => t.includes('复用参数')), '应有「复用参数」按钮：' + JSON.stringify(actTexts))

  await page.screenshot({ path: SHOT + '/t2i_history_list_view.png' })

  // [4] 首次加载动画：刷新页面构造「历史为空 + 接口延迟」的首屏加载态
  await page.route('**/api/v1/t2i/tasks*', async (route) => {
    await new Promise((res) => setTimeout(res, 1500))
    await route.continue()
  })
  await page.reload({ waitUntil: 'domcontentloaded' })
  await page.waitForSelector('.t2i', { timeout: 10000 })
  await page.locator('.res-tabs').first().locator('span', { hasText: '历史记录' }).click()
  await page.waitForSelector('.ll-wrap', { timeout: 6000 })
  const llLines = await page.locator('.ll-wrap .ll-line').count()
  assert(llLines >= 3, '首次加载应显示「几条线」加载动画（>=3 条），实际 ' + llLines)
  const llBox = await page.locator('.ll-wrap .ll-line').first().boundingBox()
  assert(llBox && llBox.width > 20, '加载线条应有实际宽度（可见动画）')
  await page.screenshot({ path: SHOT + '/t2i_history_loading_lines.png' })
  // 加载完成后动画消失、行出现
  await page.waitForSelector('.hist-rows .lrow', { timeout: 15000 })
  await page.waitForFunction(() => !document.querySelector('.ll-wrap'), null, { timeout: 15000 })

  // [5] 「加载更多」进行中：列表不消失 + 底部内联线条动画
  const before = await page.locator('.hist-rows .lrow').count()
  const moreBtn = page.locator('.load-more .lm-btn', { hasText: '加载更多' })
  assert(await moreBtn.count() > 0, '历史 236 条 / 每批 40 条，应存在「加载更多」按钮')
  await moreBtn.click()
  await page.waitForSelector('.lm-loading .ll-line', { timeout: 6000 })
  const lmLines = await page.locator('.lm-loading .ll-line').count()
  assert(lmLines >= 2, '「加载更多」应有内联线条动画，实际 ' + lmLines)
  const during = await page.locator('.hist-rows .lrow').count()
  assert(during === before, '「加载更多」时已有列表不应消失（加载前 ' + before + ' 行，加载中 ' + during + ' 行）')
  await page.waitForFunction((n) => document.querySelectorAll('.hist-rows .lrow').length > n, before, { timeout: 20000 })
  await page.unroute('**/api/v1/t2i/tasks*')

  // ===================== 图生图 =====================
  await page.addInitScript(() => {
    localStorage.setItem('wn_i2i_gen_method', 'local')
    localStorage.setItem('wn_i2i_mode', 'upscale')
  })
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.i2i', { timeout: 10000 })
  await page.waitForTimeout(1200)

  await page.locator('.i2i .res-tabs').first().locator('button', { hasText: '编辑历史' }).click()
  await page.waitForSelector('.i2i .res-tabs .layout-switcher', { timeout: 6000 })
  await page.locator('.i2i .res-tabs .layout-switcher .layout-btn').nth(3).click()
  await page.waitForSelector('.i2i .hist-rows .lrow', { timeout: 8000 })

  const i2iRows = await page.locator('.i2i .hist-rows .lrow').count()
  assert(i2iRows > 0, '图生图列表模式应渲染行，实际 ' + i2iRows)
  const i2iChipText = await page.locator('.i2i .hist-rows .lrow').first().locator('.lrow-chips').innerText()
  assert(i2iChipText.includes('尺寸') || i2iChipText.includes('模型'), '图生图行应有元信息 chips：' + i2iChipText)
  const i2iMode = await page.locator('.i2i .hist-rows .lrow').first().locator('.lrow-mode').count()
  assert(i2iMode >= 1, '图生图列表行应显示模式角标（如「高清放大」）')
  const i2iActs = await page.locator('.i2i .hist-rows .lrow').first().locator('.lrow-acts button').allInnerTexts()
  assert(i2iActs.some((t) => t.includes('载入参数')), '图生图行应有「载入参数」按钮：' + JSON.stringify(i2iActs))
  await page.screenshot({ path: SHOT + '/i2i_history_list_view.png' })

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('HISTORY_LIST_VIEW_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await page.screenshot({ path: SHOT + '/history_list_view_fail.png' }).catch(() => {})
  process.exitCode = 1
} finally {
  await browser.close()
}
