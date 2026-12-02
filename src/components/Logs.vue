<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { logList, logContent, logPack, qqBridgeLogs } from '../api.js'

const logs = ref([])
const loadingList = ref(false)
const selected = ref('')
const content = ref('')
const loadingContent = ref(false)
const totalLines = ref(0)
const returnedLines = ref(0)
// 当前查看文件的绝对路径（后端 /logs/{name} 返回，便于右上角展示 + 一键复制）
const currentPath = ref('')

// 目录切换：app = 主项目日志；qq = qq_bridge 机器人日志
const dir = ref('')
const DIR_TABS = [
  { key: '', label: '主项目' },
  { key: 'qq', label: 'QQ 机器人' },
]

// 搜索条件（前端即时过滤 + 高亮，单一搜索框）
const tailN = ref(300)
const grep = ref('')

// 中文备注开关（持久化到 localStorage；默认开）
const showZh = ref(true)
try {
  if (typeof localStorage !== 'undefined' && localStorage.getItem('logShowZh') === '0') {
    showZh.value = false
  }
} catch {}
watch(showZh, (v) => { try { localStorage.setItem('logShowZh', v ? '1' : '0') } catch {} })

// ---- 中文翻译字典 ----
// 覆盖 loguru 级别、NoneBot / NapCat 常见 event、action、simple_log、模块路径、HTTP / WebSocket / OOM 等
// 顺序按命中频度（先具体再通用）
const ZH_RULES = [
  // loguru 级别
  [/\|\s*WARNING\s*\|/g, '日志级别: 警告'],
  [/\|\s*ERROR\s*\|/g, '日志级别: 错误'],
  [/\|\s*INFO\s*\|/g, '日志级别: 信息'],
  [/\|\s*DEBUG\s*\|/g, '日志级别: 调试'],
  [/\bTraceback \(most recent call last\)/g, 'Python 异常堆栈开始'],
  // 通用网络 / 资源
  [/\bOOM\b/g, 'OOM(内存/显存溢出)'],
  [/\bWebSocket\b/g, 'WebSocket(长连接协议)'],
  [/ws:\/\/\S+/g, 'WebSocket 地址'],
  [/\bHTTP\s+(\d{3})\b/g, 'HTTP 状态码 $1'],
  // NoneBot / NapCat 协议
  [/\bonebot11\b/g, 'OneBot11 协议'],
  [/\bNapCat\b/g, 'NapCat(QQ 协议框架)'],
  [/forwardBotGroupMessages/g, '转发机器人群消息开关'],
  [/self_id=(\d+)/g, '机器人自身 QQ=$1'],
  [/reconnectInterval=(\d+)/g, 'NapCat 重连间隔 $1ms'],
  // event 类型
  [/event=connector_attached\b/g, '事件: 客户端已连接'],
  [/event=connector_detached\b/g, '事件: 客户端已断开'],
  [/event=action_invoked\b/g, '事件: 动作被调用'],
  [/event=handle_action\b/g, '事件: 处理动作'],
  [/relate\(\s*(\d+)\s*,\s*error[^)]*\)/g, '关联(关系 $1, 失败)'],
  [/relate\(\s*(\d+)\s*,\s*success[^)]*\)/g, '关联(关系 $1, 成功)'],
  [/relate\(\s*(\d+)\s*,\s*info[^)]*\)/g, '关联(关系 $1, 信息)'],
  [/relate\(\s*(\d+)\s*,\s*recover[^)]*\)/g, '关联(关系 $1, 已恢复)'],
  // action 类型
  [/action:global_log\b/g, '动作: 全局日志'],
  [/action:media_blocked\b/g, '动作: 媒体被屏蔽'],
  [/action:action_invalid\b/g, '动作: 事件无效'],
  [/action:action_finish\b/g, '动作: 事件结束'],
  [/action:action_invoked\b/g, '动作: 事件被调用'],
  // simple_log 类型
  [/simple_log:global_log\b/g, '简单日志: 全局日志'],
  [/simple_log:media_blocked\b/g, '简单日志: 媒体被屏蔽'],
  [/simple_log:action_invalid\b/g, '简单日志: 事件无效'],
  [/simple_log:action_finish\b/g, '简单日志: 事件结束'],
  // 模块路径
  [/events:config:event_loop:blocked task loop=\d+/g, '事件循环被阻塞（同步调用导致任务循环卡住）'],
  [/events:config:_entry_point_/g, '模块: 事件入口点_'],
  [/events:adapter\.bot\.connect\b/g, '模块: 适配器.机器人.连接'],
  // relate / status 详情
  [/with_status=(\d+)/g, 'with_status(状态码)=$1'],
  [/error\/recoverInternal\b/g, 'error/recoverInternal(错误/恢复内部)'],
  [/status,\s*fail\b/g, 'status: 失败'],
  [/status,\s*success\b/g, 'status: 成功'],
]

