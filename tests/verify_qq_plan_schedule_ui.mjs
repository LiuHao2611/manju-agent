// 验证 QQ 任务中心「定时计划」UI 优化（2026-09-13 续）
//   · 计划卡片明确显示：模板名（🧩）、预计执行时长（约 X 分钟）、清晰的执行时间（今天/明天/周X）
//   · 定时弹窗顶部信息条显示：🧩 模板 · 📦 条数 · ⏱ 预计时长；日期选择器中文星期
// 机器判定：断言命中即 PASS，非零退出码即 FAIL。
// 说明：本用例会种入一个临时计划并按名字清理，可重复运行且不留残留。
import { chromium } from 'playwright'

const BASE = 'http://127.0.0.1:8099'
const BRIDGE = 'http://127.0.0.1:8080'
const MAIN = 'http://127.0.0.1:7788'
const TEST_NAME = '验证计划-模板与时长显示'

const fails = []
function assert(cond, msg) { if (!cond) { fails.push(msg); console.log('  ✗ ' + msg) } else console.log('  ✓ ' + msg) }

async function api(method, url, body) {
  const r = await fetch(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  return { status: r.status, data: await r.json().catch(() => ({})) }
}

// 按名字清理本用例产生的计划（含历史运行遗留），保证环境干净
async function cleanupOrphans() {
  const r = await api('GET', BRIDGE + '/api/qq/plans')
  const items = (r.data && r.data.items) || []
  let n = 0
  for (const p of items) {
    if (p && p.name === TEST_NAME && p.plan_id) {
      await api('DELETE', BRIDGE + `/api/qq/plans/${encodeURIComponent(p.plan_id)}`)
      n++
    }
  }
  if (n) console.log(`  (清理历史遗留计划 ${n} 个)`)
}

async function main() {
  await cleanupOrphans()

  // 1) 取一个真实文生图模板 id（命中则卡片能反查出模板名，否则回退占位 id 仍可验证模板行）
  let tplId = 'tpl_demo_0001'
  let tplName = '演示模板'
  try {
    const t = await (await fetch(MAIN + '/t2i/templates')).json()
    const ts = (t.templates || []).filter((x) => {
      const ns = Array.isArray(x.node_summary) ? x.node_summary : []
      return !ns.some((n) => n && n.class_type === 'LoadImage')
    })
    if (ts[0]) { tplId = ts[0].id; tplName = ts[0].name }
  } catch (e) { console.log('  (模板列表取不到，用占位 id 验证模板行渲染)') }

  let pid = ''
  let browser
  try {
    // 2) 种入计划 + 定时（未来 10 分钟，每天重复）
    const future = Math.floor(Date.now() / 1000) + 600
    const save = await api('POST', BRIDGE + '/api/qq/plans', {
      name: TEST_NAME,
      channel: 'local',
      json_text: JSON.stringify([{ 正面提示词: '一只赛博朋克猫', 模板: tplId }, { 正面提示词: '第二张图', 模板: tplId }]),
    })
    assert(save.data.ok, 'bridge 保存计划成功')
    pid = save.data.plan_id
    const sched = await api('POST', BRIDGE + `/api/qq/plans/${encodeURIComponent(pid)}/schedule`, {
      schedule_at: future, repeat: 'daily', enabled: true,
    })
    assert(sched.data.ok, 'bridge 设置定时成功')

    browser = await chromium.launch()
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    page.on('console', (m) => { if (m.type() === 'error') console.log('  [browser-error] ' + m.text()) })
    // 注意：本项目路由是 createWebHistory（非 hash），正确地址是 /qq-bridge
    await page.goto(BASE + '/qq-bridge', { waitUntil: 'networkidle' })
    // 进入「任务中心」Tab
    const taskBtn = page.locator('button', { hasText: '任务中心' })
    await taskBtn.first().waitFor({ timeout: 15000 })
    await taskBtn.first().click()
    await page.waitForSelector('.qq-tc', { timeout: 10000 })
    // 进入「计划」子页
    await page.getByRole('button', { name: /^计划/ }).click()
    await page.waitForSelector('.tc-draft', { timeout: 10000 })

    // 3) 断言计划卡片显示模板 / 时长 / 清晰时间
    const card = await page.locator('.tc-draft').first().innerText()
    console.log('  卡片文本：\n----\n' + card + '\n----')
    assert(card.includes('🧩'), '卡片显示模板标识 🧩')
    assert(card.includes(tplName) || card.includes(tplId), '卡片显示模板名/ID')
    assert(/约\s/.test(card), '卡片显示预计时长（约 X 分钟）')
    assert(/(今天|明天|后天|周[一二三四五六日])/.test(card), '卡片显示清晰执行时间（含今天/明天/周X）')
    assert(card.includes('每天'), '卡片显示重复方式（每天）')

    // 4) 打开定时弹窗，断言信息条 + 中文星期
    await page.locator('.tc-draft .qq-btn', { hasText: '定时' }).first().click()
    await page.waitForSelector('.tc-sched-info', { timeout: 8000 })
    const info = await page.locator('.tc-sched-info').innerText()
    console.log('  弹窗信息条：' + info.replace(/\n/g, ' | '))
    assert(info.includes('🧩'), '弹窗信息条显示模板')
    assert(info.includes('📦'), '弹窗信息条显示条数')
    assert(info.includes('⏱'), '弹窗信息条显示预计时长')
    const pickerVal = await page.locator('.tc-sched-row .tc-el-pick input').inputValue().catch(() => '')
    console.log('  日期选择器值：' + pickerVal)
    assert(pickerVal.length > 0, '日期选择器有值')
    assert(/周[一二三四五六日]/.test(pickerVal), '日期选择器星期显示中文（周日 而非 Sun）')

    await page.screenshot({ path: 'tests/_shot_qq_plan_schedule.png', fullPage: false })
    console.log('  截图已存 tests/_shot_qq_plan_schedule.png')
  } finally {
    if (browser) await browser.close()
    if (pid) await api('DELETE', BRIDGE + `/api/qq/plans/${encodeURIComponent(pid)}`)
    await cleanupOrphans()
  }
}

main().then(() => {
  if (fails.length) { console.log(`\nQQ_PLAN_SCHEDULE_UI_FAIL (${fails.length})`); process.exit(1) }
  console.log('\nQQ_PLAN_SCHEDULE_UI_OK'); process.exit(0)
}).catch((e) => { console.error('RUN_ERROR', e); process.exit(2) })
