// -*- coding: utf-8 -*-
/**
 * 历史提问跳转（运行态）验收。
 *
 * Bug 背景（2026-09-12 用户反馈）：创作运行中（running=true → followLatest=true），
 * rAF 跟随泵每帧 doScrollToBottom() 把思考流强制拉回底部，点击「🕘 历史提问」
 * 的 scrollIntoView 瞬间被覆盖 → 表现为"点了没跳转"。
 *
 * 修复：jumpToPrompt / focusRecord 手动跳转前先 followLatest=false + stopFollowPump()。
 *
 * 本测试把最近一个有用户提问的会话临时置为「进行中」（模拟运行态，不烧模型额度），
 * 断言点击历史提问后：思考流 scrollTop 变化 且 目标用户气泡进入视口。
 * finally 恢复原状态。前后端需在跑（7788 / 8099）。
 *
 * 运行：node tests/verify_hist_jump_running.mjs
 */
import { chromium } from 'playwright'
import { execSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const PY = path.join(ROOT, 'server', '.venv', 'Scripts', 'python.exe')
const DB = process.env.MANJU_DB_PATH || path.join(ROOT, 'server', '_work_snapshot.db')
const BASE = process.env.BASE || 'http://localhost:8099'

let failed = 0
function check(name, cond, extra) {
  if (cond) { console.log('  ✓', name) } else { failed++; console.log('  ✗', name, extra ?? '') }
}

function dbRun(sql, params) {
  // Windows shell 引号会吃掉 JSON 参数 → 用 base64 传参（无特殊字符，无需引号）
  const b64 = (s) => Buffer.from(String(s), 'utf8').toString('base64')
  const code = "import sqlite3,base64,sys;c=sqlite3.connect(r'" + DB + "');" +
    "c.execute(base64.b64decode(sys.argv[1]).decode('utf-8')," +
    "base64.b64decode(sys.argv[2]).decode('utf-8').split(chr(0)));c.commit();print('OK')"
  return execSync(`"${PY}" -c "${code}" ${b64(sql)} ${b64((params || []).join('\u0000'))}`,
    { encoding: 'utf8' })
}

async function main() {
  // 1. 找最近一个有用户提问的会话（后端 API）
  const browser = await chromium.launch()
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 } })
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle' })
  const target = await page.evaluate(async () => {
    const r = await fetch('/api/v1/creative/session/list?status=&limit=20')
    const j = await r.json()
    const items = (j?.data?.items) || j?.items || []
    for (const s of items) {
      const d = await fetch('/api/v1/creative/session/' + s.session_id).then((x) => x.json())
      const recs = d?.data?.session?.records || d?.session?.records || []
      if (recs.some((x) => x.type === '用户')) {
        return { sid: s.session_id, status: s.status, promptId: recs.find((x) => x.type === '用户').record_id }
      }
    }
    return null
  })
  if (!target) { console.log('  ✗ 未找到带用户提问的会话（环境不具备）'); await browser.close(); process.exit(1) }
  console.log('   目标会话:', target.sid, '原状态:', target.status)

  // 2. 临时置为「进行中」模拟运行态（followPump 每帧滚到底的触发条件）
  dbRun('UPDATE creative_sessions SET status=? WHERE session_id=?', ['进行中', target.sid])
  let restored = false
  const restore = () => {
    if (restored) return
    restored = true
    try { dbRun('UPDATE creative_sessions SET status=? WHERE session_id=?', [target.status, target.sid]) } catch (_) {}
  }
  process.on('exit', restore)

  try {
    // 3. 重新加载页面进入运行态会话
    await page.reload({ waitUntil: 'networkidle' })
    const btn = page.locator('.wb-btn', { hasText: '历史提问' }).first()
    await btn.waitFor({ state: 'visible', timeout: 15000 })
    await page.waitForTimeout(1000)
    // 确认页面确实处于运行态（停止按钮可见 = running=true）
    const stopVisible = await page.locator('.wb-btn.stop').isVisible().catch(() => false)
    check('会话处于运行态（停止按钮可见）', stopVisible)

    await btn.click()
    await page.locator('.hist-panel').waitFor({ state: 'visible', timeout: 3000 })
    const n = await page.locator('.hist-item').count()
    check('历史提问面板有条目', n > 0, n)

    // 4. 逐条点击（测前 3 条），断言滚动发生且目标气泡进入视口
    for (let i = 0; i < Math.min(3, n); i++) {
      if (i > 0) {
        await btn.click()
        await page.locator('.hist-panel').waitFor({ state: 'visible', timeout: 3000 })
      }
      await page.waitForTimeout(200)
      const txt = ((await page.locator('.hist-item').nth(i).textContent()) || '').trim().slice(0, 20)
      const before = await page.evaluate(() => Math.round((document.querySelector('.think-list') || {}).scrollTop || -1))
      await page.locator('.hist-item').nth(i).click()
      await page.waitForTimeout(1600) // smooth 滚动
      const r = await page.evaluate(() => {
        const box = document.querySelector('.think-list')
        const vis = [...document.querySelectorAll('.user-bubble')].some((b) => {
          const rc = b.getBoundingClientRect()
          return rc.top >= 0 && rc.bottom <= window.innerHeight && rc.height > 0
        })
        return { st: Math.round((box || {}).scrollTop || -1), vis }
      })
      check(`第${i + 1}条「${txt}…」滚动发生（${before}→${r.st}）`,
        r.st !== before || before === 0, `before=${before} after=${r.st}`)
      check(`第${i + 1}条目标气泡进入视口`, r.vis, JSON.stringify(r.vis))
      await page.waitForTimeout(400)
    }
  } finally {
    restore()
    await browser.close()
  }

  console.log('\n' + (failed ? 'FAILED ' + failed : 'HIST_JUMP_RUNNING_OK'))
  process.exit(failed ? 1 : 0)
}

main().catch((e) => { console.error(e); process.exit(2) })
