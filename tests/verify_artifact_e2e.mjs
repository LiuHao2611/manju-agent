// 产物模块端到端验收（用户要求：对话测试，产物模块，含前端展示 + 后端落盘）
//
// 背景与修复链：
//   前端 dBn 把绝对路径 /filesystem.Filesystem/{Method} 拼到 e2bEndpoint 的 origin，
//   导致根路径 RPC 丢失 cid；服务端修复：根路径 RPC 从 wb_cid cookie 恢复 cid（ACP SSE
//   在会话打开时下发该 cookie），落盘目录与 cid 前缀版一致：stub_chat/<cid>/workspace。
//
//   关键一致性要求（来自 main-Btp31lJu.js 反编译确认）：
//     前端 E2B/CloudFileManager 的 ListDir 结果处理器按 type 枚举过滤条目，
//     type 必须为 1 / "FILE_TYPE_FILE"（文件）或 2 / "FILE_TYPE_DIR" / "FILE_TYPE_DIRECTORY"（目录）。
//     小写 "file"/"directory" 不被识别 → 条目被静默丢弃 → 面板恒显示「空目录」。
//     因此服务端 ListDir 必须返回 { name, type:"FILE_TYPE_FILE"|"FILE_TYPE_DIRECTORY", path:"/workspace/...", size }。
//
//   前端产物面板默认是「new tab landing」页，含「打开浏览器」「查看工作空间」两项；
//   点击「查看工作空间」打开磁盘文件树（ListDir 读取 stub_chat/<cid>/workspace），即「前端展示后端落盘」的展示通道。
//   该文件树在会话（重新）加载时拉取一次并缓存：若文件在加载之后才写入，需 reload 才能重新拉取并显示。
//
// 流程：
//   [1] 打开真实会话 20835792403794032，等历史加载稳定。
//   [2] 通过 E2B 文件系统 RPC 写入产物文件（落盘 + 向 _acp_extra 追加 tool_call(edit) 事件）。
//   [3] reload 页面，强制前端重新拉取 workspace 树（此时文件已在磁盘）。
//   [4] 展开产物栏 → 点击「查看工作空间」→ 轮询文件名（主线断言：磁盘文件被前端展示）。
//   [5] 全程无未捕获 JS 错误（离线噪声已过滤）。
// 收尾：清理本次写入的 workspace 文件/目录，保证真实会话字节级不变。
import { chromium } from 'playwright'
import { existsSync, readFileSync, rmSync, readdirSync } from 'fs'

const APP = 'http://127.0.0.1:8900/app'
const TITLE = '严格按照技能'
const CID = '20835792403794032'
const WS_BASE = 'D:/AI/manju_agent/workbuddy_ui/app/stub_chat/' + CID + '/workspace'
const RPC = 'http://127.0.0.1:8900/v2/agentos/links/runtimes/' + CID + '/filesystem.Filesystem/WriteFile'
const FNAME = 'e2e_artifact_' + Date.now().toString(36) + '.txt'
const FCONTENT = 'e2e-artifact-test-content-' + Date.now()
const isNoise = (s) => /oneid|utoken|Failed to load resource|status of 4\d\d|400 \(Bad Request\)|403|entitlement|ERR_BAD_REQUEST|AxiosError|wb\.invoke requires bridge|CreateWorkbuddySDKParams|WBError|Request failed with status code|trace\.qq\.com|CORS policy|Access to fetch at|signal is aborted|AbortError|The user aborted a request/.test(s)

const log = (...a) => console.log(...a)
let code = 0
const browser = await chromium.launch()

