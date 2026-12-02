// 验收文生图「放大预览」弹窗（左图右栏灯箱式）：
// 正/负原文提示词 + 实际生成正/负提示词（折叠，需展开）+ 完整生成参数
// （模型 / 比例 / 尺寸 / 步数 / CFG / 采样器 / 调度器 / 种子 / 耗时 / 文件大小 / 文件日期 / 任务 ID）
// 以及历史卡片「复用参数」是否把负面提示词与分辨率/比例一起回填。
// 机器判定：断言失败抛错并以非零退出码结束；自建的历史记录在 finally 中删除，库保持干净。
// 注意：后端运行实例当前实际连接 server/_work_snapshot.db（与项目根 data/manju_app.db 不同步），seed 须写到此库。
import { chromium } from 'playwright'
import { execFileSync } from 'node:child_process'

const BASE = 'http://127.0.0.1:8099'
const SHOT = 'D:/AI/manju_agent/shots'
const PY = 'D:\\AI\\manju_agent\\server\\.venv\\Scripts\\python.exe'
const DB = 'D:\\AI\\manju_agent\\server\\_work_snapshot.db'
const TID = 't2i_verify_preview_info'
const PROMPT = '预览信息验收·正面提示词·赛博城市雨夜'
const NEG = '预览信息验收·负面提示词·低质量水印'
const PROMPT_USED = 'cyberpunk city, rainy night, neon reflections, cinematic lighting'
const NEG_USED = 'low quality, blurry, watermark, text'
const errors = []

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const params = JSON.stringify({
  width: 1280, height: 720, steps: 28, cfg: 6.5, count: 1, seed: 12345,
  enhance: true, orchestrator: 'none', style: '电影感', template: null, polish: false,
  resolution: '1280', ratio: '16:9',
})
const result = JSON.stringify({
  images: [],
  prompt_used: PROMPT_USED,
  negative_used: NEG_USED,
  orchestrator_used: 'raw',
  model: 'v1-5-pruned-emaonly.safetensors',
  sampler: 'dpmpp_2m',
  scheduler: 'karras',
  steps: 28,
  cfg: 6.5,
  width: 1280,
  height: 720,
  elapsed_ms: 95000,
  note: '验收用记录',
})

const PY_SCRIPT = `
import os, sqlite3, json, time
from datetime import datetime, timedelta
db = os.environ['MANJU_DB']
tid = os.environ['MANJU_TID']
conn = sqlite3.connect(db)
conn.execute("DELETE FROM image_tasks WHERE task_id=?", (tid,))
if os.environ.get('MANJU_MODE', 'upsert') == 'upsert':
    base = datetime.now()
    now_dt = base.strftime('%Y-%m-%d %H:%M:%S')
    mx = conn.execute("SELECT MAX(created_at) FROM image_tasks").fetchone()[0]
    if isinstance(mx, str) and mx > now_dt:
        now_dt = mx
    start_dt = (base - timedelta(seconds=5)).strftime('%Y-%m-%d %H:%M:%S')
    fin_dt = (base - timedelta(seconds=2)).strftime('%Y-%m-%d %H:%M:%S')
    imgs = [{"url": os.environ['MANJU_IMG_URL'], "seed": 12345, "width": 1280, "height": 720}]
    r = json.loads(os.environ['MANJU_RESULT'])
    r["images"] = imgs
    conn.execute(
        "INSERT INTO image_tasks(task_id,prompt,negative_prompt,params,status,progress,result,source,"
        "created_at,started_at,finished_at) VALUES(?,?,?,?,'succeeded',1,?,'local',?,?,?)",
        (tid, os.environ['MANJU_PROMPT'], os.environ['MANJU_NEG'], os.environ['MANJU_PARAMS'],
         json.dumps(r, ensure_ascii=False), now_dt, start_dt, fin_dt))
conn.commit()
conn.close()
print('DB_OK')
`
function seedDb(mode = 'upsert', imgUrl = '/file?name=avatar-default.jpg') {
  const out = execFileSync(PY, ['-c', PY_SCRIPT], {
    env: {
      ...process.env,
      MANJU_DB: DB, MANJU_TID: TID, MANJU_MODE: mode,
      MANJU_PROMPT: PROMPT, MANJU_NEG: NEG, MANJU_PARAMS: params,
      MANJU_RESULT: result, MANJU_IMG_URL: imgUrl,
    },
    encoding: 'utf-8',
  })
  if (!String(out).includes('DB_OK')) throw new Error('SETUP FAIL: seed 历史记录失败 → ' + out)
}

async function existingImageUrl() {
  const r = await fetch(BASE + '/api/v1/t2i/tasks?page=1&size=20')
  const j = await r.json()
  const items = (j && j.data && j.data.items) || []
  for (const it of items) {
    const im = (it.images || [])[0]
    if (im && im.url) return im.url
  }
  return null
}

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } })
page.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('Failed to load resource')) errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('PAGEERROR: ' + e.message))