function zhNotesFor(text) {
  const notes = []
  for (const [re, note] of ZH_RULES) {
    re.lastIndex = 0
    const mt = re.exec(text)
    // 用捕获组填充 note 中的 $1 / $2（如 self_id=$1、relate(关系 $1, ...)）
    if (mt) notes.push(note.replace(/\$(\d)/g, (_, n) => mt[Number(n)] ?? ''))
  }
  return notes.length ? [...new Set(notes)].join('；') : ''
}

// ---- 文件名中文备注（左侧日志条目下方一行说明） ----
// 设计：先匹配「模块名 + 类型」最具体的规则，未命中走后缀兜底，再无则「应用日志」
const FILE_ZH_RULES = [
  // 主项目后端 7788
  [/^backend_console\.log$/, '主项目后端 7788 · 控制台输出（loguru 全量）'],
  [/^backend_err\.log$/, '主项目后端 7788 · 错误日志'],
  [/^backend\.err\.log$/, '主项目后端 7788 · 错误日志'],
  [/^backend\.err$/, '主项目后端 7788 · 错误输出'],
  [/^backend\.out\.log$/, '主项目后端 7788 · 标准输出'],
  [/^backend\.log$/, '主项目后端 7788 · 主进程 loguru'],
  // 前端 web_app.py 8099
  [/^frontend\.out\.log$/, '前端 web_app.py 8099 · 标准输出'],
  [/^web_app\.log$/, '前端 web_app.py · 主进程'],
  [/^web_console\.log$/, '前端 web · 控制台输出'],
  [/^web_err\.log$/, '前端 web · 错误输出'],
  // QQ 桥接 NoneBot（兼容下划线与点分隔两种命名）
  [/^qq_bridge_error\.log$/, 'QQ 桥接 NoneBot · 错误日志'],
  [/^qq_bridge\.error\.log$/, 'QQ 桥接 NoneBot · 错误日志'],
  [/^qq_bridge\.log$/, 'QQ 桥接 NoneBot · 主进程 loguru'],
  [/^qq_bridge\.err$/, 'QQ 桥接 NoneBot · 错误输出'],
  [/^qq_bridge\.out$/, 'QQ 桥接 NoneBot · 标准输出'],
  // bot.py 启动器（start_bridge.ps1 / start_all.ps1 拉起）
  [/^bot_run\.log$/, 'bot.py · 启动运行日志'],
  [/^bot_out\.log$/, 'bot.py · 启动输出'],
  [/^bot\.err\.log$/, 'bot.py · 启动错误'],
  // NapCat QQ 协议层
  [/^napcat_launch\.log$/, 'NapCat 一键启动器（拉起 QQ 客户端）'],
  [/^napcat_boot\.err$/, 'NapCat 引导启动错误'],
  [/^napcat_boot\.log$/, 'NapCat 引导启动日志'],
  [/^napcat\.err$/, 'NapCat 错误输出'],
  // 桥接启动脚本
  [/^bridge_err\.log$/, '桥接启动脚本 · 错误'],
  [/^bridge\.err$/, '桥接启动脚本 · 错误'],
  [/^bridge\.log$/, '桥接启动脚本（start_bridge.ps1）'],
  // 端到端 / Node 测试
  [/^e2e_bridge\.out$/, '桥接 e2e 测试输出'],
  [/^n22_test\.err$/, 'Node22 测试错误'],
  [/^n22_test\.log$/, 'Node22 测试日志'],
  [/^node_test\.err$/, 'Node 测试错误'],
  [/^node_test\.log$/, 'Node 测试日志'],
  // 后缀兜底（出现未覆盖文件时给最简标签）
  [/\.err$/, '错误输出'],
  [/\.out$/, '标准输出'],
]
function fileZhNote(name) {
  const lower = name.toLowerCase()
  for (const [re, note] of FILE_ZH_RULES) {
    if (re.test(lower)) return note
  }
  return '应用日志'
}

async function loadList() {
  loadingList.value = true
  try {
    const r = await logList(dir.value)
    const items = r.logs || []
    logs.value = items
    if (!selected.value && logs.value.length) selected.value = logs.value[0].name
  } catch (e) {
    logs.value = []
    ElMessage.error('日志列表加载失败：' + (e.message || e))
  } finally {
    loadingList.value = false
  }
}

