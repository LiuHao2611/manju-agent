// 创意工坊·会话笔记契约验证（2026-09-15）
//
// 回归根因：src/api.js 的 creativeSessionNoteDelete 原先漏传 session_id，
// 拼成 '/creative/session/notes/<note_id>'（缺 sid 段）→ 后端 404，
// Workbench 的 delNote / toggleNotePin 调用后笔记删不掉 / 置顶失效。
// 修复后 creativeSessionNoteDelete(sid, noteId) 拼出正确路径。
//
// 本测试只走 HTTP（不烧模型），验证：
//   1) 新增笔记 → 200，列表含该笔记；
//   2) 旧错误路径（缺 sid 段）DELETE 必 404（证明回归根因真实存在）；
//   3) 修复后正确路径 DELETE → 200，列表不再含该笔记（删除生效）；
//   4) 置顶 PUT（正确路径）→ 200，笔记 pinned=1。
//
// 失败 → 退出码非 0；全过 → 打印 CREATIVE_NOTE_CONTRACT_OK。
import { chromium } from 'playwright'

const API = 'http://127.0.0.1:7788/api/v1'

const browser = await chromium.launch()
const ctx = await browser.newContext({ ignoreHTTPCache: true })
const page = await ctx.newPage()
const fail = (m) => { console.log('FAIL:', m); process.exitCode = 1 }
const step = (m) => console.log('· ' + m)

async function req(method, url, body) {
  const opt = { method, headers: { 'Content-Type': 'application/json' } }
  if (body !== undefined) opt.data = body
  const r = await page.request.fetch(API + url, opt)
  let json = null
  try { json = await r.json() } catch {}
  return { status: r.status(), json }
}

try {
  // 取一个已有会话（避免污染：用完删笔记即可，不删会话）
  const list = await req('GET', '/creative/session/list?limit=10')
  const items = ((list.json && (list.json.data || list.json).items) || [])
  if (!items.length) { fail('后端无创作会话，无法验证笔记契约'); await browser.close(); process.exit(process.exitCode || 0) }
  const sid = items[0].session_id
  step('target session: ' + sid)

  // 1) 新增
  const content = '契约测试笔记_' + Date.now()
  const add = await req('POST', `/creative/session/${sid}/notes`, { content, pinned: 0 })
  if (add.status !== 200) fail('新增笔记应 200，实际 ' + add.status + ' ' + JSON.stringify(add.json))
  const noteId = (add.json && (add.json.data || add.json).note_id)
  if (!noteId) fail('新增笔记未返回 note_id: ' + JSON.stringify(add.json))
  step('added note_id=' + noteId)

  // 2) 旧错误路径（缺 sid 段）→ 必 404
  const bad = await req('DELETE', `/creative/session/notes/${noteId}`)
  if (bad.status !== 404) fail('旧错误路径（缺 sid）应 404，实际 ' + bad.status)
  else step('旧错误路径（缺 sid）确为 404（根因复现）')

  // 3) 修复后正确路径 → 200，且列表不再含
  const del = await req('DELETE', `/creative/session/${sid}/notes/${noteId}`)
  if (del.status !== 200) fail('修复路径删除应 200，实际 ' + del.status + ' ' + JSON.stringify(del.json))
  else step('修复路径删除 200')
  const after = await req('GET', `/creative/session/${sid}/notes`)
  const left = ((after.json && (after.json.data || after.json).items) || [])
  if (left.some((n) => n.note_id === noteId)) fail('删除后列表仍含该笔记')
  else step('删除后列表已不含该笔记')

  // 4) 置顶 PUT（正确路径）
  const add2 = await req('POST', `/creative/session/${sid}/notes`, { content: '契约测试_置顶_' + Date.now() })
  const nid2 = (add2.json && (add2.json.data || add2.json).note_id)
  const pin = await req('PUT', `/creative/session/${sid}/notes/${nid2}`, { pinned: 1 })
  if (pin.status !== 200) fail('置顶应 200，实际 ' + pin.status)
  const after2 = await req('GET', `/creative/session/${sid}/notes`)
  const pinned = ((after2.json && (after2.json.data || after2.json).items) || []).find((n) => n.note_id === nid2)
  if (!pinned || !pinned.pinned) fail('置顶后笔记 pinned 不为真')
  else step('置顶 PUT 生效，pinned=' + pinned.pinned)
  // 清理
  await req('DELETE', `/creative/session/${sid}/notes/${nid2}`)

  if (!process.exitCode) console.log('CREATIVE_NOTE_CONTRACT_OK')
} catch (e) {
  fail('异常: ' + (e && e.stack || e))
} finally {
  await browser.close()
}
process.exit(process.exitCode || 0)
