// 万能短剧 · 文生图（T2I）真实生图 · 详细进度条节点级实拍验证（Playwright · 机器判定）
// 目标：真实跑通「文生图 → 资源检查 → 模型加载 → 图像生成 → 完成」全链路，
//       并机器判定后端 progress_detail / WS 确实推送了「当前执行节点 node / 模型 model / 采样器 sampler」等节点级信息，
//       同时实拍页面进度条渲染效果（截图到 .tmp/verify/t2i_live/）。
// 任何一个 check 失败 → 进程非零退出；全部通过 → 退出 0。
import { chromium } from 'playwright'
import { mkdirSync } from 'node:fs'

const BASE = process.env.E2E_BASE || 'http://localhost:8099'
const WS_URL = 'ws://127.0.0.1:7788/ws'
const SHOTS = 'D:/AI/manju_agent/.tmp/verify/t2i_live'
mkdirSync(SHOTS, { recursive: true })

// 768x432（16:9），比 480p 更小，6GB fp32 显存稳定不 OOM
const PROMPT = 'a cozy wooden cabin by a lake at sunrise, warm golden light, soft mist over calm water, pine trees, highly detailed'

const results = []
function check(name, cond, detail = '') {
  results.push({ name, ok: !!cond, detail })
  console.log(`${cond ? 'PASS' : 'FAIL'} | ${name}${detail ? ' :: ' + detail : ''}`)
}

