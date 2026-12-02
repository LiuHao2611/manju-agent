// 验收：词典宇宙视图 · 聚焦态「固定展台」
//
// 用户诉求（2026-09-05）：
//   1. 点击星球后，星球固定在屏幕中心、缩放到固定大小（而非随 galaxyGroup 漂移）
//   2. 达到该聚焦位时才显示胶囊
//   3. 鼠标拖动 -> 旋转「单个」星球（不是转整个星系）
//   4. 放大仍保持聚焦；缩小越过阈值 -> 回到旋转宇宙空间并隐藏胶囊
//
// 运行：node tests/verify_galaxy_focus_stage.mjs（需 8099 前端 + 7788 后端）
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const FOCUS_DISTANCE = 9        // 与组件常量一致
const FOCUS_EXIT_DISTANCE = 16  // 与组件常量一致

const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-webgl'] })
// ignoreHTTPCache：避免浏览器缓存旧 bundle 导致测的是老代码
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, ignoreHTTPCache: true })
const page = await ctx.newPage()
const errs = []
page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()) })
page.on('pageerror', (e) => errs.push('PAGEERR: ' + e.message))

let fail = false
const expect = (c, m) => { if (!c) { console.log('FAIL:', m); fail = true } else console.log('PASS:', m) }

// 读取组件暴露的调试态（相机 / 聚焦 / 星球投影）
const dbg = (fn) => page.evaluate((f) => {
  const el = document.querySelector('.galaxy-canvas')
  const d = el && el.__galaxyDebug
  return d && d[f] ? d[f]() : null
}, fn)

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  await page.locator('.tab', { hasText: '词典浏览' }).first().click()
  await page.waitForTimeout(1600)

  // ---- 0. 前置：概览态未聚焦、无胶囊 ----
  const chipsOverview = await page.locator('.g-chip').count()
  const idxBefore = await dbg('focusedIdx')
  expect(idxBefore === -1, `初始未聚焦（focusedIdx=${idxBefore}）`)
  expect(chipsOverview === 0, `概览态无胶囊（实得 ${chipsOverview}）`)

  // ---- 1. 点击星球标签 -> 进入聚焦 ----
  await page.locator('.g-planet-label').first().click()
  await page.waitForTimeout(2000)  // 等相机 lerp 收敛

  const idxAfter = await dbg('focusedIdx')
  expect(idxAfter >= 0, `点击标签后进入聚焦态（focusedIdx=${idxAfter}）`)
  const fp = await dbg('focusedPlanet')
  console.log('focusedPlanet:', JSON.stringify(fp))

  // ---- 2. 固定缩放：相机到星球距离约等于 FOCUS_DISTANCE ----
  expect(fp && Math.abs(fp.camDistToPlanet - FOCUS_DISTANCE) < 1.0,
    `聚焦后相机到星球距离约等于 ${FOCUS_DISTANCE}（实得 ${fp ? fp.camDistToPlanet.toFixed(2) : 'null'}）`)

  // ---- 3. 固定位置：星球投影落在容器中心 ----
  expect(fp && Math.abs(fp.ndcX) < 0.15 && Math.abs(fp.ndcY) < 0.15,
    `聚焦星球固定在屏幕中心（ndc=${fp ? fp.ndcX.toFixed(3) + ',' + fp.ndcY.toFixed(3) : 'null'}）`)

  // ---- 4. 达到聚焦位 -> 胶囊出现且可见 ----
  const chipsFocus = await page.locator('.g-chip').count()
  expect(chipsFocus > 0, `聚焦后出现词条胶囊（实得 ${chipsFocus}）`)
  const visChips = await page.evaluate(() => [...document.querySelectorAll('.g-chip')]
    .filter((el) => parseFloat(el.style.opacity || '0') > 0.4).length)
  expect(visChips >= 3, `至少 3 个胶囊可见 opacity>0.4（实得 ${visChips}）`)
  await page.screenshot({ path: 'd:/AI/manju_agent/.tmp/galaxy_focus_stage.png' })

  // ---- 5. 拖动 = 旋转单个星球（dragRotY 变，galaxy 整体不转）----
  const rotBefore = await dbg('rotation')
  const dragRotBefore = (await dbg('focusedPlanet')).dragRotY
  const box = await page.locator('.galaxy-canvas').boundingBox()
  const cx = box.x + box.width / 2
  const cy = box.y + box.height / 2
  await page.mouse.move(cx, cy)
  await page.mouse.down()
  for (let i = 1; i <= 10; i++) await page.mouse.move(cx + i * 18, cy)
  await page.mouse.up()
  await page.waitForTimeout(400)
  const fpAfterDrag = await dbg('focusedPlanet')
  const rotAfter = await dbg('rotation')
  console.log('drag: dragRotY', dragRotBefore, '->', fpAfterDrag && fpAfterDrag.dragRotY,
    '| galaxyRot', JSON.stringify(rotBefore), '->', JSON.stringify(rotAfter))
  expect(fpAfterDrag && Math.abs(fpAfterDrag.dragRotY - dragRotBefore) > 0.5,
    `拖动使聚焦星球自转（ΔdragRotY=${fpAfterDrag ? (fpAfterDrag.dragRotY - dragRotBefore).toFixed(3) : 'null'}）`)
  const dRot = Math.abs(rotAfter.y - rotBefore.y) + Math.abs(rotAfter.x - rotBefore.x)
  expect(dRot < 0.02, `聚焦态拖动不再旋转整个星系（ΔgalaxyRot=${dRot.toFixed(4)}）`)

  // ---- 6. 滚轮放大：仍聚焦、相机更近、胶囊仍在 ----
  await page.mouse.move(cx, cy)
  for (let i = 0; i < 3; i++) { await page.mouse.wheel(0, -120); await page.waitForTimeout(120) }
  await page.waitForTimeout(900)
  const fpZoomIn = await dbg('focusedPlanet')
  const idxZoomIn = await dbg('focusedIdx')
  console.log('zoomIn: idx=', idxZoomIn, 'dist=', fpZoomIn && fpZoomIn.camDistToPlanet.toFixed(2))
  expect(idxZoomIn >= 0, `滚轮放大后仍在聚焦态（idx=${idxZoomIn}）`)
  expect(fpZoomIn && fpZoomIn.camDistToPlanet < FOCUS_DISTANCE - 0.3,
    `放大后相机更靠近星球（${fpZoomIn ? fpZoomIn.camDistToPlanet.toFixed(2) : 'null'} < ${FOCUS_DISTANCE}）`)
  const chipsZoomIn = await page.locator('.g-chip').count()
  expect(chipsZoomIn > 0, `放大后胶囊仍在（实得 ${chipsZoomIn}）`)

  // ---- 7. 滚轮缩小越过阈值 -> 退出聚焦、胶囊隐藏 ----
  for (let i = 0; i < 14; i++) { await page.mouse.wheel(0, 120); await page.waitForTimeout(100) }
  await page.waitForTimeout(1400)
  const idxZoomOut = await dbg('focusedIdx')
  const chipsZoomOut = await page.locator('.g-chip').count()
  console.log('zoomOut: idx=', idxZoomOut, 'chips=', chipsZoomOut)
  expect(idxZoomOut === -1, `缩小越过 ${FOCUS_EXIT_DISTANCE} 自动退出聚焦（focusedIdx=${idxZoomOut}）`)
  expect(chipsZoomOut === 0, `退出聚焦后胶囊隐藏（实得 ${chipsZoomOut}）`)
  await page.screenshot({ path: 'd:/AI/manju_agent/.tmp/galaxy_focus_zoomout.png' })

  // ---- 8. 回归：退出后再点另一颗星仍能聚焦（相机再次回到固定展台）----
  await page.locator('.g-planet-label').nth(1).click()
  await page.waitForTimeout(2000)
  const fp2 = await dbg('focusedPlanet')
  console.log('refocus:', JSON.stringify(fp2))
  expect(fp2 && Math.abs(fp2.camDistToPlanet - FOCUS_DISTANCE) < 1.0,
    `再次聚焦仍回到固定缩放（实得 ${fp2 ? fp2.camDistToPlanet.toFixed(2) : 'null'}）`)
  expect(fp2 && Math.abs(fp2.ndcX) < 0.15 && Math.abs(fp2.ndcY) < 0.15,
    `再次聚焦仍固定在屏幕中心（ndc=${fp2 ? fp2.ndcX.toFixed(3) + ',' + fp2.ndcY.toFixed(3) : 'null'}）`)
} catch (e) { console.log('EXC:', e.message, e.stack); fail = true }
if (errs.length) console.log('console errors:', JSON.stringify(errs.slice(0, 3)))
await browser.close()
console.log(fail ? 'FOCUS_STAGE_FAIL' : 'FOCUS_STAGE_OK')
process.exitCode = fail ? 1 : 0
