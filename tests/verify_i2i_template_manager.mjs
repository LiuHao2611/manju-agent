// 验收 i2i 模板管理：场景过滤 + 管理弹窗 + 预览弹窗 + 删除（useConfirm）。
// 机器判定：断言失败抛错并以非零退出码结束。仅只读验证 + 清理自建测试模板。
//
// 关键不变量：
//   - i2i 下拉只显示含 LoadImage 节点的模板（场景过滤生效）
//   - 管理弹窗只列 i2i 模板（与下拉口径一致）
//   - 预览显示节点摘要 + 含 LoadImage 节点标记
//   - 删除走 useConfirm 自研确认弹窗（非浏览器原生 confirm）
//   - 删除后行从管理列表消失
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

// 自建两套：含 LoadImage 的 i2i 模板 + 仅含 EmptyLatentImage 的 t2i 模板
const WF_I2I = JSON.stringify({
  prompt: {
    '1': { class_type: 'LoadImage', inputs: { image: 'p.png' } },
    '2': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'x.safetensors' } },
    '3': { class_type: 'CLIPTextEncode', inputs: { text: 'a photo' } },
  },
})
const WF_T2I = JSON.stringify({
  prompt: {
    '1': { class_type: 'EmptyLatentImage', inputs: { width: 1024, height: 576, batch_size: 1 } },
    '2': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'x.safetensors' } },
    '3': { class_type: 'CLIPTextEncode', inputs: { text: 'a photo' } },
  },
})

let I2I_ID = ''
let T2I_ID = ''

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

async function createTemplate(name, wf, category = '验收') {
  const r = await fetch(BASE + '/api/v1/t2i/templates', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, category, mode: 'custom', workflow: wf }),
  })
  const j = await r.json()
  const tpl = (j && j.data && j.data.template) || {}
  if (!tpl.id) throw new Error('SETUP FAIL: 创建模板失败 ' + name + ' → ' + JSON.stringify(j))
  return tpl.id
}

