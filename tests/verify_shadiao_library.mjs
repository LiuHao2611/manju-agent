// 沙雕动画模块 · E2E-1 素材库（设计文档 §3.2）
// 用法：node tests/verify_shadiao_library.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const URL = `${BASE}/shadiao`
const SHOT_DIR = 'D:/AI/manju_agent/.tmp'

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }
let passed = 0

async function ok(label, cond) {
  console.log((cond ? 'PASS' : 'FAIL') + ':', label)
  if (cond) passed++
  else fail(label)
}

try {
  await page.goto(URL, { waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)

  const tabs = await page.locator('.sd-tabs .el-tabs__item').allInnerTexts()
  console.log('tabs:', tabs.join(' | '))
  ok('5 tabs visible', tabs.length === 5 && tabs.join('').includes('素材库') && tabs.join('').includes('分镜编排') && tabs.join('').includes('制作向导') && tabs.join('').includes('发布中心') && tabs.join('').includes('设置'))

  const cards = await page.locator('.sd-card').count()
  console.log('asset cards:', cards)
  ok('asset cards >= 30', cards >= 30)
  const statText = await page.locator('.sd-statbar').innerText()
  ok('statbar shows counts', /共 \d+ 项素材/.test(statText))

  // 分类筛选
  await page.locator('.sd-cat', { hasText: '表情/动作' }).first().click()
  await page.waitForTimeout(400)
  const exprCards = await page.locator('.sd-card').count()
  console.log('expression category cards:', exprCards)
  ok('category filter narrows (expression=4)', exprCards === 4)

  // 回全部 + fx-打斗 标签筛选
  await page.locator('.sd-cat', { hasText: '全部' }).first().click()
  await page.waitForTimeout(300)
  await page.locator('.sd-toolbar .el-select').nth(0).click()
  await page.locator('.el-select-dropdown__item', { hasText: 'fx-打斗' }).first().click()
  await page.waitForTimeout(400)
  const fxCards = await page.locator('.sd-card').count()
  console.log('fx-打斗 filtered cards:', fxCards)
  ok('fx-打斗 filter => 1 card', fxCards === 1)
  ok('fx badge shown on card', (await page.locator('.sd-fx-tag').count()) === 1)

  // 刷新重置筛选（同时验证刷新不丢数据层）
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)
  const cardsAfter = await page.locator('.sd-card').count()
  ok('reload keeps asset list', cardsAfter >= 30)

  // 搜索
  await page.locator('.sd-toolbar input').first().fill('上勾拳')
  await page.waitForTimeout(400)
  const searchCards = await page.locator('.sd-card').count()
  console.log('search 上勾拳 cards:', searchCards)
  ok('search works', searchCards === 1)
  await page.locator('.sd-toolbar input').first().fill('')
  await page.waitForTimeout(300)

  // 收藏星标（点一下 ⭐，再点还原）
  const star = page.locator('.sd-hover button').nth(2).first()
  const starText0 = await star.innerText()
  await star.click()
  await page.waitForTimeout(300)
  const starText1 = await star.innerText()
  console.log('star:', starText0, '->', starText1)
  ok('fav star toggles', starText0 !== starText1 && starText1 === '⭐')
  await star.click()
  await page.waitForTimeout(200)

  // 详情抽屉：角色卡 部件清单 + 换装槽位（设计文档 §8.1/§8.4）
  const roleCard = page.locator('.sd-card', { hasText: 'Q版学生男' }).first()
  await roleCard.dblclick()
  await page.locator('.sd-drawer.open').waitFor({ state: 'visible', timeout: 5000 })
  const drawerText = await page.locator('.sd-drawer.open').innerText()
  ok('drawer shows 部件清单 (6 parts)', drawerText.includes('部件清单') && drawerText.includes('身体底盘') && drawerText.includes('头部'))
  ok('drawer shows 换装槽位 (hair/coat)', drawerText.includes('换装槽位') && drawerText.includes('hair') && drawerText.includes('coat'))
  await page.keyboard.press('Escape')
  await page.waitForTimeout(300)

  // 特效套件详情（fx-打斗 卡）
  await page.locator('.sd-toolbar input').first().fill('上勾拳')
  await page.waitForTimeout(300)
  await page.locator('.sd-card').first().dblclick()
  await page.locator('.sd-drawer.open').waitFor({ state: 'visible', timeout: 5000 })
  const fxText = await page.locator('.sd-drawer.open').innerText()
  ok('fx kit parts shown', fxText.includes('特效套件') && fxText.includes('拳风特效'))
  await page.keyboard.press('Escape')
  await page.waitForTimeout(300)
  await page.locator('.sd-toolbar input').first().fill('')
  await page.waitForTimeout(300)

  // 登记素材抽屉
  await page.locator('.sd-cat.add').click()
  await page.locator('.sd-drawer.open').waitFor({ state: 'visible', timeout: 5000 })
  ok('import drawer opens', (await page.locator('.sd-drawer.open').innerText()).includes('登记新素材'))
  await page.keyboard.press('Escape')
  await page.waitForTimeout(300)

  await page.screenshot({ path: `${SHOT_DIR}/shadiao_library_dark.png` })
  console.log('screenshot: shadiao_library_dark.png')

  await page.evaluate(() => {
    document.documentElement.classList.remove('dark')
    document.documentElement.classList.add('light')
  })
  await page.waitForTimeout(500)
  await page.screenshot({ path: `${SHOT_DIR}/shadiao_library_light.png` })
  await page.evaluate(() => {
    document.documentElement.classList.remove('light')
    document.documentElement.classList.add('dark')
  })

  console.log(`\nRESULT: ${passed} PASS`)
} catch (e) {
  console.log('EXCEPTION:', e.message)
  await page.screenshot({ path: `${SHOT_DIR}/shadiao_library_err.png` }).catch(() => {})
  process.exitCode = 1
} finally {
  await browser.close()
}
