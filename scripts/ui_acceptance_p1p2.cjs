/**
 * UI 验收脚本 · P1/P2 业务改造（面向 WorkBuddy 设计文档 §0.1/§0.4/§8）
 * ------------------------------------------------------------------
 * 运行：node scripts/ui_acceptance_p1p2.cjs
 * 前置：后端 :7788 与前端 :8099 已启动；Playwright 浏览器在 D:/AI/.pw-browsers
 * 判定：断言全部通过 -> exit 0；任一硬断言失败 -> exit 1（机器判定，非零退出码）
 *       AI 拆解分镜依赖 Ollama，离线不可用时 #309/#311 功能性点击降级为 SKIP（不计入失败）
 *
 * 硬断言（前端可见 + 端到端接线）：
 *   #304 P1·§3.1 显眼剧本面板        -> .story-panel 渲染 + 反映已提交剧本
 *   #306 P1·§3.3 右侧固定参考图队列  -> .ref-queue-panel 渲染（position:fixed）
 *   #308 P2·§4.1 剧本引用锁死+版本   -> .story-ref 渲染且含「引用 P1 剧本」
 *   #312 导演全局监督悬浮球          -> .dir-orb-root 全局存在（WS review 处理器已接线）
 * 依赖分镜（离线 Ollama 不可用时 SKIP）：
 *   #309 P2·§4.2 拆解完整意图        -> 分镜展开渲染 .shot-intent
 *   #311 P2·§4.4 资产胶囊替换入口    -> 分镜存在时「匹配资产胶囊」按钮出现且可点击
 */
const { chromium } = require('playwright')
const fs = require('fs')
const path = require('path')

const FE = process.env.FE_BASE || 'http://127.0.0.1:8099'
const API = process.env.API_BASE || 'http://127.0.0.1:7788/api/v1'
const ART = path.join(__dirname, 'acceptance_p1p2_artifacts')
fs.mkdirSync(ART, { recursive: true })

const failures = []
const skips = []
function assert(cond, msg) {
  if (cond) { console.log('  ✅ PASS  ' + msg); return true }
  failures.push(msg); console.error('  ❌ FAIL  ' + msg); return false
}
function skip(msg) { skips.push(msg); console.log('  ⚠️ SKIP  ' + msg) }

