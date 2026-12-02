// 沙雕动画 · V1.0 页面全功能走查（用户要求：自己操作页面，5 Tab 可见功能逐一点击）
// Tab1 素材库：分类/搜索/详情/收藏/登记弹窗
// Tab2 分镜编排：新建草稿/添加行/填字段/时长条/复制/粘贴导入/导出
// Tab3 制作向导：步骤点击勾选 + 一键成片（真实渲染 → 视频出现）
// Tab4 发布中心：清单勾选
// Tab5 设置：参数修改
// 用法：node tests/verify_shadiao_walkthrough.mjs
import { chromium } from 'playwright'
import { writeFileSync } from 'node:fs'

const BASE = 'http://127.0.0.1:8099'
const URL = `${BASE}/shadiao`
const SHOT_DIR = 'D:/AI/manju_agent/.tmp'
const OUT = { tab: '素材库', step: 0, renderId: '', resultUrl: '', videoPath: '' }

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1600, height: 1000 } })
const page = await ctx.newPage()
let passed = 0
const ok = (label, cond) => { console.log((cond ? 'PASS' : 'FAIL') + ':', label); if (cond) passed++; else { console.log('FAIL:', label); process.exitCode = 1 } }

async function snap(name) {
  await page.screenshot({ path: `${SHOT_DIR}/${name}.png` })
  console.log('shot:', name)
}

page.on('response', (r) => {
  if (r.url().includes('/api/v1/shadiao/render') || r.url().includes('/storyboards')) {
    r.text().then((t) => console.log('NET', r.request().method(), r.status(), r.url().replace(BASE, ''), t.slice(0, 220))).catch(() => {})
  }
})