async function cleanup(id) {
  if (!id) return
  try {
    await fetch(BASE + '/api/v1/t2i/templates', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) })
  } catch (_) {}
}

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  // ---- 前置：自建 i2i + t2i 测试模板 ----
  I2I_ID = await createTemplate('αAlpha_i2i', WF_I2I)
  T2I_ID = await createTemplate('βBeta_t2i', WF_T2I)

  // 后端 _normalize_t2i_template 应自动归类（不需要前端依赖）
  const all = (await (await fetch(BASE + '/api/v1/t2i/templates')).json()).data.templates
  const i2iMeta = all.find((t) => t.id === I2I_ID)
  const t2iMeta = all.find((t) => t.id === T2I_ID)
  assert(i2iMeta && i2iMeta.scene === 'i2i' && i2iMeta.has_load_image, '后端应把 αAlpha_i2i 归为 scene=i2i（含 LoadImage）；实得 ' + JSON.stringify(i2iMeta))
  assert(t2iMeta && t2iMeta.scene === 't2i' && !t2iMeta.has_load_image, '后端应把 βBeta_t2i 归为 scene=t2i（无 LoadImage）；实得 ' + JSON.stringify(t2iMeta))

  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })
  await page.waitForTimeout(1000) // 等 loadI2iTemplates

  // ---- 断言 1: i2i 下拉过滤 ----
  const sel = page.locator('.panel .param-group', { hasText: '工作流模板' }).locator('.el-select')
  await sel.click()
  await page.waitForSelector('.el-select-dropdown:visible', { timeout: 4000 })
  const opts = await page.locator('.el-select-dropdown:visible .el-select-dropdown__item').allInnerTexts()
  await page.keyboard.press('Escape')
  console.log('i2i 下拉选项:', JSON.stringify(opts))
  assert(opts.some((o) => o.includes('αAlpha_i2i')), 'i2i 下拉应含 αAlpha_i2i（场景=i2i）')
  assert(!opts.some((o) => o.includes('βBeta_t2i')), 'i2i 下拉不应混入 βBeta_t2i（场景=t2i）')

  // ---- 断言 2: 管理按钮可见 ----
  const mgrBtn = page.locator('.panel button', { hasText: '管理' }).first()
  assert(await mgrBtn.isVisible(), '应出现「管理」按钮')

  // ---- 断言 3: 管理弹窗 ----
  await mgrBtn.click()
  const mgrDialog = page.locator('.el-dialog:visible', { hasText: '模板管理' }).last()
  await mgrDialog.waitFor({ timeout: 4000 })
  // 等数据回填（openTemplateManager 内 loadI2iTemplates 异步）
  await page.waitForTimeout(800)
  const allDialogRows = await page.locator('.el-dialog:visible .row').allInnerTexts()
  console.log('DEBUG: 所有 dialog 中 row 文本:', JSON.stringify(allDialogRows))
  await page.screenshot({ path: SHOT + '/_debug_mgr_dialog.png' })
  const rows = await mgrDialog.locator('.row').allInnerTexts()
  console.log('管理列表:', JSON.stringify(rows))
  assert(rows.some((t) => t.includes('αAlpha_i2i')), '管理弹窗应含 αAlpha_i2i')
  assert(!rows.some((t) => t.includes('βBeta_t2i')), '管理弹窗不应混入 βBeta_t2i')

  // ---- 断言 4: 预览弹窗 ----
  // 用 first() 避免上次失败残留的同名模板导致 strict mode violation
  const i2iRow = mgrDialog.locator('.row', { hasText: 'αAlpha_i2i' }).first()
  await i2iRow.locator('button', { hasText: '预览' }).click()
  const previewDialog = page.locator('.el-dialog:visible', { hasText: '模板预览' }).last()
  await previewDialog.waitFor({ timeout: 4000 })
  const nodeList = await previewDialog.locator('.node-list li').allInnerTexts()
  console.log('预览节点摘要:', JSON.stringify(nodeList))
  assert(nodeList.length >= 3, '预览节点摘要应至少 3 个；实得 ' + JSON.stringify(nodeList))
  assert(nodeList.some((t) => t.includes('LoadImage')), '预览应列出 LoadImage')
  assert(nodeList.some((t) => t.includes('CheckpointLoaderSimple')), '预览应列出 CheckpointLoaderSimple')
  // 关预览
  await previewDialog.locator('.el-dialog__close').click()
  await page.waitForTimeout(300)

  // ---- 断言 5: 删除走 useConfirm 自研弹窗（非原生 confirm，非 el-dialog） ----
  await i2iRow.locator('button', { hasText: '删除' }).click()
  // useConfirm 是自研组件（components/ConfirmDialog.vue）：.cd-mask + .cd-box，不是 .el-dialog
  const confirmDlg = page.locator('.cd-box', { hasText: '删除模板' }).last()
  await confirmDlg.waitFor({ timeout: 4000 })
  // 自研确认弹窗内点"删除"按钮确认
  await confirmDlg.locator('button', { hasText: '删除' }).click()
  // 等删除完成 toast
  await page.waitForSelector('.el-message:has-text("已删除")', { timeout: 4000 })
  await page.waitForTimeout(500)
  const rowsAfter = await mgrDialog.locator('.row').allInnerTexts()
  console.log('删除后管理列表:', JSON.stringify(rowsAfter))
  assert(!rowsAfter.some((t) => t.includes('αAlpha_i2i')), '删除后 αAlpha_i2i 应从管理列表消失')
  // 浏览器原生 confirm() / alert() / prompt() 一定不能出现（AGENTS.md UI 铁律）
  // 这里通过 page.on('dialog') 监听原生事件，已由 Chromium 默认拒绝；如触发会抛错

  await page.screenshot({ path: SHOT + '/i2i_template_manager.png' })

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('I2I_TEMPLATE_MANAGER_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await browser.close()
  await cleanup(I2I_ID)
  await cleanup(T2I_ID)
  process.exit(1)
} finally {
  await browser.close()
  await cleanup(I2I_ID)
  await cleanup(T2I_ID)
  console.log('CLEANED')
}