// 验收「无采样器（KSampler）的图像放大/超分工作流」能否在图生图页正常导入。
//
// 背景（2026-09-13 真实故障）：用户导入 D:/AI/json/Zimage_瑶光_放大.json（SeedVR2 视频超分放大：
// LoadImage → ImageScaleBy → SeedVR2VideoUpscaler(← SeedVR2LoadDiTModel + SeedVR2LoadVAEModel) → SaveImage），
// 被前端 validateWorkflow 的「必须有 KSampler / SamplerCustomAdvanced」硬校验拦死，
// 提示「工作流缺少采样器节点…无法执行生图」——工作流本身完全合法，是校验过严。
//
// 本测试断言：
//   [1] 真实文件导入不再被拦，导入摘要能读出 SeedVR2 权重（底模卡片不再是「未指定」）
//   [2] 模板成功落库（mode=custom + 含 LoadImage）
//   [3] 图生图模板下拉可选中该模板
//   [4] 反例 A：LoadImage → SaveImage 空转链路（无任何执行节点）仍必须被拦截
//   [5] 反例 B：UpscaleModelLoader（加载器后缀）不算执行节点，仍必须被拦截
//   [6] 反例 C：无 LoadImage 的放大器工作流在图生图页仍必须被拦截（源图注入点不可缺）
// 机器判定：断言失败抛错 + 非零退出码；测试模板在 finally 中删除，库保持干净。

import fs from 'node:fs'
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
// 用户真实工作流（外部只读文件）
const WF_FILE = 'D:/AI/json/Zimage_瑶光_放大.json'
const NAME = 'SeedVR2放大导入验收模板'

const errors = []
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

// 反例 A：没有任何「执行节点」（LoadImage 直连 SaveImage = 空转）
const WF_NO_EXECUTOR = JSON.stringify({
  prompt: {
    '1': { class_type: 'LoadImage', inputs: { image: 'a.png' } },
    '2': { class_type: 'SaveImage', inputs: { filename_prefix: 'x', images: ['1', 0] } },
  },
})

// 反例 B：只有超分「模型加载器」(UpscaleModelLoader)，没有任何放大执行节点
const WF_LOADER_ONLY = JSON.stringify({
  prompt: {
    '1': { class_type: 'LoadImage', inputs: { image: 'a.png' } },
    '2': { class_type: 'UpscaleModelLoader', inputs: { model_name: '4x-UltraSharp.pth' } },
    '3': { class_type: 'SaveImage', inputs: { filename_prefix: 'x', images: ['1', 0] } },
  },
})

// 反例 C：链路合法的放大器工作流，但**没有 LoadImage**（图生图缺源图注入点）
const WF_UPSCALE_NO_LOADIMAGE = JSON.stringify({
  prompt: {
    '1': { class_type: 'SeedVR2LoadDiTModel', inputs: { model: 'seedvr2_ema_3b_fp16.safetensors', device: 'cuda:0' } },
    '2': { class_type: 'SeedVR2LoadVAEModel', inputs: { model: 'ema_vae_fp16.safetensors', device: 'cuda:0' } },
    '3': { class_type: 'EmptyImage', inputs: { width: 512, height: 512, batch_size: 1, color: 0 } },
    '4': { class_type: 'SeedVR2VideoUpscaler', inputs: { image: ['3', 0], dit: ['1', 0], vae: ['2', 0], seed: 1, resolution: 2048 } },
    '5': { class_type: 'SaveImage', inputs: { filename_prefix: 'x', images: ['4', 0] } },
  },
})

async function listTemplates() {
  const r = await fetch(BASE + '/api/v1/t2i/templates')
  const j = await r.json()
  return (j && j.data && j.data.templates) || (j && j.templates) || []
}
async function deleteTemplate(id) {
  await fetch(BASE + '/api/v1/t2i/templates?id=' + encodeURIComponent(id), { method: 'DELETE' })
}

const browser = await chromium.launch()
// 全新 context：无缓存，避免跑到旧 bundle
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
const page = await ctx.newPage()
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

const dialog = () => page.locator('.wfi-dialog')
async function openImportDialog() {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })
  await page.click('.segment-tabs.gen-method button[data-tab-id="local"]')
  await page.waitForTimeout(800)
  await page.locator('.panel .param-group', { hasText: '工作流模板' }).locator('button', { hasText: '导入模板' }).click()
  await page.waitForSelector('.wfi-dialog', { timeout: 6000 })
  await page.waitForTimeout(300)
}
/**
 * 把工作流 JSON 塞进弹窗。
 * 注意：文件选择控件 <input type=file hidden> 只在 dropzone 的「未加载工作流」空态渲染，
 * 加载过一次后（v-if="!importForm.workflowText"）就消失了，所以后续用例必须走 JSON 文本框通道。
 */
