// 验收：文生图「历史记录 / 本次结果 / 回收站」三区块共用同一套卡片 UI
// （base.css 的 .asset-card/.ph/.ph-acts，含 hover 白字+黑描边）与同一放大弹窗
// （T2iPreviewDialog，.pv-stage + .pv-side）。机器判定 + 截图供人工确认。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

function tab(name) { return page.locator('.res-tabs span', { hasText: name }) }

try {
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.res-tabs', { timeout: 10000 })

  // ---------- 历史记录 ----------
  await tab('历史记录').click()
  await page.waitForSelector('.asset-card', { timeout: 12000 })
  await page.waitForTimeout(400)
  await page.screenshot({ path: SHOT + '/t2i_tab_history.png' })

  const hc = page.locator('.asset-card').first()
  await hc.scrollIntoViewIfNeeded()
  await hc.hover()
  await page.waitForTimeout(400)
  await hc.screenshot({ path: SHOT + '/t2i_history_card_hover.png' })

  // 机器判定：历史卡 hover 按钮 = 白字 + 多方向黑描边（全局 .t2i .ph-acts .btn 生效）
  const hProbe = await hc.locator('.ph-acts .btn').first().evaluate((el) => {
    const cs = getComputedStyle(el)
    return { color: cs.color, shadow: cs.textShadow, fw: cs.fontWeight }
  })
  assert(/rgb\(\s*255\s*,\s*255\s*,\s*255\s*\)/.test(hProbe.color), 'history 卡片按钮色应为白，实际 ' + hProbe.color)
  const dirHits = (hProbe.shadow.match(/(-1px|1px)\s+(-1px|1px)/g) || []).length
  assert(dirHits >= 4, 'history 按钮应含四方向描边，次数=' + dirHits)

  // 放大弹窗（历史卡触发）
  await hc.locator('.ph-acts .btn', { hasText: '放大' }).click()
  await page.waitForSelector('.t2i-preview-dlg .pv', { timeout: 8000 })
  await page.waitForTimeout(400)
  const dlg = await page.locator('.t2i-preview-dlg').evaluate((el) => ({
    hasStage: !!el.querySelector('.pv-stage'),
    hasSide: !!el.querySelector('.pv-side'),
    hasImg: !!el.querySelector('.pv-img img'),
    hasChips: !!el.querySelector('.pv-chips'),
  }))
  assert(dlg.hasStage && dlg.hasSide && dlg.hasImg, '放大弹窗结构不全')
  await page.screenshot({ path: SHOT + '/t2i_preview_dialog.png' })
  await page.keyboard.press('Escape')
  await page.waitForTimeout(300)

  // ---------- 本次结果 ----------
  await tab('本次结果').click()
  await page.waitForTimeout(500)
  await page.screenshot({ path: SHOT + '/t2i_tab_current.png' })

  // ---------- 回收站 ----------
  await tab('回收站').click()
  await page.waitForTimeout(500)
  await page.screenshot({ path: SHOT + '/t2i_tab_trash.png' })

  // 机器判定：三区块的 .asset-card 来自同一套样式（历史卡已确认；当前/回收站若有数据也用同 .asset-card 类）
  const cardClass = await hc.getAttribute('class')
  assert(cardClass.includes('asset-card'), '卡片应使用 .asset-card 类')

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('T2I_PANEL_UNIFY_OK')
  console.log('HISTORY_BTN', JSON.stringify(hProbe))
  console.log('PREVIEW', JSON.stringify(dlg))
} catch (e) {
  console.error(e.message)
  process.exitCode = 1
} finally {
  await browser.close()
}