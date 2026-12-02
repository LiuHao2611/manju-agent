/**
 * 功能回归：图生图「原图对比」滑块。
 * 1) 取一个本地图生图任务，通过新端点 /api/v1/t2i/edit-source 绑定一张源图（持久化到 params.source_url）
 * 2) 前端打开该历史项预览 → 出现「原图对比」按钮
 * 3) 点击后渲染 ImageCompare（.cmp），鼠标在图上移动 → 竖线 left 跟随变化
 */
import { chromium } from 'playwright'

const BASE = process.env.BASE || 'http://127.0.0.1:8099'
const SHOTS = 'shots_after'
const log = (...a) => console.log(...a)

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
const errors = []
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push('pageerror: ' + e.message))

let failed = false
function check(c, l) { if (!c) { failed = true; log('  ✗', l) } else log('  ✓', l) }

try {
  // 1) 取一个本地图生图任务 id
  const list = await (await fetch(`${BASE}/api/v1/t2i/tasks?page=1&size=20&source=local`)).json()
  const tasks = (list.data && list.data.items) || []
  // 必须与前端 _isEditItem 完全一致：kind=edit 或 带 mode（result.mode 亦可）
  const isEdit = (t) => {
    const p = t.params || {}
    return p.kind === 'edit' || !!p.mode || !!(t.result && t.result.mode)
  }
  const editTasks = tasks.filter(isEdit)
  if (!editTasks.length) {
    log('  (调试) 全部任务 params 摘要:')
    tasks.slice(0, 5).forEach((t) => log('   -', t.task_id, 'kind=', (t.params || {}).kind, 'mode=', (t.params || {}).mode, 'hasImages=', !!(t.images && t.images.length), 'source=', t.source))
    throw new Error('没有可用的本地图生图编辑历史任务（列表 ' + tasks.length + ' 条，编辑类 ' + editTasks.length + ' 条）')
  }
  const taskId = editTasks[0].task_id
  log('选中的任务:', taskId)

  // 2) 绑定源图（1x1 PNG）
  const b64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII='
  const buf = Buffer.from(b64, 'base64')
  const fd = new FormData()
  fd.append('image', new Blob([buf], { type: 'image/png' }), 'src.png')
  const up = await fetch(`${BASE}/api/v1/t2i/edit-source/${taskId}`, { method: 'POST', body: fd })
  const upj = await up.json()
  check(upj.code === 0 && upj.data && upj.data.source_url, '源图持久化成功: ' + (upj.data && upj.data.source_url))
  const srcUrl = upj.data.source_url

  // 3) 前端打开预览
  await page.goto(`${BASE}/img2img`, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.waitForSelector('.i2i.page', { timeout: 20000 })
  await page.locator('.res-tabs button:has-text("编辑历史")').first().click()
  await page.waitForTimeout(1500)
  const emptyTxt = await page.locator('.asset-grid .empty').first().textContent().catch(() => '')
  log('  历史空提示:', emptyTxt || '(无)')
  await page.waitForSelector('.asset-grid .cell', { timeout: 20000 })
  const cellCount = await page.locator('.asset-grid .cell').count()
  log('  历史单元数:', cellCount)
  await page.locator('.asset-grid .cell').first().click()
  await page.waitForSelector('.el-dialog .pv', { timeout: 15000 })
  log('预览弹窗已打开')

  // 原图对比按钮应出现（因为已绑定 source_url）
  const cmpBtn = page.locator('.i2i-preview-dlg .pv-ico:has-text("原图对比")')
  check(await cmpBtn.count() > 0, '出现「原图对比」按钮')

  // 点击进入对比
  await cmpBtn.first().click()
  await page.waitForSelector('.i2i-preview-dlg .cmp', { timeout: 10000 })
  log('对比视图已渲染')
  const divider = page.locator('.i2i-preview-dlg .cmp-divider')
  const left1 = await divider.evaluate((el) => el.style.left)
  // 鼠标移动到图片左 1/4 处
  const box = await page.locator('.i2i-preview-dlg .cmp').boundingBox()
  await page.mouse.move(box.x + box.width * 0.25, box.y + box.height / 2)
  await page.waitForTimeout(150)
  const left2 = await divider.evaluate((el) => el.style.left)
  await page.mouse.move(box.x + box.width * 0.75, box.y + box.height / 2)
  await page.waitForTimeout(150)
  const left3 = await divider.evaluate((el) => el.style.left)
  log(`  竖线 left: 初始=${left1} 左移=${left2} 右移=${left3}`)
  check(left2 !== left3, '竖线位置随鼠标变化')
  check(parseFloat(left2) < parseFloat(left3), '左侧移动 → 竖线更靠左')

  await page.screenshot({ path: `${SHOTS}/i2i-compare.png` })

  if (errors.length) { errors.slice(0, 10).forEach((e) => log('  console err:', e)); failed = true }
  else log('\n✅ 无控制台错误')
  log(failed ? '\n❌ 有断言失败' : '\n✅ 全部通过')
} catch (e) {
  failed = true
  log('\n❌ 异常:', e.message)
  await page.screenshot({ path: `${SHOTS}/i2i-compare-FAIL.png` }).catch(() => {})
} finally {
  await browser.close()
}
process.exitCode = failed ? 1 : 0