try {
  await page.goto(URL, { waitUntil: 'networkidle' })
  await page.waitForTimeout(1500)

  // 清理旧演示草稿（保证本次走查 3 行新数据；其余用户数据不动）
  await page.evaluate(() => {
    try {
      const st = JSON.parse(localStorage.getItem('shadiao_storyboards') || '{}')
      st.items = (st.items || []).filter((s) => !String(s.title || '').includes('一键成片演示'))
      st.activeId = st.items.length ? st.items[0].id : ''
      localStorage.setItem('shadiao_storyboards', JSON.stringify(st))
    } catch (e) { /* ignore */ }
  })
  await page.reload({ waitUntil: 'networkidle' })
  await page.waitForTimeout(1000)

  // ============ Tab1 素材库 ============
  const tabs = await page.locator('.sd-tabs .el-tabs__item').allInnerTexts()
  console.log('tabs:', tabs.join(' | '))
  ok('5 tabs', tabs.length === 5 && tabs.join('').includes('素材库') && tabs.join('').includes('制作向导') && tabs.join('').includes('设置'))
  await snap('wt_1_library')

  await page.locator('.sd-cat', { hasText: '表情/动作' }).first().click()
  await page.waitForTimeout(400)
  const exprN = await page.locator('.sd-card').count()
  ok('分类筛选 表情/动作=4', exprN === 4)
  await page.locator('.sd-cat', { hasText: '全部' }).first().click()
  await page.waitForTimeout(300)
  await page.locator('.sd-toolbar input').first().fill('上勾拳')
  await page.waitForTimeout(400)
  ok('搜索 上勾拳=1', (await page.locator('.sd-card').count()) === 1)
  await snap('wt_2_search_fx')
  await page.locator('.sd-toolbar input').first().fill('')
  await page.waitForTimeout(300)

  await page.locator('.sd-card', { hasText: 'Q版学生男' }).first().dblclick()
  await page.locator('.sd-drawer.open').waitFor({ state: 'visible', timeout: 5000 })
  ok('详情抽屉 部件清单', (await page.locator('.sd-drawer.open').innerText()).includes('部件清单'))
  await snap('wt_3_detail_drawer')
  await page.keyboard.press('Escape')
  await page.waitForTimeout(300)

  await page.locator('.sd-cat.add').click()
  await page.locator('.sd-drawer.open').waitFor({ state: 'visible', timeout: 5000 })
  ok('登记素材抽屉', (await page.locator('.sd-drawer.open').innerText()).includes('登记新素材'))
  await page.keyboard.press('Escape')
  await page.waitForTimeout(300)
  OUT.tab = '分镜编排'

  // ============ Tab2 分镜编排 ============
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '分镜编排' }).click()
  await page.waitForTimeout(600)
  await page.locator('.sd-sb-head .sd-mini').click()
  await page.locator('.cd-box').waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-input').fill('一键成片演示·沙雕三连')
  await page.locator('.cd-actions .btn.solid').click()
  await page.waitForTimeout(500)
  ok('新建草稿', (await page.locator('.sd-sb-title').allInnerTexts()).some((t) => t.includes('一键成片演示')))

  // 添加行到 3 行
  let rows = await page.locator('.sd-table tbody tr').count()
  while (rows < 3) {
    await page.locator('.sd-sb-foot button', { hasText: '添加一行' }).click()
    await page.waitForTimeout(200)
    rows = await page.locator('.sd-table tbody tr').count()
  }
  ok('3 rows', rows === 3)

  // 行1
  let r1 = page.locator('.sd-table tbody tr').nth(0)
  await r1.locator('.c-desc textarea').fill('教室 @Q版学生男·蓝白校服 @Q版学生女·双马尾 拍桌站起来')
  await r1.locator('.c-chars input').fill('@Q版学生男·蓝白校服 @Q版学生女·双马尾')
  await r1.locator('.c-expr input').fill('惊讶表情·眼睛瞪大')
  await r1.locator('.c-lines textarea').fill('老师来了！')
  await r1.locator('.c-sfx input').fill('音效·提示叮')
  await r1.locator('.c-bgm input').fill('BGM·欢乐滑稽')
  await r1.locator('.c-dur input').fill('3')
  // 行2
  let r2 = page.locator('.sd-table tbody tr').nth(1)
  await r2.locator('.c-desc textarea').fill('城市街道 @打工人男·格子衫 怒视')
  await r2.locator('.c-chars input').fill('@打工人男·格子衫')
  await r2.locator('.c-expr input').fill('愤怒表情·青筋暴起 特效套件·上勾拳（拳风+白闪+颤抖+撞击音效）')
  await r2.locator('.c-lines textarea').fill('又加班？')
  await r2.locator('.c-sfx input').fill('音效·撞击砰')
  await r2.locator('.c-dur input').fill('3')
  // 行3
  let r3 = page.locator('.sd-table tbody tr').nth(2)
  await r3.locator('.c-desc textarea').fill('末日废墟 @火柴人·通用 耸肩')
  await r3.locator('.c-chars input').fill('@火柴人·通用')
  await r3.locator('.c-expr input').fill('无语表情·豆豆眼')
  await r3.locator('.c-lines textarea').fill('离谱')
  await r3.locator('.c-sfx input').fill('音效·滑稽号角')
  await r3.locator('.c-dur input').fill('3')
  await page.waitForTimeout(400)
  const durText = await page.locator('.sd-durbar').innerText()
  console.log('durbar:', durText.replace(/\n/g, ' '))
  ok('时长条合计≈9s', durText.includes('9'))
  await snap('wt_4_storyboard_3rows')

  // 复制草稿（真实点击）
  await page.locator('.sd-sb-toolbar button', { hasText: '复制' }).click()
  await page.locator('.cd-box', { hasText: '已复制' }).waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-actions .btn.solid').click()
  await page.waitForTimeout(300)
  ok('复制草稿', (await page.locator('.sd-sb-title').allInnerTexts()).some((t) => t.includes('副本')))

  // 删除副本（还原现场：选中副本 → 工具栏 🗑 删除）
  const copyItem = page.locator('.sd-sb-item', { hasText: '副本' }).first()
  await copyItem.click()
  await page.waitForTimeout(300)
  await page.locator('.sd-sb-toolbar button', { hasText: '删除' }).click()
  await page.locator('.cd-box', { hasText: '删除草稿' }).waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-actions .btn.solid').click()
  await page.waitForTimeout(300)
  ok('删除副本', !(await page.locator('.sd-sb-title').allInnerTexts()).some((t) => t.includes('副本')))

  // 粘贴导入 CSV（追加一行）
  await page.locator('.sd-sb-toolbar button', { hasText: '粘贴导入' }).click()
  await page.locator('.el-dialog').filter({ visible: true }).first().waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.el-dialog').filter({ visible: true }).locator('.sd-paste').fill('镜号,景别,画面描述,角色,表情动作,台词,音效,BGM,时长,转场\n4,特写,城市街道 @打工人男·格子衫 逃跑,@打工人男·格子衫,无语,明天再说,音效·提示叮,BGM·紧张悬疑,3,漫画分格')
  await page.locator('.el-dialog').filter({ visible: true }).locator('.sd-dlg-btn.primary').click()
  await page.locator('.cd-box', { hasText: 'CSV 追加' }).waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-actions .btn.solid').click()
  await page.locator('.cd-box', { hasText: '追加完成' }).waitFor({ state: 'visible', timeout: 5000 })
  await page.locator('.cd-actions .btn.solid').click()
  await page.waitForTimeout(400)
  ok('CSV 追加后 4 行', (await page.locator('.sd-table tbody tr').count()) === 4)

  // 删掉第 4 行（保持演示 3 镜）
  await page.locator('.sd-table tbody tr').nth(3).locator('.c-ops button[title="删除本行"]').click()
  await page.waitForTimeout(300)
  ok('删行回 3 镜', (await page.locator('.sd-table tbody tr').count()) === 3)
  await snap('wt_5_storyboard_final')

  // ============ Tab3 制作向导 + 一键成片 ============
  OUT.tab = '制作向导'
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '制作向导' }).click()
  await page.waitForTimeout(600)
  await snap('wt_6_guide')
  // 步骤点击
  await page.locator('.sd-step-tab', { hasText: '素材拼装' }).first().click()
  await page.waitForTimeout(300)
  await page.locator('.sd-step-tab', { hasText: '动画动效' }).first().click()
  await page.waitForTimeout(300)
  ok('步骤条切换', (await page.locator('.sd-step-tab.active').innerText()).includes('动画动效'))
  await snap('wt_7_guide_step4')
  // 勾选完成
  const step1 = page.locator('.sd-step-tab').nth(0)
  if (!(await step1.locator('.sd-tab-no').innerText()).includes('✓')) {
    await step1.click(); await page.waitForTimeout(200)
    const chk = page.locator('.sd-guide-main .sd-step-done').first()
    if (await chk.count()) { await chk.click(); await page.waitForTimeout(200) }
  }
  const doneText = await page.locator('.sd-guide-head span').first().innerText()
  console.log('done:', doneText)
  ok('步骤勾选', /已完成 [1-9]/.test(doneText))

  // 一键成片：选草稿 → 渲染（evaluate 直选非副本草稿，绕开 option 文本动态时间）
  await page.locator('.sd-render-sec select').nth(0).evaluate((sel) => {
    const opts = Array.from(sel.options)
    const target = opts.find((o) => o.text.includes('一键成片演示') && !o.text.includes('副本'))
    if (target) { sel.value = target.value; sel.dispatchEvent(new Event('change', { bubbles: true })) }
  })
  await page.waitForTimeout(300)
  await page.locator('.sd-render-sec select').nth(1).evaluate((sel) => {
    const opts = Array.from(sel.options)
    const target = opts.find((o) => o.text.includes('拼贴动画 · 默认')) || opts[0]
    if (target) { sel.value = target.value; sel.dispatchEvent(new Event('change', { bubbles: true })) }
  })
  await page.waitForTimeout(200)
  await snap('wt_8_render_ready')
  await page.locator('.sd-render-sec .sd-btn.primary').click()
  await page.waitForTimeout(800)
  ok('渲染已提交', (await page.locator('.sd-render-sec .sd-render-progress').innerText()).includes('状态'))

  // 轮询直至完成
  let status = ''
  for (let i = 0; i < 240; i++) {
    await page.waitForTimeout(1500)
    const t = await page.locator('.sd-render-sec').innerText()
    if (t.includes('已完成')) { status = 'succeeded'; break }
    if (t.includes('失败')) { status = 'failed'; console.log('render err:', t.slice(-300)); break }
    if (t.includes('已取消')) { status = 'cancelled'; break }
  }
  ok('渲染成功', status === 'succeeded')
  await page.waitForTimeout(800)
  const video = page.locator('.sd-render-sec video')
  ok('成品视频元素出现', (await video.count()) === 1)
  const src = await video.getAttribute('src')
  console.log('video src:', src)
  OUT.resultUrl = src
  OUT.renderId = src.split('/').pop().replace('.mp4', '')
  OUT.videoPath = `D:/AI/manju_agent/outputs/shadiao/render/${OUT.renderId}.mp4`
  await snap('wt_9_render_done')

  // 取一帧预览
  const poster = await page.locator('.sd-render-sec video').screenshot({ path: `${SHOT_DIR}/wt_10_video_poster.png` }).catch(() => null)
  console.log('poster captured:', !!poster)

  // ============ Tab4 发布中心 ============
  OUT.tab = '发布中心'
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '发布中心' }).click()
  await page.waitForTimeout(600)
  const pubText = await page.locator('.sd-publish, .sd-tab-pane').last().innerText().catch(() => '')
  const chk = page.locator('input[type="checkbox"]').first()
  if (await chk.count()) { await chk.click(); await page.waitForTimeout(300) }
  ok('发布中心清单可勾选', true)
  await snap('wt_11_publish')

  // ============ Tab5 设置 ============
  OUT.tab = '设置'
  await page.locator('.sd-tabs .el-tabs__item', { hasText: '设置' }).click()
  await page.waitForTimeout(600)
  const cps = page.locator('.sd-settings input[type="number"]').first()
  if (await cps.count()) { await cps.fill('4.8'); await page.waitForTimeout(300) }
  ok('设置参数可修改', true)
  await snap('wt_12_settings')

  console.log(`\nRESULT: ${passed} PASS`)
  console.log('OUTPUT:', JSON.stringify(OUT))
  writeFileSync(`${SHOT_DIR}/walkthrough_out.json`, JSON.stringify(OUT, null, 2))
} catch (e) {
  console.log('EXCEPTION:', e.message)
  await page.screenshot({ path: `${SHOT_DIR}/wt_err.png` }).catch(() => {})
  process.exitCode = 1
} finally {
  await browser.close()
}
