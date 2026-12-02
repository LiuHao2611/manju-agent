// 截取文生图「模板管理」画布中已搬运的真实控件（工具栏 / 节点工具条 / 属性面板 / 右键菜单）
import { chromium } from 'playwright'
import { mkdirSync } from 'fs'

const BASE = 'http://127.0.0.1:8099'
const OUT = 'D:/AI/manju_agent/docs/evidence/tm_canvas_controls_20260925'
mkdirSync(OUT, { recursive: true })

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1680, height: 1000 } })
const errors = []
page.on('pageerror', (e) => errors.push(e.message))

await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
await page.waitForTimeout(1200)
await page.locator('button.btn.sm.ghost', { hasText: '管理' }).first().click()
await page.waitForSelector('.tm-dialog', { timeout: 15000 })
await page.locator('.tm-item').first().click()
await page.waitForSelector('.wf-node', { timeout: 20000 })
await page.waitForTimeout(800)

// 1) 工具栏 + 节点工具条（悬停）+ 属性面板（点击节点头）
await page.locator('.wf-node').nth(1).hover()
await page.waitForTimeout(150)
await page.locator('.wf-node').first().locator('.wf-head').click()
await page.waitForSelector('.tm-panel', { timeout: 5000 })
await page.waitForTimeout(400)
await page.screenshot({ path: OUT + '/01_toolbar_nodebar_panel.png' })

// 2) 节点右键菜单
await page.locator('.wf-node').first().locator('.wf-head').click({ button: 'right' })
await page.waitForSelector('.tm-ctx', { timeout: 5000 })
await page.waitForTimeout(250)
await page.screenshot({ path: OUT + '/02_node_context_menu.png' })

// 3) 画布右键菜单（空白区）
await page.mouse.click(100, 950, { button: 'right' })
await page.waitForTimeout(200)
await page.screenshot({ path: OUT + '/03_pane_context_menu.png' })

console.log('errors:', errors.length ? errors.join(' | ') : 'none')
console.log('saved screenshots to', OUT)
await browser.close()