const run = async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
  const pageErrors = []
  page.on('pageerror', (e) => pageErrors.push(e.message))

  // 捕获生成接口返回的 task_id（Promise 化，比固定 waitForTimeout 更快拿到）
  let taskId = null
  let taskIdResolve
  const taskIdPromise = new Promise((r) => { taskIdResolve = r })
  page.on('response', async (resp) => {
    if (/\/api\/v1\/t2i\/generate/.test(resp.url())) {
      try {
        const j = await resp.json()
        if (j && j.data && j.data.task_id) { taskId = j.data.task_id; taskIdResolve(taskId) }
      } catch (e) { /* 非 JSON 响应忽略 */ }
    }
  })

  // ---- 1. 打开页面 + 预设参数（768 分辨率 / 1 张 / 英文直出，跳过 Ollama 翻译，最快最稳）----
  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.evaluate((p) => {
    localStorage.setItem('wn_t2i_state', JSON.stringify({
      prompt: p, negative: 'low quality, blurry, watermark, text, deformed, bad anatomy',
      model: 'realistic_vision', resolution: '768', ratio: '16:9',
      style: '电影感', steps: 20, count: 1, seed: -1,
      enhance: false, orchestrator: 'none', templateId: '',
    }))
  }, PROMPT)
  await page.reload({ waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForTimeout(1500)

  const promptVal = await page.locator('.el-textarea__inner').first().inputValue().catch(() => '')
  check('S-1 预设参数已载入（提示词回填）', promptVal.includes('cabin'), JSON.stringify(promptVal.slice(0, 40)))

  // ---- 1.5 预先建立 WS 连接，实时收集 stage 事件（捕获亚秒级 resource/model 快速阶段）----
  await page.evaluate((wsUrl) => {
    window.__wsEvents = []
    window.__wsReady = false
    const ws = new WebSocket(wsUrl)
    ws.onopen = () => { window.__wsReady = true }
    ws.onmessage = (e) => {
      try {
        const m = JSON.parse(e.data)
        if (m.event === 'stage') window.__wsEvents.push(m.data || {})
        else if (m.event === 'completed') window.__wsEvents.push({ stage: 'done', _status: (m.data || {}).status })
      } catch (err) { /* 忽略非 JSON / 系统消息 */ }
    }
    ws.onclose = () => { window.__wsReady = false }
    window.__ws = ws
  }, WS_URL)
  await page.waitForFunction(() => window.__wsReady === true, { timeout: 5000 }).catch(() => {})

  // ---- 2. 点击开始生成，真实入队 ----
  const genBtn = page.locator('.generate-btn').first()
  check('S-2 开始生成按钮存在', (await genBtn.count()) >= 1)
  await genBtn.click()

  // 立即等 task_id（response 一回来即 resolve，不用固定 2.5s）
  const tid = await Promise.race([taskIdPromise, new Promise((r) => setTimeout(() => r(null), 8000))])
  check('S-3 捕获到生成任务 task_id', !!tid, 'task_id=' + (tid || 'null'))

  // 拿到 task_id 立即订阅该任务频道，确保不漏后续 stage 推送
  if (tid) {
    await page.evaluate((t) => {
      try { window.__ws.send(JSON.stringify({ action: 'subscribe', payload: { channels: ['task:' + t] } })) } catch (e) { /* ignore */ }
    }, tid)
  }

  await page.screenshot({ path: SHOTS + '/0_submitted.png', fullPage: false })

  // ---- 3. 轮询任务详情（兜底，捕获慢阶段 generating/done）+ 收集进度条文本 ----
  const stages = new Set()
  const nodes = new Set()
  const models = new Set()
  const samplers = new Set()
  const schedulers = new Set()
  const vram = []
  const detailSnapshots = []   // 每个阶段的 progress_detail 关键字段快照
  let finalStatus = null
  let progressTextSeen = false

  for (let i = 0; i < 50; i++) {
    await page.waitForTimeout(3000)

    // 页面进度条文本
    let progText = ''
    try { progText = await page.locator('.gen-progress').first().innerText() } catch (e) { /* 进度条未挂载 */ }
    if (progText && progText.trim().length > 0) progressTextSeen = true

    // 后端任务详情
    if (taskId) {
      try {
        const r = await page.request.get(BASE + '/api/v1/t2i/tasks/' + taskId)
        const j = await r.json()
        const t = (j && j.data && j.data.task) || {}
        finalStatus = t.status || null
        const d = t.progress_detail || {}
        if (d && typeof d === 'object') {
          if (d.stage) stages.add(String(d.stage))
          if (d.node != null) nodes.add(String(d.node))
          if (d.model != null) models.add(String(d.model))
          if (d.sampler != null) samplers.add(String(d.sampler))
          if (d.scheduler != null) schedulers.add(String(d.scheduler))
          if (d.vram_before != null) vram.push(['before', d.vram_before])
          if (d.vram_after != null) vram.push(['after', d.vram_after])
          // 快照：当前阶段 + 节点 + 进度
          if (d.stage || d.node != null) {
            detailSnapshots.push({
              stage: d.stage, node: d.node, percent: d.percent, image_index: d.image_index,
              image_total: d.image_total, model: d.model, sampler: d.sampler, scheduler: d.scheduler,
            })
          }
        }
      } catch (e) { /* 单次轮询失败忽略，下一轮重试 */ }
    }

    // 页面截图（进度条区域 + 全页）
    await page.screenshot({ path: SHOTS + '/1_live_' + String(i).padStart(2, '0') + '.png', fullPage: false })

    const lastSnap = detailSnapshots.length ? JSON.stringify(detailSnapshots[detailSnapshots.length - 1]) : '{}'
    console.log(`[t=${i * 3}s] status=${finalStatus} stage=${lastSnap} progress="${progText.replace(/\s+/g, ' ').slice(0, 60)}"`)

    if (finalStatus && !['queued', 'running', 'processing', 'pending'].includes(finalStatus)) break
  }

  await page.waitForTimeout(1000)
  await page.screenshot({ path: SHOTS + '/2_final.png', fullPage: false })

  // ---- 3.5 合并 WS 实时事件（补充轮询漏掉的快速阶段）----
  const wsEvents = await page.evaluate(() => window.__wsEvents || [])
  const merge = (d) => {
    if (!d || typeof d !== 'object') return
    if (d.stage) stages.add(String(d.stage))
    if (d.node != null) nodes.add(String(d.node))
    if (d.model != null) models.add(String(d.model))
    if (d.sampler != null) samplers.add(String(d.sampler))
    if (d.scheduler != null) schedulers.add(String(d.scheduler))
    if (d.vram_before != null) vram.push(['before', d.vram_before])
    if (d.vram_after != null) vram.push(['after', d.vram_after])
    if (d.stage || d.node != null) {
      detailSnapshots.push({
        stage: d.stage, node: d.node, percent: d.percent, image_index: d.image_index,
        image_total: d.image_total, model: d.model, sampler: d.sampler, scheduler: d.scheduler,
      })
    }
  }
  wsEvents.forEach(merge)

  // ---- 4. 机器判定 ----
  const stageList = [...stages]
  const nodeList = [...nodes]
  const modelList = [...models]
  const samplerList = [...samplers]
  const schedulerList = [...schedulers]

  check('P-1 任务最终状态 = succeeded（真实出图成功）', finalStatus === 'succeeded', 'status=' + finalStatus)
  check('P-2 出现「资源检查」阶段（resource，含显存信息）', stages.has('resource'), 'vram样本=' + JSON.stringify(vram.slice(0, 4)))
  check('P-3 出现「模型加载」阶段（model）', stages.has('model'), 'stage=' + stageList.join(','))
  check('P-4 出现「图像生成」阶段（generating）', stages.has('generating'), 'stage=' + stageList.join(','))
  check('P-5 出现「完成」阶段（done）', stages.has('done'), 'stage=' + stageList.join(','))
  check('P-6 推送了「当前执行节点」node（节点级进度核心证据）', nodeList.length > 0, 'nodes=' + nodeList.join(','))
  check('P-7 推送了「模型名」model', modelList.length > 0, 'models=' + modelList.join(','))
  check('P-8 推送了「采样器」sampler', samplerList.length > 0, 'samplers=' + samplerList.join(','))
  check('P-9 推送了「调度器」scheduler', schedulerList.length > 0, 'schedulers=' + schedulerList.join(','))
  check('P-10 页面进度条已渲染（.gen-progress 有内容）', progressTextSeen)
  check('P-11 无 pageerror（页面不崩溃）', pageErrors.length === 0, pageErrors.slice(0, 3).join(' | '))

  console.log('\n==== progress_detail 节点级快照序列（WS + 轮询合并）====')
  detailSnapshots.forEach((s, idx) => console.log(`  #${String(idx).padStart(2)} ${JSON.stringify(s)}`))

  await browser.close()

  const failed = results.filter((r) => !r.ok)
  console.log(`\n==== T2I 真实生图 + 详细进度条验收汇总：${results.length - failed.length}/${results.length} PASS ====`)
  if (failed.length) {
    console.log('FAILED:')
    failed.forEach((f) => console.log(' - ' + f.name + (f.detail ? ' :: ' + f.detail : '')))
    process.exit(1)
  }
  process.exit(0)
}

run().catch((e) => { console.error('RUNNER ERROR', e); process.exit(2) })
