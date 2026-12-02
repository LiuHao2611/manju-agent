// 验证：创意工坊思考流聊天化改造（2026-09-10）
//   ① 用户消息渲染为 QQ 聊天式右侧气泡（.user-bubble 在滚动容器右半区）
//   ② AI 记录卡片 IDE 风格：状态图标 .th-ico + 彩色类型徽章 + 流式呼吸边框
//   ③ 思考时自动展开 / 完成自动折叠（isLiveRec + liveRids watch + session_done 兜底）
//   ④ 顶部「历史提问」下拉：数量 = 会话内用户记录数，点击跳转对应消息进入可视区
// 断言全部机器判定（boundingBox 几何断言 + 源码静态断言），非零退出码。
import { chromium } from 'playwright'
import { readFileSync } from 'fs'

const BASE = 'http://127.0.0.1:8099'
const SRC = 'd:/AI/manju_agent/src/components/creative/Workbench.vue'
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const src = readFileSync(SRC, 'utf8')

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))

try {
  // ---- A. 源码静态断言 ----
  assert(/class="user-bubble"/.test(src), '应有用户消息右侧气泡 .user-bubble')
  assert(/userRecs: g\.recs\.filter\(\(r\) => r\.type === '用户'\)/.test(src), 'roundGroups 应拆分 userRecs')
  assert(/aiRecs: g\.recs\.filter\(\(r\) => r\.type !== '用户'\)/.test(src), 'roundGroups 应拆分 aiRecs')
  assert(/function isLiveRec\(/.test(src), '应有流式判定 isLiveRec')
  assert(/const liveRids = computed\(/.test(src), '应有 liveRids computed')
  assert(/watch\(liveRids[\s\S]{0,400}expanded\.value = arr\.length \? arr\[arr\.length - 1\] : null/.test(src),
    'watch(liveRids) 应自动展开最新流式记录、完成后折叠')
  assert(/event === 'session_done'[\s\S]{0,300}expanded\.value = null/.test(src),
    'session_done 应兜底折叠全部卡片')
  assert(/function typeIcon\(/.test(src) && /class="th-ico"/.test(src), 'AI 卡片应有状态图标')
  assert(/@keyframes livePulse/.test(src) && /\.think\.live/.test(src), '流式卡片应有呼吸边框样式')
  assert(/r\.duration_ms != null/.test(src), 'isLiveRec 应用 != null 判断 duration_ms，避免 0ms 工具记录误判为生成中')
  assert(/if \(running\.value\) ensureFollowPump\(\)/.test(src), 'scrollLatest 仅在 running 时启动跟随泵')
  assert(/followLatest\.value = running\.value/.test(src), 'loadSession 仅在创作进行中启用自动跟随')
  assert(/event === 'session_done'[\s\S]{0,300}followLatest\.value = false/.test(src), 'session_done 应关闭自动跟随')
  assert(/event === 'session_done'[\s\S]{0,300}stopFollowPump\(\)/.test(src), 'session_done 应停止跟随泵')
  assert(/class="hist-panel"/.test(src) && /function jumpToPrompt\(/.test(src), '应有历史提问下拉与跳转')
  assert(/const userPrompts = computed\(\(\) => records\.value\.filter\(\(r\) => r\.type === '用户'\)\)/.test(src),
    '历史提问数据源应为会话内用户记录')

  // ---- B. 行为断言 ----
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.think-list', { timeout: 15000 })

  // 经 API 找一个含用户记录的会话（拿 title 供会话库定位）
  const target = await page.evaluate(async () => {
    const d = await fetch('/api/v1/creative/session/list?limit=50').then((x) => x.json()).catch(() => null)
    const list = (d && d.data && d.data.items) || []
    let fallback = null
    for (const s of list) {
      const sd = await fetch('/api/v1/creative/session/' + s.session_id).then((x) => x.json()).catch(() => null)
      const sess = (sd && sd.data && sd.data.session) || {}
      const recs = sess.records || []
      if (recs.some((r) => r.type === '用户')) {
        const info = { sid: s.session_id, title: s.title, status: sess.status, userCount: recs.filter((r) => r.type === '用户').length }
        if (sess.status === '已完成' || sess.status === '中断') return info
        if (!fallback) fallback = info
      }
    }
    return fallback
  })
  assert(target, '库中应存在含用户提问的会话')

  // 若当前不是目标会话，经会话库打开
  const cur = await page.evaluate(() => location.hash || '')
  const isOpen = await page.evaluate(async () => {
    return true
  })
  void cur; void isOpen
  const needSwitch = await page.evaluate(async (sid) => {
    // 判断当前加载的会话是否已是目标：看 DOM 里用户气泡 + API 比对太绕，直接比较当前会话 id 不可见；
    // 简化：始终通过会话库点一次目标会话（幂等）
    void sid
    return true
  }, target.sid)
  void needSwitch
  await page.click('.wb-top button:has-text("会话库")')
  await page.waitForSelector('.wb-lib', { timeout: 5000 })
  await page.locator('.lib-item', { hasText: target.title.slice(0, 12) }).first().click()
  await page.waitForSelector('.wb-lib', { state: 'detached', timeout: 5000 })
  await page.waitForTimeout(800)

  // ① 用户气泡靠右：气泡中心 x 大于滚动容器中线
  await page.waitForSelector('.user-bubble', { timeout: 8000 })
  const geo = await page.evaluate(() => {
    const box = document.querySelector('.think-list').getBoundingClientRect()
    const b = document.querySelector('.user-bubble').getBoundingClientRect()
    return { boxMidX: box.left + box.width / 2, bubbleMidX: b.left + b.width / 2, boxLeft: box.left, boxRight: box.right }
  })
  assert(geo.bubbleMidX > geo.boxMidX, `气泡应在容器右半区（bubbleMidX=${geo.bubbleMidX.toFixed(0)} > boxMidX=${geo.boxMidX.toFixed(0)}）`)
  assert(geo.bubbleMidX < geo.boxRight, '气泡不应溢出容器右缘')

  // ④ 历史提问：数量与会话内用户记录数一致
  const btnText = await page.locator('.hist-wrap .wb-btn').innerText()
  assert(btnText.includes(String(target.userCount)), `历史提问按钮应显示数量 ${target.userCount}，实际：${btnText.replace(/\s+/g, ' ')}`)

  // ⑤ 已结束会话不应锁定滚动：followLatest=false → "跟随最新"按钮可见，且上滑不弹回
  if (target.status === '已完成' || target.status === '中断') {
    await page.waitForSelector('.follow-btn', { state: 'visible', timeout: 5000 })
    const canScroll = await page.evaluate(async () => {
      const box = document.querySelector('.think-list')
      if (!box || box.scrollHeight <= box.clientHeight) return null // 内容不足，无需滚动
      const before = box.scrollTop
      box.scrollTop = Math.max(0, box.scrollHeight - box.clientHeight - 80)
      await new Promise((r) => setTimeout(r, 600))
      return box.scrollTop < box.scrollHeight - box.clientHeight - 40
    })
    if (canScroll === false) {
      assert(false, '已结束会话应允许用户自由上滑，不应被 rAF 跟随泵弹回底部')
    }
  }

  // 打开下拉 → 点最后一条 → 面板关闭 + 气泡滚动进可视区
  await page.click('.hist-wrap .wb-btn')
  await page.waitForSelector('.hist-panel', { timeout: 3000 })
  const itemCount = await page.locator('.hist-item').count()
  assert(itemCount === target.userCount, `下拉项数应 = ${target.userCount}，实际 ${itemCount}`)
  await page.locator('.hist-item').last().click()
  await page.waitForSelector('.hist-panel', { state: 'detached', timeout: 3000 })
  await page.waitForTimeout(900) // smooth scrollIntoView
  const inView = await page.evaluate(() => {
    const box = document.querySelector('.think-list').getBoundingClientRect()
    const bubbles = [...document.querySelectorAll('.user-bubble')]
    const last = bubbles[bubbles.length - 1]
    const b = last.getBoundingClientRect()
    return b.top >= box.top - 10 && b.bottom <= box.bottom + 10
  })
  assert(inView, '点击历史提问后，目标消息应滚动进思考流可视区')

  if (errors.length) console.log('（页面警告/错误）', errors.slice(0, 3).join(' | '))

  console.log('THINKFLOW_CHAT_UI_OK')
} catch (e) {
  console.error('THINKFLOW_CHAT_UI_FAIL:', e.message)
  if (errors.length) console.error('页面错误:', errors.slice(0, 5).join(' | '))
  process.exitCode = 1
} finally {
  await browser.close()
}
