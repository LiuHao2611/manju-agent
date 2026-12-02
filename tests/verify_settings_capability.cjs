// 验证：设置 → 能力维度 Tab 前后台功能（正式环境 · 真实后端 7788 + 构建产物 8099）
// 机判：打开 Tab → 设备等四区正确渲染 + 无页面/console 错误
const { chromium } = require('playwright')

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/.tmp/cap_tab.png'

;(async () => {
  const browser = await chromium.launch()
  const page = await browser.newPage({ viewport: { width: 1366, height: 900 } })
  const errors = []
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message))
  page.on('console', (m) => { if (m.type() === 'error') errors.push('console.error: ' + m.text()) })

  const fails = []
  await page.goto(BASE + '/settings', { waitUntil: 'networkidle' }).catch(() => {})
  await page.waitForTimeout(800)

  // 点开「能力维度」Tab
  const tab = page.locator('.el-tabs__item', { hasText: '能力维度' })
  if ((await tab.count()) === 0) { fails.push('找不到「能力维度」Tab'); await browser.close(); report(fails, errors, {}); return }
  await tab.first().click()
  // 等数据加载完成（设备面板或能力维度卡片出现）
  await page.waitForSelector('.cap-card', { timeout: 15000 }).catch(() => {})
  await page.waitForTimeout(500)

  const snap = await page.evaluate(() => {
    const txt = (sel) => { const e = document.querySelector(sel); return e ? e.textContent.trim() : null }
    const all = (sel) => [...document.querySelectorAll(sel)].map((e) => e.textContent.trim())
    return {
      gpu: txt('.device-panel .dev-val'),
      vram: all('.device-panel .dev-val').join(' | '),
      devCaps: all('.device-panel .dev-cap').join(' || '),
      reason: txt('.device-panel .dev-note'),
      onlineTag: txt('.cap-banner .el-tag'),
      capCards: document.querySelectorAll('.cap-card').length,
      capCardNames: all('.cap-card .cap-name'),
      weightSummary: txt('.weight-readiness .wr-summary'),
      weightMissing: all('.weight-readiness .wr-item.missing .wr-name'),
      resCards: document.querySelectorAll('.res-card').length,
      declaredHeader: all('.cap-bucket-h').find((t) => /节点族已声明实现/.test(t)) || null,
    }
  })

  // ---- 机判 ----
  if (!/1660\s*Ti/i.test(snap.vram) && !/1660 Ti/i.test(snap.gpu || '')) {
    if (!/1660 Ti/i.test((snap.gpu || '') + ' ' + (snap.vram || ''))) fails.push('GPU 名称未显示 1660 Ti: ' + JSON.stringify(snap))
  }
  if (!/6\s*GB（6144 MB）/.test(snap.vram)) fails.push('显存显示不正确（应含 6 GB 与 6144 MB）: ' + snap.vram)
  if (!/图像生成/.test(snap.devCaps) || !/✓/.test(snap.devCaps)) fails.push('图像生成未标记可用: ' + snap.devCaps)
  if (!/视频生成/.test(snap.devCaps) || !/✕/.test(snap.devCaps)) fails.push('视频生成未标记不可用: ' + snap.devCaps)
  if (!snap.reason || !/低于视频生成门槛/.test(snap.reason)) fails.push('视频不可行原因未诚实展示: ' + snap.reason)
  if (!snap.onlineTag || !/离线/.test(snap.onlineTag)) fails.push('ComfyUI 在线状态标签异常: ' + snap.onlineTag)
  if (snap.capCards < 6) fails.push('能力维度卡片数 < 6: ' + snap.capCards)
  if (!snap.weightSummary || !/部分权重缺失|缺失/.test(snap.weightSummary)) fails.push('权重就绪摘要未诚实显示缺失: ' + snap.weightSummary)
  if (!snap.weightMissing.some((n) => /ControlNet/.test(n))) fails.push('未显示 ControlNet 权重缺失: ' + JSON.stringify(snap.weightMissing))
  if (snap.resCards < 1) fails.push('资源清单（已声明实现）未渲染: resCards=' + snap.resCards)
  if (!snap.declaredHeader) fails.push('未显示「节点族已声明实现」区块')

  await page.screenshot({ path: SHOT, fullPage: true })
  await browser.close()
  report(fails, errors, snap)
})()

function report(fails, errors, snap) {
  console.log('--- 能力维度 Tab 快照 ---')
  console.log(JSON.stringify(snap, null, 2))
  if (errors.length) { console.log('--- 页面/console 错误 ---'); errors.forEach((e) => console.log('  ' + e)) }
  if (fails.length) { console.log('--- 失败项 ---'); fails.forEach((f) => console.log('  ✗ ' + f)); console.log('RESULT=FAIL'); process.exit(1) }
  if (errors.length) { console.log('RESULT=FAIL(有页面错误)'); process.exit(1) }
  console.log('RESULT=PASS · 能力维度 Tab 前后台渲染正常')
  process.exit(0)
}