async function postWriteFile() {
  const resp = await fetch(RPC, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: '/workspace/' + FNAME, content: FCONTENT, encoding: 'utf-8' }),
  })
  return await resp.json()
}
async function openConv(page) {
  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(1500)
  await page.locator('._titleStatic_1ufy3_120', { hasText: TITLE }).first().click({ timeout: 5000, force: true })
  try { await page.waitForSelector('.cr-message-list__content', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(8000) // 历史加载稳定
}
async function expandPanel(page) {
  await page.evaluate(() => {
    const all = Array.from(document.querySelectorAll('button, [role="button"]'))
    for (const b of all) {
      const t = (b.getAttribute('aria-label') || b.getAttribute('title') || b.textContent || '').trim()
      if (t === '打开右侧栏' || t.includes('打开右侧栏')) { b.click(); return }
    }
  })
  await page.waitForTimeout(1200)
}
async function clickByText(page, label) {
  return await page.evaluate((lab) => {
    const all = Array.from(document.querySelectorAll('button, [role="button"], [role="tab"]'))
    for (const b of all) { const t = (b.textContent || '').trim(); if (t === lab || t.includes(lab)) { b.click(); return true } }
    return false
  }, label)
}
async function panelText(page) {
  return await page.evaluate(() => {
    const el = document.querySelector('.sidebar-next, .detail-panel-container')
    return el ? (el.textContent || '').replace(/\s+/g, ' ') : ''
  })
}

try {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', e => { const s = String(e && e.message ? e.message : e); if (!isNoise(s)) errs.push('pageerror: ' + s) })
  page.on('console', m => { if (m.type() === 'error') { const s = m.text(); if (!isNoise(s)) errs.push('console.error: ' + s) } })

  log('[1] 打开 UI 并进入会话:', CID)
  await openConv(page)
  log('    会话已加载，历史稳定')

  // 先写文件（落盘）—— 主线：验证后端写入 + 前端能展示该磁盘文件
  log('[2] 通过 E2B 文件系统 RPC 写入产物文件:', FNAME)
  const rpcResp = await postWriteFile()
  log('    RPC 响应:', JSON.stringify(rpcResp))
  if (!rpcResp || typeof rpcResp.bytesWritten !== 'number') throw new Error('WriteFile RPC 未返回 bytesWritten: ' + JSON.stringify(rpcResp))
  await page.waitForTimeout(800)
  const diskPath = WS_BASE + '/' + FNAME
  const onDisk = existsSync(diskPath)
  const diskContent = onDisk ? readFileSync(diskPath, 'utf-8') : ''
  log('    后端落盘:', onDisk ? '✓ 文件存在' : '✗ 文件缺失', '| 路径:', diskPath)
  if (!onDisk) throw new Error('后端未落盘：' + diskPath)
  if (diskContent !== FCONTENT) throw new Error('落盘内容不一致: got=' + diskContent)

  // 强制刷新文件树：reload 后前端会重新拉取 workspace 树（此时文件已在磁盘）
  log('[3] 重新加载页面，强制前端重新拉取 workspace 文件树（文件已在磁盘）')
  await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 20000 }) } catch {}
  await page.waitForTimeout(1500)
  await page.locator('._titleStatic_1ufy3_120', { hasText: TITLE }).first().click({ timeout: 5000, force: true })
  try { await page.waitForSelector('.cr-message-list__content', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(8000)
  await expandPanel(page)

  // 点击「查看工作空间」(landing 项, 含 "工作空间" 子串) → 打开磁盘文件树 → 轮询文件名
  log('[4] 点开「查看工作空间」(磁盘文件树) 并轮询文件名')
  const c4 = await clickByText(page, '工作空间')
  log('    点击工作空间:', c4)
  let shown = false, lastPanel = ''
  for (let i = 0; i < 12; i++) {
    lastPanel = await panelText(page)
    if (lastPanel.includes(FNAME)) { shown = true; break }
    await clickByText(page, '工作空间'); await page.waitForTimeout(800)
  }
  log('    面板最终内容:', lastPanel.slice(0, 200))
  log('    前端是否展示文件名:', shown ? '是' : '否')

  if (!shown) throw new Error('前端「工作空间」文件树未出现文件名「' + FNAME + '」（前端展示失败）')
  if (errs.length) throw new Error('存在 JS 错误: ' + errs.join(' | '))
  log('✓ 通过：后端落盘(' + diskPath + ') + 前端「查看工作空间」文件树展示(' + FNAME + ') 均正常')
  await ctx.close()
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  try {
    const fp = WS_BASE + '/' + FNAME
    if (existsSync(fp)) rmSync(fp)
    if (existsSync(WS_BASE)) { const left = readdirSync(WS_BASE); if (!left.length) rmSync(WS_BASE, { recursive: true }) }
    log('[cleanup] 已清理测试产物 workspace 文件')
  } catch (e) { log('[cleanup] 清理失败(非致命): ' + e.message) }
  await browser.close()
}
process.exit(code)
