/* 端到端验收：高清放大模板「放大倍数」节点值可绑定到前台「放大倍数(scale)」
 *
 * 背景（2026-09-12 用户反馈）：
 *   「高清放大的模板中，这个节点（PrimitiveFloat 放大倍数）应该可以绑定高清放大页面的放大倍数，
 *     把节点的值绑定放开让我自己绑定。」
 *   - 原实现 BINDABLE_INPUT_MAP 只映射 CLIPTextEncode.text → prompt/negative，
 *     数值型 Primitive 节点的输入名是 value，不在 BINDABLE_PARAMS 里 → 无 🔗 按钮、无法绑定。
 *   - 后端模板分支也未把前台 scale 传入 _comfy_img2img_custom / values → 即便绑了 {{scale}} 也填不进。
 *
 * 验收（机器判定，退出码 0=UPSCALE_SCALE_BINDING_OK）：
 *   [1] 真实模板存在「放大倍数」PrimitiveFloat 节点，且初始未绑定 {{scale}}（前置条件）
 *   [2] buildGraph 逻辑：该 value 输入 bindable=true 且 bindableParams 含 'scale'
 *   [3] UI：打开模板管理 → 选中该模板 → 放大倍数节点出现 🔗 → 选择器提供「放大倍数」→ 绑定成功（徽标 + dirty）
 *   [4] 关闭弹窗「不保存」→ 重新拉库，workflow 里没有 {{scale}}（未误写库）
 *
 * 只读验收：全程不点保存，不改数据库。
 */
import { chromium } from 'playwright'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { dirname, resolve } from 'node:path'

const __dirname = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(__dirname, '..')
const SHOT = resolve(ROOT, 'shots')
const BASE = process.env.MANJU_BASE || 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const graphMod = await import(pathToFileURL(resolve(ROOT, 'src/modules/shared/composables/workflowGraph.js')).href)
const { buildGraph } = graphMod

const FAIL = []
function assert(cond, msg) {
  if (cond) console.log('  ok -', msg)
  else { console.error('  FAIL -', msg); FAIL.push(msg) }
}
const tplName = () => '传图版高清放大-ZIT'

async function fetchTpl() {
  const r = await fetch(API + '/t2i/templates', { signal: AbortSignal.timeout(6000) })
  const j = await r.json()
  const list = (j && j.data && j.data.templates) || []
  return list.find((x) => /高清放大/.test(x.name))
}

