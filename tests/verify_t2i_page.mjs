// 万能短剧 · 文生图（T2I）页面 · 正式验收（Playwright 真浏览器 · 机器判定）
// 覆盖：文生图 / 在线生图 / 漫画创作 三模式完整渲染 + 关键交互（展开高级配置 / 打开导入模板 / 点击生成不崩溃）
// 任何一个 check 失败 → 进程非零退出；全部通过 → 退出 0。
import { chromium } from 'playwright'
import { mkdirSync, readFileSync } from 'node:fs'

const BASE = process.env.E2E_BASE || 'http://localhost:8099'
const SHOTS = 'D:/AI/manju_agent/.tmp/verify/t2i_page'
mkdirSync(SHOTS, { recursive: true })

const results = []
function check(name, cond, detail = '') {
  results.push({ name, ok: !!cond, detail })
  console.log(`${cond ? 'PASS' : 'FAIL'} | ${name}${detail ? ' :: ' + detail : ''}`)
}

const run = async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
  const pageErrors = []
  const consoleErrors = []
  page.on('pageerror', (e) => pageErrors.push(e.message))
  page.on('console', (m) => { if (m.type() === 'error' && !/WebSocket/i.test(m.text())) consoleErrors.push(m.text()) })

  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForTimeout(1500)

  // ---- 1. 页头三模式 tab ----
  // 等待模式 tab 渲染完成（避免 count() 竞态：首次调用时组件尚未挂载）
  await page.waitForFunction(() => document.querySelectorAll('.segment-tabs button').length === 3, null, { timeout: 15000 })
  const tabs = page.locator('.segment-tabs button')
  const tabCount = await tabs.count()
  check('H-1 页头含 3 个模式 tab（文生图/在线生图/漫画创作）', tabCount === 3, 'count=' + tabCount)
  const tabTexts = await tabs.allTextContents()
  check('H-1 tab 文案正确', /文生图/.test(tabTexts[0] || '') && /在线生图/.test(tabTexts[1] || '') && /漫画创作/.test(tabTexts[2] || ''), JSON.stringify(tabTexts))
  check('H-1 默认激活「文生图」', ((await tabs.nth(0).getAttribute('class')) || '').includes('active'))

  // ---- 2. 服务状态条已被生图进度条替代（用户要求移除 dify/ollama 那一排）----
  const entrySrc = readFileSync('src/components/Txt2Img.vue', 'utf8')
  check('S-1 入口壳引用了生图进度条 T2iProgress', /T2iProgress/.test(entrySrc))
  check('S-2 入口壳未引用服务状态条 T2iServiceBar', !/T2iServiceBar/.test(entrySrc))
  check('S-3 服务状态条已移除（.svc-bar 不渲染）', (await page.locator('.svc-bar').count()) === 0, 'count=' + (await page.locator('.svc-bar').count()))
  const previewSrc = readFileSync('src/modules/t2i/components/T2iPreviewDialog.vue', 'utf8')
  check('P-1 预览框含「一键复制提示词」（copyPrompt + 复制按钮）', /copyPrompt/.test(previewSrc) && /复制/.test(previewSrc))
  const cssSrc = readFileSync('src/modules/t2i/styles/base.css', 'utf8')
  check('P-2 预览遮罩排除变形（.el-overlay 不被挤成 relative）', /:not\(\.el-overlay\)/.test(cssSrc))

  // ---- 3. 文生图参数面板 ----
  const localTitle = await page.locator('.param-group .g-title').allTextContents()
  const localTitleJoined = localTitle.join('|')
  check('L-1 文生图参数组完整（提示词/反向提示词/模型与参数/提示词编排）',
    /提示词/.test(localTitleJoined) && /反向提示词/.test(localTitleJoined) && /模型与参数/.test(localTitleJoined) && /提示词编排/.test(localTitleJoined), localTitleJoined)
  const paramLab = await page.locator('.param-row .lab').allTextContents()
  const paramLabJoined = paramLab.join('|')
  check('L-2 模型与参数字段完整（模型/分辨率/比例/风格/采样步数/张数/种子）',
    /模型/.test(paramLabJoined) && /分辨率/.test(paramLabJoined) && /比例/.test(paramLabJoined) && /风格/.test(paramLabJoined) && /采样步数/.test(paramLabJoined) && /张数/.test(paramLabJoined) && /种子/.test(paramLabJoined), paramLabJoined)
  check('L-3 提示词编排含 智能润色/编排方/导入模板', /智能润色/.test(paramLabJoined) && /编排方/.test(paramLabJoined) && (await page.locator('button', { hasText: '导入模板' }).count()) >= 1)

  // ---- 4. 高级：Dify 编排配置 可展开 ----
  const advToggle = page.locator('.adv-toggle')
  check('L-4 高级：Dify 编排配置 折叠项存在', (await advToggle.count()) >= 1)
  await advToggle.first().click()
  await page.waitForTimeout(300)
  const advBoxVisible = await page.locator('.adv-box').isVisible().catch(() => false)
  check('L-4 点击后高级配置展开（Base URL/API Key/App ID/保存配置）', advBoxVisible)
  const advBoxText = advBoxVisible ? await page.locator('.adv-box').innerText() : ''
  check('L-4 高级配置字段完整', /Base URL/.test(advBoxText) && /API Key/.test(advBoxText) && /App ID/.test(advBoxText) && /保存配置/.test(advBoxText), advBoxText.replace(/\s+/g, ' ').slice(0, 60))

  // ---- 5. 结果面板 + 历史面板 ----
  const resTabs = await page.locator('.res-tabs span').allTextContents()
  check('R-1 结果面板含 本次结果/历史记录', resTabs.some((t) => /本次结果/.test(t)) && resTabs.some((t) => /历史记录/.test(t)), resTabs.join('|'))

  // ---- 6. 点击「开始生成」（空提示词，验证不崩溃、有友好提示）----
  const genBtn = page.locator('.generate-btn').first()
  check('G-1 开始生成按钮存在且文案正确', (await genBtn.count()) >= 1 && /开始生成/.test(await genBtn.innerText()))
  await genBtn.click()
  await page.waitForTimeout(1200)
  check('G-2 点击生成后无 pageerror（不崩溃）', pageErrors.length === 0, pageErrors.slice(0, 2).join(' | '))
  await page.screenshot({ path: SHOTS + '/1_t2i_mode.png', fullPage: true })

  // ---- 6b. 模板选用（导入的 ComfyUI 模板可下拉选择 + 生成时携带 template_id）----
  const tmplRow = page.locator('.param-row', { hasText: '模板' }).first()
  check('T-1 「模板」选择行存在（默认内置流程 + 可下拉）', (await tmplRow.count()) >= 1)

  let tplList = []
  try {
    const tplResp = await page.request.get(BASE + '/api/v1/t2i/templates')
    const tplJson = await tplResp.json()
    tplList = (tplJson && tplJson.data && tplJson.data.templates) || (tplJson && tplJson.templates) || []
  } catch (e) { tplList = [] }
  check('T-2 后端存在已导入模板（可选用）', tplList.length >= 1, 'count=' + tplList.length)

  if (tplList.length) {
    const target = tplList[0]
    const sel = tmplRow.locator('.el-select').first()
    await sel.click()
    await page.waitForTimeout(500)
    const optTexts = await page.locator('.el-select-dropdown:visible .el-select-dropdown__item').allTextContents()
    check('T-3 下拉含「默认」+ 已导入模板项', optTexts.some((t) => /默认/.test(t)) && optTexts.some((t) => t.includes(target.name)), JSON.stringify(optTexts.slice(0, 8)))

    await page.locator('.el-select-dropdown:visible .el-select-dropdown__item', { hasText: target.name }).first().click()
    await page.waitForTimeout(400)

    let postedTemplateId = null
    await page.route('**/api/v1/t2i/generate', async (route) => {
      try { postedTemplateId = (route.request().postDataJSON() || {}).template_id || null } catch (e) { postedTemplateId = null }
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ code: 1, message: 'verify-mock（验证拦截，不走真实入队）', data: null }) })
    })

    await page.locator('.el-textarea__inner').first().fill('a neon cyberpunk city at night, rain reflections')
    await page.locator('.generate-btn').first().click()
    await page.waitForTimeout(1200)
    check('T-4 生成请求携带 template_id（= 所选模板 id）', postedTemplateId === target.id, 'posted=' + postedTemplateId + ' expected=' + target.id)
    await page.unroute('**/api/v1/t2i/generate')
  }

  // ---- 7. 在线生图模式 ----
  await tabs.nth(1).click()
  await page.waitForTimeout(800)
  const onlineTitle = await page.locator('.param-group .g-title').allTextContents()
  const onlineTitleJoined = onlineTitle.join('|')
  check('O-1 在线生图参数组完整（平台/模型名/提示词/反向提示词/图像参数）',
    /平台/.test(onlineTitleJoined) && /模型名/.test(onlineTitleJoined) && /提示词/.test(onlineTitleJoined) && /反向提示词/.test(onlineTitleJoined) && /图像参数/.test(onlineTitleJoined), onlineTitleJoined)
  check('O-2 在线生图生成按钮存在', (await page.locator('.generate-btn').count()) >= 1)
  await page.screenshot({ path: SHOTS + '/2_online_mode.png', fullPage: true })

  // ---- 8. 漫画创作模式 ----
  await tabs.nth(2).click()
  await page.waitForTimeout(800)
  check('C-1 漫画创作容器渲染', (await page.locator('.comic-wrap').count()) >= 1)
  const comicTitle = await page.locator('.param-group .g-title').allTextContents()
  const comicTitleJoined = comicTitle.join('|')
  check('C-2 漫画参数组完整（故事/剧情 + 漫画设置 + 角色一致性参考图）',
    /故事/.test(comicTitleJoined) && /漫画设置/.test(comicTitleJoined) && /角色一致性参考图/.test(comicTitleJoined), comicTitleJoined)
  const comicLab = await page.locator('.param-row .lab').allTextContents()
  const comicLabJoined = comicLab.join('|')
  check('C-3 漫画设置字段完整（风格/格数/分辨率/比例/采样步数）',
    /风格/.test(comicLabJoined) && /格数/.test(comicLabJoined) && /分辨率/.test(comicLabJoined) && /比例/.test(comicLabJoined) && /采样步数/.test(comicLabJoined), comicLabJoined)
  check('C-4 角色参考图上传入口存在', (await page.locator('.ref-add').count()) >= 1)
  check('C-5 一键生成漫画按钮存在', (await page.locator('.generate-btn', { hasText: '一键生成' }).count()) >= 1)
  await page.screenshot({ path: SHOTS + '/3_comic_mode.png', fullPage: true })

  // ---- 9. 无 pageerror / console error ----
  check('E-1 无 pageerror', pageErrors.length === 0, pageErrors.slice(0, 3).join(' | '))
  check('E-2 无 console error（除 WebSocket）', consoleErrors.length === 0, consoleErrors.slice(0, 3).join(' | '))

  await browser.close()

  const failed = results.filter((r) => !r.ok)
  console.log(`\n==== T2I 页面验收汇总：${results.length - failed.length}/${results.length} PASS ====`)
  if (failed.length) {
    console.log('FAILED:')
    failed.forEach((f) => console.log(' - ' + f.name + (f.detail ? ' :: ' + f.detail : '')))
    process.exit(1)
  }
  process.exit(0)
}

run().catch((e) => { console.error('RUNNER ERROR', e); process.exit(2) })