async function loadContent() {
  if (!selected.value) { content.value = ''; currentPath.value = ''; return }
  loadingContent.value = true
  try {
    // 仅按末尾行数拉取，搜索/过滤在前端实时完成（响应快、单搜索框）
    const r = await logContent(selected.value, { dir: dir.value, tail: tailN.value })
    content.value = r.text || ''
    totalLines.value = r.total_lines || 0
    returnedLines.value = r.returned_lines || 0
    currentPath.value = r.path || ''  // 后端返回的绝对路径，供右上角展示与复制
  } catch (e) {
    content.value = ''
    currentPath.value = ''
    ElMessage.error('读取失败：' + (e.message || e))
  } finally {
    loadingContent.value = false
  }
}

// 切换目录：重置选择并重新拉列表
function switchDir(key) {
  if (key === dir.value) return
  dir.value = key
  selected.value = ''
  content.value = ''
  grep.value = ''
  currentPath.value = ''
  loadList()
}

// ---- 日志行解析：行号 + 级别着色 + 关键词高亮 ----
function detectLevel(text) {
  const t = text.toLowerCase()
  if (/(error|err|traceback|exception|failed|失败|fatal|cannot|unable)/.test(t)) return 'error'
  if (/(warn|warning|警告)/.test(t)) return 'warn'
  if (/(^|\s)info(:|\s)/.test(t) || /\binfo\b/.test(t)) return 'info'
  if (/(^|\s)debug(:|\s)/.test(t) || /\bdebug\b/.test(t)) return 'debug'
  return 'normal'
}
function escapeHtml(s) {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}
function highlight(text, kw, withZh) {
  const safe = escapeHtml(text)
  let result = safe
  if (kw) {
    const lower = text.toLowerCase()
    const k = kw.toLowerCase()
    let idx = lower.indexOf(k)
    if (idx !== -1) {
      let out = ''
      let i = 0
      while (idx !== -1) {
        out += escapeHtml(text.slice(i, idx)) + '<mark>' + escapeHtml(text.slice(idx, idx + k.length)) + '</mark>'
        i = idx + k.length
        idx = lower.indexOf(k, i)
      }
      out += escapeHtml(text.slice(i))
      result = out
    }
  }
  if (withZh) {
    const notes = zhNotesFor(text)
    if (notes) {
      result += ' <span class="zh-note">// ' + escapeHtml(notes) + '</span>'
    }
  }
  return result
}
const lines = computed(() => {
  let raw = (content.value || '').split('\n')
  // 去掉末尾因换行产生的空行，避免多出一个空行号
  if (raw.length && raw[raw.length - 1] === '') raw = raw.slice(0, -1)
  // 真实行号：纯 tail 时首行 = 总行数 - 返回行数 + 1（grep 过滤时近似）
  const start = Math.max(1, totalLines.value - returnedLines.value + 1)
  return raw.map((text, i) => ({ no: start + i, text, level: detectLevel(text) }))
})
const displayLines = computed(() => {
  const kw = grep.value.trim().toLowerCase()
  if (!kw) return lines.value
  return lines.value.filter((l) => l.text.toLowerCase().includes(kw))
})
const matchCount = computed(() => displayLines.value.length)

watch(selected, () => { grep.value = ''; loadContent() })

// 搜索框输入即过滤；回车/点按刷新尾部
function onSearchInput() { /* displayLines 已响应式，无需额外操作 */ }


function fmtSize(n) {
  if (n < 1024) return n + ' B'
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB'
  return (n / 1024 / 1024).toFixed(2) + ' MB'
}
function fmtTime(t) {
  if (!t) return ''
  const d = new Date(t * 1000)
  const p = (x) => (x < 10 ? '0' + x : '' + x)
  return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes())
}

async function packAll() {
  try {
    await logPack([], dir.value)
    ElMessage.success('已打包全部日志开始下载')
  } catch (e) {
    ElMessage.error('打包失败：' + (e.message || e))
  }
}

// 复制当前展示区内容（按 grep 过滤后；纯原始文本，无 v-html 标签污染）
async function copyContent() {
  if (!displayLines.value.length) {
    ElMessage.warning('无内容可复制')
    return
  }
  const text = displayLines.value.map((l) => l.text).join('\n')
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      // 兜底：旧浏览器 / 非安全上下文
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      try { document.execCommand('copy') } catch {}
      document.body.removeChild(ta)
    }
    ElMessage.success(`已复制 ${displayLines.value.length} 行到剪贴板`)
  } catch (e) {
    ElMessage.error('复制失败：' + (e.message || e))
  }
}

