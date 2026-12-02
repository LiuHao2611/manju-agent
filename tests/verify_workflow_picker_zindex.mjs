// 验证：模板管理流程图 picker 不会被 Vue Flow 其它节点遮挡（picker 改 Teleport + fixed）。
// 场景：EmptyLatentImage 的 height 右侧 🔗 按钮在节点底部，picker 弹出时正好位于下方 Seed 节点之上。
//       修复前 picker 用 absolute + z-index:50，被 Seed 节点盖住；修复后 Teleport 到 body + fixed。
//
// 机器判定（无人工目测）：
//   - picker DOM 实际位于 document.body（不在节点卡片 .wf-node 内）
//   - picker computed position === 'fixed'
//   - picker z-index >= 9999
//   - picker 视口坐标（left/top）落在按钮正下方
//   - picker 中心点 elementFromPoint 返回 picker 或其子元素（不是其它节点）
//   - 滚动/缩放窗口时 picker 自动关闭
//   - 点 Esc 关闭
//
// 前置：前端 8099 + 后端 7788 在线；自建测试模板，结束时清理。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

// 模板：5 个节点 — EmptyLatentImage(width/height/batch_size 可绑定) + Seed 节点 + KSampler(steps/cfg 可绑定)，
// 用 Seed 节点恰好夹在 EmptyLatentImage 下方 → 复现 picker 被遮挡场景。
// API 格式：根级 dict（id→node），不带 `prompt` 包装。
const WF_T2I_BIND = JSON.stringify({
  '1': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'x.safetensors' } },
  '2': { class_type: 'CLIPTextEncode', inputs: { text: 'anime style' } },
  '3': { class_type: 'EmptyLatentImage', inputs: { width: 1280, height: 720, batch_size: 1 } },
  '4': { class_type: 'Seed (rgthree)', inputs: { seed: -1 } },
  '5': { class_type: 'KSampler', inputs: { seed: 42, steps: 20, cfg: 7, sampler_name: 'euler', scheduler: 'normal', denoise: 1 } },
})

let TPL_ID = ''
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

