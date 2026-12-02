/**
 * 验收：角色参考图「链式生成」前端契约（2026-09-17）
 *
 * 目标（用户诉求）：不再一次性并行 5 张，改为
 *   基础设定图（文生图）→ 定妆照（图生图）→ 四视图 4 张（图生图）→ 本地拼接总览图
 *
 * 断言（机器判定，任一失败即非零退出）：
 *  1. 角色编辑弹窗内「参考图集（Lock 锁定）」区块可见
 *  2. 生成引擎默认选中「在线模型」（链式图生图依赖在线模型）
 *  3. 切到「本地 ComfyUI」时出现警示文案（禁止静默退化成文生图）
 *  4. 参考图集区文案体现链式流程（基础设定图 / 定妆照 / 四视图）
 *  5. 后端 GET /assets/{id}/reference-set 的 prompt_preview 覆盖链式 6 段
 *  6. 全程无 JS 报错
 *
 * 运行：node tests/verify_reference_chain_ui.mjs（需 7788 + 8099 已启动）
 */
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const PID = process.env.VERIFY_PID || '4636d5b7-5ed0-428c-b3f7-d623d69c6ab2'
const ROLE_ID = process.env.VERIFY_ROLE_ID || '4e5fcc48-77d0-48d0-b45c-5c621584a4b6' // 程晴

const CHAIN = ['standard_portrait', 'styling', 'front_half', 'front_full', 'side_full', 'back_full']

let failures = 0
const ok = (cond, msg) => {
  if (cond) console.log('  ✓ ' + msg)
  else { console.log('  ✗ ' + msg); failures++ }
}

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1600, height: 1000 } })
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()) })

const API = BASE + '/api/v1'
let savedQueue = null

