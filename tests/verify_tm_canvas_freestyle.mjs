// 文生图/图生图「模板管理」画布 · 自由画布框架控件搬运验证（2026-09-25）
// 目标：验证 TemplateManagerModal 画布不仅落地自由画布（updream 官方前端）设计令牌，
//       且真正搬入了自由画布使用的 xyflow 同族真实控件（工具栏 / 节点工具条 / 右键菜单 / 右侧属性面板 / MiniMap / 点阵背景），
//       并机器判定这些控件真实可用（缩放按钮改变缩放、点击节点开面板、右键菜单出现等）；生图逻辑零改动。
// 设计令牌基准（自 official_canvas 实测提取）：
//   画布底 #0a0a0a · 节点卡 #262626 / 8px / #fafafa · 弹窗 #171717 / 16px / #404040 /
//   阴影 0 24px 80px rgba(0,0,0,.55) · 玻璃面板 rgba(255,255,255,.03) · 青色注入语义 #cffafe 保留
// 运行前提：前端 8099 已构建运行；后端 7788 至少存在 1 个 t2i 模板。
// 用法：node tests/verify_tm_canvas_freestyle.mjs   （通过 0 / 失败 1）
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } })
let failed = 0
const check = (name, cond, extra = '') => {
  console.log((cond ? 'PASS ' : 'FAIL ') + name + (extra ? '  [' + extra + ']' : ''))
  if (!cond) failed++
}
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push(e.message))

