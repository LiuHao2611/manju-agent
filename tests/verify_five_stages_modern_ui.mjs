// 五阶段页「通用现代简洁」UI 改造验收（机器判定）
// 验证点：
//  1) 未设置主题时默认回退「默认主题」t-default（不再默认 P5）
//  2) 五阶段页 premium-badge 徽章已移除
//  3) 主按钮为文生图同款蓝紫渐变（#8B7ED8→#6A82D8→#5A96E3），非旧粉紫
//  4) 卡片/三栏为 token 实色背景（var(--card)），非玻璃拟态 rgba 白
//  5) 浅色主题下卡片为白色实底（token 自适应），不崩坏
//  6) 主按钮圆角统一 14px（对齐文生图 .generate-btn）
import { launchChromium } from './launch_chromium_safe.mjs'
import { mkdirSync } from 'fs'

const BASE = 'http://localhost:8099'
const PID = '064d418d-30a4-4f02-b611-f182edb2d6f1'
const OUT = 'D:/AI/manju_agent/.tmp/verify/five_stages_modern'
mkdirSync(OUT, { recursive: true })

const checks = []
const check = (ok, name, extra = '') => {
  checks.push({ ok, name, extra })
  console.log((ok ? 'PASS ' : 'FAIL ') + name + (extra ? ' | ' + extra : ''))
}

const { browser, ctx } = await launchChromium({ label: 'five_stages_modern' })
// 每次页面加载前清除主题偏好，模拟「未设置主题」的新用户
await ctx.addInitScript(() => localStorage.removeItem('manju_theme'))
const page = await ctx.newPage()
await page.setViewportSize({ width: 1440, height: 900 })
const pageErrors = []
page.on('pageerror', e => pageErrors.push(String(e)))

const htmlCls = () => page.evaluate(() => document.documentElement.className)
const btnBg = (sel) => page.evaluate((s) => {
  const el = document.querySelector(s)
  if (!el) return ''
  const cs = getComputedStyle(el)
  return cs.backgroundImage || cs.backgroundColor || ''
}, sel)
const btnRadius = (sel) => page.evaluate((s) => {
  const el = document.querySelector(s)
  return el ? getComputedStyle(el).borderRadius : ''
}, sel)
const cardBg = (sel) => page.evaluate((s) => {
  const el = document.querySelector(s)
  return el ? getComputedStyle(el).backgroundColor : ''
}, sel)
const badgeCount = () => page.evaluate(() => document.querySelectorAll('.premium-badge').length)

// ---- 1) 项目中心列表页 ----
await page.goto(BASE + '/projects', { waitUntil: 'networkidle' })
await page.waitForTimeout(800)

const cls1 = await htmlCls()
check(cls1.includes('t-default') && !cls1.includes('t-p5'), '未设置主题时默认回退「默认主题」t-default', cls1)
check((await badgeCount()) === 0, '项目中心徽章已移除', `premium-badge=${await badgeCount()}`)

const btnBgList = await btnBg('.btn-primary')
check(/linear-gradient/.test(btnBgList) && /139,\s*126,\s*216/.test(btnBgList), '新建项目按钮为文生图同款蓝紫渐变', btnBgList)
check(!/255,\s*77,\s*141/.test(btnBgList), '按钮非旧粉紫渐变(#ff4d8d)', btnBgList)

const cardBgList = await cardBg('.pl-card')
check(cardBgList === 'rgb(26, 29, 37)', '项目卡片为 token 实色背景(var(--card))', cardBgList)
await page.screenshot({ path: OUT + '/1_projects_dark.png' })

// 圆角统一验证（对齐文生图 .generate-btn 14px）
const radiusNew = await btnRadius('.btn-primary')
check(radiusNew === '14px', '新建项目按钮圆角 14px(对齐文生图)', radiusNew)

// 打开创建弹窗，验证弹窗主按钮圆角
await page.click('.btn-primary')
await page.waitForTimeout(600)
const radiusDialog = await btnRadius('.create-dialog .el-button--primary')
check(radiusDialog === '14px', '弹窗主按钮(立即创建)圆角 14px', radiusDialog)
await page.screenshot({ path: OUT + '/4_create_dialog.png' })
await page.keyboard.press('Escape')
await page.waitForTimeout(400)

// ---- 2) 分镜编辑器页（P3 核心页）----
await page.goto(BASE + '/projects/' + PID + '/editor', { waitUntil: 'networkidle' })
await page.waitForTimeout(1200)

check((await badgeCount()) === 0, '分镜编辑器徽章已移除', `premium-badge=${await badgeCount()}`)

const btnBgEdit = await btnBg('.btn-premium')
check(/linear-gradient/.test(btnBgEdit) && /139,\s*126,\s*216/.test(btnBgEdit), '编辑器主按钮(合成全集)为文生图同款蓝紫渐变', btnBgEdit)
const radiusEdit = await btnRadius('.btn-premium')
check(radiusEdit === '14px', '编辑器主按钮(合成全集)圆角 14px', radiusEdit)

const colLeftBg = await cardBg('.frag-body .col-left')
check(colLeftBg === 'rgb(26, 29, 37)', '三栏卡片为 token 实色背景(非玻璃 rgba 白)', colLeftBg)
await page.screenshot({ path: OUT + '/2_editor_dark.png' })

// ---- 2.5) 资产页按钮统一（--grad 已改蓝紫 + 主按钮 14px / 小按钮 10px）----
await page.goto(BASE + '/projects/' + PID + '/assets', { waitUntil: 'networkidle' })
await page.waitForTimeout(1000)

const upBg = await btnBg('.upload-inline')
check(/linear-gradient/.test(upBg) && /139,\s*126,\s*216/.test(upBg), '资产页上传按钮为蓝紫渐变(--grad 已统一)', upBg)
check(!/255,\s*77,\s*141/.test(upBg), '资产页上传按钮非旧粉紫', upBg)
const upRadius = await btnRadius('.upload-inline')
check(upRadius === '14px', '资产页上传按钮圆角 14px', upRadius)

const importRadius = await btnRadius('.import-btn')
check(importRadius === '10px', '资产页次按钮(从全集导入)圆角 10px', importRadius)
await page.screenshot({ path: OUT + '/5_assets_buttons.png' })

// ---- 3) 浅色主题自适应（回到编辑器页验证三栏 token）----
await page.goto(BASE + '/projects/' + PID + '/editor', { waitUntil: 'networkidle' })
await page.waitForTimeout(800)
await page.evaluate(() => {
  localStorage.setItem('manju_theme', 'default')
  localStorage.setItem('wn_settings', JSON.stringify({ theme: 'light' }))
})
await page.reload({ waitUntil: 'networkidle' })
await page.waitForTimeout(800)
const clsLight = await htmlCls()
check(clsLight.includes('light') && clsLight.includes('t-default'), '浅色+默认主题生效', clsLight)
const colLeftLight = await cardBg('.frag-body .col-left')
check(colLeftLight === 'rgb(255, 255, 255)', '浅色主题三栏为白色实底(token 自适应)', colLeftLight)
await page.screenshot({ path: OUT + '/3_editor_light.png' })

// ---- 4) 无 page error ----
check(pageErrors.length === 0, '无 page error', pageErrors.slice(0, 3).join(' || '))

await browser.close()
const failed = checks.filter(c => !c.ok)
console.log('\n==== RESULT: ' + (checks.length - failed.length) + '/' + checks.length + ' passed ====')
process.exit(failed.length ? 1 : 0)
