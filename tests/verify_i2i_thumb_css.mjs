/**
 * 验证：.i2i .gen-grid 与 .i2i .asset-grid 实际生效规则（三 tab 缩略图尺寸一致 + 紧凑）。
 * 用法：node tests/verify_i2i_thumb_css.mjs（需 8099 已 build 并 serve 新 dist）
 */
import { chromium } from 'playwright'

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 720 } })
await page.goto('http://127.0.0.1:8099/img2img', { waitUntil: 'domcontentloaded', timeout: 60000 })
await page.waitForSelector('.i2i.page', { timeout: 20000 })

// 列出所有含 gen-grid / asset-grid 的 CSS 规则
const rules = await page.evaluate(() => {
  const out = []
  let sheetOrder = 0
  for (const sheet of document.styleSheets) {
    sheetOrder++
    try {
      for (const rule of sheet.cssRules) {
        if (rule.selectorText && (/gen-grid|asset-grid/.test(rule.selectorText))) {
          out.push({ sheetIdx: sheetOrder, href: (sheet.href || 'inline').split('/').pop(), selector: rule.selectorText, cssText: rule.cssText })
        }
      }
    } catch (e) { /* 跨域跳过 */ }
  }
  return out
})
console.log('--- 所有 gen-grid / asset-grid CSS 规则（按 stylesheet 加载顺序）---')
if (!rules.length) console.log('  （未找到）')
rules.forEach(r => console.log(`  sheet#${r.sheetIdx} ${r.href} ${r.selector} => ${r.cssText}`))

// 注入临时元素，检查两个网格的计算样式（600px 宽面板）
async function measure(cls) {
  return page.evaluate((c) => {
    const wrap = document.createElement('div')
    wrap.className = 'i2i'
    wrap.style.cssText = 'width:600px; display:block;'
    const el = document.createElement('div')
    el.className = c
    el.style.cssText = 'display:grid; height:1px;'
    wrap.appendChild(el)
    document.body.appendChild(wrap)
    const cs = getComputedStyle(el)
    const r = { gridTemplateColumns: cs.gridTemplateColumns, gap: cs.gap, maxWidth: cs.maxWidth, width: cs.width }
    document.body.removeChild(wrap)
    return r
  }, cls)
}

const gen = await measure('gen-grid')
const asset = await measure('asset-grid')
console.log('\n--- .i2i (600px) > .gen-grid 计算样式   ---')
console.log('   grid-template-columns:', gen.gridTemplateColumns, '| gap:', gen.gap, '| max-width:', gen.maxWidth)
console.log('--- .i2i (600px) > .asset-grid 计算样式 ---')
console.log('   grid-template-columns:', asset.gridTemplateColumns, '| gap:', asset.gap, '| max-width:', asset.maxWidth)

// 判定：规则文本含 auto-fill + minmax(≤160px) 即"紧凑小网格"；且两网格计算轨道宽度一致
// .i2i .asset-grid 在 CSS 中被定义了两次（一次仅 margin-top 覆盖，一次完整 grid），
// 用 some 取"含 grid-template-columns 的紧凑定义"的那条判定。
const genRules = rules.filter(r => r.selector === '.i2i .gen-grid')
const assetRules = rules.filter(r => r.selector === '.i2i .asset-grid')
const compact = (r) => !!r && /auto-fill/.test(r.cssText) && /minmax\((1[0-6]0px|1[0-5]0px|1[0-4]0px|1[0-3]0px|1[0-2]0px)/.test(r.cssText)
const compactGen = genRules.some(compact)
const compactAsset = assetRules.some(compact)
const genW = (gen.gridTemplateColumns.match(/[\d.]+px/) || [['0']])[0]
const assetW = (asset.gridTemplateColumns.match(/[\d.]+px/) || [['0']])[0]

console.log('\n--- 判定 ---')
console.log('  .gen-grid 含紧凑定义?', compactGen, '| .asset-grid 含紧凑定义?', compactAsset)
console.log('  单轨道宽度 gen:', genW, '| asset:', assetW, '| 一致?', genW === assetW)

const ok = compactGen && compactAsset && genW === assetW
if (ok) console.log('  ✅ 三 tab 缩略图均为紧凑小网格（auto-fill 160px）且尺寸完全一致')
else console.log('  ❌ 未达预期（需检查 CSS）')

await browser.close()
process.exitCode = ok ? 0 : 1