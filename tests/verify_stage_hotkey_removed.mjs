// 项目中心「阶段左右翻页」键盘快捷键已移除 验收（机器判定）
// 需求：把项目中心用 ← / → 跳转前后阶段的键盘快捷键去掉（鼠标折角翻页按钮保留）。
// 验证点：
//  1) 源码不再注册 keydown 监听、不再引用 ArrowLeft/ArrowRight（静态回归护栏）
//  2) 分镜编排页按 ← / →，URL 保持不变（前阶段 planning、后阶段 production 都不会被触发）
//  3) 回归：鼠标点击右上折角按钮 .fold-next 仍能进入「生成生产」、左上 .fold-prev 返回「分镜编排」
//  4) 无 page error
import { launchChromium } from './launch_chromium_safe.mjs'
import { readFileSync } from 'fs'

const BASE = 'http://localhost:8099'
const PID = '064d418d-30a4-4f02-b611-f182edb2d6f1'
const SRC = 'D:/AI/manju_agent/src/components/ProjectBookShell.vue'
const EDITOR = BASE + '/projects/' + PID + '/editor'
const NEXT = BASE + '/projects/' + PID + '/production'
const PREV = BASE + '/projects/' + PID + '/planning'

const checks = []
const check = (ok, name, extra = '') => {
  checks.push({ ok, name, extra })
  console.log((ok ? 'PASS ' : 'FAIL ') + name + (extra ? ' | ' + extra : ''))
}

// ---- 1) 静态护栏：快捷键监听已从源码移除 ----
const src = readFileSync(SRC, 'utf8')
check(!/addEventListener\(\s*['"]keydown/.test(src), '源码不再注册 keydown 监听', '')
check(!/ArrowLeft|ArrowRight/.test(src), '源码不再引用 ArrowLeft/ArrowRight', '')
check(!/onMounted|onUnmounted/.test(src), '源码不再 import onMounted/onUnmounted', '')

// ---- 2) 行为验证 ----
const { browser, ctx } = await launchChromium({ label: 'stage_hotkey_removed' })
const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 900 })
const pageErrors = []
page.on('pageerror', e => pageErrors.push(String(e)))

await page.goto(EDITOR, { waitUntil: 'networkidle' })
await page.waitForSelector('.book-shell .fold-next', { timeout: 20000 })
await page.waitForTimeout(600)

const url = () => page.url()
check(url().endsWith('/editor'), '初始位于分镜编排页(/editor)', url())

// 让键盘事件落到 window（避免焦点在输入框内被吞）
const blur = () => page.evaluate(() => document.activeElement && document.activeElement.blur())

// 记录按 ← / → 前的状态，避免多按叠加导致连锁跳转
async function pressKeyAndAssert(key, name) {
  await blur()
  const before = url()
  await page.keyboard.press(key)
  await page.waitForTimeout(700)
  const after = url()
  check(after === before, name, `before=${before} after=${after}`)
}

await pressKeyAndAssert('ArrowRight', '按 → 不再跳转到下一阶段「生成生产」')
await pressKeyAndAssert('ArrowLeft', '按 ← 不再跳转到上一阶段「项目策划」')
await pressKeyAndAssert('ArrowUp', '按 ↑ 不触发阶段跳转（边界）')
await pressKeyAndAssert('ArrowDown', '按 ↓ 不触发阶段跳转（边界）')

// 回归：鼠标折角按钮仍然可用
await page.click('.book-shell .fold-next')
await page.waitForURL(NEXT, { timeout: 15000 })
check(url().endsWith('/production'), '鼠标点击右上折角按钮仍进入「生成生产」', url())

await page.waitForSelector('.book-shell .fold-prev', { timeout: 15000 })
await page.click('.book-shell .fold-prev')
await page.waitForURL(EDITOR, { timeout: 15000 })
check(url().endsWith('/editor'), '鼠标点击左上折角按钮仍返回「分镜编排」', url())

check(pageErrors.length === 0, '无 page error', pageErrors.slice(0, 3).join(' || '))

await browser.close()
const failed = checks.filter(c => !c.ok)
console.log('\n==== RESULT: ' + (checks.length - failed.length) + '/' + checks.length + ' passed ====')
console.log(failed.length ? '❌ STAGE_HOTKEY_REMOVE_FAILED' : '✅ STAGE_HOTKEY_REMOVE_OK')
process.exit(failed.length ? 1 : 0)
