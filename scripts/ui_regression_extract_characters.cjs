#!/usr/bin/env node
/**
 * 回归测试：模型返回 characters 字段时，前端仍能正确显示角色（#313）。
 * 通过 mock /models/local 和 /extract-assets 避免依赖 Ollama。
 */
const { chromium } = require('playwright-core')
const path = require('path')
const fs = require('fs')

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:8099/api/v1'  // 前端反代地址，与浏览器实际请求一致
const ARTIFACTS = path.join(__dirname, 'acceptance_p1p2_artifacts')

function now() {
  return new Date().toLocaleString('zh-CN')
}

function fail(msg) {
  console.error(`[FAIL] ${msg}`)
  process.exit(1)
}

function ok(msg) {
  console.log(`[PASS] ${msg}`)
}

async function createProject() {
  const r = await fetch(`${API}/projects`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: `E2E角色别名回归_${Date.now()}`, project_type: 'short_drama' }),
  })
  if (!r.ok) fail(`创建项目失败: ${r.status}`)
  const body = await r.json()
  return body.data.project.project_id
}

async function cleanup(pid) {
  try { await fetch(`${API}/projects/${pid}`, { method: 'DELETE' }) } catch {}
}

;(async () => {
  let exitCode = 0
  let pid
  let browser
  try {
    pid = await createProject()
    console.log(`[INFO] ${now()} 项目: ${pid}`)

    const browsersPath = process.env.PLAYWRIGHT_BROWSERS_PATH || 'D:/AI/.pw-browsers'
    browser = await chromium.launch({
      headless: true,
      executablePath: path.join(browsersPath, 'chromium-1234', 'chrome-win64', 'chrome.exe'),
    })
    const context = await browser.newContext({ viewport: { width: 1600, height: 900 } })
    const page = await context.newPage()

    // 拦截本地模型列表 + extract-assets：模拟模型返回 characters 而非 roles
    await page.route(`${API}/projects/${pid}/extract-assets`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          code: 0,
          data: {
            characters: [
              { name: '高志', role_type: 'protagonist', description: '高二男生，额角有旧疤' },
            ],
            scenes: [{ name: '县城老街', description: '90年代老旧街道' }],
            props: [{ name: '北极星闹钟', description: '老式闹钟' }],
            meta: { model: 'qwen2.5:7b', provider: 'local', source: 'llm', raw_preview: '{"characters":["高志"]}' },
          },
        }),
      })
    })
    await page.route(`${API}/models/local`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ code: 0, data: { models: ['qwen2.5:7b'] } }),
      })
    })

    // 访问 Assets 页面并打开提取弹窗
    await page.goto(`${BASE}/projects/${pid}/assets`, { waitUntil: 'networkidle' })
    await page.waitForSelector('button:has-text("从剧本提取")', { timeout: 10000 })
    await page.click('button:has-text("从剧本提取")')
    await page.waitForSelector('text=从剧本一键提取资产', { timeout: 10000 })

    // 选择「粘贴剧本」并输入文本
    await page.locator('input[type="radio"][value="paste"]').check({ force: true })
    await page.fill('textarea.extract-story', '高志走在县城老街，手里拿着北极星闹钟。')

    // 等待模型列表加载（mock），然后点击开始提取
    await page.waitForTimeout(1500)

    // 等待模型列表加载（mock），然后点击开始提取
    await page.waitForSelector('button:has-text("开始提取"):not([disabled])', { timeout: 10000 })
    await page.click('button:has-text("开始提取")')

    // 等待进入 review 步骤并断言角色显示
    await page.waitForSelector('.extract-groups', { timeout: 10000 })
    const roleGroup = await page.locator('.extract-group:has-text("角色")').first()
    await roleGroup.waitFor({ timeout: 10000 })
    // input 的 value 不会出现在 textContent 中，需直接取值
    const firstRoleName = await roleGroup.locator('input.input').first().inputValue()
    if (firstRoleName !== '高志') {
      fail(`第一个角色名应为"高志"，实际：${firstRoleName}`)
    }
    const roleText = await roleGroup.textContent()
    if (!roleText.includes('角色（1）')) {
      fail(`角色计数不对，实际文本：${roleText}`)
    }
    ok('模型返回 characters 时，前端正确渲染角色组（高志）')

    // 截图留证
    fs.mkdirSync(ARTIFACTS, { recursive: true })
    await page.screenshot({ path: path.join(ARTIFACTS, 'regression_extract_characters.png'), fullPage: true })

    // 额外断言：场景、道具 input 值也正确
    const sceneName = await page.locator('.extract-group:has-text("场景")').first().locator('input.input').first().inputValue()
    if (sceneName !== '县城老街') fail(`场景名应为"县城老街"，实际：${sceneName}`)
    ok('场景正确渲染')
    const propName = await page.locator('.extract-group:has-text("道具")').first().locator('input.input').first().inputValue()
    if (propName !== '北极星闹钟') fail(`道具名应为"北极星闹钟"，实际：${propName}`)
    ok('道具正确渲染')

    // 检查页面无 JS 错误
    const errors = []
    page.on('pageerror', (err) => errors.push(err.message))
    await page.waitForTimeout(500)
    if (errors.length) fail(`页面 JS 错误: ${errors.join('; ')}`)
    ok('页面无 JS 运行时错误')

    console.log(`\n[INFO] ${now()} RESULT: ALL PASS`)
  } catch (e) {
    console.error(`\n[ERROR] ${e.message}`)
    exitCode = 1
  } finally {
    if (browser) await browser.close()
    if (pid) await cleanup(pid)
  }
  process.exit(exitCode)
})()
