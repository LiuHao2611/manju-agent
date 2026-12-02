// verify_qq_plan_schedule.mjs —— QQ 任务中心「计划定时执行」前端验收（2026-09-13）
//
// 覆盖（机器判定，任一条失败即非零退出）：
//   1. 任务中心「我的计划（草稿）」折叠区（2026-09-15：草稿区不再占页签）行有定时入口，未定时显示「未定时」
//   2. 点「⏰ 定时」→ 弹窗出现，默认时间为 10 分钟后
//   3. 快捷「+5 分钟」→ 输入值 ≈ 当前 +5 分钟
//   4. 保存 → 请求体 {schedule_at≈now+300, repeat:'none', enabled:true}，弹窗关闭
//   5. 保存后草稿行显示「待触发」+ 按钮变「定时中」，并回填原时刻
//   6. 再进弹窗「取消定时」→ 请求体 enabled:false → 行回「未定时」
//   7. 后端报错时弹窗内显示错误（不静默）
//
// 说明：计划接口用 route 拦截（mock 后端），因此本脚本只依赖 8099 前端，
//       不需要 bridge 已加载新端点；真实后端闭环由
//       qq_bridge/tests/test_plan_schedule_e2e.py（独立 bridge 进程）覆盖。
//
// 运行：cd D:\AI\manju_agent && node tests/verify_qq_plan_schedule.mjs
// 前置：8099 前端在跑。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
let failures = 0

function ok(cond, label, detail = '') {
  if (cond) {
    console.log(`  ✓ ${label}`)
  } else {
    failures++
    console.error(`  ✗ ${label}${detail ? ' —— ' + detail : ''}`)
  }
}

const nowSec = () => Math.floor(Date.now() / 1000)
// el-date-picker 输入框显示的是 format 后的值。组件当前 format="YYYY-MM-DD ddd HH:mm"
// （如「2026-09-15 周二 14:24」，带中文星期）；此处同时兼容历史「MM-DD HH:mm」形态。
// 2026-09-15：此前正则只认 MM-DD HH:mm，组件 format 变更后匹配失败 → 返回 0 → 断言静默假失败。
const dispToTs = (v) => {
  const s = String(v || '').trim()
  const m = s.match(/^(?:(\d{4})-)?(\d{2})-(\d{2})(?:[\sT]+\S+)?[\sT]+(\d{2}):(\d{2})$/)
  if (!m) return 0
  const y = m[1] || String(new Date().getFullYear())
  return Math.round(new Date(`${y}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:00`).getTime() / 1000)
}

let planState = {
  plan_id: 'e2e-sched-1', name: 'E2E 定时计划', channel: 'local', json_text: '[]',
  created_at: 1, last_run_batch: '', last_run_at: 0,
  schedule_enabled: false, schedule_at: 0, schedule_repeat: 'none',
  schedule_last_fired_at: 0, schedule_last_batch: '',
}
let schedReq = null      // 捕获前端发出的 schedule 请求体
let forceError = null    // 强制后端返回该错误文案

const browser = await chromium.launch()
const context = await browser.newContext({ viewport: { width: 1680, height: 950 } })
await context.route('**/*', async (route) => {
  const h = route.request().headers()
  await route.continue({ headers: { ...h, 'cache-control': 'no-cache' } })
})

// 只拦截「计划」相关接口，其余（队列/批次等）走真实 bridge，保证页面正常渲染
await context.route('**/api/qq/plans**', async (route) => {
  const req = route.request()
  const url = req.url()
  const json = (obj, status = 200) =>
    route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(obj) })

  if (req.method() === 'GET') {
    return json({ ok: true, items: [planState] })
  }
  if (req.method() === 'POST' && /\/schedule$/.test(url)) {
    schedReq = JSON.parse(req.postData() || '{}')
    if (forceError) return json({ ok: false, error: forceError }, 400)
    if (schedReq.enabled === false) {
      planState = { ...planState, schedule_enabled: false, schedule_at: 0, schedule_repeat: 'none' }
    } else {
      planState = {
        ...planState, schedule_enabled: true,
        schedule_at: schedReq.schedule_at, schedule_repeat: schedReq.repeat,
      }
    }
    return json({ ok: true, plan: planState })
  }
  return route.continue()
})