try {
  const imgUrl = await existingImageUrl()
  assert(imgUrl, 'SETUP FAIL: 库中没有任何历史图片可作为 seed 图片')
  seedDb('upsert', imgUrl)

  await page.goto(BASE + '/txt2img', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.res-tabs', { timeout: 10000 })
  await page.locator('.res-tabs span', { hasText: '历史记录' }).click()
  await page.waitForSelector('.asset-card', { timeout: 12000 })
  await page.waitForTimeout(500)

  const card = page.locator('.asset-card', { hasText: PROMPT.slice(0, 8) }).first()
  await card.waitFor({ state: 'visible', timeout: 8000 }).catch(() => {})
  assert(await card.count() > 0, '历史列表应出现 seed 记录卡片')

  // 1) 放大 → 预览弹窗（左图右栏灯箱）
  await card.locator('button', { hasText: '放大' }).click()
  await page.waitForSelector('.el-dialog .pv', { timeout: 5000 })

  // 2) 正/负原文提示词（默认展开）
  const pv = await page.locator('.el-dialog .pv').innerText()
  assert(pv.includes('正向提示词') && pv.includes(PROMPT), '应展示正面提示词原文')
  assert(pv.includes('负向提示词') && pv.includes(NEG), '应展示负面提示词原文（此前缺失）')

  // 3) 实际生成提示词（SD 英文）默认折叠，点击展开
  const genBtn = page.locator('.el-dialog .pv-bt.click', { hasText: '实际生成提示词（SD）' })
  assert(await genBtn.count() > 0, '应存在「实际生成提示词（SD）」折叠区')
  await genBtn.click()
  await page.waitForTimeout(250)
  const genTxt = await genBtn.locator('xpath=following-sibling::div[contains(@class,"pv-txt")]').innerText()
  assert(genTxt.includes(PROMPT_USED), '展开后应展示实际生成正面提示词')

  const genNBtn = page.locator('.el-dialog .pv-bt.click', { hasText: '实际生成负向（SD）' })
  await genNBtn.click()
  await page.waitForTimeout(250)
  const genNTxt = await genNBtn.locator('xpath=following-sibling::div[contains(@class,"pv-txt")]').innerText()
  assert(genNTxt.includes(NEG_USED), '展开后应展示实际生成负面提示词')

  // 4) 完整生成参数（chips + 参数网格）
  const chips = await page.locator('.el-dialog .pv-chips').innerText()
  const cells = await page.locator('.el-dialog .pv-gc').allInnerTexts()
  const grid = cells.join(' || ')
  const cellVal = (k) => { const c = cells.find((x) => x.includes(k)); return c ? c.replace(k, '').replace(/\n/g, ' ').trim() : '' }

  const need = [
    ['模型', 'v1-5-pruned-emaonly.safetensors', chips],
    ['比例', '16:9', chips],
    ['尺寸', '1280×720', chips],
    ['步数', '28', chips],
    ['CFG', '6.5', chips],
    ['采样', 'dpmpp_2m', chips],
    ['种子', '12345', chips],
    ['调度器', 'karras', grid],
    ['耗时', '1 m 35.0 s', grid],
    ['任务 ID', TID, grid],
  ]
  for (const [k, v, where] of need) {
    assert(where.includes(k), '应含参数键「' + k + '」')
    assert(where.includes(v), '参数「' + k + '」应为 ' + v)
  }
  const sizeVal = cellVal('文件大小')
  assert(/^\d+(\.\d+)?\s*(B|KB|MB)$/.test(sizeVal), '文件大小应显示真实值（如 376.8 KB），实际：' + sizeVal)
  const dateVal = cellVal('文件日期')
  assert(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(dateVal), '文件日期应显示可读时间，实际：' + dateVal)

  await page.screenshot({ path: SHOT + '/t2i_preview_info.png' })
  await page.keyboard.press('Escape')
  await page.waitForTimeout(400)

  // 5) 复用参数 → 正面 + 负面 + 分辨率/比例 全部回填
  await card.locator('button', { hasText: '复用参数' }).click()
  await page.waitForTimeout(500)
  const tas = page.locator('.t2i textarea')
  const pos = await tas.nth(0).inputValue()
  const neg = await tas.nth(1).inputValue()
  assert(pos === PROMPT, '复用参数应回填正面提示词')
  assert(neg === NEG, '复用参数应回填负面提示词')
  const ls = await page.evaluate(() => localStorage.getItem('wn_t2i_state') || '')
  assert(ls.includes('"resolution":"1280"') || ls.includes('"resolution": "1280"'), '复用参数应回填分辨率 1280')
  assert(ls.includes('16:9'), '复用参数应回填比例 16:9')

  if (errors.length) throw new Error('CONSOLE_ERRORS: ' + JSON.stringify(errors))
  console.log('T2I_PREVIEW_INFO_OK')
} catch (e) {
  console.error(e.message)
  if (errors.length) console.error('CONSOLE_ERRORS=' + JSON.stringify(errors))
  process.exitCode = 1
} finally {
  await browser.close()
  try { seedDb('delete') } catch (e) { console.error('CLEANUP_FAIL: ' + e.message) }
  console.log('CLEANED')
}
