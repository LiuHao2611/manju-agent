// 沙雕动画模块 · E2E-2 分镜编排（设计文档 §3.3）
// 用法：node tests/verify_shadiao_storyboard.mjs
import { chromium } from 'playwright'
import { readFileSync } from 'node:fs'

const BASE = 'http://127.0.0.1:8099'
const URL = `${BASE}/shadiao`
const SHOT_DIR = 'D:/AI/manju_agent/.tmp'

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true, acceptDownloads: true })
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
  await page.waitForTimeout(1000)
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '分镜编排' }).click()
  await page.waitForTimeout(600)

  // 新建草稿（自研 prompt 弹窗）
  await page.locator('.sd-sb-head .sd-mini').click()
  await page.locator('.cd-box').waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-input').fill('沙雕测试集E2E')
  await page.locator('.cd-actions .btn.solid').click()
  await page.waitForTimeout(500)
  const titles = await page.locator('.sd-sb-item .sd-sb-title').allInnerTexts()
  console.log('drafts:', titles.join(' | '))
  ok('draft created', titles.includes('沙雕测试集E2E'))
  let rows = await page.locator('.sd-table tbody tr').count()
  console.log('rows after create:', rows)
  ok('new draft starts with 1 row', rows === 1)

  // 添加一行 → 2
  await page.locator('.sd-sb-foot button', { hasText: '添加一行' }).click()
  await page.waitForTimeout(300)
  rows = await page.locator('.sd-table tbody tr').count()
  console.log('rows after add:', rows)
  ok('row added (1->2)', rows === 2)

  // 行内编辑（显式单元格选择器）
  const firstRow = page.locator('.sd-table tbody tr').first()
  await firstRow.locator('.c-desc textarea').fill('教室 @Q版学生男·蓝白校服 拍桌站起来')
  await firstRow.locator('.c-lines textarea').fill('不是吧，这也能算作业？')
  await firstRow.locator('.c-chars input').fill('@Q版学生男·蓝白校服 @老奶奶·卷发')
  await firstRow.locator('.c-sfx input').fill('拍桌|乌鸦飞过')
  await firstRow.locator('.c-dur input').fill('5')
  await page.waitForTimeout(400)

  const durText = await page.locator('.sd-durbar').innerText()
  console.log('duration bar:', durText.replace(/\s+/g, ' ').trim())
  ok('duration bar shows both sums', /Σ 镜头时长/.test(durText) && /TTS 估算/.test(durText))

  // @引用悬停浮层
  const descCell = firstRow.locator('.c-desc .sd-cell')
  await descCell.hover()
  await page.waitForTimeout(400)
  const hintCount = await page.locator('.sd-hint-line').count()
  console.log('@ref hover hints:', hintCount)
  ok('@ref hover shows matched assets', hintCount >= 1)
  await page.mouse.move(10, 10)
  await page.waitForTimeout(300)

  // 插入 @引用（音效列 📎）
  await firstRow.locator('.c-sfx .sd-ref-btn').click()
  await page.locator('.el-dialog').waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.el-dialog .el-select').click()
  const opt = page.locator('.el-select-dropdown__item', { hasText: '特效套件' }).filter({ visible: true }).first()
  await opt.waitFor({ state: 'visible', timeout: 5000 })
  await opt.click()
  await page.locator('.el-dialog .sd-dlg-btn.primary').click()
  await page.waitForTimeout(400)
  const sfxVal = await firstRow.locator('.c-sfx input').inputValue()
  console.log('sfx after insert:', sfxVal)
  ok('insert @ref into sfx field', sfxVal.includes('特效套件'))

  // CSV 导出（UTF-8 BOM + 固定列头）→ 关掉「已导出 CSV」提示
  const dlPromise = page.waitForEvent('download', { timeout: 8000 })
  await page.locator('.sd-sb-toolbar .sd-btn.primary').click()
  const dl = await dlPromise
  const dlPath = await dl.path()
  const buf = readFileSync(dlPath)
  const hasBom = buf[0] === 0xEF && buf[1] === 0xBB && buf[2] === 0xBF
  const csvText = buf.toString('utf8').replace(/^\uFEFF/, '')
  console.log('csv BOM:', hasBom, '| header:', csvText.split('\n')[0])
  ok('csv export has UTF-8 BOM', hasBom)
  ok('csv export header fixed', csvText.split('\n')[0] === '镜号,景别,画面描述,角色,表情动作,台词,音效,BGM,时长,转场')
  ok('csv export contains row', csvText.includes('不是吧，这也能算作业？'))
  await page.locator('.cd-box', { hasText: '已导出 CSV' }).waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-actions .btn.solid').click()
  await page.waitForTimeout(300)

  // 粘贴导入 CSV（追加）
  await page.locator('.sd-sb-toolbar button', { hasText: '粘贴导入' }).click()
  await page.locator('.el-dialog').filter({ visible: true }).first().waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.el-dialog').filter({ visible: true }).locator('.sd-paste').fill('镜号,景别,画面描述,角色,表情动作,台词,音效,BGM,时长,转场\n2,近景,走廊追逐,@Q版学生男·蓝白校服 边跑边回头,惊讶,救命啊！,脚步|喘气,悬疑,4,漫画分格')
  await page.locator('.el-dialog').filter({ visible: true }).locator('.sd-dlg-btn.primary').click()
  await page.locator('.cd-box', { hasText: 'CSV 追加' }).waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-actions .btn.solid').click()
  await page.locator('.cd-box', { hasText: '追加完成' }).waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-actions .btn.solid').click()
  await page.waitForTimeout(500)
  rows = await page.locator('.sd-table tbody tr').count()
  console.log('rows after import:', rows)
  ok('csv import appended row (2->3)', rows === 3)

  // 刷新持久
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForTimeout(1200)
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '分镜编排' }).click()
  await page.waitForTimeout(600)
  const titles2 = await page.locator('.sd-sb-item .sd-sb-title').allInnerTexts()
  const rows2 = await page.locator('.sd-table tbody tr').count()
  console.log('after reload:', titles2.join('|'), 'rows=', rows2)
  ok('draft persisted after reload', titles2.includes('沙雕测试集E2E') && rows2 === 3)

  await page.screenshot({ path: `${SHOT_DIR}/shadiao_storyboard_dark.png` })
  console.log('screenshot: shadiao_storyboard_dark.png')
  console.log(`\nRESULT: ${passed} PASS`)
} catch (e) {
  console.log('EXCEPTION:', e.message)
  await page.screenshot({ path: `${SHOT_DIR}/shadiao_storyboard_err.png` }).catch(() => {})
  process.exitCode = 1
} finally {
  await browser.close()
}
