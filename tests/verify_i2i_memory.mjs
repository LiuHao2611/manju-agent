// 验收脚本：i2i 侧边参数栏记忆（刷新不丢）
// 机器判定：断言失败抛错并以非零退出码结束；仅做只读验证，不改任何业务代码。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  await page.goto(BASE + '/img2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })

  // 1) 记录 mode（全局，验证模式记忆）：切到 扩图
  await page.click('.segment-tabs.mode-tabs button[data-tab-id="outpaint"]')
  await page.waitForTimeout(200)

  // 2) 切到在线平台，并填写在线提示词（验证 生成方式 + 在线态 记忆）
  await page.click('.segment-tabs.gen-method button[data-tab-id="online"]')
  await page.waitForSelector('.panel .param-group', { timeout: 5000 })
  await page.waitForTimeout(300)
  const ta = page.locator('.panel textarea').first()
  await ta.fill('记忆测试PROMPT_123')
  await page.waitForTimeout(200)
  await page.screenshot({ path: SHOT + '/i2i_memory_before.png' })

  // 3) 刷新页面
  await page.reload({ waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.segment-tabs.gen-method', { timeout: 10000 })
  await page.waitForTimeout(500)

  // 4) 断言：生成方式记住 online
  const gm = await page.$eval('.segment-tabs.gen-method button.active', (e) => e.dataset.tabId)
  assert(gm === 'online', 'genMethod 应记住 online，实际 ' + gm)

  // 5) 断言：模式记住 outpaint
  const md = await page.$eval('.segment-tabs.mode-tabs button.active', (e) => e.dataset.tabId)
  assert(md === 'outpaint', 'mode 应记住 outpaint，实际 ' + md)

  // 6) 断言：在线提示词记住
  const promptVal = await page.locator('.panel textarea').first().inputValue()
  assert(promptVal === '记忆测试PROMPT_123', '在线提示词应记住，实际 ' + JSON.stringify(promptVal))

  // 7) 断言：localStorage 三个记忆键都存在
  const keys = await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith('wn_i2i_')))
  assert(keys.includes('wn_i2i_gen_method'), '缺少 wn_i2i_gen_method: ' + JSON.stringify(keys))
  assert(keys.includes('wn_i2i_mode'), '缺少 wn_i2i_mode: ' + JSON.stringify(keys))
  assert(keys.includes('wn_i2i_online_state'), '缺少 wn_i2i_online_state: ' + JSON.stringify(keys))

  await page.screenshot({ path: SHOT + '/i2i_memory_after.png' })

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('I2I_MEMORY_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  await browser.close()
  process.exit(1)
}
await browser.close()
