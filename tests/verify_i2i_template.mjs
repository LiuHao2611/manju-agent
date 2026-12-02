// 验收 i2i 本地「工作流模板」下拉：出现 + 按名排序 + 刷新记忆 + 最近分组 + 提交携带 template_id。
// 机器判定：断言失败抛错并以非零退出码结束。仅只读验证 + 清理自建测试模板。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
// 测试模板由本脚本自建（自足可重复运行），创建后回填真实 id
const WF = JSON.stringify({ prompt: { '1': { class_type: 'LoadImage', inputs: { image: 'p.png' } } } })
let ALPHA_ID = ''
let ZETA_ID = ''
const errors = []

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

async function createTemplate(name) {
  const r = await fetch(BASE + '/api/v1/t2i/templates', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, category: '验收', mode: 'custom', workflow: WF }),
  })
  const j = await r.json()
  const tpl = (j && j.data && j.data.template) || {}
  if (!tpl.id) throw new Error('SETUP FAIL: 创建模板失败 ' + name + ' → ' + JSON.stringify(j))
  return tpl.id
}

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
await page.addInitScript(() => {
  const o = window.fetch
  window.__editBody = null
  window.fetch = (u, opt) => {
    if (typeof u === 'string' && u.includes('/api/v1/t2i/edit') && opt && opt.body instanceof FormData) {
      const e = {}
      for (const [k, v] of opt.body.entries()) e[k] = String(v).slice(0, 80)
      window.__editBody = JSON.stringify(e)
    }
    return o(u, opt)
  }
})
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

async function upload() {
  const fi = page.locator('.panel .el-upload input[type=file]').first()
  await fi.setInputFiles({ name: 'src.png', mimeType: 'image/png', buffer: Buffer.from(PNG, 'base64') }, { force: true })
  await page.waitForTimeout(300)
}
const tmpl = () => page.locator('.panel .param-group', { hasText: '工作流模板' }).locator('.el-select')

try {
  ALPHA_ID = await createTemplate('Alpha模板')
  ZETA_ID = await createTemplate('Zeta模板')
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })
  await page.waitForTimeout(900) // 等 loadI2iTemplates

  // 1) 模板下拉出现
  const sel = tmpl()
  await sel.click()
  await page.waitForSelector('.el-select-dropdown:visible', { timeout: 4000 })
  const opts = await page.locator('.el-select-dropdown:visible .el-select-dropdown__item').allInnerTexts()
  await page.keyboard.press('Escape')
  assert(opts.some((o) => o.includes('Alpha模板')), '下拉应含 Alpha模板: ' + JSON.stringify(opts))
  assert(opts.some((o) => o.includes('Zeta模板')), '下拉应含 Zeta模板: ' + JSON.stringify(opts))
  // 2) 按名排序：Alpha 在 Zeta 前
  const ai = opts.findIndex((o) => o.includes('Alpha模板'))
  const zi = opts.findIndex((o) => o.includes('Zeta模板'))
  assert(ai >= 0 && zi >= 0 && ai < zi, '按名排序 Alpha 应在 Zeta 前: ' + JSON.stringify(opts))

  // 3) 选 Zeta
  await sel.click()
  await page.waitForSelector('.el-select-dropdown:visible', { timeout: 4000 })
  await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: 'Zeta模板' }).click()
  await page.waitForTimeout(300)
  await upload()

  // 4) 刷新后记住
  await page.reload({ waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })
  await page.waitForTimeout(700)
  const selText = await sel.innerText()
  assert(selText.includes('Zeta模板'), '刷新后模板应记住 Zeta模板: ' + selText)
  const ls = await page.evaluate(() => localStorage.getItem('wn_i2i_template'))
  assert(ls && ls.includes(ZETA_ID), 'localStorage wn_i2i_template 应含 ZetaId: ' + ls)

  // 5) 最近使用分组出现
  await sel.click()
  await page.waitForSelector('.el-select-dropdown:visible', { timeout: 4000 })
  const recentCount = await page.locator('.el-select-dropdown:visible .el-select-group__title', { hasText: '最近使用' }).count()
  await page.keyboard.press('Escape')
  assert(recentCount > 0, '应出现「最近使用」分组')

  // 6) 提交携带 template_id
  await upload()
  const genBtn = page.locator('.panel button', { hasText: '开始编辑' }).first()
  console.log('BTN_COUNT', await page.locator('.panel button').count())
  console.log('BTN_TXT', JSON.stringify(await page.locator('.panel button').allInnerTexts()))
  await genBtn.click()
  await page.waitForTimeout(800)
  const toast = await page.locator('.el-message').allInnerTexts().catch(() => [])
  console.log('TOAST', JSON.stringify(toast))
  await page.waitForTimeout(1200)
  const eb = await page.evaluate(() => window.__editBody)
  console.log('EDIT_BODY', eb)
  assert(eb != null, '应发出 /api/v1/t2i/edit 请求（FormData 被捕获）')
  assert(eb.includes('template_id') && eb.includes(ZETA_ID), '提交体应包含 template_id=' + ZETA_ID + '；实际: ' + eb)
  await page.screenshot({ path: SHOT + '/i2i_template.png' })

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('I2I_TEMPLATE_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await browser.close()
  process.exit(1)
} finally {
  await browser.close()
  // 清理自建测试模板
  for (const id of [ALPHA_ID, ZETA_ID]) {
    if (!id) continue
    try {
      await fetch(BASE + '/api/v1/t2i/templates', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) })
    } catch (_) {}
  }
  console.log('CLEANED')
}
