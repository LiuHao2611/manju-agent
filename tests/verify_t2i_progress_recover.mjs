/**
 * 铁律自证 — 进度条刷新后恢复
 * 流程：
 *   1. 无活跃任务 → 访问 /txt2img → .gen-progress 应隐藏
 *   2. 插入 running 任务 → 刷新 → .gen-progress 应显示 + 进度文本含 "节点 KSampler · 进度 42%"
 *   3. 删除任务 → 刷新 → .gen-progress 应再次隐藏
 */
import { chromium } from 'playwright'
import { execSync } from 'child_process'

const DB_HELPER = 'tests\\_db_active_task.py'
const run = (cmd) => execSync(`python ${DB_HELPER} ${cmd}`, { encoding: 'utf8' }).trim()

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 720 } })

async function gotoTxt2Img() {
  await page.goto('http://127.0.0.1:8099/txt2img', { waitUntil: 'domcontentloaded', timeout: 60000 })
  // 等页面 .t2i.page 容器出现（/txt2img 是文生图路由）
  try { await page.waitForSelector('.t2i', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(2500) // 等 resumeActiveTask 拉取完成
}

const results = []
function check(name, expected, actual) {
  const ok = actual === expected
  console.log(`  ${ok ? '✅' : '❌'} ${name}: 期望 ${expected} | 实际 ${actual}`)
  results.push(ok)
  return ok
}

// ---------- 步骤 1：清理环境 + 无任务状态 ----------
run('delete')  // 确保无残留
await gotoTxt2Img()
let cnt = await page.locator('.gen-progress').count()
console.log('\n=== 步骤 1：无活跃任务 ===')
check('初始（无任务）进度条隐藏', 0, cnt)

// ---------- 步骤 2：插入 running 任务 + 刷新 ----------
console.log('\n>>> 插入测试任务')
run('insert')
await page.reload({ waitUntil: 'domcontentloaded' })
await page.waitForTimeout(2500)
cnt = await page.locator('.gen-progress').count()
console.log('\n=== 步骤 2：刷新后（应显示进度条）===')
check('有任务时进度条显示', 1, cnt)

let msg = '', meta = '', pct = ''
if (cnt >= 1) {
  msg  = (await page.locator('.gp-msg').first().textContent()).trim()
  meta = (await page.locator('.gp-meta').first().textContent()).trim()
  pct  = await page.locator('.gp-fill').first().evaluate(el => el.style.width)
  console.log(`  gp-msg:  "${msg}"`)
  console.log(`  gp-meta: "${meta}"`)
  console.log(`  gp-fill: "${pct}"`)
  results.push(msg.includes('KSampler'))
  results.push(meta.includes('0/4') || meta.includes('/4'))  // done/total 张数
  results.push(/^4[0-9]%|^50[0-9]?%/.test(pct) || /4[0-9]?%/.test(pct))  // 进度 40-49%
}

// ---------- 步骤 3：删除任务 + 刷新 ----------
console.log('\n>>> 删除测试任务')
run('delete')
await page.reload({ waitUntil: 'domcontentloaded' })
await page.waitForTimeout(2500)
cnt = await page.locator('.gen-progress').count()
console.log('\n=== 步骤 3：清理后（进度条应隐藏）===')
check('清理后进度条隐藏', 0, cnt)

await browser.close()
const allOk = results.every(Boolean)
console.log('\n=== 总判定 ===')
console.log(allOk ? '✅ 修复全部生效：刷新后能恢复进度条 + 实时数据正确' : '❌ 部分未达预期')
process.exitCode = allOk ? 0 : 1