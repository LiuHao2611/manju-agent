// 临时：小机器人的机器验收（布局无位移 / 亮色主题 / 减少动态效果真的静止）
import { chromium } from 'playwright'

const url = 'http://127.0.0.1:8099/qq-bridge'
const browser = await chromium.launch()
const pass = []
const fail = []
const ck = (name, ok, extra = '') => (ok ? pass : fail).push(name + (extra ? ' → ' + extra : ''))

const vp = { width: 1440, height: 900 }
const page = await browser.newPage({ viewport: vp, deviceScaleFactor: 2 })
const errs = []
page.on('pageerror', (e) => errs.push(e.message))
await page.goto(url, { waitUntil: 'domcontentloaded' })
await page.waitForSelector('.qq-bot-rig', { timeout: 25000 })
await page.waitForTimeout(500)

const geo = await page.evaluate(() => {
  const bar = document.querySelector('.qq-bar')
  const h2 = document.querySelector('.qq-title h2')
  const rig = document.querySelector('.qq-bot-rig')
  const panel = document.querySelector('.qq-panel')
  return {
    barH: bar.offsetHeight,
    h2W: h2.offsetWidth,
    h2Text: h2.textContent,
    rigW: rig.offsetWidth,
    rigH: rig.offsetHeight,
    accent: getComputedStyle(panel).getPropertyValue('--bot-accent').trim(),
    chars: h2.children.length,
  }
})
console.log('geo =', JSON.stringify(geo))

// 改造前量到的基线：bar 65 高、h2 125 宽、文本 "QQ 机器人管理"
ck('顶部栏高度未变（65）', geo.barH === 65, String(geo.barH))
ck('标题宽度未变（125）', geo.h2W === 125, String(geo.h2W))
ck('标题文字完整（含全角空格）', geo.h2Text === 'QQ\u00A0机器人管理', JSON.stringify(geo.h2Text))
ck('标题拆成 8 个 span', geo.chars === 8, String(geo.chars))
ck('机器人 32×32', geo.rigW === 32 && geo.rigH === 32, geo.rigW + 'x' + geo.rigH)
ck('青色变量已解析', geo.accent === '#00F0FF', geo.accent)
ck('无 JS 运行时异常', errs.length === 0, errs.join(' | '))

// 亮色主题：把 html 的 class 换掉，确认图标与标题仍可读
await page.evaluate(() => { document.documentElement.className = 'light t-default' })
await page.waitForTimeout(400)
const lightAccent = await page.evaluate(() =>
  getComputedStyle(document.querySelector('.qq-panel')).getPropertyValue('--bot-accent').trim())
ck('亮色主题下换深一档青色', lightAccent === '#0a8fa0', lightAccent)
const barLight = await page.locator('.qq-bar').first().boundingBox()
await page.screenshot({ path: '_verify_light.png', clip: { x: barLight.x - 6, y: barLight.y - 8, width: 460, height: barLight.height + 16 } })
await page.evaluate(() => { document.documentElement.className = 'dark t-default' })

// 减少动态效果：两次截图必须逐字节相同，否则说明还有东西在动
const rm = await browser.newContext({ viewport: vp, reducedMotion: 'reduce', deviceScaleFactor: 1 })
const p2 = await rm.newPage()
await p2.goto(url, { waitUntil: 'domcontentloaded' })
await p2.waitForSelector('.qq-bot-rig', { timeout: 25000 })
await p2.waitForTimeout(9000)
const b2 = await p2.locator('.qq-bar').first().boundingBox()
const clip = { x: Math.round(b2.x) + 4, y: Math.round(b2.y) + 4, width: 300, height: Math.round(b2.height) - 8 }
const s1 = await p2.screenshot({ clip })
await p2.waitForTimeout(2600)
const s2 = await p2.screenshot({ clip })
ck('prefers-reduced-motion 下彻底静止', Buffer.compare(s1, s2) === 0, Buffer.compare(s1, s2) === 0 ? '两帧一致' : '两帧不同')
await p2.screenshot({ path: '_verify_reduced.png', clip })
await rm.close()

await browser.close()
pass.forEach((p) => console.log('PASS ' + p))
fail.forEach((p) => console.log('FAIL ' + p))
console.log(`\n${pass.length} PASS / ${fail.length} FAIL`)