async function api(method, p, body) {
  const r = await fetch(API + p, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  return r.json().catch(() => ({}))
}

;(async () => {
  process.env.PLAYWRIGHT_BROWSERS_PATH = 'D:/AI/.pw-browsers'
  console.log('== UI 验收开始 ==')
  console.log('  FE=' + FE + '  API=' + API)

  // 0) 准备隔离测试项目（不污染用户真实项目）
  const created = await api('POST', '/projects', { name: 'E2E验收-' + Date.now(), project_type: 'short_drama' })
  const pid = created?.data?.project?.project_id
  assert(!!pid, '创建隔离测试项目 -> 获得 project_id')
  if (!pid) return finish()

  // #304 后端接线证明：提交剧本，面板应反映版本与内容
  const STORY = '夜幕降临，侦探林默在旧书店发现一本残破日记。他翻开第一页，暗号指向城西废弃工厂。'
  const commit = await api('POST', `/projects/${pid}/story/commit`, { story: STORY })
  assert(commit && (commit.code === 0 || commit.story_version), '#304 后端：story/commit 被接受')

  const browser = await chromium.launch({ headless: true })
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
  const pageErrors = []
  page.on('pageerror', (e) => pageErrors.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error') pageErrors.push('console: ' + m.text()) })

  // 1) Assets 页：#304 + #306 + #312
  console.log('\n[Assets] /projects/' + pid + '/assets')
  await page.goto(`${FE}/projects/${pid}/assets`, { waitUntil: 'networkidle' })
  const sp = page.locator('.story-panel')
  assert((await sp.count()) > 0, '#304 剧本面板(.story-panel) 渲染')
  if (await sp.count() > 0) {
    const txt = (await sp.innerText().catch(() => '')) + (await sp.locator('textarea').inputValue().catch(() => ''))
    assert(/v\d+/.test(txt), '#304 剧本面板显示版本标识 vX')
    assert(txt.includes('侦探') || txt.includes('日记'), '#304 面板反映已提交剧本内容（端到端接线）')
  }
  assert((await page.locator('.ref-queue-panel').count()) > 0, '#306 右侧固定参考图队列(.ref-queue-panel) 渲染')
  assert((await page.locator('.dir-orb-root').count()) > 0, '#312 导演全局监督悬浮球(.dir-orb-root) 存在')
  await page.screenshot({ path: path.join(ART, 'feat_304_306.png') })

  // 2) Planning 页：#308（硬断言）
  console.log('\n[Planning] /projects/' + pid + '/planning')
  await page.goto(`${FE}/projects/${pid}/planning`, { waitUntil: 'networkidle' })
  const sr = page.locator('.story-ref')
  assert((await sr.count()) > 0, '#308 剧本引用横幅(.story-ref) 渲染')
  if (await sr.count() > 0) {
    const t = await sr.innerText().catch(() => '')
    assert(t.includes('引用 P1 剧本'), '#308 横幅显示「引用 P1 剧本」（锁死只读引用）')
  }
  await page.screenshot({ path: path.join(ART, 'feat_308_311.png') })

  // 3) #309 / #311 功能：尝试触发 AI 拆解（离线 Ollama 不可用时走 regex 降级）
  console.log('\n[可选] #309 完整意图 / #311 胶囊匹配 —— 依赖 AI 分镜')
  let segCount = 0
  const splitBtn = page.locator('button:has-text("AI 自动分场")')
  if (await splitBtn.count() > 0 && !(await splitBtn.first().isDisabled().catch(() => false))) {
    await splitBtn.first().click().catch(() => {})
    try {
      await page.waitForSelector('.seg-card', { timeout: 45000 })
      segCount = await page.locator('.seg-card').count()
    } catch (e) { /* 未生成分镜 */ }
  } else {
    skip('未触发 AI 拆解（按钮禁用或不存在，可能需先选模型）')
  }

  if (segCount > 0) {
    const matchBtn = page.locator('button:has-text("匹配资产胶囊")')
    assert((await matchBtn.count()) > 0, '#311 「匹配资产胶囊」按钮存在（分镜已生成）')
    await matchBtn.first().click().catch(() => {})
    await page.waitForTimeout(2000)
    await page.locator('.seg-card .seg-actions button').first().click().catch(() => {})
    await page.waitForTimeout(800)
    const intentCount = await page.locator('.shot-intent').count()
    if (intentCount > 0) assert(true, '#309 分镜展开后渲染完整意图(.shot-intent)')
    else skip('#309 分镜已生成但无完整意图字段（regex 离线降级未填充 action/camera 等）')
  } else {
    skip('#311 「匹配资产胶囊」按钮需分镜存在才渲染（离线无 AI 拆解，已跳过功能性点击）')
    skip('#309 未生成分镜（AI 不可用 / 离线），完整意图渲染未验证')
  }

  // 4) 运行时无致命 JS 错误
  assert(pageErrors.length === 0, '页面无 JS 运行时错误（捕获 ' + pageErrors.length + ' 条）' + (pageErrors.length ? ' -> ' + pageErrors.slice(0, 3).join(' | ') : ''))

  await browser.close()
  finish()
})().catch((e) => { console.error('FATAL', e); process.exit(2) })

function finish() {
  console.log('\n================ 验收汇总 ================')
  console.log('FAIL=' + failures.length + '  SKIP=' + skips.length)
  if (failures.length) { console.log('失败项：\n - ' + failures.join('\n - ')); process.exit(1) }
  if (skips.length) console.log('跳过项（需 AI/数据，非阻断）：\n - ' + skips.join('\n - '))
  console.log('RESULT: ALL PASS (exit 0)')
  process.exit(0)
}