try {
  console.log('[0] 备份并临时清空「逐项提取」草稿（仅当项目停在 extract 阶段时）')
  // 背景：2026-09-17 阶段化重构后，队列未清时资产页停在 extract 阶段、不渲染资产网格，
  // 角色卡打不开。这里临时清空以便验证，验证结束后原样恢复（不留副作用）。
  try {
    const rd = await (await fetch(`${API}/projects/${PID}/extract-draft`)).json()
    savedQueue = (rd && rd.data && rd.data.queue) || null
    if (savedQueue && savedQueue.length) {
      await fetch(`${API}/projects/${PID}/extract-draft`, { method: 'DELETE' })
      console.log('  已临时清空草稿（' + savedQueue.length + ' 项），验证后恢复')
    }
  } catch (e) { console.log('  草稿读取失败（忽略）：' + e.message) }

  console.log('[1] 打开项目资产页')
  await page.goto(`${BASE}/projects/${PID}/assets`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  // 阶段化重构后 ops 阶段才渲染资产网格，且 ready 前置有异步加载，需等卡片真正出现
  await page.waitForSelector('.asset-card', { timeout: 30000 }).catch(() => {})
  await page.waitForTimeout(2000)

  console.log('[2] 打开角色编辑弹窗')
  let opened = false
  const cards = page.locator('.asset-card, .asset-add-card ~ div, .asset-grid > div').first()
  // 逐个尝试 hover 后点「编辑角色」按钮
  const editBtns = page.locator('button.card-act[title="编辑角色"]')
  const n = await editBtns.count()
  console.log('  找到「编辑角色」按钮数：' + n)
  for (let i = 0; i < Math.min(n, 5); i++) {
    try {
      const btn = editBtns.nth(i)
      await btn.scrollIntoViewIfNeeded({ timeout: 5000 }).catch(() => {})
      await btn.click({ timeout: 5000, force: true })
      await page.waitForSelector('.role-editor-dialog', { state: 'visible', timeout: 8000 })
      opened = true
      break
    } catch (e) { /* 换下一个 */ }
  }
  ok(opened, '角色编辑弹窗可打开')
  if (!opened) {
    // 失败诊断：落截图 + 打印页面可见文本片段（资产网格可能停在非 ops 阶段）
    await page.screenshot({ path: '.tmp/refchain_no_editor.png', fullPage: false }).catch(() => {})
    const dump = await page.evaluate(() => (document.body.innerText || '').slice(0, 600))
    console.log('  诊断 · 页面文本片段：\n' + dump.replace(/\n+/g, ' | '))
    throw new Error('未能打开角色编辑弹窗（选择器失效）')
  }

  console.log('[3] 参考图集区块 + 链式文案')
  // 页面上可能同时存在角色卡内与右侧资产运营面板两个 ReferenceGenPanel，
  // 必须限定在角色编辑弹窗内，否则会命中被遮罩覆盖的隐藏实例。
  const dlg = page.locator('.role-editor-dialog')
  const refset = dlg.locator('.re-refset')
  ok(await refset.count() > 0, '存在参考图集区块 .re-refset')
  const refText = (await refset.first().innerText().catch(() => '')) || ''
  ok(refText.includes('参考图集'), '区块标题为「参考图集（Lock 锁定）」')
  ok(refText.includes('基础设定图'), '文案体现「基础设定图」（链式第 1 段）')
  ok(refText.includes('定妆照') && refText.includes('四视图'), '文案体现「定妆照 → 四视图」链路')

  console.log('[4] 生成引擎默认在线 + 本地警示')
  const activeEngine = await dlg.locator('.rgp .el-radio-button.is-active').first().innerText().catch(() => '')
  ok(activeEngine.includes('在线模型'), '生成引擎默认选中「在线模型」（实际：' + activeEngine.trim() + '）')
  await dlg.locator('.rgp .el-radio-button', { hasText: '本地 ComfyUI' }).first().click({ timeout: 8000 })
  await page.waitForTimeout(600)
  const warn = await dlg.locator('.rgp .rgp-hint', { hasText: '暂不支持本地' }).count()
  ok(warn > 0, '切到「本地 ComfyUI」出现警示（图生图需在线模型，禁止静默退化）')

  console.log('[5] 后端 prompt_preview 覆盖链式 6 段')
  const preview = await page.evaluate(async (id) => {
    const r = await fetch('/api/v1/assets/' + id + '/reference-set')
    const j = await r.json()
    return ((j.data || {}).prompt_preview) || {}
  }, ROLE_ID)
  const keys = Object.keys(preview)
  ok(keys.length === CHAIN.length && CHAIN.every((k) => keys.includes(k)),
    'prompt_preview 恰为链式 6 段：' + JSON.stringify(keys))
  const stylingPrompt = preview.styling || ''
  ok(stylingPrompt.includes('based on the given reference image'),
    '定妆照提示词含身份锁（以参考图为本）')
  ok((preview.back_full || '').includes('plain pure white background'),
    '背面全身提示词强制纯白背景')

  console.log('[6] 无 JS 报错')
  const real = errors.filter((e) => !/favicon|404 \(Not Found\)/i.test(e))
  ok(real.length === 0, '无页面 JS 报错' + (real.length ? '：' + real.slice(0, 2).join(' | ') : ''))
} catch (e) {
  console.log('  ✗ 执行异常：' + e.message)
  failures++
} finally {
  // 还原提取草稿（不留副作用）
  if (savedQueue && savedQueue.length) {
    try {
      await fetch(`${API}/projects/${PID}/extract-draft`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ queue: savedQueue }),
      })
      console.log('[7] 已还原逐项提取草稿（' + savedQueue.length + ' 项）')
    } catch (e) { console.log('  ✗ 草稿还原失败：' + e.message); failures++ }
  }
  await browser.close()
}

console.log(failures === 0 ? '\nREFERENCE_CHAIN_UI_OK' : `\nFAILED: ${failures} 项`)
process.exit(failures === 0 ? 0 : 1)
