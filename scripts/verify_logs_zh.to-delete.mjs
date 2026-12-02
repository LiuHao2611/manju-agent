// 验证 Logs.vue 的两条中文备注逻辑：
// ① 日志行内容 ZH_RULES + zhNotesFor（带捕获组 $1 填充）
// ② 文件名 FILE_ZH_RULES + fileZhNote（左侧条目下方一行）
// 直接从 Logs.vue 提取两份规则，避免与源码不一致
import { readFileSync } from 'fs'
const src = readFileSync('D:/AI/manju_agent/src/components/Logs.vue', 'utf8')
function extract(name) {
  const re = new RegExp('const ' + name + ' = (\\[[\\s\\S]*?\\n\\])')
  const m = src.match(re)
  if (!m) { console.error(name + ' not found'); process.exit(1) }
  return eval(m[1])
}
const ZH_RULES = extract('ZH_RULES')
const FILE_ZH_RULES = extract('FILE_ZH_RULES')

function zhNotesFor(text) {
  const notes = []
  for (const [re, note] of ZH_RULES) { re.lastIndex = 0; const mt = re.exec(text); if (mt) notes.push(note.replace(/\$(\d)/g, (_, n) => mt[Number(n)] ?? '')) }
  return notes.length ? [...new Set(notes)].join('；') : ''
}
function fileZhNote(name) {
  const lower = name.toLowerCase()
  for (const [re, note] of FILE_ZH_RULES) { if (re.test(lower)) return note }
  return '应用日志'
}

// ============== ① 日志行内容 ZH 验证 ==============
const lineTests = [
  '2026-09-06 21:00:11 | WARNING | events:config:event_loop:blocked task loop=9',
  'WARNING | events:config:_entry_point_ | global:relate(900, error/recoverInternal)',
  'INFO | event=connector_attached self_id=3858741376',
  'ERROR | events:adapter.bot.connect failed to connect',
  'DEBUG | action:media_blocked',
  'INFO | simple_log:global_log status, success with_status=1',
  '2026-09-06 21:05:00 | INFO | NapCat forwardBotGroupMessages reconnectInterval=5000',
]
let lineOk = 0
console.log('=== ① 日志行内容中文备注 ===')
for (const t of lineTests) {
  const n = zhNotesFor(t)
  console.log('原文: ' + t)
  console.log('备注: // ' + n + '\n')
  if (n) lineOk++
}
console.log(`行命中: ${lineOk}/${lineTests.length}\n`)

// ============== ② 文件名 ZH 验证 ==============
// 来自 logs/backend.log（主项目 logs/）与 qq_bridge/{logs,}/ 的真实文件
const fileTests = [
  ['backend_console.log', '主项目后端 7788 · 控制台输出（loguru 全量）'],
  ['backend.log', '主项目后端 7788 · 主进程 loguru'],
  ['backend_err.log', '主项目后端 7788 · 错误日志'],
  ['backend.err.log', '主项目后端 7788 · 错误日志'],
  ['backend.err', '主项目后端 7788 · 错误输出'],
  ['backend.out.log', '主项目后端 7788 · 标准输出'],
  ['frontend.out.log', '前端 web_app.py 8099 · 标准输出'],
  ['web_app.log', '前端 web_app.py · 主进程'],
  ['web_console.log', '前端 web · 控制台输出'],
  ['web_err.log', '前端 web · 错误输出'],
  ['qq_bridge_error.log', 'QQ 桥接 NoneBot · 错误日志'],
  ['qq_bridge.error.log', 'QQ 桥接 NoneBot · 错误日志'],
  ['qq_bridge.log', 'QQ 桥接 NoneBot · 主进程 loguru'],
  ['qq_bridge.err', 'QQ 桥接 NoneBot · 错误输出'],
  ['qq_bridge.out', 'QQ 桥接 NoneBot · 标准输出'],
  ['bot_run.log', 'bot.py · 启动运行日志'],
  ['bot_out.log', 'bot.py · 启动输出'],
  ['bot.err.log', 'bot.py · 启动错误'],
  ['napcat_launch.log', 'NapCat 一键启动器（拉起 QQ 客户端）'],
  ['napcat_boot.err', 'NapCat 引导启动错误'],
  ['napcat_boot.log', 'NapCat 引导启动日志'],
  ['napcat.err', 'NapCat 错误输出'],
  ['bridge_err.log', '桥接启动脚本 · 错误'],
  ['bridge.err', '桥接启动脚本 · 错误'],
  ['bridge.log', '桥接启动脚本（start_bridge.ps1）'],
  ['e2e_bridge.out', '桥接 e2e 测试输出'],
  ['n22_test.err', 'Node22 测试错误'],
  ['n22_test.log', 'Node22 测试日志'],
  ['node_test.err', 'Node 测试错误'],
  ['node_test.log', 'Node 测试日志'],
]
let fileOk = 0
const fileFail = []
console.log('=== ② 文件名中文备注 ===')
for (const [name, expected] of fileTests) {
  const got = fileZhNote(name)
  const pass = got === expected
  console.log((pass ? 'OK  ' : 'FAIL') + '  ' + name.padEnd(28) + ' → ' + got + (pass ? '' : '   期望: ' + expected))
  if (pass) fileOk++
  else fileFail.push([name, got, expected])
}
console.log(`\n文件名命中: ${fileOk}/${fileTests.length}`)

const allPass = lineOk === lineTests.length && fileOk === fileTests.length
console.log(allPass ? '\n[全部通过]' : '\n[存在失败项]')
process.exit(allPass ? 0 : 2)