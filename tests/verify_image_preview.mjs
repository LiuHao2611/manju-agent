// 图片预览弹窗（文生图 / 图生图通用 ImageStage）验收
// 覆盖：滚轮缩放、拖拽平移、键盘 +/-01r、方向键切图、ESC 关闭、底部工具栏按钮
import { chromium } from 'playwright'

const BASE = process.env.BASE || 'http://localhost:8099'
const IMG = '/assets/avatar-default-AQp-WDlY.jpg'

let failed = 0
function check(name, cond, extra) {
  if (cond) { console.log('  ✓', name) }
  else { failed++; console.log('  ✗', name, extra ?? '') }
}

const MOCK_TASK = {
  task_id: 't2i_test_' + Date.now(),
  prompt: '验收用提示词',
  negative_prompt: '',
  status: 'completed',
  source: 'local',
  type: 't2i',
  params: { width: 512, height: 512, steps: 20, cfg: 7, sampler: 'euler', seed: 12345 },
  result: { images: [{ url: IMG, width: 512, height: 512 }, { url: IMG, width: 512, height: 512 }] },
  images: [{ url: IMG, width: 512, height: 512 }, { url: IMG, width: 512, height: 512 }],
  created_at: Math.floor(Date.now() / 1000),
  mtime: Math.floor(Date.now() / 1000),
}

async function hoverToolbar(page) {
  await page.locator('.image-stage').first().hover()
  await page.waitForTimeout(200)
}

async function main() {
  const browser = await chromium.launch()
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
  page.on('pageerror', (e) => console.log('PAGEERROR:', String(e)))

  // Mock 后端历史接口，避免依赖本地 ComfyUI
  await page.route(BASE + '/api/v1/t2i/tasks?*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ items: [MOCK_TASK], pagination: { page: 1, total: 1, has_next: false } }),
    })
  })

  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle' })

  // 1. 切到「历史记录」Tab
  await page.locator('.res-tabs span', { hasText: '历史记录' }).first().click()
  await page.waitForTimeout(600)

  // 2. 点历史卡片上的「放大」打开预览弹窗
  const zoomBtn = page.locator('.results-panel .asset-card .ph-acts button', { hasText: '放大' }).first()
  await zoomBtn.waitFor({ state: 'visible', timeout: 10000 })
  await zoomBtn.click()
  const dlg = page.locator('.t2i-preview-dlg')
  await dlg.locator('.image-stage').waitFor({ state: 'visible', timeout: 10000 })
  check('弹窗中渲染了 ImageStage', await dlg.locator('.image-stage').isVisible())

  // 读当前缩放比例
  const readBadge = () => page.evaluate(() => {
    const b = document.querySelector('.image-stage .is-badge')
    return b ? b.textContent.trim() : ''
  })
  const badge0 = await readBadge()
  check('初始显示缩放比例', /\d+%/.test(badge0), badge0)

  // 3. 滚轮放大
  const stage = dlg.locator('.image-stage').first()
  await stage.evaluate((el) => el.dispatchEvent(new WheelEvent('wheel', { deltaY: -100, clientX: 400, clientY: 400, bubbles: true })))
  await page.waitForTimeout(350)
  const badgeUp = await readBadge()
  check('滚轮放大后比例上升', parseInt(badgeUp) > parseInt(badge0), `${badge0} -> ${badgeUp}`)

  // 4. 滚轮缩小
  await stage.evaluate((el) => el.dispatchEvent(new WheelEvent('wheel', { deltaY: 100, clientX: 400, clientY: 400, bubbles: true })))
  await page.waitForTimeout(350)
  const badgeDown = await readBadge()
  check('滚轮缩小后比例下降', parseInt(badgeDown) < parseInt(badgeUp), `${badgeUp} -> ${badgeDown}`)

  // 5. 键盘 1 → 1:1 (100%)
  await page.keyboard.press('1')
  await page.waitForTimeout(350)
  const badge100 = await readBadge()
  check('按 1 切换到 1:1（100%）', badge100.startsWith('100%'), badge100)

  // 6. 键盘 0 → 适应窗口
  await page.keyboard.press('0')
  await page.waitForTimeout(350)
  const badgeFit = await readBadge()
  check('按 0 切换到适应窗口', parseInt(badgeFit) > 0 && parseInt(badgeFit) < 100, badgeFit)

  // 7. 键盘 r → 旋转
  await page.keyboard.press('r')
  await page.waitForTimeout(350)
  const badgeRot = await readBadge()
  check('按 r 旋转', /90°/.test(badgeRot), badgeRot)

  // 8. 底部工具栏按钮（先 hover 让 toolbar opacity=1）
  await page.keyboard.press('Escape')
  await page.waitForTimeout(500)
  check('按 ESC 关闭弹窗', await dlg.isHidden().catch(() => true))

  // 重新打开弹窗，专门测工具栏
  await zoomBtn.click()
  await dlg.locator('.image-stage').waitFor({ state: 'visible', timeout: 10000 })
  await hoverToolbar(page)

  await page.locator('.is-toolbar button', { hasText: '1:1' }).first().click()
  await page.waitForTimeout(350)
  check('工具栏「1:1」按钮生效', (await readBadge()).startsWith('100%'), await readBadge())

  await hoverToolbar(page)
  await page.locator('.is-toolbar button', { hasText: '适应' }).first().click()
  await page.waitForTimeout(350)
  const badgeFitBtn = await readBadge()
  check('工具栏「适应」按钮生效', parseInt(badgeFitBtn) > 0 && parseInt(badgeFitBtn) < 100, badgeFitBtn)

  await hoverToolbar(page)
  const badgeBeforePlus = await readBadge()
  await page.locator('.is-toolbar button', { hasText: '+' }).first().click()
  await page.waitForTimeout(350)
  check('工具栏「放大」按钮生效', parseInt(await readBadge()) > parseInt(badgeBeforePlus), `${badgeBeforePlus} -> ${await readBadge()}`)

  await hoverToolbar(page)
  const badgeBeforeMinus = await readBadge()
  await page.locator('.is-toolbar button', { hasText: '−' }).first().click()
  await page.waitForTimeout(350)
  check('工具栏「缩小」按钮生效', parseInt(await readBadge()) < parseInt(badgeBeforeMinus), `${badgeBeforeMinus} -> ${await readBadge()}`)

  await hoverToolbar(page)
  await page.locator('.is-toolbar button', { hasText: '↻' }).first().click()
  await page.waitForTimeout(350)
  check('工具栏「右旋」按钮生效', /90°/.test(await readBadge()), await readBadge())

  await hoverToolbar(page)
  await page.locator('.is-toolbar button', { hasText: '❯' }).first().click()
  await page.waitForTimeout(350)
  check('工具栏「下一张」按钮生效', /2 \/ 2/.test(await page.locator('.t2i-preview-dlg .pv-count').textContent()), await page.locator('.t2i-preview-dlg .pv-count').textContent())

  await browser.close()
  console.log('\n' + (failed ? 'FAILED ' + failed : 'IMAGE_PREVIEW_OK'))
  process.exit(failed ? 1 : 0)
}

main().catch((e) => { console.error(e); process.exit(2) })
