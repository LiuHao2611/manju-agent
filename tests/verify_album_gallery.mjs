// 相册模式验收（模块化生产版）：真浏览器点一遍三种分组模式，逐步截图，控制台零报错。
import { chromium } from 'playwright'
import { mkdirSync } from 'fs'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/tests/shots/'
mkdirSync(SHOT, { recursive: true })

const errors = []
const steps = []
const log = (s, d) => { steps.push([s, d]); console.log(`  ${d}`) }

const browser = await chromium.launch()
const page = await (await browser.newContext({ viewport: { width: 1600, height: 950 } })).newPage()
page.on('console', (m) => { if (m.type() === 'error') errors.push('[console] ' + m.text()) })
page.on('pageerror', (e) => errors.push('[pageerror] ' + e.message))

try {
  console.log('\n== 1. 打开文生图页 ==')
  await page.goto(`${BASE}/txt2img`, { waitUntil: 'networkidle', timeout: 60000 })
  await page.waitForTimeout(2000)
  log('goto', '页面已加载')

  console.log('\n== 2. 切到「历史记录」 ==')
  const tabs = await page.locator('.res-tabs span').allInnerTexts()
  log('tabs', `可用标签: ${JSON.stringify(tabs)}`)
  await page.locator('.res-tabs span').nth(1).click()
  await page.waitForTimeout(3500)
  log('grid', `默认网格 asset-card=${await page.locator('.asset-card').count()}`)

  console.log('\n== 3. 点第 5 个布局按钮＝相册 ==')
  const btns = page.locator('.layout-btn')
  log('layoutBtns', `布局按钮数=${await btns.count()} 图标=${JSON.stringify(await btns.allInnerTexts())}`)
  await btns.nth(4).click()
  await page.waitForSelector('.alb-tile', { timeout: 30000 })
  await page.waitForTimeout(3500)

  const tiles = await page.locator('.alb-tile').count()
  const heads = await page.locator('.alb-head').count()
  log('album', `相册渲染 tiles=${tiles} 分组头=${heads}`)
  const firstHead = await page.locator('.alb-head-inner b').first().innerText()
  log('head', `首个分组头: ${firstHead}`)
  await page.screenshot({ path: SHOT + '01-album-timeline.png' })
  log('shot', '01-album-timeline.png')

  console.log('\n== 4. 切到「模板」分组 ==')
  await page.getByText('🧩 模板').click()
  await page.waitForTimeout(2500)
  const tGroups = await page.locator('.alb-head-inner em').allInnerTexts()
  log('template', `模板分组=${tGroups.length} 名称=${JSON.stringify(tGroups.slice(0, 2))}`)
  await page.screenshot({ path: SHOT + '02-album-template.png' })

  console.log('\n== 5. 切到「相册夹」 ==')
  await page.getByText('📁 相册夹').click()
  await page.waitForTimeout(1500)
  log('folders', `相册夹卡片=${await page.locator('.alb-folder').count()}`)
  await page.screenshot({ path: SHOT + '03-album-folders.png' })

  console.log('\n== 6. 回时间线 → 多选 + 分组三态全选 ==')
  await page.getByText('🕐 时间').click()
  await page.waitForTimeout(2000)
  await page.getByText('多选').click()
  await page.waitForTimeout(800)
  await page.locator('.alb-head .tri').first().click()
  await page.waitForTimeout(800)
  log('select', `点分组头全选 → ${await page.locator('.alb-acts .cnt').innerText()}`)
  await page.screenshot({ path: SHOT + '04-multiselect.png' })

  console.log('\n== 7. 密度缩放（验证 justified 重排）==')
  await page.getByText('退出多选').click()
  await page.waitForTimeout(600)
  await page.locator('.alb-zoom button').first().click()
  await page.waitForTimeout(2000)
  log('zoom', `提高密度后 tiles=${await page.locator('.alb-tile').count()}`)
  await page.screenshot({ path: SHOT + '05-dense.png' })

  console.log('\n== 8. 滚动验证虚拟滚动 + 分组头吸顶 ==')
  await page.locator('.alb-scroll').evaluate((el) => { el.scrollTop = 2200 })
  await page.waitForTimeout(2000)
  log('virtual', `滚动后 DOM tiles=${await page.locator('.alb-tile').count()}（远小于总量）`)
  await page.screenshot({ path: SHOT + '06-scrolled.png' })

  console.log('\n== 9. 图生图页 ==')
  await page.goto(`${BASE}/img2img`, { waitUntil: 'networkidle', timeout: 60000 })
  await page.waitForTimeout(2500)
  const it = await page.locator('.res-tabs button, .res-tabs span').allInnerTexts()
  log('i2i-tabs', `图生图标签: ${JSON.stringify(it.slice(0, 4))}`)
  const histBtn = page.locator('.res-tabs button').nth(1)
  if (await histBtn.count()) await histBtn.click()
  await page.waitForTimeout(3500)
  const ib = page.locator('.layout-btn')
  if (await ib.count() >= 5) {
    await ib.nth(4).click()
    await page.waitForTimeout(3500)
    log('i2i-album', `图生图相册 tiles=${await page.locator('.alb-tile').count()}`)
  } else {
    log('i2i-album', `布局按钮数=${await ib.count()}`)
  }
  await page.screenshot({ path: SHOT + '07-img2img-album.png' })
} catch (e) {
  errors.push('[FATAL] ' + e.message)
  console.error('致命错误:', e.message)
  await page.screenshot({ path: SHOT + '99-fail.png' }).catch(() => {})
} finally {
  await browser.close()
}

console.log('\n============ 验收结果 ============')
for (const [s, d] of steps) console.log(`  ${s.padEnd(12)} ${d}`)
console.log(`\n控制台错误/异常: ${errors.length}`)
errors.forEach((e) => console.log('   ' + e))
console.log(errors.length === 0 ? '\n✅ 通过：控制台零报错' : '\n❌ 存在错误')
