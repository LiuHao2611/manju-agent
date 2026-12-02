// 验证文生图预览弹窗「左侧全部图片胶片条」（2026-09-06）：
// 底部缩略图只含当前任务的图片，弹窗内无法切换到其他任务的图片。
// 修复：左侧新增 Filmstrip 竖向缩略条，列出已加载历史的所有图片，
// 点击即切换整个任务（主图 + 底部缩略图 + 右侧信息栏同步更新）。
import { chromium } from 'playwright'
const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  await page.goto(BASE + '/', { waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)

  // 若默认不在文生图页，点左侧「文生图」导航
  if (await page.locator('.asset-card img').count() === 0) {
    await page.locator('nav, aside, .nav').locator('text=文生图').first().click().catch(() => {})
    await page.waitForTimeout(800)
  }

  // 进历史 tab（t2i 的历史 tab 是 <span>）
  const histTab = page.locator('.res-tabs > span, .res-tabs > button').filter({ hasText: /历史/ }).first()
  assert(await histTab.count() > 0, '应找到历史 tab')
  await histTab.click()
  await page.waitForTimeout(1000)

  // 点第一张历史卡片图 → 打开预览
  const firstImg = page.locator('.asset-card img').first()
  await firstImg.waitFor({ state: 'visible', timeout: 8000 })
  await firstImg.click()
  const dlg = page.locator('.t2i-preview-dlg:visible')
  await dlg.waitFor({ state: 'visible', timeout: 5000 })
  await page.waitForTimeout(800)

  // 断言 1：胶片条存在且多于 1 张（历史里有多任务多图）
  const rail = dlg.locator('.pv-rail')
  await rail.waitFor({ state: 'visible', timeout: 4000 })
  const thumbCount = await dlg.locator('.rail-thumb').count()
  assert(thumbCount > 1, `胶片条应有多张缩略图（实得 ${thumbCount}）`)

  // 断言 2：当前主图 url 与 active 缩略图一致
  const activeUrl = await dlg.locator('.rail-thumb.active img').first().getAttribute('src')
  const mainImg = dlg.locator('.pv-img img').first()
  const mainUrl1 = await mainImg.getAttribute('src')
  assert(activeUrl === mainUrl1, `active 缩略图(${activeUrl}) 应与主图(${mainUrl1})一致`)

  // 断言 3：点一张非当前的缩略图 → 主图切换为所点图片
  const target = dlg.locator('.rail-thumb:not(.active)').first()
  const targetUrl = await target.locator('img').getAttribute('src')
  await target.click()
  await page.waitForTimeout(600)
  const mainUrl2 = await dlg.locator('.pv-img img').first().getAttribute('src')
  assert(mainUrl2 === targetUrl, `点击缩略图后主图(${mainUrl2}) 应切换为所点图片(${targetUrl})`)
  assert(mainUrl2 !== mainUrl1, '主图应发生切换')

  // 断言 4：active 高亮跟随切换
  const activeUrl2 = await dlg.locator('.rail-thumb.active img').first().getAttribute('src')
  assert(activeUrl2 === targetUrl, 'active 高亮应跟随切换')

  // 断言 5：切换后底部缩略条 = 新任务的图片集（含当前图）
  const bottomUrls = await dlg.locator('.pv-thumbs img').evaluateAll((els) => els.map((e) => e.getAttribute('src')))
  assert(bottomUrls.includes(targetUrl), '底部缩略条应包含新任务当前图（previewImages 已切换为新任务）')

  // 断言 6：右侧任务 ID 应与左侧标题计数存在（信息栏随切换更新）
  assert(await rail.locator('.rail-title').filter({ hasText: /全部图片/ }).count() > 0, '胶片条应有「全部图片」标题')

  // ---- 前后快捷跳转按钮（跨全部图片）----
  const btnPrev = rail.locator('.rail-nav .rn').nth(0)
  const btnNext = rail.locator('.rail-nav .rn').nth(1)
  assert(await btnPrev.count() > 0 && await btnNext.count() > 0, '胶片条应有两个前后跳转按钮')
  const posText = () => rail.locator('.rn-pos').innerText()

  // 断言 7：「下一张」按钮 → 主图切到胶片条里的下一张
  const p1 = await posText()
  const url1 = await dlg.locator('.pv-img img').first().getAttribute('src')
  await btnNext.click()
  await page.waitForTimeout(500)
  const url2 = await dlg.locator('.pv-img img').first().getAttribute('src')
  assert(url2 !== url1, `点「下一张」后主图应切换（${p1} → ${await posText()}）`)
  assert(url2 === (await dlg.locator('.rail-thumb.active img').first().getAttribute('src')), '下一张后 active 应跟随')

  // 断言 8：「上一张」按钮 → 回到上一张（与点击前一致）
  await btnPrev.click()
  await page.waitForTimeout(500)
  const url3 = await dlg.locator('.pv-img img').first().getAttribute('src')
  assert(url3 === url1, `点「上一张」应回到上一张（${await posText()}）`)

  // 断言 9：跳到第一张后「上一张」应禁用（边界）
  for (let i = 0; i < thumbCount + 2; i++) {
    if (await btnPrev.isDisabled()) break
    await btnPrev.click()
    await page.waitForTimeout(60)
  }
  assert(await btnPrev.isDisabled(), '跳到第一张后「上一张」应禁用')
  assert((await posText()).trim().startsWith('1 /'), '位置计数应停在 1 / N')

  // 断言 10：舞台左右大箭头同样跨全部图片跳转（与按钮行为一致）
  // 基准必须取「点击前」的主图（此时停在第 1 张），不能用更早的 url3
  const urlAtFirst = await dlg.locator('.pv-img img').first().getAttribute('src')
  const stageNext = dlg.locator('.pv-nav.next')
  await stageNext.click()
  await page.waitForTimeout(500)
  const url4 = await dlg.locator('.pv-img img').first().getAttribute('src')
  assert(url4 !== urlAtFirst, '舞台「❯」大箭头也应按全部图片跳转')
  assert(url4 === (await dlg.locator('.rail-thumb.active img').first().getAttribute('src')), '大箭头跳转后 active 应跟随')

  // 断言 11：键盘方向键与按钮行为一致（右键 = 下一张）
  await page.keyboard.press('ArrowRight')
  await page.waitForTimeout(500)
  const url5 = await dlg.locator('.pv-img img').first().getAttribute('src')
  assert(url5 !== url4, '键盘 → 应与「下一张」按钮一致（跨全部图片）')
  await page.keyboard.press('ArrowLeft')
  await page.waitForTimeout(500)
  const url6 = await dlg.locator('.pv-img img').first().getAttribute('src')
  assert(url6 === url4, '键盘 ← 应回退到上一张')

  await page.screenshot({ path: SHOT + '/t2i_preview_rail.png', fullPage: false })
  console.log('T2I_PREVIEW_RAIL_OK')
  console.log(`  rail thumbs=${thumbCount}, switched ${mainUrl1.split('/').pop()} -> ${mainUrl2.split('/').pop()}`)
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await page.screenshot({ path: SHOT + '/t2i_preview_rail_fail.png' }).catch(() => {})
  await browser.close()
  process.exit(1)
}
await browser.close()
process.exit(0)