// 一键复制当前文件绝对路径（右上角路径展示点击触发）
async function copyPath() {
  if (!currentPath.value) {
    ElMessage.warning('暂无路径')
    return
  }
  const text = currentPath.value
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      try { document.execCommand('copy') } catch {}
      document.body.removeChild(ta)
    }
    ElMessage.success('已复制路径')
  } catch (e) {
    ElMessage.error('复制失败：' + (e.message || e))
  }
}

// 下载当前日志文件为原始 .log（不依赖打包端点，单文件直接拉取）
async function downloadLog() {
  if (!selected.value) {
    ElMessage.warning('未选择文件')
    return
  }
  try {
    // tail=0 表示不限末尾行数；max_lines 500000 兜底防超大文件爆内存
    const r = await logContent(selected.value, { dir: dir.value, tail: 0, max_lines: 500000 })
    const text = r.text || ''
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = selected.value
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    const lines = text.split('\n').filter((s) => s !== '').length
    ElMessage.success(`已下载 ${selected.value}（${lines} 行）`)
  } catch (e) {
    ElMessage.error('下载失败：' + (e.message || e))
  }
}

onMounted(loadList)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h1>系统日志</h1>
        <p class="muted">本地服务日志可在线查看、搜索并打包发助手排查。所有日志均在 D 盘，绝不上 C 盘。切换标签可分别查看主项目与 QQ 机器人（qq_bridge）日志。</p>
      </div>
      <button class="btn" :disabled="!logs.length" @click="packAll">📦 打包当前目录日志</button>
    </div>

    <div class="dir-tabs">
      <button
        v-for="t in DIR_TABS" :key="t.key"
        class="dir-tab" :class="{ active: dir === t.key }"
        @click="switchDir(t.key)"
      >{{ t.label }}</button>
    </div>

    <div class="log-layout">
      <!-- 左：文件列表 -->
      <div class="log-list">
        <div class="ll-head">
          <span>日志文件</span>
          <button class="btn ghost sm" :disabled="loadingList" @click="loadList">刷新</button>
        </div>
        <div v-if="loadingList" class="empty sm">加载中…</div>
        <div v-else-if="!logs.length" class="empty sm">暂无日志</div>
        <div
          v-for="f in logs" :key="f.name"
          class="ll-item" :class="{ active: f.name === selected }"
          @click="selected = f.name"
        >
          <div class="ll-name">{{ f.name }}</div>
          <div class="ll-note">{{ fileZhNote(f.name) }}</div>
          <div class="ll-meta">{{ fmtSize(f.size) }} · {{ fmtTime(f.modified_at) }}</div>
        </div>
      </div>

      <!-- 右：内容查看 -->
      <div class="log-view">
        <div class="lv-bar">
          <span class="lv-name">{{ selected || '未选择' }}</span>
          <button
            v-if="currentPath"
            class="lv-path" type="button"
            :title="'点击复制绝对路径\n' + currentPath"
            @click="copyPath"
          >
            <span class="lv-path-icon" aria-hidden="true">📍</span>
            <span class="lv-path-text">{{ currentPath }}</span>
            <span class="lv-path-copy" aria-hidden="true">复制</span>
          </button>
          <span class="muted">共 {{ totalLines }} 行 / 展示 {{ returnedLines }} 行<span v-if="grep.trim()"> · 匹配 {{ matchCount }} 行</span></span>
          <div class="lv-tools">
            <el-input v-model="grep" size="small" placeholder="搜索关键字（即时高亮/过滤）" clearable style="width:240px"
              @input="onSearchInput" @keyup.enter="loadContent" />
            <label class="muted">末尾</label>
            <el-input-number v-model="tailN" :min="10" :max="5000" :step="50" size="small" controls-position="right" style="width:120px" />
            <label class="muted">行</label>
            <button class="btn sm" @click="loadContent" :disabled="loadingContent">查看</button>
            <span class="lv-sep" />
            <button class="btn sm" :class="{ 'on': showZh }" :title="showZh ? '中文备注：开（点击关闭）' : '中文备注：关（点击开启）'" @click="showZh = !showZh">中注 {{ showZh ? '开' : '关' }}</button>
            <button class="btn sm" @click="copyContent" :disabled="!displayLines.length">📋 复制</button>
            <button class="btn sm" @click="downloadLog" :disabled="!selected">⬇ 下载</button>
          </div>
        </div>
        <div v-if="content" class="lv-body">
          <div class="line" :class="l.level" v-for="l in displayLines" :key="l.no">
            <span class="ln">{{ l.no }}</span>
            <span class="txt" v-html="highlight(l.text, grep, showZh)"></span>
          </div>
        </div>
        <div v-else-if="loadingContent" class="empty">读取中…</div>
        <div v-else-if="grep.trim() && !displayLines.length" class="empty">当前内容无匹配「{{ grep }}」</div>
        <div v-else class="empty">选择左侧日志文件查看内容</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 16px; }
