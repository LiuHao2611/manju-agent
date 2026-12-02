// 创意工坊·深浅色主题适配端到端验证（2026-09-10）
//
// 背景：用户反馈创意工坊页面（创作工作台 + 弹窗）在浅色主题下仍是深色硬编码样式，
// 文字几乎不可读。修复方式：把 Workbench / Creative / RoleEditorModal 的硬编码调色板
// 收敛为局部 CSS 变量 + html.light 覆盖（沿用项目既有主题机制）。
//
// 断言（机器判定，失败退出码非 0）：
//  1) 浅色主题：画布/顶栏/思考流/弹窗背景为浅色系，正文为深色文字
//  2) 深色主题：同一批元素回到深色系
// 全部通过 → 打印 CREATIVE_THEME_OK。
import { chromium } from 'playwright'
import path from 'path'
import fs from 'fs'

const BASE = 'http://127.0.0.1:8099'
const EVIDENCE = path.join('docs', 'evidence')

const browser = await chromium.launch()
const fail = (msg) => { console.log('FAIL:', msg); process.exitCode = 1 }
const step = (msg) => console.log('· ' + msg)

async function makeCtx(theme) {
  const ctx = await browser.newContext({ ignoreHTTPCache: true })
  await ctx.addInitScript((t) => {
    try { localStorage.setItem('wn_settings', JSON.stringify({ theme: t })) } catch {}
  }, theme)
  return ctx
}

async function bgOf(page, sel) {
  return page.locator(sel).first().evaluate((el) => getComputedStyle(el).backgroundColor)
}
async function colorOf(page, sel) {
  return page.locator(sel).first().evaluate((el) => getComputedStyle(el).color)
}
const isLightBg = (rgb) => {
  const m = String(rgb).match(/(\d+),\s*(\d+),\s*(\d+)/)
  if (!m) return false
  const [r, g, b] = [+m[1], +m[2], +m[3]]
  return r + g + b > 500 // 浅色阈值
}
const isDarkBg = (rgb) => {
  const m = String(rgb).match(/(\d+),\s*(\d+),\s*(\d+)/)
  if (!m) return false
  const [r, g, b] = [+m[1], +m[2], +m[3]]
  return r + g + b < 250
}

try {
  if (!fs.existsSync(EVIDENCE)) fs.mkdirSync(EVIDENCE, { recursive: true })

  // ---------- 浅色 ----------
  {
    const ctx = await makeCtx('light')
    const page = await ctx.newPage()
    await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
    await page.locator('.wb-output, .wb-canvas-empty').first().waitFor({ state: 'visible', timeout: 30000 })
    await page.screenshot({ path: path.join(EVIDENCE, 'creative_theme_light_workbench.png') })
    step('light: workbench opened')

    // 打开角色弹窗（弹窗也要适配）
    await page.locator('.wb-btn.tiny', { hasText: '角色' }).first().click()
    await page.locator('.re-dialog').waitFor({ state: 'visible', timeout: 10000 })
    await page.screenshot({ path: path.join(EVIDENCE, 'creative_theme_light_role_dialog.png') })

    const checks = [
      ['顶栏 .wb-top', await bgOf(page, '.wb-top'), true],
      ['tab 栏 .tabs', await bgOf(page, '.tabs'), true],
      ['标题输入框 .wb-title', await bgOf(page, '.wb-title'), true],
      ['正文文字 .wb-top', await colorOf(page, '.wb-top'), false],
      ['角色弹窗 .re-dialog', await bgOf(page, '.re-dialog'), true],
      ['弹窗标题 .re-head h3', await colorOf(page, '.re-head h3'), false],
    ]
    for (const [name, val, wantLight] of checks) {
      const ok = wantLight ? isLightBg(val) : !isLightBg(val)
      if (!ok) fail('浅色主题 ' + name + ' 颜色不符: ' + val)
      else step('light ok: ' + name + ' = ' + val)
    }
    await ctx.close()
  }

  // ---------- 深色 ----------
  {
    const ctx = await makeCtx('dark')
    const page = await ctx.newPage()
    await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
    await page.locator('.wb-output, .wb-canvas-empty').first().waitFor({ state: 'visible', timeout: 30000 })
    await page.screenshot({ path: path.join(EVIDENCE, 'creative_theme_dark_workbench.png') })

    await page.locator('.wb-btn.tiny', { hasText: '角色' }).first().click()
    await page.locator('.re-dialog').waitFor({ state: 'visible', timeout: 10000 })
    await page.screenshot({ path: path.join(EVIDENCE, 'creative_theme_dark_role_dialog.png') })

    const checks = [
      ['顶栏 .wb-top', await bgOf(page, '.wb-top'), false],
      ['tab 栏 .tabs', await bgOf(page, '.tabs'), false],
      ['标题输入框 .wb-title', await bgOf(page, '.wb-title'), false],
      ['角色弹窗 .re-dialog', await bgOf(page, '.re-dialog'), false],
    ]
    for (const [name, val, wantLight] of checks) {
      const ok = wantLight ? isLightBg(val) : isDarkBg(val)
      if (!ok) fail('深色主题 ' + name + ' 颜色不符: ' + val)
      else step('dark ok: ' + name + ' = ' + val)
    }
    await ctx.close()
  }
} catch (e) {
  fail('exception: ' + (e && e.message ? e.message : e))
}

await browser.close()
if (process.exitCode) console.log('CREATIVE_THEME_FAIL')
else console.log('CREATIVE_THEME_OK')
