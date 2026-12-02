// 验收 i2i 本地「导入模板」：入口可见 + 打开（图生图）导入对话框 + 缺 LoadImage 被拦截 + 合法工作流导入后进入下拉。
// 机器判定：断言失败抛错并以非零退出码结束；自建模板在 finally 中删除，库保持干净。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const NAME_I2I = 'i2i导入验收模板'
const NAME_T2I = 't2i导入验收模板'

// 合法图生图工作流：含 LoadImage（源图注入点）、采样器、输出、底模等完整链路
const WF_OK_I2I = JSON.stringify({
  prompt: {
    '1': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'x.safetensors' } },
    '2': { class_type: 'LoadImage', inputs: { image: 'placeholder.png' } },
    '3': { class_type: 'CLIPTextEncode', inputs: { text: '', clip: ['1', 1] } },
    '4': { class_type: 'VAEEncode', inputs: { pixels: ['2', 0], vae: ['1', 2] } },
    '5': { class_type: 'KSampler', inputs: { seed: 123, steps: 20, cfg: 7.5, sampler_name: 'euler', scheduler: 'normal', denoise: 0.75, model: ['1', 0], positive: ['3', 0], negative: ['3', 0], latent_image: ['4', 0] } },
    '6': { class_type: 'VAEDecode', inputs: { samples: ['5', 0], vae: ['1', 2] } },
    '7': { class_type: 'SaveImage', inputs: { filename_prefix: 'x', images: ['6', 0] } },
  },
})

// 合法文生图工作流：不含 LoadImage，可在文生图页下拉出现（共享库 + 场景过滤）
const WF_OK_T2I = JSON.stringify({
  prompt: {
    '1': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'x.safetensors' } },
    '2': { class_type: 'EmptyLatentImage', inputs: { width: 512, height: 512, batch_size: 1 } },
    '3': { class_type: 'CLIPTextEncode', inputs: { text: '', clip: ['1', 1] } },
    '4': { class_type: 'KSampler', inputs: { seed: 123, steps: 20, cfg: 7.5, sampler_name: 'euler', scheduler: 'normal', model: ['1', 0], positive: ['3', 0], negative: ['3', 0], latent_image: ['2', 0] } },
    '5': { class_type: 'VAEDecode', inputs: { samples: ['4', 0], vae: ['1', 2] } },
    '6': { class_type: 'SaveImage', inputs: { filename_prefix: 'x', images: ['5', 0] } },
  },
})

// 非法：无 LoadImage 节点（后端无法注入源图，必须被前置校验拦截）。
// 构造一个其它条件都满足（采样器/输出/底模都有）只差 LoadImage 的工作流。
const WF_BAD = JSON.stringify({
  prompt: {
    '1': { class_type: 'CheckpointLoaderSimple', inputs: { ckpt_name: 'x.safetensors' } },
    '2': { class_type: 'KSampler', inputs: { seed: 123, steps: 20, model: ['1', 0], positive: ['3', 0], negative: ['3', 0], latent_image: ['4', 0] } },
    '3': { class_type: 'CLIPTextEncode', inputs: { text: '', clip: ['1', 1] } },
    '4': { class_type: 'EmptyLatentImage', inputs: { width: 512, height: 512, batch_size: 1 } },
    '5': { class_type: 'VAEDecode', inputs: { samples: ['2', 0], vae: ['1', 2] } },
    '6': { class_type: 'SaveImage', inputs: { filename_prefix: 'x', images: ['5', 0] } },
  },
})
const errors = []

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

async function listTemplates() {
  const r = await fetch(BASE + '/api/v1/t2i/templates')
  const j = await r.json()
  return (j && j.data && j.data.templates) || []
}
async function deleteTemplate(id) {
  await fetch(BASE + '/api/v1/t2i/templates', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id }),
  })
}

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

const group = () => page.locator('.panel .param-group', { hasText: '工作流模板' })

