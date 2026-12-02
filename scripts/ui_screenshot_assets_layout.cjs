const { chromium } = require('playwright-core')
const path = require('path')

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788/api/v1'
const browsersPath = 'D:/AI/.pw-browsers'
const chromePath = path.join(browsersPath, 'chromium-1234/chrome-win64/chrome.exe')
const ARTIFACTS = path.join(__dirname, 'acceptance_p1p2_artifacts')

;(async () => {
  const browser = await chromium.launch({ executablePath: chromePath, headless: true })
  const context = await browser.newContext({ viewport: { width: 1600, height: 900 } })
  const page = await context.newPage()

  // 创建临时项目
  const createRes = await fetch(API + '/projects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: '布局验证临时项目', project_type: 'short_drama' }),
  })
  const createData = await createRes.json()
  const pid = createData.data.project_id

  // 提交一段剧本，让左侧面板有内容
  await fetch(API + '/projects/' + pid + '/story/commit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ story: '高志走在县城老街，手里拿着北极星闹钟。' }),
  })

  // 打开资产页
  await page.goto(BASE + '/projects/' + pid + '/assets')
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(1500)

  // 截图：整页（fullPage 可能很长，但能看到三栏）
  await page.screenshot({ path: path.join(ARTIFACTS, 'assets_layout_full.png'), fullPage: true })
  // 截图：视口（重点看左右面板）
  await page.screenshot({ path: path.join(ARTIFACTS, 'assets_layout_viewport.png') })

  // 检查关键元素存在
  const left = await page.locator('.extract-panel').count()
  const main = await page.locator('.assets-main').count()
  const right = await page.locator('.ref-queue-panel').count()
  const toolbarBtn = await page.locator('button:has-text("从剧本提取")').count()
  const jsErrors = []
  page.on('pageerror', (e) => jsErrors.push(e.message))

  await page.waitForTimeout(500)

  console.log('left panel:', left)
  console.log('main panel:', main)
  console.log('right panel:', right)
  console.log('old toolbar button (should be 0):', toolbarBtn)
  console.log('js errors:', jsErrors.length)

  // 清理临时项目
  await fetch(API + '/projects/' + pid, { method: 'DELETE' })

  await browser.close()
  console.log('screenshots saved to', ARTIFACTS)
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
