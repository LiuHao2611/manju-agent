/**
 * 验收：文生图/图生图 提示词输入框优化（PromptTextarea 组件）
 * 机器判定：每个检查用 assert，失败 process.exit(1)
 * 覆盖：auto-grow 自动高度 / 语法高亮 overlay / 自动补全下拉 / 词数·字数·token 计数 / 选中加权重
 * 运行：node tests/verify_prompt_textarea.mjs  （需 8099 前端 + 后端已启动）
 */
import { chromium } from 'playwright'
import assert from 'assert'

const BASE = 'http://127.0.0.1:8099'
let passed = 0
function ok(name) { passed++; console.log('  ✓', name) }

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } })
page.on('pageerror', (e) => { console.error('PAGE ERROR:', e.message); })

// ============ 1. 文生图（本地默认）正提示词框 ============
await page.goto(BASE + '/txt2img', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('.pt-area', { timeout: 20000 })
await page.waitForTimeout(800)

// --- auto-grow ---
const h0 = await page.$eval('.pt-area', (el) => el.getBoundingClientRect().height)
const longPrompt = Array.from({ length: 18 }, (_, i) => `tag_${i} detailed, vibrant`).join(', ')
await page.$eval('.pt-area', (el, v) => {
  el.value = ''
  el.focus()
  // 触发 input 事件让 Vue 接管 v-model + autoGrow
  el.value = v
  el.dispatchEvent(new Event('input', { bubbles: true }))
}, longPrompt)
await page.waitForTimeout(300)
const h1 = await page.$eval('.pt-area', (el) => el.getBoundingClientRect().height)
assert.ok(h1 > h0 + 30, `auto-grow 失败：初始高 ${h0.toFixed(0)}，长文本后 ${h1.toFixed(0)}（应明显增高）`)
ok(`auto-grow 自动高度（${h0.toFixed(0)}px → ${h1.toFixed(0)}px）`)

// --- 语法高亮 overlay ---
await page.$eval('.pt-area', (el) => {
  el.value = 'masterpiece, (best quality:1.2), blue hair'
  el.dispatchEvent(new Event('input', { bubbles: true }))
})
await page.waitForTimeout(200)
const mirrorHtml = await page.$eval('.pt-mirror', (el) => el.innerHTML)
assert.ok(mirrorHtml.includes('tk-quality'), '语法高亮缺失：未给 masterpiece 上 quality 色')
assert.ok(mirrorHtml.includes('tk-wrap'), '语法高亮缺失：权重括号 () 未高亮')
assert.ok(mirrorHtml.includes('tk-sep'), '语法高亮缺失：逗号分隔符未上色')
ok('语法高亮（逗号 token 分类着色 + 权重括号高亮）')

// --- 计数 ---
const countText = await page.$eval('.pt-count', (el) => el.textContent)
assert.ok(/词/.test(countText) && /字/.test(countText) && /token/.test(countText), `计数栏缺失：${countText}`)
ok(`计数栏显示（${countText.replace(/\s+/g, ' ').trim()}）`)

// --- 自动补全下拉 ---
await page.$eval('.pt-area', (el) => {
  el.value = ''
  el.focus()
  el.dispatchEvent(new Event('input', { bubbles: true }))
})
await page.type('.pt-area', 'mast', { delay: 20 })
await page.waitForSelector('.pt-suggest', { timeout: 5000 })
const sgText = await page.$eval('.pt-suggest', (el) => el.textContent)
assert.ok(/masterpiece/i.test(sgText), `自动补全缺失 masterpiece：${sgText}`)
// 选中第一项
await page.click('.pt-suggest .pt-sg')
await page.waitForTimeout(200)
const afterPick = await page.$eval('.pt-area', (el) => el.value)
assert.ok(/^masterpiece/.test(afterPick.trim()), `补全插入失败：值为「${afterPick}」`)
ok(`自动补全下拉（输入 mast → 选中 masterpiece）`)

// --- 选中文字加权重 ---
await page.$eval('.pt-area', (el) => {
  el.value = 'blue hair'
  el.focus()
  el.select()
  el.dispatchEvent(new Event('input', { bubbles: true }))
})
await page.waitForTimeout(100)
await page.click('.pt-tool') // 第一个工具按钮 = 加权重
await page.waitForTimeout(200)
const afterWeight = await page.$eval('.pt-area', (el) => el.value)
assert.ok(afterWeight.includes('(blue hair:1.1)'), `加权重失败：值为「${afterWeight}」`)
ok('选中文字一键加权重 (blue hair) → (blue hair:1.1)')

// ============ 2. 图生图面板也存在优化框 ============
await page.goto(BASE + '/img2img', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('.pt-area', { timeout: 20000 })
const i2iCount = await page.$$eval('.pt-area', (els) => els.length)
assert.ok(i2iCount >= 1, `图生图面板未出现 PromptTextarea（找到 ${i2iCount} 个）`)
ok(`图生图面板 PromptTextarea 渲染（${i2iCount} 个框）`)

await browser.close()
console.log(`\nALL PASSED (${passed} checks)`)
process.exit(0)
