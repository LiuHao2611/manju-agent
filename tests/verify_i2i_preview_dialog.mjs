// 验证图生图放大弹窗与文生图对齐：新增「复制全部」「复制」「实际生成提示词折叠」「文件日期」
// 「模板/风格/润色/张数/调度器」等。端到端：进图生图 → 历史项点开预览 → 截图存证 + 断言关键控件存在。
import { chromium } from 'playwright'
const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1280, height: 720 }, ignoreHTTPCache: true })
// 默认 mode='upscale'（DB 有 2 条 i2i_upscale；img2img/outpaint 等 mode 在 DB 无数据，
// loadHistory 会返回 0 张卡 → 该测试无法点开预览。设 upscale 保证至少 1 张可点）
await ctx.addInitScript(() => { localStorage.setItem('wn_i2i_mode', JSON.stringify({ mode: 'upscale' })) })
const page = await ctx.newPage()
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle' })
  await page.waitForTimeout(1500)
  await page.screenshot({ path: SHOT + '/_i2i_page.png', fullPage: false })

  // 进历史 tab
  const histTab = page.locator('button').filter({ hasText: /编辑历史|历史/ }).first()
  if (await histTab.count() > 0) await histTab.click()
  await page.waitForTimeout(800)
  await page.screenshot({ path: SHOT + '/_i2i_history.png', fullPage: false })

  // 点第一张图（放大预览）：当前结果或历史/回收站
  const firstImg = page.locator('.gen-item img, .asset-grid .cell img').first()
  await firstImg.waitFor({ state: 'visible', timeout: 5000 })
  await firstImg.click()
  await page.waitForTimeout(800)

  const dlg = page.locator('.el-dialog:visible').filter({ hasText: /预览|原图对比|复制全部|生成参数/ }).last()
  await dlg.waitFor({ state: 'visible', timeout: 5000 })

  // 断言关键控件存在
  assert(await dlg.locator('.pv-ico').filter({ hasText: '路径' }).count() > 0, '应有「路径」按钮')
  assert(await dlg.locator('.pv-ico').filter({ hasText: '打开' }).count() > 0, '应有「打开」按钮')
  assert(await dlg.locator('.pv-ico').filter({ hasText: '复制全部' }).count() > 0, '应有「复制全部」按钮（新加）')
  assert(await dlg.locator('.pv-ico').filter({ hasText: /原图对比|关闭对比/ }).count() > 0, '应有「原图对比」按钮')

  // 提示词/负向 block 加复制按钮（对齐 t2i）
  const copyBtns = dlg.locator('.pv-copy')
  const copyCount = await copyBtns.count()
  assert(copyCount >= 1, '提示词/负向词 block 应有「复制」按钮（至少 1 个），实得 ' + copyCount)

  // 顶部 chip 应至少显示 比例/尺寸
  const chips = dlg.locator('.pv-chips .chip')
  const chipCount = await chips.count()
  assert(chipCount >= 2, '顶部 chip 应至少显示比例+尺寸，实得 ' + chipCount)

  // 「实际生成提示词（SD）」折叠（如果有）
  const genSec = dlg.locator('.pv-bt.click').filter({ hasText: /实际生成提示词/ })
  if (await genSec.count() > 0) {
    await genSec.click()
    await page.waitForTimeout(200)
    assert(await dlg.locator('.pv-txt').filter({ hasText: /\S/ }).count() > 0, '展开后实际生成提示词应可见')
  }

  // 「生成参数」grid 应至少有 4 项（文件大小 / 文件日期 / 生成时间 / 任务 ID 之一）
  const gridCells = dlg.locator('.pv-grid .pv-gc')
  const gridCount = await gridCells.count()
  assert(gridCount >= 4, '生成参数 grid 应至少 4 项，实得 ' + gridCount)

  // 截图存证
  await page.screenshot({ path: SHOT + '/i2i_preview_dialog.png', fullPage: false })

  console.log('I2I_PREVIEW_DIALOG_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await page.screenshot({ path: SHOT + '/i2i_preview_dialog_fail.png' }).catch(() => {})
  await browser.close()
  process.exit(1)
}

await browser.close()
process.exit(0)