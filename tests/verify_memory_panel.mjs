// -*- coding: utf-8 -*-
/**
 * 记忆与上下文面板（M3/M4）+ 会话库搜索（M5）前端验收。
 * 校验：记忆面板可打开、核心记忆增删、Tab 切换、记录卡片「📝 记笔记」按钮、
 * 会话库搜索框存在。
 * 运行：node tests/verify_memory_panel.mjs
 */
import { chromium } from 'playwright'

const BASE = process.env.BASE || 'http://localhost:8099'
let browser
let failed = 0
let okFlags = []

function check(name, cond) {
  if (cond) { okFlags.push(name); console.log('  ✓', name) }
  else { failed++; console.log('  ✗', name) }
}

async function dumpItems(page, label) {
  const n = await page.locator('.mc-item').count()
  const ids = []
  for (let i = 0; i < n; i++) {
    const id = await page.locator('.mc-item .mci-id').nth(i).textContent().catch(() => '?')
    ids.push(id)
  }
  console.log('   [' + label + '] mc-item 数量=' + n + ' ids=' + JSON.stringify(ids))
}

async function main() {
  browser = await chromium.launch()
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })

  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  // 顶栏记忆按钮
  const memBtn = page.locator('.wb-btn.mem')
  await memBtn.first().waitFor({ state: 'visible', timeout: 15000 })
  check('记忆按钮存在', await memBtn.first().isVisible())

  await memBtn.first().click()
  const dlg = page.locator('.mem-dlg')
  await dlg.waitFor({ state: 'visible', timeout: 5000 })
  check('记忆面板打开', await dlg.isVisible())

  // ---- 核心记忆：新增 ----
  await page.locator('.mc-bar .wb-btn', { hasText: '新增块' }).click()
  await page.locator('.mc-edit input').nth(0).fill('test_profile')
  await page.locator('.mc-edit input').nth(1).fill('测试标题')
  await page.locator('.mc-edit textarea').fill('偏好：冷色调电影感')
  await page.locator('.mc-edit-actions .wb-btn.primary').click()
  await page.waitForTimeout(600)
  await dumpItems(page, '新增后')
  const item = page.locator('.mc-item', { hasText: 'test_profile' })
  check('核心记忆新增可见', await item.count() > 0)

  // ---- 核心记忆：删除（走 useConfirm 确认）----
  await page.locator('.mc-item', { hasText: 'test_profile' }).locator('.mci-actions .wb-btn', { hasText: '删除' }).click()
  // 确认弹窗按钮是 .btn.solid（见 ConfirmDialog.vue），不是 .wb-btn
  const cdMask = page.locator('.cd-mask')
  await cdMask.waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-box .btn.solid').click()
  await cdMask.waitFor({ state: 'hidden', timeout: 5000 })
  // 显式等待目标项消失
  await page.locator('.mc-item', { hasText: 'test_profile' }).first()
    .waitFor({ state: 'detached', timeout: 5000 }).catch(() => {})
  await page.waitForTimeout(300)
  await dumpItems(page, '删除后')
  check('核心记忆删除后消失', await page.locator('.mc-item', { hasText: 'test_profile' }).count() === 0)

  // ---- Tab 切换：本会话 / 笔记 渲染无崩溃 ----
  await page.locator('.mem-tabs button', { hasText: '本会话' }).click()
  await page.waitForTimeout(300)
  check('本会话 Tab 渲染', await page.locator('.mem-session').isVisible())
  await page.locator('.mem-tabs button', { hasText: '笔记' }).click()
  await page.waitForTimeout(300)
  check('笔记 Tab 渲染', await page.locator('.mem-notes').isVisible())

  // 关闭面板
  await page.locator('.mem-head .wb-btn', { hasText: '✕' }).click()
  await page.waitForTimeout(300)
  check('面板可关闭', await dlg.isVisible() === false)

  // ---- 会话库搜索框存在（M5）：需先打开会话库抽屉 ----
  const libBtn = page.locator('.wb-btn', { hasText: '会话库' })
  if (await libBtn.count() > 0) {
    await libBtn.first().click()
    await page.waitForTimeout(300)
  }
  const libSearch = page.locator('.lib-search')
  if (await libSearch.count() > 0) {
    check('会话库搜索框存在', await libSearch.first().isVisible())
    await libSearch.first().fill('测试')
    await page.waitForTimeout(400)
    check('搜索输入不崩溃', true)
  } else {
    check('会话库搜索框存在', false)
  }

  // ---- P0-7 / V10：重命名走自研输入弹窗（非原生 window.prompt）----
  if (await page.locator('.wb-lib-mask').count() === 0) {
    const libBtn2 = page.locator('.wb-btn', { hasText: '会话库' })
    if (await libBtn2.count() > 0) { await libBtn2.first().click(); await page.waitForTimeout(300) }
  }
  // 先清空上文搜索过滤（否则会话列表被过滤为空，找不到重命名按钮）
  const libSearch2 = page.locator('.lib-search')
  if (await libSearch2.count() > 0) { await libSearch2.first().fill(''); await page.waitForTimeout(300) }
  const renameBtn = page.locator('.wb-lib-mask .li-menu button[title="重命名"]').first()
  if (await renameBtn.count() > 0) {
    // 菜单按钮仅在行 hover 时显示，先 hover 行再点
    await page.locator('.wb-lib-mask .lib-item').first().hover().catch(() => {})
    await page.waitForTimeout(200)
    await renameBtn.click({ force: true })
    // 自研 ConfirmDialog 输入模式应出现 .cd-input（原生 prompt 不会有此 DOM）
    const appeared = await page.locator('.cd-box .cd-input').waitFor({ state: 'visible', timeout: 5000 })
      .then(() => true).catch(() => false)
    check('重命名走自研输入弹窗(无原生prompt)', appeared)
    if (appeared) {
      const cancelBtn = page.locator('.cd-box .btn.ghost')
      if (await cancelBtn.count() > 0) await cancelBtn.first().click()
      await page.waitForTimeout(200)
    }
  } else {
    check('重命名走自研输入弹窗(无原生prompt)', false)
  }

  // 前端无报错
  const realErrors = errors.filter((e) => !/favicon|404|net::ERR/.test(e))
  check('前端无 JS 运行时错误', realErrors.length === 0)
  if (realErrors.length) console.log('   errors:', realErrors.slice(0, 3))

  await browser.close()
  console.log('\n' + (failed ? 'FAILED ' + failed : 'MEMORY_PANEL_OK') + ' (' + okFlags.length + ' checks)')
  process.exit(failed ? 1 : 0)
}

main().catch((e) => { console.error(e); process.exit(2) })
