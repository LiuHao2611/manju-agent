// 验证展开进度详情面板（.gp-detail）的深浅色主题兼容 + aurora 进度条
// 判定方式：构建后的 CSS 注入最小 DOM（.t2i>.gp-detail 结构），
//   分别切 html.light / 默认深色，读取关键区块 computed style 断言非透明 +
//   进度条为渐变；并各截一张图供人工复核。机器判定，非零退出。
// 附带：将未被 index.html 引用的旧 hash 死 bundle rename 为 .to-delete（不直接删，符合清理纪律）。
import { chromium } from 'playwright'
import { readFileSync, readdirSync, renameSync } from 'fs'

const ROOT = 'D:/AI/manju_agent'
const DIST = `${ROOT}/frontend/dist/assets`
const SHOT = 'D:/AI/manju_agent/shots'
const errors = []
function assert(cond, msg) { if (!cond) throw new Error('ASSERT FAIL: ' + msg) }

// 1) 清理未被 index.html 引用的旧 hash 死 bundle（仅 rename 为 .to-delete，不直接删）
const idxHtml = readFileSync(`${ROOT}/frontend/dist/index.html`, 'utf8')
const refs = [...idxHtml.matchAll(/assets\/([A-Za-z0-9_./-]+)/g)].map(m => m[1])
if (refs.length) {
  let n = 0
  for (const f of readdirSync(DIST)) {
    if (!refs.includes(f) && (f.endsWith('.js') || f.endsWith('.css')) && !f.endsWith('.to-delete')) {
      try { renameSync(`${DIST}/${f}`, `${DIST}/${f}.to-delete`); n++ } catch (e) {}
    }
  }
  if (n) console.log(`[cleanup] renamed ${n} stale bundle(s) -> .to-delete`)
}

// 2) 精确取 index.html 引用的主 css（避免命中 stale）
const cssFile = refs.find(r => /^index-.*\.css$/.test(r))
assert(cssFile, 'index.html 引用了主 css')
const css = readFileSync(`${DIST}/${cssFile}`, 'utf8')

const STRUCT = `
<div class="gp-detail">
  <div class="lab"><span>生成中</span><span>3/12 张 · 25%</span></div>
  <div class="gp-bar"><div class="gp-bar-track"><div class="gp-bar-fill" style="width:25%"><span class="gp-bar-shine"></span></div></div><span class="gp-bar-pct">25%</span></div>
  <div class="stage-steps">
    <div class="stage-step done"><span class="step-mark">✓</span><span class="step-label">资源</span></div>
    <div class="stage-step active"><span class="step-mark">2</span><span class="step-label">提示词</span></div>
    <div class="stage-step"><span class="step-mark">3</span><span class="step-label">生成</span></div>
  </div>
  <div class="wf-line"><div class="wf-line-head"><span class="wf-line-title">工作流节点</span><span class="wf-count">3/8</span></div>
    <div class="wf-track">
      <div class="wf-stop done"><span class="wf-dot">✓</span><span class="wf-name">LoadImage</span></div>
      <div class="wf-rail passed"></div>
      <div class="wf-stop active"><span class="wf-dot"></span><span class="wf-name">KSampler</span></div>
      <div class="wf-rail"></div>
      <div class="wf-stop"><span class="wf-dot"></span><span class="wf-name">SaveImage</span></div>
    </div>
  </div>
  <div class="stage-panel">
    <div class="stage-head"><span class="stage-dot live"></span><span class="stage-name">正在生成</span><span class="stage-pct">25%</span><span class="stage-elapsed">已用 3.2s</span></div>
    <div class="stage-grid">
      <div class="stage-cell"><span class="k">当前节点</span><span class="v">KSampler</span></div>
      <div class="stage-cell stage-full"><span class="k">显存</span><span class="v">3.2 / 8.0 GB</span></div>
    </div>
  </div>
</div>`

const html = `<!doctype html><html><head><meta charset="utf-8"><style>${css}</style>
<style>.t2i{padding:24px;font-family:system-ui}body{margin:0}</style></head>
<body><div class="t2i">${STRUCT}</div></body></html>`

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 520, height: 640 } })
await page.setContent(html, { waitUntil: 'load' })

const selBg = (sel) => page.$eval(sel, el => getComputedStyle(el).backgroundColor)
const selColor = (sel) => page.$eval(sel, el => getComputedStyle(el).color)
const selBgImg = (sel) => page.$eval(sel, el => getComputedStyle(el).backgroundImage)

// ---- 浅色主题 ----
await page.evaluate(() => document.documentElement.classList.add('light'))
await page.waitForTimeout(60)
const lightStage = await selBg('.t2i .stage-step')
const lightWf = await selBg('.t2i .wf-line')
const lightCell = await selBg('.t2i .stage-cell')
const lightPct = await selColor('.t2i .stage-step.done')
const barImgLight = await selBgImg('.t2i .gp-bar-fill')
assert(lightStage !== 'rgba(0, 0, 0, 0)' && lightStage !== 'transparent', `浅色 .stage-step 背景非透明 (got ${lightStage})`)
assert(lightWf !== 'rgba(0, 0, 0, 0)' && lightWf !== 'transparent', `浅色 .wf-line 背景非透明 (got ${lightWf})`)
assert(lightCell !== 'rgba(0, 0, 0, 0)' && lightCell !== 'transparent', `浅色 .stage-cell 背景非透明 (got ${lightCell})`)
assert(/gradient/.test(barImgLight), `浅色 .gp-bar-fill 为渐变流光 (got ${barImgLight})`)
assert(/0, ?181, ?120/.test(lightPct), `浅色 done 步为绿 var(--green)=#00b578 (got ${lightPct})`)
await page.screenshot({ path: `${SHOT}/progress_detail_light.png`, fullPage: true })
console.log('[light] stage=%s wf=%s cell=%s pct=%s', lightStage, lightWf, lightCell, lightPct)

// ---- 深色主题 ----
await page.evaluate(() => document.documentElement.classList.remove('light'))
await page.waitForTimeout(60)
const darkStage = await selBg('.t2i .stage-step')
const darkWf = await selBg('.t2i .wf-line')
const darkCell = await selBg('.t2i .stage-cell')
const barImgDark = await selBgImg('.t2i .gp-bar-fill')
assert(darkStage !== 'rgba(0, 0, 0, 0)' && darkStage !== 'transparent', `深色 .stage-step 背景非透明 (got ${darkStage})`)
assert(darkWf !== 'rgba(0, 0, 0, 0)' && darkWf !== 'transparent', `深色 .wf-line 背景非透明 (got ${darkWf})`)
assert(darkCell !== 'rgba(0, 0, 0, 0)' && darkCell !== 'transparent', `深色 .stage-cell 背景非透明 (got ${darkCell})`)
assert(/gradient/.test(barImgDark), `深色 .gp-bar-fill 为渐变流光 (got ${barImgDark})`)
await page.screenshot({ path: `${SHOT}/progress_detail_dark.png`, fullPage: true })
console.log('[dark] stage=%s wf=%s cell=%s', darkStage, darkWf, darkCell)

await browser.close()
console.log('PROGRESS_THEME_OK: 深浅色兼容 + aurora 进度条验证通过')