async function run() {
  let browser = null
  try {
    // ---------- [1][2] 纯逻辑：真实模板 + buildGraph ----------
    console.log('[1] 拉取真实高清放大模板')
    const tpl0 = await fetchTpl()
    assert(!!tpl0, '找到名为「高清放大」的模板')
    if (!tpl0) throw new Error('模板不存在')
    const wfStr0 = typeof tpl0.workflow === 'string' ? tpl0.workflow : JSON.stringify(tpl0.workflow)
    assert(!wfStr0.includes('{{scale}}'), '初始模板未含 {{scale}}（前置条件：未绑定）')

    console.log('[2] buildGraph：放大倍数节点 value 可绑定到 scale')
    const g = buildGraph(tpl0.workflow, tpl0.scene || 'i2i')
    const pfNode = g.nodes.find((n) => /放大倍数/.test(String((n.data && n.data.title) || '')))
    assert(!!pfNode, 'buildGraph 找到标题为「放大倍数」的节点')
    const pfVal = pfNode && pfNode.data.inputs.find((i) => i.key === 'value')
    assert(!!pfVal && pfVal.kind === 'literal', '放大倍数节点的 value 是字面值（可操作）')
    assert(!!pfVal && pfVal.bindable === true, '放大倍数 value bindable=true（UI 会渲染 🔗 按钮）')
    assert(!!pfVal && Array.isArray(pfVal.bindableParams) && pfVal.bindableParams.includes('scale'),
      '放大倍数 value 的 bindableParams 含 scale（放大倍数）')

    // ---------- [3] UI：真实点 🔗 绑定 ----------
    console.log('[3] UI：模板管理里把放大倍数绑到前台放大倍数')
    browser = await chromium.launch({ headless: true })
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
    const page = await ctx.newPage()
    const consoleErrors = []
    page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) consoleErrors.push(m.text()) })
    page.on('pageerror', (e) => consoleErrors.push('PAGEERROR: ' + e.message))

    // 高清放大模板 scene=i2i，只出现在图生图页面的模板管理里（文生图页按 scene 过滤掉）
    await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
    await page.waitForSelector('.segment-tabs.gen-method', { timeout: 12000 })
    await page.waitForTimeout(900)

    const manageBtn = page.locator('.panel .param-group', { hasText: '工作流模板' })
      .locator('button', { hasText: '管理' }).first()
    await manageBtn.waitFor({ state: 'visible', timeout: 8000 })
    await manageBtn.click()
    await page.waitForSelector('.el-dialog:has-text("模板管理")', { timeout: 8000 })

    const item = page.locator(`.tm-item:has-text("${tplName()}")`).first()
    await item.waitFor({ state: 'visible', timeout: 6000 })
    await item.click()
    await page.waitForSelector('.vue-flow__node:has-text("PrimitiveFloat")', { timeout: 8000 })

    const node = page.locator('.vue-flow__node:has-text("放大倍数")').first()
    await node.waitFor({ state: 'visible', timeout: 6000 })
    const row = node.locator('.wf-row').filter({ hasText: 'value' }).first()
    const bindBtn = row.locator('.wf-bind').first()
    await bindBtn.waitFor({ state: 'visible', timeout: 4000 })
    assert(true, '放大倍数节点出现 🔗 绑定按钮')
    await bindBtn.click()
    await page.waitForTimeout(300)

    const picker = page.locator('body > .wf-picker').first()
    await picker.waitFor({ state: 'visible', timeout: 3000 })
    const opt = picker.locator('.wf-picker-opt').filter({ hasText: '放大倍数' }).first()
    await opt.waitFor({ state: 'visible', timeout: 3000 })
    const optText = await opt.innerText()
    assert(/放大倍数/.test(optText) && /scale/.test(optText), '选择器提供「放大倍数 (scale)」选项')
    await opt.click()
    await page.waitForTimeout(400)

    const boundBadge = node.locator('.wf-val-bound').first()
    await boundBadge.waitFor({ state: 'visible', timeout: 3000 })
    const badgeText = await boundBadge.innerText()
    assert(/放大倍数/.test(badgeText), '绑定后行显示「⟶ 放大倍数 ▾」徽标')
    await page.waitForSelector('.tm-dirty:has-text("未保存")', { timeout: 3000 })
    assert(true, '出现「未保存」脏标记（证明绑定写入待保存状态）')
    await page.screenshot({ path: resolve(SHOT, 'upscale_scale_binding.png'), fullPage: false }).catch(() => {})

    // ---------- [4] 不保存关闭 → 库不变 ----------
    console.log('[4] 不保存关闭，校验数据库未被写入')
    const headerBtn = page.locator('.el-dialog:has-text("模板管理") .el-dialog__headerbtn').first()
    if (await headerBtn.count() > 0) await headerBtn.click()
    await page.waitForTimeout(500)
    // 若关闭时弹了确认（useConfirm/自研），点「放弃」以不保存
    const giveUp = page.locator('button:has-text("放弃")').first()
    if (await giveUp.count() > 0 && await giveUp.isVisible().catch(() => false)) {
      await giveUp.click()
      await page.waitForTimeout(400)
    }
    await browser.close()
    browser = null

    const tpl1 = await fetchTpl()
    const wfStr1 = typeof tpl1.workflow === 'string' ? tpl1.workflow : JSON.stringify(tpl1.workflow)
    assert(!wfStr1.includes('{{scale}}'), '关闭不保存后 DB 里仍无 {{scale}}（未误写库）')
    assert(consoleErrors.length === 0, '无未捕获前端错误' + (consoleErrors.length ? '：' + JSON.stringify(consoleErrors) : ''))
  } catch (e) {
    console.error('EXCEPTION:', e && e.message)
    FAIL.push('EXCEPTION: ' + (e && e.message))
    if (browser) await browser.close().catch(() => {})
  }

  if (FAIL.length) {
    console.error('\nFAILED:', FAIL.length)
    process.exit(1)
  }
  console.log('\nUPSCALE_SCALE_BINDING_OK')
  process.exit(0)
}

run()