.page-head p { margin: 4px 0 0; font-size: 12px; max-width: 720px; }
.dir-tabs { display: flex; gap: 8px; margin-bottom: 14px; }
.dir-tab { padding: 7px 16px; border-radius: 9px; border: 1px solid var(--line); background: var(--card); color: var(--muted); cursor: pointer; font-size: 13px; font-weight: 600; transition: all .15s; }
.dir-tab:hover { color: var(--text); }
.dir-tab.active { background: var(--pur); color: #fff; border-color: var(--pur); }
.log-layout { display: grid; grid-template-columns: 280px 1fr; gap: 16px; align-items: start; }
.log-list { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 12px; max-height: 70vh; overflow: auto; }
.ll-head { display: flex; align-items: center; justify-content: space-between; font-weight: 700; margin-bottom: 8px; font-size: 13px; }
.ll-item { padding: 9px 10px; border-radius: 9px; cursor: pointer; border: 1px solid transparent; margin-bottom: 4px; }
.ll-item:hover { background: var(--card-2); }
.ll-item.active { background: var(--card-2); border-color: var(--pur); }
.ll-name { font-size: 13px; font-weight: 700; word-break: break-all; }
.ll-note { font-size: 11px; color: var(--pur); margin-top: 3px; line-height: 1.4; font-weight: 600; }
.ll-meta { font-size: 11px; color: var(--muted); margin-top: 2px; }
.log-view { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 12px; }
.lv-bar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
.lv-name { font-weight: 800; font-size: 14px; }
.lv-path {
  display: inline-flex; align-items: center; gap: 6px;
  margin-left: 12px;
  max-width: 520px;
  padding: 5px 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--card-2);
  color: var(--text);
  font-size: 11.5px;
  font-family: ui-monospace, Menlo, Consolas, monospace;
  cursor: pointer;
  user-select: text;
  -webkit-user-select: text;
  transition: all .15s;
}
.lv-path:hover { border-color: var(--pur); background: rgba(120, 119, 198, .12); }
.lv-path:active { transform: translateY(1px); }
.lv-path-icon { font-size: 13px; flex-shrink: 0; }
.lv-path-text {
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  direction: rtl;  /* 让路径末尾（文件名）始终可见，路径开头省略 */
  text-align: left;
  flex: 1; min-width: 0;
}
.lv-path-copy {
  flex-shrink: 0; font-size: 10px; font-weight: 700;
  color: var(--pur);
  padding: 2px 6px;
  border-radius: 4px;
  background: rgba(120, 119, 198, .15);
  font-family: inherit;
}
.lv-tools { margin-left: auto; display: flex; align-items: center; gap: 6px; }
.lv-sep { width: 1px; height: 20px; background: var(--line); margin: 0 4px; }
.btn.on { background: var(--pur); color: #fff; border-color: var(--pur); }
.lv-body { background: #0e1015; color: #d8e0ea; border-radius: 10px; padding: 8px 0; font-size: 12px;
  line-height: 1.55; max-height: 64vh; overflow: auto; font-family: ui-monospace, Menlo, Consolas, monospace; }
.line { display: flex; gap: 12px; padding: 0 12px; border-radius: 4px; }
.line:hover { background: rgba(255,255,255,.04); }
.ln { color: #5a6573; text-align: right; min-width: 52px; flex-shrink: 0; user-select: none; }
.txt { flex: 1; white-space: pre-wrap; word-break: break-word; user-select: text; -webkit-user-select: text; }
.zh-note { color: #6dd47e; font-style: italic; margin-left: 8px; font-size: 11px; opacity: .92; user-select: text; -webkit-user-select: text; }
.lv-body mark { background: #ffd24d; color: #1a1a1a; border-radius: 2px; padding: 0 1px; }
.line.error { background: rgba(255,107,107,.08); }
.line.error .txt { color: #ff6b6b; }
.line.warn { background: rgba(245,197,66,.07); }
.line.warn .txt { color: #f5c542; }
.line.info .txt { color: #9fd3ff; }
.line.debug .txt { color: #8a93a3; }
.lv-body mark { background: #ffd24d; color: #1a1a1a; border-radius: 2px; padding: 0 1px; }
.empty { padding: 30px; text-align: center; color: var(--muted); font-size: 13px; }
.empty.sm { padding: 14px; }
</style>
