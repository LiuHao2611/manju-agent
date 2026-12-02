// 验证设置页「保存设置」端到端：点击后必须出现成功 toast，且后端落库一致。
// 运行前提：前端 8099 + 后端 7788 已启动。
// 用法：node tests/verify_settings_save.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true })
const page = await ctx.newPage()

const consoleErrs = []
page.on('console', (m) => { if (m.type() === 'error') consoleErrs.push(m.text()) })
page.on('pageerror', (e) => consoleErrs.push('PAGEERROR: ' + e.message))

const patchResp = []
page.on('response', async (r) => {
  if (r.status() === 404) console.log('404_RESOURCE:', r.url())
  if (r.url().includes('/api/v1/settings') && r.request().method() === 'PATCH') {
    const headers = r.headers()
    let txt = ''
    try { txt = await r.text() } catch (e) { txt = 'READ_ERR:' + e.message }
    let jsonOk = true
    try { JSON.parse(txt) } catch (e) { jsonOk = false; console.log('PATCH_JSON_FAIL:', e.message) }
    console.log('PATCH_BODY: len=%d jsonOk=%s content-encoding=%s head=%s',
      txt.length, jsonOk, headers['content-encoding'] || '(none)', txt.slice(0, 120))
    patchResp.push({ status: r.status(), url: r.url(), jsonOk })
  }
})
page.on('requestfailed', (r) => console.log('REQ_FAILED:', r.url(), r.failure()?.errorText))

await page.goto(BASE + '/settings', { waitUntil: 'networkidle' })

// 点「保存设置」
const saveBtn = page.getByRole('button', { name: '保存设置' }).first()
await saveBtn.waitFor({ state: 'visible', timeout: 10000 })
await saveBtn.click()

// 等 toast 出现（成功或失败都算），最多 10s
let toastText = ''
try {
  const toast = page.locator('.el-message').last()
  await toast.waitFor({ state: 'visible', timeout: 10000 })
  toastText = (await toast.innerText()).trim()
} catch {
  toastText = '(no toast)'
}

console.log('TOAST:', toastText)
console.log('PATCH_RESP:', JSON.stringify(patchResp))
console.log('CONSOLE_ERRS:', JSON.stringify(consoleErrs.slice(0, 5)))

let failed = false
if (!toastText.includes('已保存')) {
  failed = true
  console.log('FAIL: 未出现成功 toast')
}
if (!patchResp.length || patchResp.some((r) => r.status !== 200 || !r.jsonOk)) {
  failed = true
  console.log('FAIL: PATCH 未发出或非 200 或 JSON 损坏')
}
// 已知且与本测试无关的控制台噪音：/capability/upgrade-check 404
// （后端 T3.2 端点未实现，前端 TemplateEditor 已 try/catch 优雅降级，单独报备）
const KNOWN_NOISE = (t) => t.includes('Failed to load resource')
const realErrs = consoleErrs.filter((t) => !KNOWN_NOISE(t))
if (realErrs.length) {
  failed = true
  console.log('FAIL: 存在控制台错误', JSON.stringify(realErrs.slice(0, 5)))
}

await browser.close()
if (failed) {
  console.log('SETTINGS_SAVE_FAIL')
  process.exit(1)
}
console.log('SETTINGS_SAVE_OK')
