// 验收：模板导入弹窗 redesign
// 1) 拖入 JSON 后模板名按文件名自动填充
// 2) 核心参数以只读卡片展示（尺寸/步数CFG/采样器调度/底模/LoRA/节点清单）
// 3) 原始 JSON 默认折叠，展开后为树形可折叠预览
// 机器判定：断言失败抛错并以非零退出码结束。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const WORKFLOW = {
  '1': {
    class_type: 'CheckpointLoaderSimple',
    inputs: { ckpt_name: 'v1-5-pruned-emaonly.safetensors' }
  },
  '2': {
    class_type: 'EmptyLatentImage',
    inputs: { width: 1024, height: 576, batch_size: 1 }
  },
  '3': {
    class_type: 'CLIPTextEncode',
    inputs: { text: 'masterpiece, best quality', clip: ['1', 1] }
  },
  '4': {
    class_type: 'CLIPTextEncode',
    inputs: { text: 'low quality', clip: ['1', 1] }
  },
  '5': {
    class_type: 'KSampler',
    inputs: {
      seed: 123, control_after_generate: 'fixed', steps: 25, cfg: 7.5,
      sampler_name: 'dpmpp_2m', scheduler: 'karras', denoise: 1.0,
      model: ['1', 0], positive: ['3', 0], negative: ['4', 0], latent_image: ['2', 0]
    }
  },
  '6': {
    class_type: 'VAEDecode',
    inputs: { samples: ['5', 0], vae: ['1', 2] }
  },
  '7': {
    class_type: 'SaveImage',
    inputs: { filename_prefix: 'ComfyUI', images: ['6', 0] }
  }
}

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
await page.addInitScript(() => {
  localStorage.setItem('wn_i2i_gen_method', 'local')
})
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.t2i', { timeout: 10000 })

  // 打开导入弹窗
  await page.locator('button', { hasText: '导入模板' }).first().click()
  await page.waitForSelector('.wfi-dialog', { timeout: 4000 })

  const title = await page.locator('.wfi-dialog .el-dialog__title').innerText()
  assert(title.includes('导入自定义文生图模板'), '弹窗标题应为文生图导入: ' + title)

  // 拖入文件：验证文件名自动填充模板名
  const fileInput = page.locator('.wfi-dialog input[type=file]')
  await fileInput.setInputFiles({
    name: 'my_anime_template.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(WORKFLOW))
  })
  await page.waitForTimeout(500)

  const nameVal = await page.locator('.wfi-dialog .wfi-meta-row input').first().inputValue()
  assert(nameVal === 'my_anime_template', '模板名应按文件名自动填充: ' + nameVal)

  // 验证文件 chip 出现
  const chip = await page.locator('.wfi-dialog .wfi-file-name').innerText()
  assert(chip.includes('my_anime_template.json'), '应显示文件名 chip: ' + chip)

  // 验证核心参数卡片
  const summaryText = await page.locator('.wfi-dialog .wfi-summary').innerText()
  assert(summaryText.includes('1024 × 576'), '尺寸卡片应显示 1024 × 576: ' + summaryText)
  assert(summaryText.includes('25 步 / CFG 7.5'), '步数/CFG 卡片错误: ' + summaryText)
  assert(summaryText.includes('dpmpp_2m / karras'), '采样器/调度卡片错误: ' + summaryText)
  assert(summaryText.includes('v1-5-pruned-emaonly.safetensors'), '底模卡片错误: ' + summaryText)

  // 验证节点清单 chip
  const nodeText = await page.locator('.wfi-dialog .wfi-node-list').innerText()
  assert(nodeText.includes('采样器'), '节点清单应含 采样器: ' + nodeText)
  assert(nodeText.includes('加载底模'), '节点清单应含 加载底模: ' + nodeText)
  assert(nodeText.includes('保存图像'), '节点清单应含 保存图像: ' + nodeText)

  // 原始 JSON 默认折叠
  let jsonTreeVisible = await page.locator('.wfi-dialog .wfi-json-tree').isVisible().catch(() => false)
  assert(!jsonTreeVisible, '原始 JSON 树默认应折叠')

  // 展开 JSON 树
  await page.locator('.wfi-dialog .wfi-json-bar').click()
  await page.waitForTimeout(300)
  jsonTreeVisible = await page.locator('.wfi-dialog .wfi-json-tree').isVisible().catch(() => false)
  assert(jsonTreeVisible, '点击后 JSON 树应展开')

  // 树形结构可见（折叠箭头 + 键名）
  const treeText = await page.locator('.wfi-dialog .wfi-json-tree').innerText()
  assert(treeText.includes('class_type'), 'JSON 树应显示结构化键名: ' + treeText)

  await page.screenshot({ path: SHOT + '/workflow_import_dialog_t2i.png' })

  // === 图生图弹窗 ===
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.i2i', { timeout: 10000 })
  await page.waitForTimeout(600)

  await page.locator('.i2i button', { hasText: '导入模板' }).first().click()
  await page.waitForSelector('.wfi-dialog', { timeout: 4000 })

  const i2iTitle = await page.locator('.wfi-dialog .el-dialog__title').innerText()
  assert(i2iTitle.includes('导入自定义图生图工作流'), '弹窗标题应为图生图导入: ' + i2iTitle)

  const i2iFileInput = page.locator('.wfi-dialog input[type=file]')
  await i2iFileInput.setInputFiles({
    name: 'i2i_denoise_test.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(WORKFLOW))
  })
  await page.waitForTimeout(500)

  const i2iSummary = await page.locator('.wfi-dialog .wfi-summary').innerText()
  assert(i2iSummary.includes('去噪'), '图生图摘要应含去噪卡片: ' + i2iSummary)
  assert(i2iSummary.includes('1'), '去噪值应为 1: ' + i2iSummary)

  await page.screenshot({ path: SHOT + '/workflow_import_dialog_i2i.png' })

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('WORKFLOW_IMPORT_DIALOG_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await page.screenshot({ path: SHOT + '/workflow_import_dialog_fail.png' }).catch(() => {})
  await browser.close()
  process.exit(1)
} finally {
  await browser.close()
}
