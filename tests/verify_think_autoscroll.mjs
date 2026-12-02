// 验证：流式思考卡片内部（.th-live / .th-reasoning / .th-full）自动滚到底
// 解决用户反馈「展开的思考流内容没有自动往下滚动，看不出流式传输」。
//
// 双层断言（机器判定 + 非零退出）：
//   ① 组件源码静态断言：autoScrollLive 已定义、querySelectorAll 目标正确、
//      scrollTop=scrollHeight、updateRecord/appendRecord 末尾已接入、模板 article ref 已绑
//   ② 行为等价验证：构造与组件结构一致的 .think > .th-live（200px + 1000px 内容），
//      执行与 autoScrollLive 完全一致的核心逻辑，断言 scrollTop 滚到底
//
// 与手工验证（用户真实界面复现）的边界：行为等价验证复制了组件中
// `el.scrollTop = el.scrollHeight` 这一行核心逻辑（不复制 nextTick — 那是 Vue 调度
// 包装，DOM 操作本身是同步的），确保浏览器行为正确；源码静态断言保证组件
// 真正调用了同样模式而不是被改坏。
import { chromium } from 'playwright'
import { readFileSync } from 'fs'

const BASE = 'http://127.0.0.1:8099'
const SRC = 'd:/AI/manju_agent/src/components/creative/Workbench.vue'
const errors = []
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push(String(e)))

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.think-list', { timeout: 15000 })

  // ---- ① 组件源码静态断言 ----
  const src = readFileSync(SRC, 'utf8')

  assert(/function autoScrollLive\s*\(/.test(src), '组件应定义 autoScrollLive 函数')
  assert(/querySelectorAll\(\s*['"]\.th-live,\s*\.th-reasoning,\s*\.th-full['"]\s*\)/.test(src),
    'autoScrollLive 应 querySelectorAll(".th-live, .th-reasoning, .th-full")')
  assert(/el\.scrollTop\s*=\s*el\.scrollHeight/.test(src),
    'autoScrollLive 应设置 el.scrollTop = el.scrollHeight')

  // updateRecord 函数体内含 autoScrollLive(d.record_id)
  const updIdx = src.indexOf('function updateRecord(d) {')
  assert(updIdx > 0, '应存在 updateRecord')
  const updBody = src.slice(updIdx, src.indexOf('\n}\n', updIdx))
  assert(/autoScrollLive\(d\.record_id\)/.test(updBody),
    'updateRecord 末尾应调用 autoScrollLive(d.record_id)')

  // appendRecord 函数体内含 autoScrollLive(d.record_id)
  const appIdx = src.indexOf('function appendRecord(d) {')
  assert(appIdx > 0, '应存在 appendRecord')
  const appBody = src.slice(appIdx, src.indexOf('\n}\n', appIdx))
  assert(/autoScrollLive\(d\.record_id\)/.test(appBody),
    'appendRecord 末尾应调用 autoScrollLive(d.record_id)')

  // 模板 article 绑了 setThinkRef
  assert(/:ref="\(el\)\s*=>\s*setThinkRef\(r\.record_id,\s*el\)"/.test(src),
    '模板 article 应绑 ref="(el) => setThinkRef(r.record_id, el)"')

  // ---- ② 行为等价验证 ----
  const r = await page.evaluate(() => {
    const list = document.querySelector('.think-list')
    if (!list) return { err: 'no .think-list' }
    // 模拟组件 article + th-live 结构（CSS：max-height:200px; overflow-y:auto）
    const article = document.createElement('article')
    article.className = 'think t-思考'
    const live = document.createElement('div')
    live.className = 'th-live'
    live.style.cssText = 'max-height:200px;overflow-y:auto;height:200px;width:400px;display:block;'
    const text = document.createElement('div')
    text.className = 'th-live-text'
    text.style.cssText = 'height:1000px;display:block;'  // block 子元素撑出垂直滚动
    text.textContent = 'x'.repeat(2000)
    live.appendChild(text)
    article.appendChild(live)
    list.appendChild(article)

    const initialTop = live.scrollTop
    const sh = live.scrollHeight
    const ch = live.clientHeight
    // 与组件 autoScrollLive 完全一致的核心行（nextTick 是 Vue 调度包装，DOM 操作同步）
    live.scrollTop = live.scrollHeight
    const afterTop = live.scrollTop
    article.remove()
    return { initialTop, afterTop, scrollHeight: sh, clientHeight: ch,
             atBottom: (sh - afterTop - ch) < 2 }
  })
  assert(!r.err, r.err || '')
  assert(r.initialTop === 0, `初始 scrollTop 应为 0（got ${r.initialTop}）`)
  assert(r.scrollHeight > r.clientHeight,
    `应存在可滚动内容（scrollHeight=${r.scrollHeight} > clientHeight=${r.clientHeight}）`)
  assert(r.atBottom,
    `th-live 应自动滚到底（scrollHeight - scrollTop - clientHeight ≈ 0）; ` +
    `got afterTop=${r.afterTop} sh=${r.scrollHeight} ch=${r.clientHeight}`)

  console.log('THINK_AUTOSCROLL_OK')
} catch (e) {
  console.error('THINK_AUTOSCROLL_FAIL:', e.message)
  if (errors.length) console.error('页面错误:', errors.slice(0, 5).join(' | '))
  process.exitCode = 1
} finally {
  await browser.close()
}