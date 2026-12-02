// 创意工坊·三栏布局与全页文字可选中 端到端验证（2026-09-09）：
//  1) 思考流迁入中栏（.wb-center 第一个子元素 = .think-head）
//  2) 画布迁入右栏（.wb-right 第一个子元素 = .wb-canvas）
//  3) 左栏命中词/缺词保持（.wb-left 内含 .wb-card）
//  4) 全页文字 computed user-select === "text"（覆盖 element-plus 默认 none）
// 运行前提：前端 8099 + 后端 7788 已启动。
// 用法：node tests/verify_workbench_layout.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true, ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })

  // 等三栏主体渲染
  await page.locator('.wb-body').waitFor({ state: 'visible', timeout: 10000 })

  // 1) 思考流迁入中栏
  const centerFirst = await page.locator('main.wb-center > *').first().evaluate(el => el.className || el.tagName)
  console.log('wb-center first child:', centerFirst)
  if (!/\bthink-head\b/.test(centerFirst)) fail('中栏顶部不是思考流（应为 think-head）')

  // 2) 画布迁入右栏
  const rightFirst = await page.locator('aside.wb-right > *').first().evaluate(el => el.className || el.tagName)
  console.log('wb-right first child:', rightFirst)
  if (!/\bwb-canvas\b/.test(rightFirst)) fail('右栏顶部不是画布（应为 wb-canvas）')

  // 3) 左栏命中词+缺词保持
  const leftHas = await page.locator('aside.wb-left .wb-card').count()
  console.log('wb-left .wb-card count:', leftHas)
  if (leftHas < 2) fail('左栏命中词/缺词卡片少于 2')

  // 4) 全页文字 computed user-select === "text"
  const us = await page.locator('.workbench h4').first().evaluate(el => getComputedStyle(el).userSelect)
  console.log('user-select on .workbench h4:', us)
  if (us !== 'text') fail('全页文字 user-select 不是 text，实际=' + us)

  // 5) 按钮 cursor 仍为 pointer（手感不丢失）
  const btnCur = await page.locator('.workbench .wb-btn').first().evaluate(el => getComputedStyle(el).cursor)
  console.log('cursor on .wb-btn:', btnCur)
  if (btnCur !== 'pointer') fail('按钮 cursor 不是 pointer，实际=' + btnCur)

  // 6) 隔离性：去其它页面（如 /projects）不应该有 user-select: text（除非该页面自带）
  //     但因为样式是 scoped（data-v-hash），其它页面不会继承，仅自查工作台生效
  //     这条做抽样：取任意一个元素上的 user-select 看是否一致受 .workbench 限定
  const isolated = await page.locator('.workbench').first().evaluate(el => {
    const css = Array.from(document.styleSheets).flatMap(s => {
      try { return Array.from(s.cssRules) } catch { return [] }
    }).map(r => r.cssText || '').filter(t => /\.workbench\b/.test(t) && /user-select/.test(t))
    return css.length > 0
  })
  console.log('has .workbench user-select rule:', isolated)
  if (!isolated) fail('未检测到 .workbench user-select 规则')

  console.log('layout & user-select verified')
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
}

await browser.close()
if (process.exitCode) {
  console.log('WORKBENCH_LAYOUT_FAIL')
} else {
  console.log('WORKBENCH_LAYOUT_OK')
}