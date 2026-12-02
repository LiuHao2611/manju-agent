// 端到端验收：设置页「视频」多在线账号（链接+Key）-> 后端聚合 -> 分镜编排顶部「生成模型」下拉整合展示
// 运行：node tests/verify_video_providers_aggregate.mjs （需 web_app@8099 + backend@7788 运行中）
import { chromium } from 'playwright'
import http from 'node:http'

function getJSON(url) {
  return new Promise((resolve, reject) => {
    http.get(url, (res) => {
      let data = ''
      res.on('data', (c) => (data += c))
      res.on('end', () => { try { resolve(JSON.parse(data)) } catch (e) { reject(e) } })
    }).on('error', reject)
  })
}

const BASE = 'http://127.0.0.1:8099'
const API = 'http://127.0.0.1:7788'
const PROJECT_ID = 'ac4bb044-fbf9-49cc-8dfb-4ae3da2d7f99'

let failures = 0
function assert(cond, msg) {
  if (cond) console.log('PASS: ' + msg)
  else { console.error('FAIL: ' + msg); failures++ }
}

const browser = await chromium.launch()
const page = await browser.newPage()
const pageErrors = []
page.on('pageerror', e => pageErrors.push(e.message))

try {
  // 从后端读主账号 key（自包含，避免外部 key 注入）
  const st = await getJSON(API + '/api/v1/settings')
  const videoSec = st?.data?.settings?.modelSettings?.video || {}
  const key = (videoSec.onlineProviders && videoSec.onlineProviders[0] && videoSec.onlineProviders[0].apiKey) || videoSec.online?.apiKey
  if (!key) { console.error('NO_KEY_FROM_SETTINGS'); process.exit(2) }
  console.log('GOT_KEY_PREFIX', key.slice(0, 8))

  // 记录原始 provider，清理时还原（不改动用户既有设置）
  const origProvider = videoSec.provider || 'local'

  // ---- 设置页：AI 模型 -> 视频在线区 ----
  await page.goto(BASE + '/settings', { waitUntil: 'networkidle' })
  await page.getByText('AI 模型').first().click()
  // 视频行只有切到「在线」才会显示多账号入口（Settings.vue 在线区 <template v-else> 仅 provider==='online' 渲染）
  const videoRow = page.locator('.model-row').filter({ hasText: '默认视频模型' })
  if (origProvider !== 'online') {
    await videoRow.getByText('在线', { exact: true }).first().click()
    await page.waitForTimeout(300)
  }
  await page.waitForSelector('text=添加在线账号', { timeout: 15000 })
  const before = await page.locator('.mr-provider-card').count()
  assert(before >= 1, '视频在线区默认有主账号行 before=' + before)
  const beforeBackend = (st?.data?.settings?.modelSettings?.video?.onlineProviders || []).length

  await page.getByRole('button', { name: '添加在线账号' }).click()
  await page.waitForTimeout(300)
  const after = await page.locator('.mr-provider-card').count()
  assert(after === before + 1, '添加账号后行数+1 before=' + before + ' after=' + after)

  const last = page.locator('.mr-provider-card').nth(after - 1)
  const pwInput = last.locator('input[type="password"]')
  await pwInput.click()
  await pwInput.pressSequentially(key)
  await page.getByRole('button', { name: '保存设置' }).click()
  // 轮询后端直到账号数 == 添加前+1（兼容冷启动后端 PATCH 提交较慢）
  let provs = []
  for (let i = 0; i < 20; i++) {
    const st2 = await getJSON(API + '/api/v1/settings')
    provs = (st2?.data?.settings?.modelSettings?.video?.onlineProviders) || []
    if (provs.length === beforeBackend + 1) break
    await new Promise((r) => setTimeout(r, 500))
  }
  assert(provs.length === beforeBackend + 1, `后端 onlineProviders 数量=${provs.length} 期望=${beforeBackend + 1}`)
  assert(provs.length === after, '后端 onlineProviders 数量=' + provs.length + ' 期望=' + after)
  assert(provs.filter(p => p.apiKey && p.apiKey.startsWith('ark-')).length >= 2, '至少 2 个账号配置了 key')

  // ---- 分镜编排：顶部「生成模型」下拉聚合展示 ----
  await page.goto(BASE + '/projects/' + PROJECT_ID + '/editor', { waitUntil: 'networkidle' })
  await page.waitForSelector('.fgrp:has(label:has-text("生成模型"))', { timeout: 15000 })
  await page.getByTitle('刷新在线模型列表').click()
  await page.waitForTimeout(6000)

  await page.locator('.fgrp:has(label:has-text("生成模型")) .el-select').click()
  await page.locator('.el-select-dropdown__item', { hasText: 'doubao-seedance' }).first().waitFor({ state: 'visible', timeout: 25000 })
  const onlineCount = await page.locator('.el-select-dropdown__item:has-text("doubao-seedance")').count()
  assert(onlineCount >= 6, '下拉在线模型数=' + onlineCount + ' (>=6)')

  // 多账号来源合并标注（label 形如 "...（主账号/附加账号2）" 含 "/"）
  const merged = await page.locator('.el-select-dropdown__item:has-text("/")').count()
  assert(merged >= 6, '多账号来源合并标注(含/)数=' + merged + ' (>=6，证明多链接聚合)')

  // 清理：删除测试添加的账号，并还原 provider（保持用户设置干净）
  try {
    await page.goto(BASE + '/settings', { waitUntil: 'networkidle' })
    await page.getByText('AI 模型').first().click()
    const vr2 = page.locator('.model-row').filter({ hasText: '默认视频模型' })
    // 若本测试把 provider 从非 online 切到了 online，先删账号、再还原回原 provider 再保存
    await page.waitForSelector('text=添加在线账号', { timeout: 15000 })
    const delBtns = page.locator('.mr-provider-card .el-button:has-text("删除")')
    const delCount = await delBtns.count()
    if (delCount > 1) {
      await delBtns.nth(delCount - 1).click()
    }
    if (origProvider !== 'online') {
      await vr2.getByText('本地', { exact: true }).first().click()
    }
    await page.getByRole('button', { name: '保存设置' }).click()
    await page.waitForTimeout(1000)
    console.log('CLEANUP_DONE providers_before_delete=' + delCount + ' origProvider=' + origProvider)
  } catch (e) {
    console.error('CLEANUP_WARN', e.message)
  }

  assert(pageErrors.length === 0, '无 JS 运行时异常 errors=' + pageErrors.length)
  if (pageErrors.length) console.error('PAGE_ERRORS', pageErrors.slice(0, 5))
} catch (e) {
  console.error('SCRIPT_ERROR', e.message)
  failures++
} finally {
  await browser.close()
}

if (failures > 0) { console.error('E2E_FAILURE count=' + failures); process.exit(1) }
console.log('E2E_ALL_PASS')
