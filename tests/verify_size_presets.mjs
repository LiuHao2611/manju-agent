// 验证：文生图/图生图右侧尺寸参数——紧凑快速预设 + 分辨率计算器 + 自定义收藏（2026-09-07）
// 判定方式：工具函数纯逻辑断言（node 直 import）+ Playwright 真实 UI 断言，任何失败 exit 1。
import { chromium } from 'playwright'
import {
  ALIGN_STEPS, ALIGN_STEP_TIPS, SIZE_PRESET_GROUPS, SIZE_PRESETS,
  computeSize, divDetail, warnText, alignLabel, snapTo, ratioLabel, calcResolution,
} from '../src/modules/shared/composables/useSizePresets.js'

const BASE = 'http://127.0.0.1:8099'
let passed = 0
function assert(cond, msg) {
  if (!cond) throw new Error('ASSERT FAIL: ' + msg)
  passed++
  console.log('  ok:', msg)
}

// ============ 1. 纯逻辑断言 ============
console.log('[1] 工具函数纯逻辑')
{
  assert(JSON.stringify(ALIGN_STEPS) === '[8,16,32,64,128]', '对齐档位 5 档：8/16/32/64/128')
  for (const s of ALIGN_STEPS) assert(!!ALIGN_STEP_TIPS[s], `档位 ${s} 有说明文案`)
}
{
  // 1280×720：8/16 对齐，32/64/128 不对齐
  assert(divDetail(1280, 720, 8).ok === true, '1280×720 满足 8 对齐')
  assert(divDetail(1280, 720, 16).ok === true, '1280×720 满足 16 对齐')
  assert(divDetail(1280, 720, 32).ok === false, '1280×720 不满足 32 对齐（720%32=16）')
  assert(divDetail(1280, 720, 64).ok === false, '1280×720 不满足 64 对齐')
  assert(alignLabel(1280, 720) === '8·16', 'alignLabel(1280,720)="8·16"')
  assert(warnText(1280, 720, 64) === '720 非64倍数', 'warnText 按 64 档指出高不对齐')
  assert(warnText(1280, 720, 128) === '720 非128倍数', 'warnText 按 128 档同样指出高不对齐')
}
{
  assert(alignLabel(1183, 887) === '无', 'Flux 官方档 1183×887 各档位均不对齐（如实标注，证明 64 非唯一标准）')
  assert(divDetail(1024, 1024, 128).ok === true, '1024×1024 满足最严 128 档')
  assert(alignLabel(1024, 1024) === '8·16·32·64·128', 'alignLabel(1024,1024) 五档全满足')
  assert(divDetail(1536, 896, 64).ok === true, '1536×896 满足 64 对齐')
}
{
  // 分辨率计算器核心逻辑
  const r = calcResolution({ base: 576, mode: 'short', ratio: '16:9', step: 64 })
  assert(r.landscape.w === 1024 && r.landscape.h === 576, '计算器 576+16:9 横屏 = 1024×576')
  assert(r.portrait.w === 576 && r.portrait.h === 1024, '计算器 576+16:9 竖屏 = 576×1024')
  const r2 = calcResolution({ base: 1024, mode: 'long', ratio: '16:9', step: 64 })
  assert(r2.landscape.w === 1024 && r2.landscape.h === 576, '计算器 1024长边+16:9 横屏 = 1024×576')
}
{
  assert(snapTo(720, 64) === 704, 'snapTo(720,64)=704')
  assert(snapTo(730, 8) === 728, 'snapTo(730,8)=728（按 8 档对齐）')
  assert(snapTo(730, 128) === 768, 'snapTo(730,128)=768（按 128 档对齐）')
  assert(snapTo(0, 64) === 64, 'snapTo(0) 兜底 64')
}
{
  assert(SIZE_PRESET_GROUPS.length >= 7, `预设分组 ${SIZE_PRESET_GROUPS.length} 组（≥7）`)
  const keys = SIZE_PRESET_GROUPS.map(g => g.key)
  assert(new Set(keys).size === keys.length, '分组 key 无重复')
  for (const g of SIZE_PRESET_GROUPS) {
    assert(g.presets.length > 0 && g.label && g.tip, `分组「${g.label}」字段完整（${g.presets.length} 档）`)
    for (const p of g.presets) assert(p.w > 0 && p.h > 0 && p.ratio, `  ${g.label}/${p.label} 字段完整`)
  }
  assert(SIZE_PRESET_GROUPS[0].key === 'fav', '第一组为「常用」')
  assert(SIZE_PRESETS === SIZE_PRESET_GROUPS[0].presets, 'SIZE_PRESETS 指向常用组（向后兼容）')
  const total = SIZE_PRESET_GROUPS.reduce((n, g) => n + g.presets.length, 0)
  assert(total >= 30, `预设总档位 ${total} 档（≥30）`)
}
{
  const s = computeSize('1280x720', '16:9')
  assert(s.w === 1280 && s.h === 720, 'computeSize("1280x720") 直填优先')
  assert(ratioLabel(1280, 720) === '16:9', 'ratioLabel(1280,720)=16:9')
}