const page = await context.newPage()

try {
  console.log('[1] 打开 /qq-bridge → 任务中心 → 展开「我的计划（草稿）」')
  await page.goto(`${BASE}/qq-bridge`, { waitUntil: 'domcontentloaded' })
  const tabTask = page.getByRole('button', { name: /任务中心/ }).first()
  await tabTask.waitFor({ state: 'visible', timeout: 20000 })
  await tabTask.click()
  // 2026-09-15 改版：草稿计划不再占页签，改为「📁 我的计划（草稿）」可折叠区块（默认收起）→ 先展开
  await page.waitForSelector('.tc-drafts .tc-sec-toggle', { timeout: 15000 })
  await page.locator('.tc-drafts .tc-sec-toggle').first().click()
  await page.waitForSelector('.tc-draft', { timeout: 15000 })
  ok(true, '草稿计划行已渲染')
  const draft = page.locator('.tc-draft').first()
  ok((await draft.innerText()).includes('E2E 定时计划'), '草稿行显示计划名')
  ok((await draft.locator('.tc-draft-sched').innerText()).includes('未定时'), '未定时状态文案正确')
  const schedBtn = draft.locator('.tc-draft-ops button').first()
  ok((await schedBtn.innerText()).includes('定时'), '草稿行有「定时」按钮')

  console.log('[2] 打开定时弹窗（Element Plus 控件 + 默认 10 分钟后）')
  await schedBtn.click()
  await page.waitForSelector('.tc-sched-dialog', { timeout: 5000 })
  ok(true, '定时弹窗出现')
  // 控件必须是 Element Plus（2026-09-13：此前误用浏览器原生 datetime-local/select，风格不符被用户指出）
  ok(await page.locator('.tc-sched-row .el-date-editor').count() === 1, '执行时间用 el-date-picker')
  ok(await page.locator('.tc-sched-row input[type=datetime-local]').count() === 0,
    '不再残留浏览器原生 datetime-local')
  // 定时弹窗共 3 行：执行模板(el-select) / 执行时间(el-date-picker) / 重复(el-select)
  // 2026-09-15：原断言「.tc-sched-row .el-select 全局 1 个」在新增「执行模板」行后失效 →
  //             改为按行精确定位，语义更准且不会被后续加行再次打破
  const repeatRow = page.locator('.tc-sched-row', { has: page.locator('.tc-sched-lab', { hasText: '重复' }) })
  ok(await repeatRow.count() === 1, '「重复」独立成行')
  ok(await repeatRow.locator('.el-select').count() === 1, '重复项用 el-select')
  ok(await repeatRow.locator('.el-select__wrapper').isVisible(),
    '下拉触发器走项目 token 样式（.el-select__wrapper 可见）')
  ok(await page.locator('.tc-sched-row .el-select').count() === 2,
    '定时弹窗内下拉全为 Element Plus（执行模板 + 重复）')
  // 计划表单里的下拉同样已整体换成 Element Plus（原生 select 数为 0 即证明已无残留；
  // 具体「模板/倍数」下拉的选项由 verify_qq_upscale_picker.mjs 在放大类型下覆盖）
  ok(await page.locator('.tc-plan select').count() === 0,
    '计划表单内已无原生 select（全部换成 Element Plus 下拉）')
  const input = page.locator('.tc-sched-row .el-date-editor input')
  const v0 = await input.inputValue()
  const diff0 = dispToTs(v0) - nowSec()
  ok(diff0 >= 540 && diff0 <= 660, `默认时间为 10 分钟后（实际 ${Math.round(diff0 / 60)} 分钟）`, `v=${v0}`)
  ok(await page.locator('.tc-sched-quick button', { hasText: '+5 分钟' }).isVisible(), '快捷按钮存在')

  console.log('[3] 快捷 +5 分钟')
  await page.locator('.tc-sched-quick button', { hasText: '+5 分钟' }).click()
  const diff1 = dispToTs(await input.inputValue()) - nowSec()
  ok(diff1 >= 240 && diff1 <= 360, `+5 分钟后时间正确（实际 ${diff1} 秒）`)

  console.log('[4] 保存定时')
  await page.locator('.tc-sched-foot button.primary').click()
  await page.waitForSelector('.tc-sched-dialog', { state: 'detached', timeout: 8000 })
  ok(true, '保存后弹窗自动关闭')
  ok(schedReq && schedReq.enabled === true, '请求体 enabled=true', JSON.stringify(schedReq))
  const reqDiff = (schedReq?.schedule_at || 0) - nowSec()
  ok(reqDiff >= 240 && reqDiff <= 380, `请求体 schedule_at ≈ now+300（实际 ${reqDiff} 秒）`)
  ok(schedReq && schedReq.repeat === 'none', '请求体 repeat=none（未选每天）')
  await page.waitForFunction(
    () => (document.querySelector('.tc-draft-sched')?.textContent || '').includes('待触发'),
    null, { timeout: 8000 },
  )
  ok(true, '草稿行刷新为「待触发」')
  ok((await draft.locator('.tc-draft-ops button').first().innerText()).includes('定时中'),
    '按钮变为「定时中」')
  ok((await draft.locator('.tc-draft-sched').innerText()).includes('⏰'), '定时状态带 ⏰ 标识')

  console.log('[5] 修改定时（回填原时刻）')
  await draft.locator('.tc-draft-ops button').first().click()
  await page.waitForSelector('.tc-sched-dialog', { timeout: 5000 })
  const vBack = dispToTs(await input.inputValue())
  ok(Math.abs(vBack - schedReq.schedule_at) <= 60, '再次打开时回填已设定的时刻')

  console.log('[6] 切换「每天」并保存')
  await repeatRow.locator('.el-select').click()
  await page.locator('.el-select-dropdown__item', { hasText: '每天' }).click()
  await page.locator('.tc-sched-quick button', { hasText: '明早 9:00' }).click()
  const vTom = dispToTs(await input.inputValue())
  ok(vTom > nowSec(), '「明早 9:00」在未来')
  await page.locator('.tc-sched-foot button.primary').click()
  await page.waitForSelector('.tc-sched-dialog', { state: 'detached', timeout: 8000 })
  ok(schedReq && schedReq.repeat === 'daily', '请求体 repeat=daily', JSON.stringify(schedReq))
  await page.waitForFunction(
    () => (document.querySelector('.tc-draft-sched')?.textContent || '').includes('每天'),
    null, { timeout: 8000 },
  )
  ok(true, '草稿行显示「每天」重复标识')

  console.log('[7] 取消定时')
  await draft.locator('.tc-draft-ops button').first().click()
  await page.waitForSelector('.tc-sched-dialog', { timeout: 5000 })
  await page.locator('.tc-sched-foot button.danger').click()
  await page.waitForSelector('.tc-sched-dialog', { state: 'detached', timeout: 8000 })
  ok(schedReq && schedReq.enabled === false, '取消请求体 enabled=false', JSON.stringify(schedReq))
  await page.waitForFunction(
    () => (document.querySelector('.tc-draft-sched')?.textContent || '').includes('未定时'),
    null, { timeout: 8000 },
  )
  ok(true, '草稿行回到「未定时」')

  console.log('[8] 后端报错时弹窗内展示错误（不静默）')
  forceError = '定时时间必须晚于当前时间'
  await draft.locator('.tc-draft-ops button').first().click()
  await page.waitForSelector('.tc-sched-dialog', { timeout: 5000 })
  await page.locator('.tc-sched-foot button.primary').click()
  await page.waitForSelector('.tc-sched-err', { timeout: 5000 })
  const errTxt = await page.locator('.tc-sched-err').innerText()
  ok(errTxt.includes('晚于当前时间'), '错误文案已展示', errTxt)
  ok(await page.locator('.tc-sched-dialog').isVisible(), '出错时弹窗保持打开便于修正')
  // Esc 关闭（键盘可达性）
  await page.keyboard.press('Escape')
  await page.waitForSelector('.tc-sched-dialog', { state: 'detached', timeout: 5000 })
  ok(true, 'Esc 可关闭弹窗')
} catch (e) {
  failures++
  console.error('  ✗ 异常：' + (e?.message || e))
} finally {
  await browser.close()
}

if (failures) {
  console.error(`\nQQ_PLAN_SCHEDULE_FAILED —— ${failures} 项断言失败`)
  process.exit(1)
}
console.log('\nQQ_PLAN_SCHEDULE_OK —— 全部断言通过')
