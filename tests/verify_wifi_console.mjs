// 前端 E2E 守门：QQ 官方页「WiFi 管理」页签（2026-11-30，用户三次纠正后固化）
//
// 背景：这个页面被反复吐槽「简陋 / 不会做滚动 / 做的是什么玩意」。逐次查出的真实缺陷：
//   1) 附近网络只显示 1 个（nmcli 默认读缓存，必须 sudo --rescan yes）
//   2) 网络列表展开后靠整页滚、右栏被拉出一大片空白（应列表自身滚、两栏独立）
//   3) 点未保存网络的「连接」，密码框出现在 40+ 行列表最底部、可视区外 2000px，
//      用户以为点了没反应（应把密码框放列表顶部 + 自动聚焦）。
// 这个脚本把上述「用户感受得到的行为」逐条点一遍，防再次回退。
//
// 前置：8099 已启动（页面 /qq-official 可访问），手机在线。
// 用法：node tests/verify_wifi_console.mjs
//       npm run test:e2e:wifi
import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

process.env.PLAYWRIGHT_BROWSERS_PATH ||= 'D:/AI/.pw-browsers'
const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8099'
const DIR = path.join(process.cwd(), 'tests', 'artifacts', 'wifi')
fs.mkdirSync(DIR, { recursive: true })

const failures = []
function chk(name, cond, detail) {
  console.log((cond ? 'PASS' : 'FAIL') + ' | ' + name + (detail ? ' | ' + detail : ''))
  if (!cond) failures.push(name + (detail ? ' :: ' + detail : ''))
}

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1680, height: 950 }, colorScheme: 'light' })
const errors = []
page.on('console', m => { if (m.type() === 'error') errors.push('CONSOLE:' + m.text()) })
page.on('pageerror', e => errors.push('PAGEERR:' + e.message))

