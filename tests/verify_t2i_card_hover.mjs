// 验收：缩略图卡片 hover 按钮文字白字 + 黑色描边（防落在浅色图片上看不清）。
// 机器判定：按钮 computed text-shadow 含描边偏移、color 为白色；截图保存供人工确认。
// 不动数据库（hover 真实历史卡片即可）。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.res-tabs', { timeout: 10000 })
  await page.locator('.res-tabs span', { hasText: '历史记录' }).click()
  await page.waitForSelector('.asset-card', { timeout: 12000 })
  await page.waitForTimeout(500)

  // 选一张缩略图（任意第一张）并 hover
  const card = page.locator('.asset-card').first()
  await card.waitFor({ state: 'visible' })
  await card.hover()
  await page.waitForTimeout(500) // 等待 .ph-acts opacity 过渡

  // 断言 hover 按钮已显示
  const useBtn = card.locator('.ph-acts .btn', { hasText: '复用参数' })
  const bigBtn = card.locator('.ph-acts .btn', { hasText: '放大' })
  assert(await useBtn.count() > 0, 'hover 应显示「复用参数」按钮')
  assert(await bigBtn.count() > 0, 'hover 应显示「放大」按钮')

  // 断言按钮文字：白字 + 黑色描边（多方向 text-shadow）
  const probe = await useBtn.evaluate((el) => {
    const cs = getComputedStyle(el)
    return {
      color: cs.color,
      textShadow: cs.textShadow,
      opacity: cs.opacity,
      fontWeight: cs.fontWeight,
    }
  })
  // 颜色应为白色 rgb(255, 255, 255)
  assert(/rgb\(\s*255\s*,\s*255\s*,\s*255\s*\)/.test(probe.color), '按钮文字色应为白色，实际：' + probe.color)
  // text-shadow 应含黑色调
  assert(/rgba\(\s*0\s*,\s*0\s*,\s*0/.test(probe.textShadow), '描边应为黑色调，实际：' + probe.textShadow)
  // 四方向 1px 描边偏移（-1px -1px / 1px -1px / -1px 1px / 1px 1px）至少 4 次
  const dirHits = (probe.textShadow.match(/(-1px|1px)\s+(-1px|1px)/g) || []).length
  assert(dirHits >= 4, '应有四方向 1px 描边偏移，实际次数=' + dirHits + ' / ' + probe.textShadow)
  // font-weight 提到 600 增强可读
  assert(probe.fontWeight === '600' || probe.fontWeight === 'bold' || Number(probe.fontWeight) >= 600,
    '按钮字重应 ≥600，实际：' + probe.fontWeight)

  // 截图整张卡片（hover 状态，可见按钮 + 描边效果）
  await card.scrollIntoViewIfNeeded()
  await page.waitForTimeout(150)
  await card.screenshot({ path: SHOT + '/t2i_card_hover_stroke.png' })
  // 再取一张包含两张相邻卡片的对比图（hover 左/右两张以更明显展示效果）
  const cards = page.locator('.asset-card')
  const count = await cards.count()
  if (count >= 2) {
    await cards.nth(0).hover()
    await page.waitForTimeout(300)
    await page.screenshot({
      path: SHOT + '/t2i_cards_hover_compare.png',
      clip: await cards.nth(0).boundingBox().then((b) => ({
        x: Math.max(0, b.x - 20), y: Math.max(0, b.y - 20),
        width: Math.min(900, (b.width + 40) * Math.min(count, 3)),
        height: b.height + 40,
      })),
    })
  }

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('T2I_CARD_HOVER_STROKE_OK')
  console.log('BUTTON_STYLE', JSON.stringify(probe))
} catch (e) {
  console.error(e.message)
  process.exitCode = 1
} finally {
  await browser.close()
}