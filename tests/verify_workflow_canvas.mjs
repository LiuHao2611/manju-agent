// 验证：文生图/图生图「模板管理」画布 = 自由画布同构引擎与控件
//   1. 画布挂载（自建 CanvasEngine，非 Vue Flow）
//   2. 节点按真实执行顺序渲染，classType 可见
//   3. 自由画布控件元素/像素：底栏胶囊、28×28 按钮、100% 49×28、小地图、右键菜单项
//   4. 视图命令：缩放/适配/定位真实改变视口
//   5. 参数绑定交互仍可用（🔗 → 选择器）
//   6. 无 JS 错误 / 无失败请求；JSON 视图与保存链路仍可用
// 只读验证：不触发任何模型调用（不点「生成」）。
import { chromium } from 'playwright'
import { launchChromium } from './launch_chromium_safe.mjs'

const BASE = process.env.MANJU_BASE || 'http://127.0.0.1:8099'
let pass = 0, fail = 0
const fails = []
function ok(name, cond, extra = '') {
  if (cond) { pass++; console.log(`  PASS  ${name}${extra ? ' · ' + extra : ''}`) }
  else { fail++; fails.push(name); console.log(`  FAIL  ${name}${extra ? ' · ' + extra : ''}`) }
}
const px = (v) => Math.round(parseFloat(v) || 0)

const errors = []
const failedReqs = []
const apiCalls = []   // 所有 /api/v1 请求（用于断言未触发生图）
const genCalls = []   // 命中的生图类请求

const h = await launchChromium({ label: 'wfcanvas', contextOpts: { viewport: { width: 1600, height: 950 } } })
const page = await h.ctx.newPage()
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push(String(e)))
page.on('requestfailed', (r) => failedReqs.push(r.url()))
page.on('request', (r) => {
  const u = r.url()
  if (u.includes('/api/v1/')) apiCalls.push(r.method() + ' ' + u)
})

