// 局部高清截图：服务编排区（4 卡 + 状态灯 + 密码卡），并强制切换四态各拍一张，
// 用于人工核对「在线 / 待登录 / 离线 / 未知」动效图标是否都成立。
// 用法：PLAYWRIGHT_BROWSERS_PATH=D:/AI/.pw-browsers node tests/_shot_qq_states.mjs
import { chromium } from 'playwright'

process.env.PLAYWRIGHT_BROWSERS_PATH ||= 'D:/AI/.pw-browsers'
const BASE = process.env.E2E_BASE || 'http://localhost:8099'

const browser = await chromium.launch()
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2 })
const page = await ctx.newPage()
await page.goto(BASE + '/qq-bridge', { waitUntil: 'domcontentloaded', timeout: 60000 })
const t = page.locator('button:has-text("机器人配置")').first()
if (await t.count()) await t.click().catch(() => {})
await page.waitForSelector('.svc-card', { timeout: 45000 })

// 1) 服务编排区整体（含标题行 + 4 卡）
const head = page.locator('.qq-svchead')
const dash = page.locator('.qq-dash')
const hb = await head.boundingBox()
const db = await dash.boundingBox()
await page.screenshot({
  path: '_shot_svc_zoom.png',
  clip: { x: hb.x - 6, y: hb.y - 8, width: db.width + 12, height: db.y + db.height - hb.y + 16 },
})

// 2) 密码卡
const pwd = page.locator('.qq-pwd')
await pwd.screenshot({ path: '_shot_qq_pwd.png' })

// 3) 四态：把第一张卡整体伪装成某状态（卡片 class + 徽标 + 按钮可用性一起改），各拍一张单卡
const card = page.locator('.svc-card').first()
const STATE_TXT = { online: '在线', wait: '等待', offline: '离线', unknown: '未知' }
for (const st of ['online', 'wait', 'offline', 'unknown']) {
  await page.evaluate(
    ({ s, txt }) => {
      const c = document.querySelector('.svc-card')
      c.className = 'svc-card is-' + s
      const pill = c.querySelector('.svc-pill')
      pill.className = 'svc-pill is-' + s
      pill.innerHTML = '<i class="pill-dot"></i>' + txt
      const btns = [...c.querySelectorAll('.svc-mini')]
      // 在线：启动/停止 不可点；离线：启动可点、停止不可点；未知：三者都只剩重启可点
      btns[0].disabled = s === 'online'
      btns[1].disabled = false
      btns[2].disabled = s !== 'online'
    },
    { s: st, txt: STATE_TXT[st] },
  )
  await page.waitForTimeout(320)
  await card.screenshot({ path: `_shot_svc_${st}.png` })
}

// 4) 顶部状态灯四态
const chip = page.locator('.qq-status')
for (const st of ['online', 'wait', 'offline', 'unknown']) {
  await page.evaluate((s) => {
    document.querySelector('.qq-status').className = 'qq-status is-' + s
    document.querySelector('.qq-status .st-text').textContent = { online: '机器人在线', wait: '等待 QQ 登录', offline: '服务已停止', unknown: '状态未知' }[s]
  }, st)
  await page.waitForTimeout(320)
  await chip.screenshot({ path: `_shot_status_${st}.png` })
}

// 5) 日志图标按钮 + 日志弹窗（bridge / napcat 各一张）
await page.evaluate(() => {
  const c = document.querySelector('.svc-card')
  c.className = 'svc-card is-online'
})
await page.locator('.svc-card .svc-logbtn').nth(2).click()
await page.waitForSelector('.qq-logmodal .log-line', { timeout: 20000 })
await page.waitForTimeout(900)
await page.screenshot({ path: '_shot_qq_log_bridge.png' })
await page.keyboard.press('Escape')

await page.locator('.svc-card .svc-logbtn').nth(1).click()
await page.waitForSelector('.qq-logmodal .log-line', { timeout: 20000 })
await page.waitForTimeout(900)
await page.screenshot({ path: '_shot_qq_log_napcat.png' })
await page.keyboard.press('Escape')

console.log('shots -> _shot_svc_zoom.png / _shot_qq_pwd.png / _shot_svc_{online,wait,offline,unknown}.png / _shot_status_*.png / _shot_qq_log_{bridge,napcat}.png')
await browser.close()