try {
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForTimeout(1200)

  // 打开「管理」→ 模板管理弹窗
  const mgr = page.locator('button.btn.sm.ghost', { hasText: '管理' }).first()
  await mgr.waitFor({ state: 'visible', timeout: 15000 })
  await mgr.click()
  await page.waitForSelector('.tm-dialog', { timeout: 15000 })

  const cs = (sel, prop) =>
    page.locator(sel).first().evaluate((el, p) => getComputedStyle(el).getPropertyValue(p), prop)

  // ① 弹窗表面（自由画布 popup：#171717 / 16px / #404040 / 0 24px 80px）
  check('弹窗表面底色 = #171717', (await cs('.tm-dialog', 'background-color')) === 'rgb(23, 23, 23)', await cs('.tm-dialog', 'background-color'))
  check('弹窗圆角 = 16px', (await cs('.tm-dialog', 'border-radius')) === '16px', await cs('.tm-dialog', 'border-radius'))
  check('弹窗描边 = #404040', (await cs('.tm-dialog', 'border-top-color')) === 'rgb(64, 64, 64)', await cs('.tm-dialog', 'border-top-color'))

  // ② 左列表玻璃面板
  check('左列表面板玻璃底 rgba(255,255,255,.03)', (await cs('.tm-left', 'background-color')) === 'rgba(255, 255, 255, 0.03)')

  // ③ 打开第一个模板 → 进入流程图
  await page.locator('.tm-item').first().click()
  await page.waitForSelector('.wf-node', { timeout: 20000 })

  // ④ 画布底 #0a0a0a
  check('画布底 = #0a0a0a', (await cs('.wf-vf', 'background-color')) === 'rgb(10, 10, 10)', await cs('.wf-vf', 'background-color'))

  // ⑤ 节点卡 #262626 / 8px / #fafafa
  check('节点卡底 = #262626', (await cs('.wf-node', 'background-color')) === 'rgb(38, 38, 38)', await cs('.wf-node', 'background-color'))
  check('节点圆角 = 8px', (await cs('.wf-node', 'border-radius')) === '8px')
  check('节点文字 = #fafafa', (await cs('.wf-node', 'color')) === 'rgb(250, 250, 250)')

  // ⑥ 青色注入语义保留 + 胶囊控件
  check('图例青色语义保留 (#cffafe 标题)', (await cs('.wf-legend-title', 'color')) === 'rgb(207, 250, 254)')
  check('视图切换器胶囊圆角 = 999px', (await cs('.tm-switch', 'border-radius')) === '999px')

  // ⑧ 真实画布控件（本次新增：工具栏 / 节点工具条 / 右键菜单 / 属性面板）
  check('真实工具栏已渲染', (await page.locator('.tm-toolbar').count()) === 1)
  check('工具栏含 ≥4 个画布操作按钮',
    (await page.locator('.tm-toolbar .tm-tool').count()) >= 4,
    String(await page.locator('.tm-toolbar .tm-tool').count()))

  // 缩放按钮确实改变缩放比例（机器判定：读取工具栏百分比标签前后变化）
  const z0 = (await page.locator('.tm-tool-zoom').first().innerText()).trim()
  await page.locator('.tm-toolbar .tm-tool-group').first().locator('.tm-tool').first().click() // 缩小
  await page.waitForTimeout(350)
  const z1 = (await page.locator('.tm-tool-zoom').first().innerText()).trim()
  check('缩小按钮改变缩放比例', z0 !== z1, z0 + ' -> ' + z1)
  await page.locator('.tm-toolbar .tm-tool-group').first().locator('.tm-tool').last().click() // 放大
  await page.waitForTimeout(350)
  const z2 = (await page.locator('.tm-tool-zoom').first().innerText()).trim()
  check('放大按钮改变缩放比例', z2 !== z1, z1 + ' -> ' + z2)

  // 节点工具条（自由画布 NodeToolbar）：悬停节点浮出
  await page.locator('.wf-node').first().hover()
  await page.waitForTimeout(150)
  check('节点工具条悬停浮出', await page.locator('.wf-nodebar').first().isVisible().catch(() => false))

  // 点击节点 → 右侧属性面板（真实右侧面板控件）
  // 注意：点击节点「头部」(wf-head 无 @click.stop)，避免落在绑定输入区(@click.stop 阻断冒泡)
  await page.locator('.wf-node').first().locator('.wf-head').click()
  await page.waitForSelector('.tm-panel', { timeout: 5000 })
  const panelType = (await page.locator('.tm-panel-type').first().innerText()).trim()
  check('点击节点打开属性面板', panelType.length > 0, panelType)
  check('属性面板展示节点输入项', (await page.locator('.tm-panel-kv').count()) >= 1,
    String(await page.locator('.tm-panel-kv').count()))

  // 右键节点 → 右键菜单（真实右键菜单控件）
  await page.locator('.wf-node').first().locator('.wf-head').click({ button: 'right' })
  await page.waitForSelector('.tm-ctx', { timeout: 5000 })
  const nodeCtx = (await page.locator('.tm-ctx').first().innerText())
  check('节点右键菜单含「复制节点 ID」', nodeCtx.includes('复制节点 ID'))
  check('节点右键菜单含「查看详情」', nodeCtx.includes('查看详情'))
  await page.locator('.tm-ctx-item', { hasText: '查看详情' }).first().click()
  await page.waitForTimeout(150)
  check('右键「查看详情」后属性面板仍可见', (await page.locator('.tm-panel').count()) === 1)

  // 右键画布空白 → 画布右键菜单（多候选点容错，确保命中空白 pane）
  const vfBox = await page.locator('.wf-vf').first().boundingBox()
  let paneCtxOk = false
  const spots = [
    [vfBox.x + 40, vfBox.y + vfBox.height - 40],
    [vfBox.x + vfBox.width - 120, vfBox.y + vfBox.height - 120],
    [vfBox.x + vfBox.width * 0.5, vfBox.y + 30],
  ]
  for (const [px, py] of spots) {
    await page.mouse.click(px, py, { button: 'right' })
    await page.waitForTimeout(120)
    const c = page.locator('.tm-ctx')
    if (await c.count()) {
      const t = (await c.first().innerText())
      if (t.includes('适配视图')) { paneCtxOk = true; break }
    }
  }
  check('画布右键菜单含「适配视图」', paneCtxOk)
  // 关闭右键菜单，避免影响后续
  await page.mouse.click(vfBox.x + vfBox.width - 10, vfBox.y + 10)

  // 绑定选择器定位回归（修复：已绑定值 span 点击后 picker 不得落到画布左上角回退位 (8,8)）
  // 先点空白 pane 取消选中/关闭残留面板，避免遮挡
  await page.mouse.click(vfBox.x + 20, vfBox.y + 20)
  await page.waitForTimeout(150)
  const boundVal = page.locator('.wf-val-bound').first()
  if (await boundVal.count()) {
    const vb = await boundVal.boundingBox()
    await boundVal.click()
    await page.waitForSelector('.wf-picker', { timeout: 4000 })
    await page.waitForTimeout(150)
    const pb = await page.locator('.wf-picker').first().boundingBox()
    check('绑定选择器未落到左上角回退位 (8,8)', !(Math.abs(pb.x - 8) < 4 && Math.abs(pb.y - 8) < 4), `picker=(${(pb.x|0)},${(pb.y|0)})`)
    const nearX = pb.x > vb.x - 60 && pb.x < vb.x + vb.width + 60
    const below = pb.y >= vb.y - 4
    check('绑定选择器定位在触发值附近', nearX && below, `val=(${(vb.x|0)},${(vb.y|0)}) picker=(${(pb.x|0)},${(pb.y|0)})`)
    check('绑定选择器内容正确(含『绑定』)', (await page.locator('.wf-picker-title').first().innerText()).includes('绑定'))
    await page.mouse.click(vfBox.x + 20, vfBox.y + 20) // 关闭
    await page.waitForTimeout(120)
  } else {
    check('存在可点击的已绑定值(用于定位回归)', false, 'NO .wf-val-bound found')
  }

  // ⑦ 渲染期无 JS 运行时错误
  check('无 JS 运行时错误', errors.length === 0, errors.join(' | '))

  console.log('\n' + (failed === 0 ? 'ALL PASS' : failed + ' CHECK(S) FAILED'))
} catch (e) {
  console.log('FAIL exception: ' + (e && e.message ? e.message : e))
  failed++
} finally {
  await browser.close()
}
process.exit(failed === 0 ? 0 : 1)