// ============ 2. UI 断言（文生图本地页） ============
console.log('[2] 文生图页 UI')
const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true })
const page = await ctx.newPage()
page.on('pageerror', (e) => { throw new Error('PAGE ERROR: ' + e.message) })

await page.goto(BASE + '/txt2img', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('.szp', { timeout: 15000 })

// 2.1 对齐档位
const stepChips = await page.locator('.szp-steps .step-chip').count()
assert(stepChips === 5, `对齐档位 chips ${stepChips} === 5`)
const activeStep = await page.textContent('.szp-steps .step-chip.active')
assert(activeStep.trim() === '64', `默认档位 64（当前「${activeStep.trim()}」）`)

// 2.2 快速预设行（默认显示收藏）
const quickChips = await page.locator('.szp-qchips .size-chip').count()
assert(quickChips >= 4, `快速预设 chips ${quickChips} >= 4`)

// 2.3 "全部"弹窗内分组折叠
await page.click('.szp-actions .szp-btn[title="全部预设"]')
await page.waitForSelector('.spm-panel-all .szp-all', { timeout: 5000 })
const groupCount = await page.locator('.spm-panel-all .szp-all .szp-group').count()
assert(groupCount === SIZE_PRESET_GROUPS.length, `全部弹窗分组数 ${groupCount} === ${SIZE_PRESET_GROUPS.length}`)
// 默认全部弹窗内未展开
const visibleChipRows = await page.locator('.spm-panel-all .szp-all .szp-chips:visible').count()
assert(visibleChipRows === 0, `全部弹窗默认全部折叠（可见 ${visibleChipRows}）`)
// 展开 SDXL
await page.click('.spm-panel-all .szp-all .szp-group:has-text("SDXL 官方桶") .szp-ghead')
await page.waitForTimeout(300)
const sdxlExpect = SIZE_PRESET_GROUPS.find(g => g.key === 'sdxl').presets.length
const sdxlChips = await page.locator('.spm-panel-all .szp-all .szp-group:has-text("SDXL 官方桶") .size-chip').count()
assert(sdxlChips === sdxlExpect, `SDXL 组 chips ${sdxlChips} === ${sdxlExpect}`)
await page.keyboard.press('Escape')
await page.waitForTimeout(300)

// 2.4 档位切换 → 徽标与 ✓ 标记联动（用快速预设 1344×768：64/16 倍数，非 128 倍数）
await page.click('.szp-qchips .size-chip:has-text("1344×768")')
await page.waitForTimeout(300)
let badge = await page.textContent('.size-hint .size-badge')
assert(badge.includes('✓') && badge.includes('64'), `64 档下 1344×768 徽标「${badge.trim()}」`)
let d64 = await page.locator('.szp-qchips .size-chip:has-text("1344×768") .d64').count()
assert(d64 === 1, '64 档下 1344×768 带 ✓ 标记')

await page.click('.szp-steps .step-chip:has-text("16")')
await page.waitForTimeout(300)
d64 = await page.locator('.szp-qchips .size-chip:has-text("1344×768") .d64').count()
assert(d64 === 1, '16 档下 1344×768 仍带 ✓ 标记')

await page.click('.szp-steps .step-chip:has-text("128")')
await page.waitForTimeout(300)
badge = await page.textContent('.size-hint .size-badge')
assert(badge.includes('非128'), `128 档下 1344×768 徽标「${badge.trim()}」`)
d64 = await page.locator('.szp-qchips .size-chip:has-text("1344×768") .d64').count()
assert(d64 === 0, '128 档下 1344×768 无 ✓ 标记')

await page.click('.szp-steps .step-chip:has-text("64")')
await page.waitForTimeout(200)
await page.click('.szp-qchips .size-chip:has-text("1536×896")')
await page.waitForTimeout(300)
const tagAfter = (await page.textContent('.size-hint .size-tag')).trim()
assert(tagAfter === '1536×896', `点击快速预设后当前尺寸「${tagAfter}」`)
const persisted = await page.evaluate(() => JSON.parse(localStorage.getItem('wn_t2i_state') || '{}'))
assert(persisted.resolution === '1536x896', `持久化 resolution = "${persisted.resolution}"`)
const stepPersisted = await page.evaluate(() => JSON.parse(localStorage.getItem('wn_size_align_step') || '{}').step)
assert(Number(stepPersisted) === 64, `对齐档位持久化 wn_size_align_step.step = ${stepPersisted}`)

// 2.5 分辨率计算器弹窗
await page.click('.szp-actions .szp-btn[title="分辨率计算器"]')
await page.waitForSelector('.rc-body', { timeout: 5000 })
await page.fill('.rc-body .el-input-number input', '576')
await page.click('.rc-ratios .rc-ratio:has-text("16:9")')
await page.click('.rc-steps .rc-step:has-text("64")')
await page.waitForTimeout(200)
const calcLandscape = await page.textContent('.rc-results .rc-card:first-child .rc-size')
assert(calcLandscape.includes('1024') && calcLandscape.includes('576'), `计算器结果「${calcLandscape.trim()}」`)
await page.click('.rc-results .rc-card:first-child .btn.sm:not(.ghost)') // 应用横屏
await page.waitForTimeout(300)
const tagCalc = (await page.textContent('.size-hint .size-tag')).trim()
assert(tagCalc === '1024×576', `计算器应用后当前尺寸「${tagCalc}」`)

// 2.5b 自定义尺寸收藏（1080×1920 应能出现在快速预设行）
await page.click('.szp-actions .szp-btn[title="分辨率计算器"]')
await page.waitForSelector('.rc-body', { timeout: 5000 })
await page.fill('.rc-body .el-input-number input', '1080')
await page.click('.rc-ratios .rc-ratio:has-text("9:16")')
await page.click('.rc-steps .rc-step:has-text("64")')
await page.waitForTimeout(200)
const calcPortrait = await page.textContent('.rc-results .rc-card:last-child .rc-size')
assert(calcPortrait.includes('1080') && calcPortrait.includes('1920'), `计算器竖屏结果「${calcPortrait.trim()}」`)
// 收藏竖屏（该尺寸不在预定义分组中，用于验证自定义收藏也能显示）
await page.click('.rc-results .rc-card:last-child .rc-actions button:last-child')
await page.waitForTimeout(200)
await page.keyboard.press('Escape')
await page.waitForTimeout(300)
const customChip = await page.locator('.szp-qchips .size-chip:has-text("1080×1920")').count()
assert(customChip === 1, '自定义尺寸 1080×1920 出现在快速预设行')

// 2.6 自定义快速预设管理弹窗
await page.click('.szp-actions .szp-btn[title="自定义快速预设"]')
await page.waitForSelector('.pm-body', { timeout: 5000 })
const favCountBefore = await page.locator('.pm-fav-chip').count()
assert(favCountBefore >= 4, `管理弹窗默认收藏 ${favCountBefore} >= 4`)
// 取消第一个收藏
const firstFav = await page.textContent('.pm-fav-chip:first-child')
await page.click('.pm-fav-chip:first-child .pm-del')
await page.waitForTimeout(200)
const favCountAfter = await page.locator('.pm-fav-chip').count()
assert(favCountAfter === favCountBefore - 1, `取消收藏后 ${favCountAfter} = ${favCountBefore - 1}`)
await page.keyboard.press('Escape')
await page.waitForTimeout(200)
const quickAfter = await page.locator('.szp-qchips .size-chip').count()
assert(quickAfter === favCountAfter, `快速行数量 ${quickAfter} 与管理弹窗一致`)

// ============ 3. UI 断言（文生图在线：⇄ 对齐按钮跟随档位） ============
console.log('[3] 在线生图页 UI')
await page.click('.segment-tabs button[data-tab-id="online"]')
await page.waitForSelector('.panel', { timeout: 15000 })
await page.locator('.el-select', { hasText: '火山引擎' }).first().click()
await page.locator('.el-select-dropdown__item:has-text("硅基流动")').first().click()
await page.waitForSelector('.online-size-wrap .szp', { timeout: 15000 })
assert(await page.locator('.online-size-wrap .szp-qchips .size-chip').count() > 0, '在线页渲染快速预设')

await page.fill('.online-size-wrap .el-input-number input', '730')
await page.waitForTimeout(300)
let snapBtn = await page.textContent('.online-size-wrap .snap-btn')
assert(snapBtn.includes('64'), `对齐按钮显示当前档位「${snapBtn.trim()}」`)
await page.click('.online-size-wrap .snap-btn')
await page.waitForTimeout(300)
let hVal = await page.inputValue('.online-size-wrap .el-input-number input')
assert(Number(hVal) === 704, `64 档下 730 → ${hVal}`)

await page.click('.online-size-wrap .step-chip:has-text("128")')
await page.waitForTimeout(200)
await page.fill('.online-size-wrap .el-input-number input', '730')
await page.waitForTimeout(200)
snapBtn = await page.textContent('.online-size-wrap .snap-btn')
assert(snapBtn.includes('128'), `档位切换后按钮「${snapBtn.trim()}」`)
await page.click('.online-size-wrap .snap-btn')
await page.waitForTimeout(300)
hVal = await page.inputValue('.online-size-wrap .el-input-number input')
assert(Number(hVal) === 768, `128 档下 730 → ${hVal}`)

// 在线页点击快速预设
await page.click('.online-size-wrap .step-chip:has-text("64")')
await page.waitForTimeout(200)
await page.click('.online-size-wrap .szp-qchips .size-chip:has-text("1344×768")')
await page.waitForTimeout(300)
const onlineH = await page.inputValue('.online-size-wrap .el-input-number input')
assert(Number(onlineH) === 768, `在线点击快速预设 1344×768 → 高 ${onlineH}`)
const onlineBadge = await page.textContent('.online-size-wrap .size-badge')
assert(onlineBadge.includes('✓'), `徽标「${onlineBadge.trim()}」`)

// ============ 4. UI 断言（图生图在线平台） ============
console.log('[4] 图生图页 UI')
const page2 = await ctx.newPage()
await page2.goto(BASE + '/img2img', { waitUntil: 'domcontentloaded' })
await page2.waitForSelector('.gen-method button[data-tab-id="online"]', { timeout: 15000 })
await page2.click('.gen-method button[data-tab-id="online"]')
await page2.waitForTimeout(800)
await page2.locator('.el-select', { hasText: '火山引擎' }).first().click()
await page2.locator('.el-select-dropdown__item:has-text("硅基流动")').first().click()
await page2.waitForSelector('.online-size-wrap .szp', { timeout: 15000 })
const i2iChips = await page2.locator('.online-size-wrap .szp-qchips .i2i-chip').count()
assert(i2iChips > 0, '图生图页快速预设使用 i2i-chip 皮肤')
await page2.click('.online-size-wrap .step-chip:has-text("8")')
await page2.waitForTimeout(300)
await page2.click('.online-size-wrap .szp-qchips .i2i-chip:has-text("1344×768")')
await page2.waitForTimeout(300)
const i2iBadge = await page2.textContent('.online-size-wrap .size-badge')
assert(i2iBadge.includes('✓') && i2iBadge.includes('8'), `8 档下 1344×768 徽标「${i2iBadge.trim()}」`)

await browser.close()
console.log(`\nSIZE_PRESET_GROUPS_OK：${passed} 条断言全部通过`)
process.exit(0)
