/**
 * 创意工坊·M3（MCP 集成）端到端验收
 *
 * 机器判定：断言 + 非零退出码，输出 MCP_VERIFY_OK 才算通过（禁止人工读日志判 PASS）。
 * 零在线模型调用：MCP 服务用本地 mock server（真实 stdio + tools/list 链路，不造假）。
 *
 * 运行：node tests/verify_creative_mcp.mjs
 */
import { chromium } from 'playwright'

const WEB = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const PY = 'D:\\AI\\manju_agent\\server\\.venv\\Scripts\\python.exe'
const MOCK = 'D:\\AI\\manju_agent\\server\\tests\\mock_mcp_server.py'
const ROLE_PAINTER = 'cr_builtin_painter' // 画面企划官

let browser
let serverId = ''
let failed = false

function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
  console.log('  ✓ ' + msg)
}

async function api(method, path, body) {
  const res = await fetch(API + path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const json = await res.json().catch(() => ({}))
  if (!res.ok) {
    const e = new Error('HTTP %s %s -> %s %s'.replace('%s', res.status).replace('%s', path))
    e.detail = json
    throw e
  }
  return json
}

/** 清理：解绑内置角色 + 删除测试用 MCP server，保证库干净 */
async function cleanup() {
  try {
    await api('PUT', '/creative/roles/' + ROLE_PAINTER + '/mcp', { mcp: [] })
  } catch (e) {
    console.log('  (cleanup 解绑跳过) ' + (e.message || e))
  }
  if (serverId) {
    try {
      await api('DELETE', '/creative/mcp/servers/' + serverId)
      console.log('  ✓ 清理：已删除测试 MCP 服务 ' + serverId)
    } catch (e) {
      console.log('  (cleanup 删除失败) ' + (e.message || e))
    }
  }
}

try {
  browser = await chromium.launch()
  const ctx = await browser.newContext({ ignoreHTTPCache: true, viewport: { width: 1500, height: 950 } })
  const page = await ctx.newPage()
  const pageErrors = []
  page.on('pageerror', (e) => pageErrors.push(String(e)))

  // ---- [0] 准备：注册 mock MCP server（真实 stdio）+ 探活写回工具清单 ----
  const srvName = 'E2E_MCP_' + Date.now()
  console.log('[0] 注册并探活 mock MCP server')
  const reg = await api('POST', '/creative/mcp/servers', {
    name: srvName, transport: 'stdio', command: PY, args: [MOCK],
  })
  serverId = reg.data.server.server_id
  assert(!!serverId, '注册返回 server_id=' + serverId)

  const disc = await api('POST', '/creative/mcp/discover', {
    transport: 'stdio', command: PY, args: [MOCK], server_id: serverId,
  })
  const toolNames = (disc.data.tools || []).map((t) => t.name)
  assert(toolNames.includes('echo_tool'), '真实 stdio 探活拿到工具 echo_tool（实际：' + toolNames.join(',') + '）')
  assert(disc.data.status === 'online', '探活状态 online')

  // ---- [1] 进入创意工坊 ----
  console.log('[1] 打开 /creative')
  await page.goto(WEB + '/creative', { waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)
  assert(await page.locator('.workbench').isVisible(), '工作台已渲染')

  // ---- [2] 打开角色编辑器，检查 MCP 区 ----
  console.log('[2] 角色编辑器 → MCP 区（创作设置 → 角色）')
  await page.locator('.chat-toolbar button', { hasText: '创作设置' }).click()
  await page.waitForSelector('.creative-setup-dialog', { timeout: 5000 })
  await page.locator('.creative-setup-dialog button', { hasText: '角色' }).first().click()
  await page.waitForSelector('.mcp-grid', { timeout: 15000 })
  const cardCount = await page.locator('.mcp-grid .mcp-card').count()
  assert(cardCount >= 1, 'MCP 区渲染出 ' + cardCount + ' 个服务卡片')

  // ---- [3] 勾选刚注册的 server ----
  console.log('[3] 勾选该 MCP 服务')
  const card = page.locator('.mcp-card', { hasText: srvName }).first()
  assert((await card.count()) > 0, '找到刚注册的服务卡片 ' + srvName)
  // 点卡片标题区（卡中心可能落在「探活」按钮上，其 @click.stop 不会切换选中态）
  await card.locator('.mc-name').click()
  await page.waitForTimeout(300)
  assert(await card.evaluate((el) => el.classList.contains('on')), '卡片已高亮（.mcp-card.on）')

  // ---- [4] 保存角色 ----
  console.log('[4] 保存角色')
  await page.locator('.re-foot button:has-text("保存"), button:has-text("保存")').first().click()
  await page.waitForTimeout(1500)

  // ---- [5] 工作台顶部出现「本次注册」的 MCP chip ----
  // 注意：内置角色「剧本编剧」默认已绑定内置 MCP「创意工具箱」，因此总 chip 数
  // 不能用来判定动态变化（切到它也是 1）。这里只断言「本测试注册的 E2E server」
  // 随画面企划官出现——这才是对「切角色→工具集变化」的精确验证。
  console.log('[5] 工作台顶部 MCP chip')
  // 注意：内置角色「画面企划官」默认会绑定内置 MCP「创意工具箱」，故 .ro-mc.first()
  // 可能是「🔌 创意工具箱」而非本测试 server —— 必须按名字精确过滤（见 ID 25195418）。
  await page.waitForSelector('.ro-mc', { timeout: 10000 })
  const cntPainterE2E = await page.locator('.ro-mc:has-text("' + srvName + '")').count()
  assert(cntPainterE2E === 1, '顶部出现本测试 MCP chip「🔌 ' + srvName + '」（实际 ' + cntPainterE2E + '）')

  // ---- [6] 切到「剧本编剧」→ 本测试 MCP chip 应随角色切换而消失（动态变化） ----
  // 若前端有「切角色不刷新 MCP 区」的 bug，本测试 server 的 chip 会残留（==1）而被抓出。
  console.log('[6] 切角色 → 本测试 MCP chip 应消失')
  await page.locator('.su-role').first().click()
  await page.waitForTimeout(400)
  await page.locator('.el-select-dropdown__item:has-text("剧本编剧")').first().click()
  await page.waitForTimeout(1200)
  const cntWriterE2E = await page.locator('.ro-mc:has-text("' + srvName + '")').count()
  assert(cntWriterE2E === 0, '切到「剧本编剧」后本测试 MCP chip 消失（动态变化，实际 ' + cntWriterE2E + '）')

  // ---- [7] 切回「画面企划官」→ 本测试 MCP chip 重现 ----
  console.log('[7] 切回 → 本测试 MCP chip 应重现')
  await page.locator('.su-role').first().click()
  await page.waitForTimeout(400)
  await page.locator('.el-select-dropdown__item:has-text("画面企划官")').first().click()
  await page.waitForTimeout(1200)
  const cntBackE2E = await page.locator('.ro-mc:has-text("' + srvName + '")').count()
  assert(cntBackE2E === 1, '切回「画面企划官」后本测试 MCP chip 重现（实际 ' + cntBackE2E + '）')

  // ---- [8] 无 JS 运行时错误 ----
  assert(pageErrors.length === 0, '无 JS 运行时错误（实际 ' + pageErrors.length + '）')

  console.log('\nMCP_VERIFY_OK')
} catch (e) {
  failed = true
  console.error('\n[FAILED] ' + (e && e.message ? e.message : e))
  if (e && e.detail) console.error('  detail: ' + JSON.stringify(e.detail))
} finally {
  await cleanup()
  if (browser) await browser.close()
}
process.exit(failed ? 1 : 0)