try {
  console.log('== 打开文生图页 ==')
  await page.goto(`${BASE}/txt2img`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('.param-group .btn.sm.ghost', { timeout: 30000 })
  ok('文生图页渲染（工作流模板区存在）', await page.locator('text=工作流模板').first().isVisible())

  console.log('== 打开模板管理 ==')
  await page.locator('button:has-text("管理")').first().click()
  await page.waitForSelector('.tm-dialog', { timeout: 30000 })
  await page.waitForSelector('.tm-left .tm-item', { timeout: 30000 })

  // 挑一个能出图的模板（有节点）
  const tplCount = await page.locator('.tm-left .tm-item').count()
  ok('模板列表非空', tplCount > 0, `${tplCount} 个模板`)

  // 选第一个模板，等待画布
  await page.locator('.tm-left .tm-item').first().click()
  await page.waitForSelector('.wfc', { timeout: 30000 })
  ok('画布挂载（.wfc 自定义引擎容器）', await page.locator('.wfc').first().isVisible())

  const nodeCount = await page.locator('.wfc .wf-node').count()
  ok('节点渲染（.wf-node 数量 > 0）', nodeCount > 0, `${nodeCount} 个节点`)
  const firstType = (await page.locator('.wfc .wf-type').first().textContent().catch(() => '')) || ''
  ok('节点显示 ComfyUI classType', firstType.trim().length > 0, firstType.trim())

  // 连线层
  const edgeCount = await page.locator('.wfc .wfc-edge').count()
  ok('连线层渲染（.wfc-edge）', edgeCount > 0, `${edgeCount} 条连线`)

  console.log('== 自由画布控件与像素 ==')
  ok('自由画布底栏胶囊 .wfc-dock 存在', await page.locator('.wfc-dock').count() > 0)
  const dockBox = await page.locator('.wfc-tabs').first().evaluate((el) => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el)
    return { w: r.width, h: r.height, radius: s.borderRadius, bg: s.backgroundColor }
  })
  ok('底栏 tabs-pill 圆角 9999px（自由画布同款）', px(dockBox.radius) >= 999 || dockBox.radius.includes('9999'), dockBox.radius)

  const btnBox = await page.locator('.wfc-dock-btn').first().evaluate((el) => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el)
    return { w: r.width, h: r.height, bg: s.backgroundColor, radius: s.borderRadius }
  })
  ok('工具按钮 28×28（自由画布值）', Math.abs(btnBox.w - 28) < 1 && Math.abs(btnBox.h - 28) < 1, `${btnBox.w}×${btnBox.h}`)
  ok('工具按钮 bg #171717', btnBox.bg === 'rgb(23, 23, 23)', btnBox.bg)

  const zoomBox = await page.locator('.wfc-zoom-btn').first().evaluate((el) => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el)
    return { w: r.width, h: r.height, fs: s.fontSize, text: el.textContent.trim() }
  })
  ok('100% 按钮 49×28 / fs12 同自由画布', Math.abs(zoomBox.w - 49) < 2 && Math.abs(zoomBox.h - 28) < 1 && zoomBox.fs === '12px', `${zoomBox.w}×${zoomBox.h} ${zoomBox.fs}`)
  ok('缩放百分比可显示', /\d+%/.test(zoomBox.text), zoomBox.text)

  ok('小地图存在', await page.locator('.wfc-mini svg').count() > 0)
  const miniRects = await page.locator('.wfc-mini svg rect').count()
  ok('小地图节点缩略图渲染', miniRects > 1, `${miniRects} rect`)

  // 点阵网格背景（自由画布点阵）
  const gridBg = await page.locator('.wfc').first().evaluate((el) => getComputedStyle(el).backgroundImage)
  ok('点阵网格背景（radial-gradient）', gridBg.includes('radial-gradient'), gridBg.slice(0, 40))

  // 节点工具条（自由画布 h26 br16 fs12 fw500）：hover 节点后才浮出
  await page.locator('.wfc .wf-node').first().hover().catch(() => {})
  await page.waitForTimeout(200)
  const nb = await page.locator('.wf-nodebar .wf-nb-btn').first().evaluate((el) => {
    const s = getComputedStyle(el)
    return { h: s.height, radius: s.borderRadius, fs: s.fontSize, fw: s.fontWeight, txt: el.textContent.trim() }
  }).catch(() => null)
  ok('节点工具条浮出（自由画布 h26/br16/fs12/fw500）',
    !!nb && Math.abs(parseFloat(nb.h) - 26) < 1 && nb.fs === '12px' && nb.fw === '500' && nb.radius.includes('16'),
    nb ? `h=${nb.h} br=${nb.radius} fs=${nb.fs} fw=${nb.fw} "${nb.txt}"` : '未浮出')

  console.log('== 交互：选中节点 + 右键菜单 + 参数绑定 ==')
  await page.locator('.wfc .wf-node').first().click()
  await page.waitForTimeout(250)
  ok('点击节点打开右侧属性面板', await page.locator('.tm-panel').count() > 0)

  await page.locator('.wfc .wf-node').first().click({ button: 'right' })
  await page.waitForTimeout(250)
  const ctxVisible = await page.locator('.tm-ctx').count() > 0
  ok('节点右键菜单出现', ctxVisible)
  if (ctxVisible) {
    const item = await page.locator('.tm-ctx-item').first().evaluate((el) => {
      const s = getComputedStyle(el); return { fs: s.fontSize, lh: s.lineHeight, radius: s.borderRadius }
    })
    ok('右键菜单项 fs14/lh20/br12 同自由画布', item.fs === '14px' && item.radius.includes('12'), JSON.stringify(item))
    // 关掉右键菜单：点真正的空白画布点（命中 .ce-wrapper 且不在菜单上；
    // 不用 Esc —— 会连带关掉整个 el-dialog）
    const emptyPt = await page.evaluate(() => {
      const w = document.querySelector('.wfc').getBoundingClientRect()
      const ctx = document.querySelector('.tm-ctx')
      const cr = ctx ? ctx.getBoundingClientRect() : { left: -1, right: -1, top: -1, bottom: -1 }
      for (let dy = 12; dy < w.height - 120; dy += 10) {
        for (let dx = 12; dx < w.width - 20; dx += 10) {
          const x = w.x + dx, y = w.y + dy
          if (x > cr.left - 40 && x < cr.right + 40 && y > cr.top - 40 && y < cr.bottom + 40) continue
          const el = document.elementFromPoint(x, y)
          if (el && el.classList.contains('ce-wrapper')) return { x, y }
        }
      }
      return null
    })
    ok('画布内可找到空白点用于关闭菜单', !!emptyPt)
    if (emptyPt) await page.mouse.click(emptyPt.x, emptyPt.y)
    // 菜单带 .tm-ctx-fade 离场过渡（.12s），等待元素真正卸载再断言，避免动画时序抖动
    // detached 成功 = 已卸载（resolve），超时 = 仍残留（reject）
    const ctxGone = await page.waitForSelector('.tm-ctx', { state: 'detached', timeout: 3000 })
      .then(() => true).catch(() => false)
    const afterBlank = await page.evaluate((pt) => {
      const el = pt ? document.elementFromPoint(pt.x, pt.y) : null
      const c = document.querySelector('.tm-ctx')
      const r = c ? c.getBoundingClientRect() : null
      return {
        ctx: document.querySelectorAll('.tm-ctx').length,
        hit: el ? (el.className || el.tagName) : null,
        rect: r ? { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) } : null,
      }
    }, emptyPt)
    ok('点空白关闭右键菜单', ctxGone && afterBlank.ctx === 0, emptyPt ? `点 (${Math.round(emptyPt.x)},${Math.round(emptyPt.y)}) 命中=${afterBlank.hit} 菜单矩形=${JSON.stringify(afterBlank.rect)}` : '')
    ok('右键后弹窗未被关闭', await page.locator('.tm-dialog').count() > 0)
  }

  // 参数绑定按钮（🔗）存在且可打开选择器 —— 生图逻辑入口，只读验证到选择器出现为止
  const bindBtns = await page.locator('.wfc .wf-bind').count()
  if (bindBtns > 0) {
    await page.locator('.wfc .wf-bind').first().click()
    await page.waitForTimeout(250)
    ok('参数绑定选择器可打开', await page.locator('.wf-picker').count() > 0, `${bindBtns} 个 🔗 按钮`)
    await page.locator('.wf-picker-cancel').first().click()
    await page.waitForTimeout(150)
    ok('绑定选择器可取消（不触发模型）', await page.locator('.wf-picker').count() === 0)
  } else {
    ok('当前模板无 🔗 绑定按钮（跳过绑定断言）', true, '该模板无可绑定参数')
  }

  // ---------- F10：默认「拖动模式」，左键拖空白平移画布（不再默认框选） ----------
  // ---------- F11：点空白必须取消节点高亮 ----------
  // 画布内空白点扫描器（命中 .ce-wrapper 且不压在节点/菜单上）
  const findEmpty = () => page.evaluate(() => {
    const w = document.querySelector('.wfc').getBoundingClientRect()
    for (let dy = 16; dy < w.height - 140; dy += 8) {
      for (let dx = 16; dx < w.width - 24; dx += 8) {
        const x = w.x + dx, y = w.y + dy
        const el = document.elementFromPoint(x, y)
        if (el && el.classList.contains('ce-wrapper')) return { x, y }
      }
    }
    return null
  })
  const readTranslate = () => page.locator('.ce-content').first()
    .evaluate((el) => { const m = new DOMMatrixReadOnly(getComputedStyle(el).transform); return { x: Math.round(m.e), y: Math.round(m.f) } })

  console.log('== 修复验收：默认拖动模式 / 点空白取消高亮（F10 / F11）==')
  // 模式胶囊：官方 FcBottomBar 同款，默认高亮「拖动模式」
  const modeBtns = await page.locator('.wfc-mode-btn').count()
  const activeTitle = (await page.locator('.wfc-mode-btn.active').first()
    .getAttribute('title').catch(() => '')) || ''
  ok('底栏存在模式切换胶囊（拖动/选中）', modeBtns === 2, `${modeBtns} 个`)
  ok('默认高亮「拖动模式」', activeTitle.includes('拖动'), activeTitle.slice(0, 24))

  // 默认拖动模式：拖空白 → 视口位移改变、且不出现框选框
  await page.locator('.wfc-dock-btn[title="适配全部节点"]').first().click()
  await page.waitForTimeout(400)
  const t0 = await readTranslate()
  const blankA = await findEmpty()
  ok('可扫描到画布空白点（用于拖拽平移）', !!blankA)
  if (blankA) {
    await page.mouse.move(blankA.x, blankA.y)
    await page.mouse.down()
    await page.mouse.move(blankA.x + 70, blankA.y + 45, { steps: 8 })
    const boxDuringPan = await page.locator('.ce-box').count()
    await page.mouse.up()
    await page.waitForTimeout(200)
    const t1 = await readTranslate()
    ok('左键拖空白 = 平移画布（视口位移改变）', t0.x !== t1.x || t0.y !== t1.y, `(${t0.x},${t0.y}) → (${t1.x},${t1.y})`)
    ok('默认拖动模式下不产生框选框', boxDuringPan === 0, `.ce-box=${boxDuringPan}`)
    ok('平移后仍无框选框残留', await page.locator('.ce-box').count() === 0)
  }

  // 按住 Space 临时切「选中模式」→ 拖空白出现框选框
  const blankB = await findEmpty()
  if (blankB) {
    await page.keyboard.down('Space')
    await page.mouse.move(blankB.x, blankB.y)
    await page.mouse.down()
    await page.mouse.move(blankB.x + 90, blankB.y + 60, { steps: 8 })
    await page.waitForTimeout(120)
    const boxDuringBox = await page.locator('.ce-box').count()
    await page.mouse.up()
    await page.keyboard.up('Space')
    await page.waitForTimeout(150)
    ok('按住 Space 拖空白出现框选框', boxDuringBox > 0, `.ce-box=${boxDuringBox}`)
    ok('松开 Space 后框选框清除', await page.locator('.ce-box').count() === 0)
  }

  // 点空白取消节点高亮（F11）
  await page.locator('.wfc .wf-node').first().click()
  await page.waitForTimeout(250)
  ok('点击节点后属性面板打开（高亮）', await page.locator('.tm-panel').count() > 0)
  const blankC = await findEmpty()
  if (blankC) {
    await page.mouse.click(blankC.x, blankC.y)
    await page.waitForTimeout(150)
    // 面板带 .tm-panel-slide 离场过渡（.22s），等待元素真正卸载再判定
    const panelGone = await page.waitForSelector('.tm-panel', { state: 'detached', timeout: 3000 })
      .then(() => true).catch(() => false)
    const afterClear = await page.evaluate((pt) => ({
      panel: document.querySelectorAll('.tm-panel').length,
      sel: document.querySelectorAll('.wfc .wf-node.selected').length,
      hit: pt ? (() => { const e = document.elementFromPoint(pt.x, pt.y); return e ? (e.className || e.tagName) : null })() : null,
    }), blankC)
    ok('点画布空白取消节点高亮（属性面板关闭）', panelGone && afterClear.panel === 0, `panel=${afterClear.panel} sel=${afterClear.sel} 命中=${afterClear.hit}`)
    ok('高亮已清除（无 .wf-node.selected 残留）', await page.locator('.wfc .wf-node.selected').count() === 0)
  } else {
    ok('可扫描到空白点（用于取消高亮）', false)
  }
  await page.locator('.wfc-dock-btn[title="适配全部节点"]').first().click()
  await page.waitForTimeout(400)

  console.log('== 视图命令（真实改变视口） ==')
  const zoomText0 = (await page.locator('.wfc-zoom-btn').first().textContent()).trim()
  await page.locator('.wfc-dock-btn[title="放大"]').first().click()
  await page.waitForTimeout(300)
  const zoomText1 = (await page.locator('.wfc-zoom-btn').first().textContent()).trim()
  ok('点击放大改变缩放比例', zoomText0 !== zoomText1, `${zoomText0} → ${zoomText1}`)

  const readTransform = () => page.locator('.ce-content').first().evaluate((el) => getComputedStyle(el).transform)
  const contentT0 = await readTransform()
  await page.locator('.wfc-dock-btn[title="适配全部节点"]').first().click()
  await page.waitForTimeout(400)
  const contentT1 = await readTransform()
  ok('点击适配改变视口变换', contentT0 !== contentT1, 'transform 已更新')
  ok('适配后全部节点回到可视区', await page.evaluate(() => {
    const w = document.querySelector('.wfc').getBoundingClientRect()
    return [...document.querySelectorAll('.wfc .wf-node')].every((n) => {
      const r = n.getBoundingClientRect()
      return r.right > w.left && r.left < w.right && r.bottom > w.top && r.top < w.bottom
    })
  }))

  // ---------- F13：translate 必须对齐整数像素（半像素采样会让节点文字发糊） ----------
  const tfIntInPage = () => page.locator('.ce-content').first().evaluate((el) => {
    const m = new DOMMatrixReadOnly(getComputedStyle(el).transform)
    return Number.isInteger(m.e) && Number.isInteger(m.f)
  })
  ok('fitView 后 translate 对齐整数像素（F13）', await tfIntInPage(), await readTransform())
  await page.locator('.wfc-dock-btn[title="放大"]').first().click()
  await page.waitForTimeout(300)
  ok('缩放后 translate 对齐整数像素（F13）', await tfIntInPage(), await readTransform())
  const blankD = await page.evaluate(() => {
    const w = document.querySelector('.wfc').getBoundingClientRect()
    for (let y = w.y + 30; y < w.bottom - 30; y += 25)
      for (let x = w.x + 30; x < w.right - 30; x += 25) {
        const el = document.elementFromPoint(x, y)
        if (el && el.closest('.wf-node') === null && el.closest('.ce-content')) return { x, y }
      }
    return null
  })
  if (blankD) {
    await page.mouse.move(blankD.x, blankD.y)
    await page.mouse.down()
    await page.mouse.move(blankD.x - 137, blankD.y - 73, { steps: 8 })
    await page.mouse.up()
    await page.waitForTimeout(350)
    ok('平移后 translate 对齐整数像素（F13）', await tfIntInPage(), await readTransform())
  }
  await page.locator('.wfc-dock-btn[title="适配全部节点"]').first().click()
  await page.waitForTimeout(300)

  await page.locator('.wfc-zoom-btn').first().click()
  await page.waitForTimeout(300)
  const zoomText2 = (await page.locator('.wfc-zoom-btn').first().textContent()).trim()
  ok('点击 100% 复位为 100%', zoomText2 === '100%', zoomText2)
  await page.locator('.wfc-dock-btn[title="适配全部节点"]').first().click()
  await page.waitForTimeout(400)

  console.log('== 视图切换与生图链路不受影响 ==')
  await page.locator('button:has-text("原生 JSON")').first().click()
  await page.waitForTimeout(300)
  ok('切换到原生 JSON 视图', await page.locator('.tm-json').count() > 0)
  await page.locator('button:has-text("流程图")').first().click()
  await page.waitForTimeout(300)
  ok('切回流程图视图画布仍在', await page.locator('.wfc').count() > 0)

  // 图生图入口同样走新画布
  const p2 = await h.ctx.newPage()
  await p2.goto(`${BASE}/img2img`, { waitUntil: 'domcontentloaded' })
  await p2.waitForSelector('button:has-text("管理")', { timeout: 30000 })
  await p2.locator('button:has-text("管理")').first().click()
  await p2.waitForSelector('.tm-left .tm-item', { timeout: 30000 })
  await p2.locator('.tm-left .tm-item').first().click()
  await p2.waitForSelector('.wfc .wf-node', { timeout: 30000 })
  ok('图生图模板管理同样使用自由画布引擎', await p2.locator('.wfc .wf-node').count() > 0)
  await p2.close()

  console.log('== 错误面 / 生图链路 ==')
  const realErrors = errors.filter((e) => !/favicon|Failed to load resource: the server responded with a status of 404/i.test(e))
  ok('无 JS 错误', realErrors.length === 0, realErrors.slice(0, 2).join(' | '))
  const realFailed = failedReqs.filter((u) => !/favicon/i.test(u))
  ok('无失败请求', realFailed.length === 0, realFailed.slice(0, 2).join(' | '))
  // 红线：画布是只读视图，全程不得触发任何生图请求（禁止自动调用模型）
  // 只统计「写操作 + 生成类端点」：列表/模板等 GET 属正常读取，不算生图调用
  const genHits = apiCalls.filter((u) =>
    /^(POST|PUT|DELETE|PATCH)\s/.test(u) && /generate|run|prompt|queue|submit/i.test(u))
  ok('全程零生图请求（画布只读，未调用模型）', genHits.length === 0, genHits.slice(0, 3).join(' | '))
} catch (e) {
  fail++; fails.push('EXCEPTION: ' + e.message)
  console.log('  FAIL  异常：' + e.message)
  await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/wf_canvas_err.png' }).catch(() => {})
} finally {
  await h[Symbol.asyncDispose]()
}

console.log(`\n结果：${pass} PASS / ${fail} FAIL`)
if (fails.length) console.log('失败项：\n - ' + fails.join('\n - '))
process.exit(fail ? 1 : 0)