async function loadWorkflow(jsonText, fileName = 'upscale_validate.json') {
  const fi = dialog().locator('input[type=file]')
  if (await fi.count() > 0) {
    await fi.setInputFiles({ name: fileName, mimeType: 'application/json', buffer: Buffer.from(jsonText) })
  } else {
    // JSON 面板是「点击折叠/展开」的开关，只有收起状态才需要点开
    const ta = dialog().locator('.wfi-json-editor textarea')
    if (!(await ta.isVisible().catch(() => false))) {
      await dialog().locator('.wfi-json-bar').click()
      await page.waitForTimeout(250)
    }
    await ta.fill(jsonText)
  }
  await dialog().locator('.wfi-meta-row input').first().fill(NAME)
  await page.waitForTimeout(400)
}
async function clickImport() {
  await dialog().locator('button', { hasText: '导入并选用' }).click()
}
async function waitToastsGone() {
  await page.waitForTimeout(3400)
}
// 失败时把弹窗 DOM 现状打出来，便于定位（不再靠猜）
async function dumpDialogState(tag) {
  try {
    const dlgCount = await dialog().count()
    const fiCount = await dialog().locator('input[type=file]').count()
    const bodyHtml = dlgCount ? (await dialog().locator('.wfi-body').innerHTML()).slice(0, 800) : '(no dialog)'
    console.error('DIALOG_STATE@' + tag + ' dialog=' + dlgCount + ' fileInput=' + fiCount + '\n' + bodyHtml)
  } catch (e) {
    console.error('DIALOG_STATE@' + tag + ' dump failed: ' + e.message)
  }
}

try {
  // ============ [1] 真实放大工作流：拖入后摘要识别正确 ============
  await openImportDialog()
  // 文件控件必须存在（真实用户走的就是「拖入/选择 .json」这一步）
  assert(await dialog().locator('input[type=file]').count() > 0, '导入弹窗应存在文件选择控件（dropzone 空态）')
  await loadWorkflow(fs.readFileSync(WF_FILE, 'utf-8'), 'Zimage_瑶光_放大.json')

  const summary = await dialog().locator('.wfi-summary').innerText()
  assert(summary.includes('视频超分放大'), '节点清单应识别 SeedVR2VideoUpscaler（期望中文标签「视频超分放大」）：' + summary)
  assert(summary.includes('seedvr2_ema_3b_fp16.safetensors'), '底模卡片应回退读出 SeedVR2 DiT 权重名：' + summary)
  // 导入前不应当出现任何「缺采样器」类拦截（本轮故障现象）
  const preToasts = await page.locator('.el-message').allInnerTexts()
  assert(!preToasts.some((t) => t.includes('缺少采样器') || t.includes('缺少可执行节点')),
    '合法放大工作流不应被前置拦截，实际 toast：' + JSON.stringify(preToasts))

  // ============ [2] 导入成功并落库 ============
  await clickImport()
  await page.waitForSelector('.el-message:has-text("已导入")', { timeout: 8000 })
  const created = (await listTemplates()).find((t) => t.name === NAME)
  assert(created, '模板应已落库：' + NAME)
  assert(created.mode === 'custom', '落库模板 mode 应为 custom，实际：' + created.mode)
  assert(String(created.workflow || '').includes('SeedVR2VideoUpscaler'), '落库工作流应保留 SeedVR2VideoUpscaler 节点')
  assert(String(created.workflow || '').includes('LoadImage'), '落库工作流应保留 LoadImage（源图注入点）')
  assert(created.has_load_image === true || created.scene === 'i2i', '应被判定为图生图场景模板，实际：' + JSON.stringify({ scene: created.scene, has_load_image: created.has_load_image }))
  await page.screenshot({ path: SHOT + '/i2i_upscale_import_ok.png' })
  // 导入成功 → 弹窗自动关闭（submitImport 里 importVisible=false）
  await dialog().waitFor({ state: 'hidden', timeout: 6000 }).catch(() => {})
  await waitToastsGone()

  // ============ [3] 图生图下拉可选中 ============
  const sel = page.locator('.panel .param-group', { hasText: '工作流模板' }).locator('.el-select')
  await sel.click()
  await page.waitForSelector('.el-select-dropdown:visible', { timeout: 5000 })
  const opts = await page.locator('.el-select-dropdown:visible .el-select-dropdown__item').allInnerTexts()
  await page.keyboard.press('Escape')
  assert(opts.some((o) => o.includes(NAME)), '图生图模板下拉应含刚导入的放大模板，实际：' + JSON.stringify(opts))

  // ============ [4] 反例 A：无任何执行节点 → 必须拦截 ============
  await openImportDialog()
  await loadWorkflow(WF_NO_EXECUTOR)
  await clickImport()
  await page.waitForSelector('.el-message:has-text("缺少可执行节点")', { timeout: 6000 })
  await waitToastsGone()

  // ============ [5] 反例 B：只有 UpscaleModelLoader → 必须拦截 ============
  await loadWorkflow(WF_LOADER_ONLY)
  await clickImport()
  await page.waitForSelector('.el-message:has-text("缺少可执行节点")', { timeout: 6000 })
  await waitToastsGone()

  // ============ [6] 反例 C：放大器工作流但缺 LoadImage → 图生图必须拦截 ============
  await loadWorkflow(WF_UPSCALE_NO_LOADIMAGE)
  await clickImport()
  await page.waitForSelector('.el-message:has-text("LoadImage")', { timeout: 6000 })
  await waitToastsGone()
  await dialog().locator('button', { hasText: '取消' }).click()
  await page.waitForTimeout(400)

  // 三条反例都不允许把模板写进库（库里只应有 [2] 创建的那一个同名模板）
  const sameName = (await listTemplates()).filter((t) => t.name === NAME)
  assert(sameName.length === 1, '三条反例均不应落库，同名模板应仅剩 1 个（真实工作流那份），实际：' + sameName.length)

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('I2I_UPSCALE_IMPORT_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await dumpDialogState('FAIL')
  await page.screenshot({ path: SHOT + '/i2i_upscale_import_fail.png' }).catch(() => {})
  process.exitCode = 1
} finally {
  await browser.close()
  for (const t of await listTemplates()) {
    if (t.name === NAME) await deleteTemplate(t.id)
  }
  console.log('CLEANED')
}
