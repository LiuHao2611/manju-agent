import { chromium } from 'playwright'
const b = await chromium.launch()
const p = await b.newPage()
const e = []
p.on('console', (m) => { if (m.type() === 'error') e.push(m.text()) })
p.on('pageerror', (x) => e.push(String(x)))
await p.goto('http://127.0.0.1:8099/qq-bridge', { waitUntil: 'networkidle' })
await p.waitForTimeout(800)
console.log('allButtons=', JSON.stringify(await p.locator('button').allInnerTexts().catch(() => [])))
const taskTab = p.locator('button', { hasText: '任务' })
console.log('taskTab count=', await taskTab.count())
if (await taskTab.count()) { await taskTab.first().click(); await p.waitForTimeout(600) }
console.log('.qq-tc=', await p.locator('.qq-tc').count())
console.log('.tc-tabs=', await p.locator('.tc-tabs').count())
console.log('tabs=', JSON.stringify(await p.locator('.tc-tabs button').allInnerTexts().catch(() => [])))
console.log('.tc-plan-sec=', await p.locator('.tc-plan-sec').count())
console.log('errs=', JSON.stringify(e.slice(0, 6)))
await b.close()