async function createTemplate(name, wf) {
  const r = await fetch(BASE + '/api/v1/t2i/templates', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, category: '验收', mode: 'custom', workflow: wf }),
  })
  const j = await r.json()
  const tpl = (j && j.data && j.data.template) || {}
  if (!tpl.id) throw new Error('SETUP FAIL: 创建模板失败 → ' + JSON.stringify(j))
  return tpl.id
}
async function cleanup(id) {
  if (!id) return
  try { await fetch(BASE + '/api/v1/t2i/templates', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) }) } catch (_) {}
}

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
const page = await ctx.newPage()
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  TPL_ID = await createTemplate('ΠPicker_zindex_test', WF_T2I_BIND)
  console.log('SETUP: 创建测试模板', TPL_ID)

  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.panel .param-group', { timeout: 10000 })
  await page.waitForTimeout(800)

  // 打开「管理」弹窗（使用 first() 避免其它 dialog strict mode 误命中）
  const mgrBtn = page.locator('.panel button', { hasText: '管理' }).first()
  assert(await mgrBtn.isVisible(), '应出现「管理」按钮')
  await mgrBtn.click()
  const mgrDialog = page.locator('.el-dialog:visible', { hasText: '模板管理' }).last()
  await mgrDialog.waitFor({ timeout: 4000 })
  await page.waitForTimeout(800)

  // 选中我们的测试模板（点这一行 → 触发 selectTemplate 渲染 Vue Flow）
  const row = mgrDialog.locator('.tm-item', { hasText: 'ΠPicker_zindex_test' }).first()
  assert(await row.count() > 0, '管理列表应出现 ΠPicker_zindex_test 行')
  await row.click()
  await page.waitForTimeout(2000) // selectTemplate 异步：拉详情 → graph 重算 → 节点渲染

  // 等 Vue Flow 节点渲染（Locator 用 .first().waitFor() 而非 waitForSelector）
  await mgrDialog.locator('.vue-flow__node').first().waitFor({ timeout: 6000 })
  await page.waitForTimeout(500) // 等所有节点 layout 完
  const nodeCount = await mgrDialog.locator('.vue-flow__node').count()
  assert(nodeCount >= 4, '应渲染至少 4 个节点；实得 ' + nodeCount)
  console.log('节点数=', nodeCount)

  // 找 EmptyLatentImage 节点（标题或类型含 EmptyLatentImage），点其中任一可绑定行的 🔗 按钮
  const emptyNode = mgrDialog.locator('.vue-flow__node', { hasText: 'EmptyLatentImage' }).first()
  await emptyNode.waitFor({ timeout: 4000 })
  // 点击 height 那一行右侧的 🔗 按钮（三个里第二个；用 nth-of-type 更稳：取最后一个按钮）
  const bindBtns = emptyNode.locator('.wf-bind')
  const bindBtnCount = await bindBtns.count()
  assert(bindBtnCount >= 1, 'EmptyLatentImage 节点应有 ≥1 个 🔗 按钮；实得 ' + bindBtnCount)
  // 记录点前 picker 不在 body
  const pickerBefore = await page.locator('body > .wf-picker').count()
  assert(pickerBefore === 0, '点 🔗 前 body 里不应有 picker；实得 ' + pickerBefore)

  const targetBtn = bindBtns.nth(Math.floor(bindBtnCount / 2)) // 中间那个 → height
  const btnBox = await targetBtn.boundingBox()
  assert(btnBox && btnBox.width > 0, '🔗 按钮 boundingBox 应可用')
  await targetBtn.click()
  await page.waitForTimeout(200) // 等 nextTick + pickerStyle 算完

  // ---- 断言 1: picker 在 document.body 里（不在节点内） ----
  const picker = page.locator('body > .wf-picker')
  await picker.waitFor({ timeout: 2000 })
  const pickerCount = await picker.count()
  assert(pickerCount === 1, 'body 内应有且仅 1 个 .wf-picker；实得 ' + pickerCount)

  const pickerParent = await picker.evaluate((el) => el.parentElement && el.parentElement.tagName)
  assert(pickerParent === 'BODY', 'picker 应直接挂在 <body> 下；实得 ' + pickerParent)

  // ---- 断言 2: position=fixed + z-index 高 ----
  const cs = await picker.evaluate((el) => {
    const s = window.getComputedStyle(el)
    return { position: s.position, zIndex: s.zIndex }
  })
  assert(cs.position === 'fixed', 'picker 应是 position:fixed；实得 ' + cs.position)
  const z = parseInt(cs.zIndex, 10)
  assert(!Number.isNaN(z) && z >= 9999, 'picker z-index 应 ≥ 9999；实得 ' + cs.zIndex)

  // ---- 断言 3: 坐标在按钮正下方 ----
  const pickerBox = await picker.boundingBox()
  assert(pickerBox && pickerBox.width > 0, 'picker boundingBox 应可用')
  console.log('按钮框:', JSON.stringify(btnBox))
  console.log('picker 框:', JSON.stringify(pickerBox))
  // picker top 应大于按钮 bottom（正下方）且在合理范围内（不超过 80px 距离）
  const topDelta = pickerBox.y - (btnBox.y + btnBox.height)
  assert(topDelta >= 0 && topDelta < 80, 'picker 应在按钮正下方（0~80px 内）；实得 topDelta=' + topDelta)
  // picker left 应接近按钮 left（允许 80px 偏差）
  const leftDelta = Math.abs(pickerBox.x - btnBox.x)
  assert(leftDelta < 80, 'picker left 应接近按钮 left；实得 leftDelta=' + leftDelta)

  // ---- 断言 4: picker 中心点 elementFromPoint 是 picker（或其子元素），不是其它节点 ----
  const cx = pickerBox.x + pickerBox.width / 2
  const cy = pickerBox.y + pickerBox.height / 2
  const hit = await page.evaluate(({ x, y }) => {
    const el = document.elementFromPoint(x, y)
    if (!el) return null
    return {
      tag: el.tagName,
      cls: el.className || '',
      inPicker: !!el.closest('.wf-picker'),
      inOtherNode: !!el.closest('.vue-flow__node') && !el.closest('.wf-node'),
    }
  }, { x: cx, y: cy })
  console.log('picker 中心点命中:', JSON.stringify(hit))
  assert(hit, 'picker 中心点应能命中某个元素')
  assert(hit.inPicker, 'picker 中心点 elementFromPoint 应在 .wf-picker 内；实得 ' + JSON.stringify(hit))
  assert(!hit.inOtherNode, 'picker 中心点不应命中其它 vue-flow 节点；实得 ' + JSON.stringify(hit))

  // ---- 断言 5: 截图存证 ----
  await page.screenshot({ path: SHOT + '/picker_zindex.png', clip: { x: pickerBox.x - 60, y: pickerBox.y - 60, width: pickerBox.width + 120, height: pickerBox.height + 120 } })

  // ---- 断言 6: Esc 关闭 ----
  await page.keyboard.press('Escape')
  await page.waitForTimeout(200)
  const pickerAfterEsc = await page.locator('body > .wf-picker').count()
  assert(pickerAfterEsc === 0, 'Esc 后 picker 应关闭；实得 ' + pickerAfterEsc)

  // ---- 断言 7: 滚动触发关闭（picker 关闭后 Vue Flow 可能重排，按钮用 force click）----
  await bindBtns.first().waitFor({ state: 'visible', timeout: 4000 })
  await page.waitForTimeout(300)
  const reBtn = bindBtns.nth(Math.floor(bindBtnCount / 2))
  await reBtn.click({ force: true })
  await page.waitForTimeout(400)
  assert(await page.locator('body > .wf-picker').count() === 1, '再次点 🔗 应重新打开 picker')
  // 滚动 mgrDialog 内的内容触发 scroll 事件
  await mgrDialog.evaluate((el) => { el.scrollTop = 200; el.dispatchEvent(new Event('scroll', { bubbles: true })) })
  await page.waitForTimeout(200)
  // 滚动兜底策略：picker 应关闭
  const pickerAfterScroll = await page.locator('body > .wf-picker').count()
  assert(pickerAfterScroll === 0, '滚动后 picker 应自动关闭；实得 ' + pickerAfterScroll)

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('PICKER_ZINDEX_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await page.screenshot({ path: SHOT + '/picker_zindex_fail.png' }).catch(() => {})
  await browser.close()
  await cleanup(TPL_ID)
  process.exit(1)
} finally {
  await browser.close()
  await cleanup(TPL_ID)
  console.log('CLEANED')
}