try {
  await page.goto(BASE + '/qq-official', { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.evaluate(() => document.documentElement.classList.add('light'))
  await page.waitForSelector('.cb-tab', { timeout: 30000 })
  await page.locator('.cb-tab', { hasText: 'WiFi 管理' }).click()
  await page.waitForSelector('.wf-net', { timeout: 30000 })
  await page.waitForTimeout(2500)
  await page.screenshot({ path: path.join(DIR, '01_default.png') })

  // --- 1. 结构齐全 ---
  const dom = await page.evaluate(() => ({
    hero: !!document.querySelector('.wf-hero'),
    ssid: document.querySelector('.wf-hero-ssid')?.textContent.trim(),
    metrics: document.querySelectorAll('.wf-metric').length,
    nets: document.querySelectorAll('.wf-net').length,
    badge: document.querySelector('.wf-badge')?.textContent.trim(),
    head: document.querySelector('.wf-card-title small')?.textContent.trim(),
    rescan: !![...document.querySelectorAll('.wf-tools button')].find(b => b.textContent.includes('扫描')),
  }))
  chk('主连接卡显示', dom.hero, 'ssid=' + dom.ssid)
  chk('4 个指标卡', dom.metrics === 4, '实际=' + dom.metrics)
  chk('网络列表非空(主动扫描,非缓存1个)', dom.nets > 5, '实际=' + dom.nets)
  chk('状态徽章', !!dom.badge, '=' + dom.badge)
  chk('扫描时间显示', !!dom.head && dom.head.includes('扫描于'), dom.head)
  chk('重新扫描按钮', dom.rescan)

  // --- 2. 区域滚动：整页不滚、列表自身滚、滚列表时主卡不动 ---
  const scr = await page.evaluate(() => {
    const body = document.querySelector('.wf-body'); const list = document.querySelector('.wf-netlist')
    return {
      bodyScroll: body.scrollHeight > body.clientHeight + 1,
      listScroll: list.scrollHeight > list.clientHeight + 1,
      heroTop: Math.round(document.querySelector('.wf-hero').getBoundingClientRect().top),
    }
  })
  chk('整页不滚', !scr.bodyScroll)
  chk('列表自身可滚', scr.listScroll)
  await page.evaluate(() => { document.querySelector('.wf-netlist').scrollTop = 9999 })
  await page.waitForTimeout(300)
  const heroTopAfter = await page.evaluate(() => Math.round(document.querySelector('.wf-hero').getBoundingClientRect().top))
  chk('滚列表时主卡不动', scr.heroTop === heroTopAfter, scr.heroTop + '->' + heroTopAfter)
  await page.screenshot({ path: path.join(DIR, '02_scrolled.png') })

  // --- 3. USB 救急链路切换 ---
  await page.locator('.wf-link', { hasText: 'USB 救急' }).click()
  await page.waitForTimeout(3000)
  const usb = await page.evaluate(() => ({
    on: document.querySelector('.wf-link.on')?.textContent.trim(),
    nets: document.querySelectorAll('.wf-net').length,
  }))
  chk('USB 链路切换生效', usb.on && usb.on.includes('USB'), 'on=' + usb.on)
  chk('USB 链路网络仍显示', usb.nets > 5, '实际=' + usb.nets)
  await page.screenshot({ path: path.join(DIR, '03_usb.png') })

  // --- 4. 已保存网络：当前连着的应标「已连接」且禁用（断网时才会变可点） ---
  await page.locator('.wf-link', { hasText: 'WiFi' }).first().click()
  await page.waitForTimeout(2500)
  const connected = page.locator('.wf-net .wf-btn.primary').filter({ hasText: /^已连接$/ })
  const connectedN = await connected.count()
  chk('已保存网络标「已连接」', connectedN > 0, '数量=' + connectedN)
  if (connectedN > 0) chk('已连接按钮禁用', await connected.first().isDisabled())
  await page.screenshot({ path: path.join(DIR, '04_connect.png') })

  // --- 5. 未保存网络：点连接 → 密码框必须在可视区且聚焦（关键回归） ---
  const plain = page.locator('.wf-net .wf-btn:not(.primary)').filter({ hasText: /^连接$/ })
  const plainN = await plain.count()
  chk('有未保存网络', plainN > 0, '数量=' + plainN)
  if (plainN > 0) {
    await plain.first().click()
    await page.waitForTimeout(300)
    const pw = await page.evaluate(() => {
      const el = document.querySelector('.wf-pwinput'); const list = document.querySelector('.wf-netlist')
      if (!el || !list) return { box: false }
      const r = el.getBoundingClientRect(); const lr = list.getBoundingClientRect()
      return {
        box: true, type: el.type, label: document.querySelector('.wf-pw-ssid')?.textContent.trim(),
        visible: r.top >= lr.top - 1 && r.bottom <= lr.bottom + 1,
        focused: document.activeElement === el,
      }
    })
    chk('密码框弹出且实际可见(非在列表外)', pw.box && pw.visible, 'ssid=' + pw.label + ' visible=' + pw.visible)
    chk('密码框是 password 类型', pw.type === 'password', 'type=' + pw.type)
    chk('密码框自动聚焦', pw.focused, 'focused=' + pw.focused)
    await page.screenshot({ path: path.join(DIR, '05_password.png') })
    await page.locator('.wf-btn.ghost', { hasText: '取消' }).click()
    await page.waitForTimeout(200)
    chk('取消后密码框消失', await page.evaluate(() => !document.querySelector('.wf-pwinput')))
  }

  // --- 6. 重新扫描 ---
  await page.locator('.wf-tools button', { hasText: '扫描' }).click()
  await page.waitForTimeout(7000)
  const after = await page.evaluate(() => document.querySelectorAll('.wf-net').length)
  chk('重新扫描后仍有网络', after > 5, '实际=' + after)
  await page.screenshot({ path: path.join(DIR, '06_rescan.png') })

  // --- 7. 重做新增交互：搜索 / 排序 / 可折叠救急指引 ---
  const beforeSearch = await page.locator('.wf-net').count()
  const firstSsid = (await page.locator('.wf-net .wf-ssid').first().textContent()).trim()
  await page.locator('.wf-search input').fill(firstSsid.slice(0, 4))
  await page.waitForTimeout(200)
  const afterSearch = await page.evaluate(() => ({
    rows: document.querySelectorAll('.wf-net').length,
    match: [...document.querySelectorAll('.wf-net .wf-ssid')].every(el =>
      el.textContent.trim().toLowerCase().includes((document.querySelector('.wf-search input').value || '').toLowerCase())),
  }))
  chk('搜索框按名称过滤网络', afterSearch.rows > 0 && afterSearch.rows < beforeSearch && afterSearch.match,
      beforeSearch + '->' + afterSearch.rows)
  await page.locator('.wf-search input').fill('')
  await page.waitForTimeout(200)

  await page.locator('.wf-sorts button', { hasText: '名称' }).click()
  await page.waitForTimeout(200)
  const names = await page.evaluate(() => [...document.querySelectorAll('.wf-net .wf-ssid')].map(el => el.textContent.trim()))
  // 当前连接固定置顶（设计如此），其余应按名称 A→Z
  const tail = names.slice(1)
  const sortedOk = tail.every((n, i) => i === 0 || tail[i - 1].localeCompare(n) <= 0)
  chk('按名称排序生效(当前连接置顶)', sortedOk, '置顶=' + names[0] + ' 其余首=' + tail[0] + ' 末=' + tail[tail.length - 1])
  await page.locator('.wf-sorts button', { hasText: '信号' }).click()

  const foldBefore = await page.evaluate(() => document.querySelector('.wf-steps-fold').open)
  await page.locator('.wf-steps-fold summary').click()
  await page.waitForTimeout(150)
  const foldAfter = await page.evaluate(() => {
    const d = document.querySelector('.wf-steps-fold')
    return { open: d.open, steps: d.querySelectorAll('.wf-steps li').length }
  })
  chk('三步救急指引默认收起、可展开', !foldBefore && foldAfter.open && foldAfter.steps === 3,
      'beforeOpen=' + foldBefore + ' afterOpen=' + foldAfter.open + ' steps=' + foldAfter.steps)
  await page.screenshot({ path: path.join(DIR, '07_guide_open.png') })

  // --- 8. Win11 内核：主开关控制列表显隐 + 逐级披露（chevron 展开属性） ---
  const tglOn = await page.evaluate(() => document.querySelector('.wf-tgl').getAttribute('aria-checked'))
  await page.locator('.wf-tgl').click()
  await page.waitForTimeout(200)
  const hidden = await page.evaluate(() => ({
    aria: document.querySelector('.wf-tgl').getAttribute('aria-checked'),
    listVisible: getComputedStyle(document.querySelector('.wf-netlist')).display !== 'none',
    offState: !!document.querySelector('.wf-list-off'),
  }))
  chk('Wi-Fi 主开关默认开、可隐藏列表', tglOn === 'true' && hidden.aria === 'false' && !hidden.listVisible && hidden.offState,
      'before=' + tglOn + ' after=' + hidden.aria + ' listVisible=' + hidden.listVisible)
  await page.screenshot({ path: path.join(DIR, '08_toggle_off.png') })
  await page.locator('.wf-tgl').click()  // 恢复
  await page.waitForTimeout(400)

  const detailBefore = await page.locator('.wf-net-detail').count()
  await page.locator('.wf-net .wf-net-chev').first().click()
  await page.waitForTimeout(200)
  const detailAfter = await page.evaluate(() => ({
    count: document.querySelectorAll('.wf-net-detail').length,
    rows: document.querySelectorAll('.wf-net-detail .wf-detail-row').length,
    expanded: document.querySelector('.wf-net-chev').getAttribute('aria-expanded'),
  }))
  chk('chevron 逐级披露网络属性(默认收起/点开5行)',
      detailBefore === 0 && detailAfter.count === 1 && detailAfter.rows === 5 && detailAfter.expanded === 'true',
      'before=' + detailBefore + ' after=' + detailAfter.count + ' rows=' + detailAfter.rows)
  await page.screenshot({ path: path.join(DIR, '09_row_expanded.png') })

  // --- 9. 设备运维：连接自检 + 重启手机二次确认闸 ---
  chk('连接自检与重启按钮存在',
      await page.locator('.wf-diag-btn').count() === 1 && await page.locator('.wf-reboot-btn').count() === 1)

  // 9a. 连接自检：真发 diagnose（只读，不改状态），验证逐项结果渲染
  await page.locator('.wf-diag-btn').click()
  await page.waitForSelector('.wf-diag-summary', { timeout: 15000 })
  await page.waitForTimeout(400)
  const diag = await page.evaluate(() => ({
    title: document.querySelector('#wf-diag-title')?.textContent.trim(),
    rows: document.querySelectorAll('.wf-diag-row').length,
    hasSummary: !!document.querySelector('.wf-diag-summary'),
    detailHasSecret: /password=|PRIVATE KEY|-----BEGIN/.test(document.body.innerText),
  }))
  chk('连接自检弹出并渲染逐项结果', diag.title === '连接自检' && diag.rows >= 5 && diag.hasSummary,
      'rows=' + diag.rows)
  chk('自检不泄露私钥/口令', !diag.detailHasSecret)
  await page.screenshot({ path: path.join(DIR, '10_diagnose.png') })
  await page.locator('.wf-dlg-wide .wf-btn.ghost', { hasText: '关闭' }).click()
  await page.waitForTimeout(200)

  // 9b. 重启手机：点开对话框，验证未勾选时确认按钮禁用（双闸的前端闸）
  await page.locator('.wf-reboot-btn').click()
  await page.waitForSelector('#wf-reboot-title', { timeout: 5000 })
  const rebootGate = await page.evaluate(() => ({
    title: document.querySelector('#wf-reboot-title')?.textContent.trim(),
    confirmDisabled: document.querySelector('.wf-dlg:not(.wf-dlg-wide) .wf-btn.danger')?.disabled,
    hasCheckbox: !!document.querySelector('.wf-dlg-check input'),
    mentionUsb: document.querySelector('.wf-dlg-desc')?.textContent.includes('USB'),
  }))
  chk('重启对话框标题/USB提示/勾选框齐全',
      rebootGate.title === '重启手机？' && rebootGate.hasCheckbox && rebootGate.mentionUsb)
  chk('未勾选确认时「确认重启」禁用', rebootGate.confirmDisabled === true,
      'disabled=' + rebootGate.confirmDisabled)
  await page.screenshot({ path: path.join(DIR, '11_reboot_gate.png') })
  // 勾选后确认按钮应可用；但**不点确认**（避免真重启生产手机）
  await page.locator('.wf-dlg-check input').check()
  await page.waitForTimeout(150)
  chk('勾选后「确认重启」可用', await page.evaluate(() =>
      document.querySelector('.wf-dlg:not(.wf-dlg-wide) .wf-btn.danger')?.disabled === false))
  await page.locator('.wf-dlg:not(.wf-dlg-wide) .wf-btn.ghost', { hasText: '取消' }).click()
  await page.waitForTimeout(200)
  chk('取消后重启对话框关闭', await page.evaluate(() => !document.querySelector('#wf-reboot-title')))

  // 9c. API 层：reboot 未 armed 必须被后端闸拒绝（真发请求但 armed=false，绝不会重启）
  const rebootApi = await page.evaluate(async () => {
    const r = await fetch('/api/phone/wifi', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'reboot', armed: false }),
    })
    return r.json()
  })
  chk('后端拒绝未确认的重启请求', rebootApi.ok === false && rebootApi.blocked === true,
      JSON.stringify(rebootApi).slice(0, 120))
} catch (e) {
  failures.push('EXCEPTION: ' + e.message)
  console.log('EXCEPTION', e.message)
}

console.log('=== console errors ===', errors.length, errors.slice(0, 5))
console.log('=== FAIL ===', failures.length, failures)
await browser.close()
if (errors.length || failures.length) process.exit(1)
console.log('ALL PASS')
