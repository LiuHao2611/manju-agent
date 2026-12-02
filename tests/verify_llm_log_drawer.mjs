// LLM 调用日志侧边栏 端到端验证（2026-09-18）：
// 根治目标：模型调用日志侧边栏是前端唯一能查看后台执行情况的地方，
// 必须展示完整详细的后台执行情况；不允许出现「已结束却永久显示进行中」的僵尸记录。
// 验证点：
//  ① 打开项目页 → 模型日志面板可见，列表按项目过滤加载；
//  ② 「参考图 · 程晴」僵尸记录（历史 review 分支漏收尾）已收敛为 done，无 running；
//  ③ 面板头部无「进行中」徽标（liveCount=0）；
//  ④ 展开记录详情区可展示 输出/错误 等区块（详情不再空壳）。
// 运行前提：前端 8099 + 后端 7788 已启动（后端带 _work_snapshot.db）。
// 用法：node tests/verify_llm_log_drawer.mjs
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const PID = '4636d5b7-5ed0-428c-b3f7-d623d69c6ab2'
const URL = `${BASE}/projects/${PID}/assets`

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPSErrors: true })
const page = await ctx.newPage()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }

try {
  await page.goto(URL, { waitUntil: 'networkidle' })

  // 1) 打开模型日志侧边栏
  await page.locator('.llm-tab').first().click()
  const panel = page.locator('.llm-panel')
  await panel.waitFor({ state: 'visible', timeout: 10000 })
  console.log('panel opened')

  // 2) 等记录加载（restore 拉 llm-logs?project_id=…）
  await page.waitForTimeout(1200)
  const items = page.locator('.llm-item')
  const n = await items.count()
  console.log('llm items:', n)
  if (!n) fail('侧边栏未加载任何记录')

  // 3) 断言：无「进行中」徽标
  const live = await page.locator('.llm-live').count()
  console.log('live badge count:', live)
  if (live > 0) fail('仍存在「进行中」徽标')

  // 4) 断言：参考图·程晴 记录状态收敛（done/failed，无 running）
  const refItems = page.locator('.llm-item', { hasText: '参考图' })
  const rn = await refItems.count()
  console.log('refimage items:', rn)
  if (!rn) fail('未找到参考图记录')
  const stTexts = []
  for (let i = 0; i < rn; i++) {
    const st = await refItems.nth(i).locator('.llm-st').innerText()
    stTexts.push(st)
  }
  console.log('refimage statuses:', stTexts.join(','))
  if (stTexts.some((t) => t.includes('进行') || t.includes('running'))) {
    fail('参考图记录仍显示进行中')
  }

  // 5) 展开第一条参考图记录，断言详情区有内容（流程步骤 / 输出 / 错误）
  await refItems.first().locator('.llm-item-head').click()
  const detail = refItems.first().locator('.llm-item-detail')
  await detail.waitFor({ state: 'visible', timeout: 5000 })
  const blockTitles = await detail.locator('.llm-detail-title').allInnerTexts()
  console.log('detail blocks:', blockTitles.join('|'))
  if (!blockTitles.length) fail('详情区无任何内容块')

  // 6) 再展开 参考图·程晴(done 收敛记录) 检查输出文本
  const convItems = page.locator('.llm-item', { hasText: '参考图 · 程晴' })
  const cn = await convItems.count()
  for (let i = 0; i < cn; i++) {
    const st = await convItems.nth(i).locator('.llm-st').innerText()
    if (st.includes('完成')) {
      await convItems.nth(i).locator('.llm-item-head').click()
      await page.waitForTimeout(300)
      const body = await convItems.nth(i).locator('.llm-item-detail').innerText()
      console.log(`conv[${i}] detail preview:`, body.slice(0, 160).replace(/\n/g, ' '))
      break
    }
  }

  await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/llm_drawer_check.png', fullPage: false })
  console.log('screenshot saved')
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
}

await browser.close()
if (process.exitCode) {
  console.log('LLM_DRAWER_VERIFY_FAIL')
} else {
  console.log('LLM_DRAWER_VERIFY_OK')
}