// 「工作流 JSON」编辑区默认折叠（showJsonEditor 初始 false，v-show 隐藏），
// 必须先展开再 fill，否则 Playwright 会因元素不可见直接超时（既有测试踩过这个坑）。
async function fillWorkflowJson(json) {
  const ta = page.locator('.wfi-dialog .wfi-json-editor textarea')
  if (!(await ta.isVisible().catch(() => false))) {
    await page.locator('.wfi-dialog .wfi-json-bar').click()
    await page.waitForTimeout(250)
  }
  await ta.fill(json)
}

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })
  // 确保在本地 ComfyUI 模式（模板区仅本地模式渲染）
  await page.click('.segment-tabs.gen-method button[data-tab-id="local"]')
  await page.waitForTimeout(900)

  // 1) 「导入模板」按钮存在
  const btn = group().locator('button', { hasText: '导入模板' })
  assert(await btn.count() === 1, '工作流模板区应有「导入模板」按钮，实际 ' + await btn.count())

  // 2) 点击打开导入对话框，且标题为图生图口径
  await btn.click()
  await page.waitForSelector('.wfi-dialog', { timeout: 5000 })
  const title = await page.locator('.wfi-dialog .el-dialog__title').first().innerText()
  assert(title.includes('图生图'), '导入对话框标题应为图生图口径，实际：' + title)
  const tip = await page.locator('.wfi-dialog .wfi-tip').innerText()
  assert(tip.includes('LoadImage'), '图生图导入提示应说明必须含 LoadImage 节点')

  // 3) 缺 LoadImage 的工作流 → 被前置拦截，且不落库
  await page.locator('.wfi-dialog .wfi-meta-row input').first().fill(NAME_I2I)
  await fillWorkflowJson(WF_BAD)
  await page.locator('.wfi-dialog button', { hasText: '导入并选用' }).click()
  await page.waitForTimeout(600)
  const warn = await page.locator('.el-message').allInnerTexts()
  assert(warn.some((t) => t.includes('LoadImage')), '缺 LoadImage 应被拦截并提示，实际 toast：' + JSON.stringify(warn))
  assert(!(await listTemplates()).some((t) => t.name === NAME_I2I), '被拦截的工作流不应写入模板库')

  // 4) 合法 i2i 工作流 → 导入成功并自动选用
  await fillWorkflowJson(WF_OK_I2I)
  await page.locator('.wfi-dialog button', { hasText: '导入并选用' }).click()
  await page.waitForTimeout(1200)
  const okMsg = await page.locator('.el-message').allInnerTexts()
  assert(okMsg.some((t) => t.includes('已导入') && t.includes(NAME_I2I)), '应提示导入成功，实际 toast：' + JSON.stringify(okMsg))
  const created = (await listTemplates()).find((t) => t.name === NAME_I2I)
  assert(created && created.mode === 'custom', '模板库应新增 mode=custom 的模板，实际：' + JSON.stringify(created))
  assert(!created.workflow || String(created.workflow).includes('LoadImage'), '入库工作流应含 LoadImage 节点')

  // 5) i2i 下拉里能选到刚导入的模板
  const sel = group().locator('.el-select')
  await sel.click()
  await page.waitForSelector('.el-select-dropdown:visible', { timeout: 4000 })
  const opts = await page.locator('.el-select-dropdown:visible .el-select-dropdown__item').allInnerTexts()
  await page.keyboard.press('Escape')
  assert(opts.some((o) => o.includes(NAME_I2I)), 'i2i 下拉应含刚导入的模板：' + JSON.stringify(opts))
  const selText = await sel.innerText()
  assert(selText.includes(NAME_I2I), '导入后应自动选用该模板，实际选中：' + selText)

  // 6) 文生图页共享同一模板库（同一份 settings.t2iTemplates），但含 LoadImage 的模板会被场景过滤。
  // 因此在 t2i 页再导入一份无 LoadImage 的 t2i 工作流，验证它出现在文生图下拉。
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForTimeout(900)
  const t2iBtn = page.locator('.t2i button', { hasText: '导入模板' }).first()
  assert(await t2iBtn.isVisible(), '文生图页应有可见的「导入模板」按钮')
  await t2iBtn.click()
  await page.waitForSelector('.wfi-dialog', { timeout: 5000 })
  const t2iTitle = await page.locator('.wfi-dialog .el-dialog__title').first().innerText()
  assert(t2iTitle.includes('文生图'), '文生图导入对话框标题应为文生图口径，实际：' + t2iTitle)

  await page.locator('.wfi-dialog .wfi-meta-row input').first().fill(NAME_T2I)
  await fillWorkflowJson(WF_OK_T2I)
  await page.locator('.wfi-dialog button', { hasText: '导入并选用' }).click()
  await page.waitForTimeout(1200)
  const t2iOk = await page.locator('.el-message').allInnerTexts()
  assert(t2iOk.some((t) => t.includes('已导入') && t.includes(NAME_T2I)), 't2i 导入应成功，实际 toast：' + JSON.stringify(t2iOk))

  // 导入成功后刷新模板列表再断言下拉
  await page.reload({ waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForTimeout(800)
  const t2iSel = page.locator('.t2i .param-group', { hasText: '工作流模板' }).locator('.el-select').first()
  await t2iSel.click()
  await page.waitForSelector('.el-select-dropdown:visible', { timeout: 4000 })
  const t2iOpts = await page.locator('.el-select-dropdown:visible .el-select-dropdown__item').allInnerTexts()
  await page.keyboard.press('Escape')
  assert(t2iOpts.some((o) => o.includes(NAME_T2I)), '文生图模板下拉应含刚导入的 t2i 模板：' + JSON.stringify(t2iOpts))

  await page.screenshot({ path: SHOT + '/i2i_import.png' })
  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('I2I_IMPORT_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  process.exitCode = 1
} finally {
  await browser.close()
  for (const t of await listTemplates()) {
    if (t.name === NAME_I2I || t.name === NAME_T2I) await deleteTemplate(t.id)
  }
  console.log('CLEANED')
}
