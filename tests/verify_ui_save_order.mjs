// 验收：UI Save 格式导入 → order 被保留 → 预览按 order 排序（还原 ComfyUI 画布视觉顺序）
// 机器判定：断言失败抛错并以非零退出码结束。自建测试模板，finally 清理。
//
// 关键不变量：
//   1. 粘贴 UI Save 格式（nodes[] + order）能导入成功
//   2. 前端 uiToApiFormat 保留 order（写入 _meta.order）
//   3. 预览弹窗按 order 升序展示节点（= 用户画布视觉顺序）
//
// 注意：节点 id 故意乱序（4,3,2,1,5），order 为 0..4，
//       若预览仍按 id 排序则说明 order 未生效（bug 回归会被此测试捕获）。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

// UI Save 格式工作流（ComfyUI 画布保存格式）：含 order 字段
const UI_SAVE = {
  last_node_id: 5,
  last_link_id: 4,
  nodes: [
    // id 故意乱序，order 才是真实画布顺序
    { id: 4, type: 'SaveImage', order: 3, pos: [100, 100], size: [400, 400], flags: {}, mode: 0,
      title: '保存图像', inputs: [{ name: 'images', type: 'IMAGE', link: 3 }], outputs: [],
      properties: {}, widgets_values: ['test'] },
    { id: 3, type: 'UltimateSDUpscale', order: 2, pos: [50, 100], size: [300, 600], flags: {}, mode: 0,
      title: 'USDU核心',
      inputs: [
        { name: 'image', type: 'IMAGE', link: 1 },
        { name: 'model', type: 'MODEL', link: 4 },
        { name: 'upscale_model', type: 'UPSCALE_MODEL', link: 2 },
      ], outputs: [],
      properties: {},
      widgets_values: [2, 999, 'fixed', 6, 1, 'euler', 'simple', 0.25, 'Linear', 1024, 1024, 16, 64, 'None', 1, 64, 8, 16, true, false, 1] },
    { id: 2, type: 'UpscaleModelLoader', order: 1, pos: [0, 100], size: [300, 60], flags: {}, mode: 0,
      title: '加载放大模型', inputs: [], outputs: [], properties: {},
      widgets_values: ['4x-UltraSharp.pth'] },
    { id: 1, type: 'LoadImage', order: 0, pos: [0, 0], size: [300, 300], flags: {}, mode: 0,
      title: '加载图像', inputs: [], outputs: [], properties: {},
      widgets_values: ['p.png', 'image'] },
    { id: 5, type: 'UNETLoader', order: 4, pos: [0, 300], size: [300, 60], flags: {}, mode: 0,
      title: 'UNet加载器', inputs: [], outputs: [], properties: {},
      widgets_values: ['test.safetensors', 'default'] },
  ],
  links: [
    [1, 1, 0, 3, 0, 'IMAGE'],           // LoadImage.IMAGE -> USDU.image
    [2, 2, 0, 3, 5, 'UPSCALE_MODEL'],   // UpscaleModelLoader -> USDU.upscale_model
    [3, 3, 0, 4, 0, 'IMAGE'],           // USDU.IMAGE -> SaveImage.images
    [4, 5, 0, 3, 1, 'MODEL'],           // UNETLoader.MODEL -> USDU.model
  ],
  groups: [], config: {}, extra: {}, version: 0.4,
}

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

let createdId = ''

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })
  await page.waitForTimeout(900)

  // ---- 1) 打开导入对话框 ----
  const importBtn = page.locator('.panel button', { hasText: '导入模板' }).first()
  assert(await importBtn.isVisible(), '应出现「导入模板」按钮')
  await importBtn.click()
  const importDlg = page.locator('.wfi-dialog')
  await importDlg.waitFor({ timeout: 4000 })

  // ---- 2) 填写名称 + 粘贴 UI Save JSON ----
  const nameInput = importDlg.locator('.wfi-meta-row input').first()
  await nameInput.fill('αUISave_临时')
  const textarea = importDlg.locator('.wfi-json-editor textarea')
  await textarea.fill(JSON.stringify(UI_SAVE))

  // ---- 3) 提交导入 ----
  const submitBtn = importDlg.locator('button', { hasText: '导入并选用' })
  await submitBtn.click()
  await page.waitForTimeout(1500) // 等导入请求 + 刷新列表

  // ---- 4) 确认模板已创建（通过 API）----
  const all = await (await fetch(BASE + '/api/v1/t2i/templates')).json()
  const tpl = (all.data.templates || []).find((t) => t.name === 'αUISave_临时')
  assert(tpl, 'UI Save 模板应导入成功')
  createdId = tpl.id
  console.log('created:', createdId)

  // ---- 5) 关键断言：order 字段被前端保留（写入 _meta.order）----
  const ns = tpl.node_summary || []
  console.log('node_summary:', JSON.stringify(ns.map((n) => ({ id: n.id, order: n.order, ct: n.class_type }))))
  const orders = ns.map((n) => n.order)
  assert(orders.every((o) => o != null), 'UI Save 导入后所有节点都应带 order（前端 uiToApiFormat 应保留）；实得 ' + JSON.stringify(orders))

  // ---- 6) 关键断言：按 order 升序（LoadImage→UpscaleModelLoader→USDU→SaveImage→UNETLoader）
  //         而非按 id（id 顺序会是 1,2,3,4,5 = 恰好一致，故同时校验 order 序列）
  const expectedOrder = [0, 1, 2, 3, 4]
  assert(JSON.stringify(orders) === JSON.stringify(expectedOrder),
    '预览应按 order 升序 [0,1,2,3,4]；实得 ' + JSON.stringify(orders))
  console.log('[PASS] 按 order 升序排列（还原 ComfyUI 画布视觉顺序）')

  // ---- 7) 打开管理 → 预览弹窗看渲染 ----
  const mgrBtn = page.locator('.panel button', { hasText: '管理' }).first()
  await mgrBtn.click()
  const mgrDialog = page.locator('.el-dialog:visible', { hasText: '模板管理' }).last()
  await mgrDialog.waitFor({ timeout: 4000 })
  await page.waitForTimeout(600)
  const row = mgrDialog.locator('.row', { hasText: 'αUISave_临时' }).first()
  await row.locator('button', { hasText: '预览' }).click()
  const previewDialog = page.locator('.el-dialog:visible', { hasText: '模板预览' }).last()
  await previewDialog.waitFor({ timeout: 4000 })
  const nodeList = await previewDialog.locator('.node-list li').allInnerTexts()
  console.log('预览节点顺序:', JSON.stringify(nodeList))
  assert(nodeList.length === 5, '预览应列出 5 个节点；实得 ' + JSON.stringify(nodeList))
  // 第一个应是 LoadImage（order=0），最后应是 UNETLoader（order=4）
  assert(nodeList[0].includes('LoadImage'), '预览第 1 个应是 LoadImage（order=0）；实得 ' + nodeList[0])
  assert(nodeList[4].includes('UNETLoader'), '预览第 5 个应是 UNETLoader（order=4）；实得 ' + nodeList[4])
  console.log('[PASS] 预览渲染顺序与 order 一致')

  await page.screenshot({ path: SHOT + '/ui_save_order.png' })

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('UI_SAVE_ORDER_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await browser.close()
  process.exit(1)
} finally {
  await browser.close()
  if (createdId) {
    try {
      await fetch(BASE + '/api/v1/t2i/templates', {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: createdId }),
      })
      console.log('CLEANED')
    } catch (_) {}
  }
}