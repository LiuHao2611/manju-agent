<script setup>
// 手机 SSH 控制端（2026-11-30）
//
// 挂载位置：官方机器人页（/qq-official）左侧活动栏的第二页。
// 通道：POST /api/phone/ssh → server/phone_ops.ssh_console —— 受控通道，
//   主机固定手机（pmos@192.168.0.50）、危险命令黑名单、全量审计落本机 D 盘。
//   sudo 口令由后端从 .env 读、只经 stdin 喂给 `sudo -S`，前端完全不接触。
//
// 三个和前端的约定：
//   1. cwd 由后端回传，前端存住下一条继续用 —— 否则 `cd` 完下一条就白输。
//   2. rc != 0 必须显式标红并带上 rc 值，不能把失败显示成「什么都没输出」。
//   3. 页面主题是浅色卡片风，这里不用终端黑底，用 var(--card)/等宽字体/细边框，
//      和周围卡片同一套 token（--line / --txt / --sub / --pur / --p5-red）。
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'

const HOST = 'pmos@sagit'
const MAX_ROWS = 600

const busy = ref(false)
const cmd = ref('')          // 当前输入（支持多行，Shift+Enter 换行）
const cwd = ref('~')
const rows = ref([])         // { id, kind: cmd|out|err|sys|meta, text }
const hist = ref([])         // 已提交过的命令（↑/↓ 翻阅）
const histIdx = ref(-1)
const box = ref(null)        // 滚动容器
const inputEl = ref(null)    // textarea
const lastMs = ref(null)     // 上次耗时
let seq = 0
let ctrlHeld = false

// ---- 提示符：把 /home/pmos 缩成 ~，避免长路径把输入行挤变形 ----
function shortCwd(p) {
  if (!p) return '~'
  if (p === '/home/pmos') return '~'
  if (p.startsWith('/home/pmos/')) return '~/' + p.slice('/home/pmos/'.length)
  return p
}
const promptText = computed(() => HOST + ':' + shortCwd(cwd.value) + '$')

// 欢迎面板：用户还没执行过任何命令时显示（sys 就绪提示不算，否则永远不出现）
const showWelcome = computed(() => !rows.value.some(r => r.kind === 'cmd' || r.kind === 'out' || r.kind === 'err'))

// ---- 快捷命令：只放只读/低危的，且都不在黑名单里 ----
const QUICK = [
  { k: 'rc-status default', t: '服务状态', i: 'pulse' },
  { k: 'df -h / /mnt/data17', t: '磁盘', i: 'disk' },
  { k: 'free -m', t: '内存', i: 'chip' },
  { k: 'dmesg | tail -20', t: '内核日志', i: 'doc' },
  { k: 'ip -br addr', t: '网卡', i: 'net' },
  { k: 'ps -o pid,etime,args | grep -E "bot.py|snowluma" | grep -v grep', t: '进程', i: 'list' },
  { k: 'sudo tail -n 20 /var/log/messages', t: 'syslog', i: 'log' },
]

function scrollEnd() {
  nextTick(() => {
    const e = box.value
    if (e) e.scrollTop = e.scrollHeight
  })
}

function push(kind, text, extra) {
  rows.value.push(Object.assign({ id: ++seq, kind, text: text == null ? '' : String(text) }, extra || {}))
  if (rows.value.length > MAX_ROWS) rows.value.splice(0, rows.value.length - MAX_ROWS)
  scrollEnd()
}

function clearAll() {
  rows.value = []
  lastMs.value = null
  push('sys', '屏幕已清空。输入 help 查看说明。')
}

function help() {
  push('sys', [
    '受控通道：主机固定手机，危险命令（reboot / 格式化 / 分区 / 停核心服务）会被后端拒绝。',
    'cd 会跨命令保持（提示符会跟着变）；sudo 的口令由后端注入，你直接写 sudo 即可。',
    'Enter 执行，Shift+Enter 换行（可粘贴多行脚本），↑/↓ 翻历史，Ctrl+L 清屏。',
    '需要重启机器人/服务请用本页的服务卡片按钮，不走这个控制台。',
  ].join('\n'))
}

async function run(text) {
  text = (text || '').replace(/\s+$/, '')
  if (!text.trim() || busy.value) return

  // 本地内建命令：不占一次 ssh
  const low = text.trim().toLowerCase()
  if (low === 'clear' || low === 'cls') { push('cmd', text, { prompt: promptText.value }); clearAll(); return }
  if (low === 'help') { push('cmd', text, { prompt: promptText.value }); help(); return }

  push('cmd', text, { prompt: promptText.value })
  hist.value.push(text)
  if (hist.value.length > 200) hist.value.shift()
  histIdx.value = -1
  cmd.value = ''
  resize()
  busy.value = true

  try {
    const r = await fetch('/api/phone/ssh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command: text, cwd: cwd.value }),
    })
    const d = await r.json()
    if (d.ok === false && d.blocked) {
      push('err', d.error || '命令被拒绝')
    } else if (d.ok === false) {
      push('err', d.error || '执行失败')
    } else {
      if (d.out) push('out', d.out)
      if (d.err) push('err', d.err)
      if (!d.out && !d.err) {
        push('meta', d.empty
          ? '（rc=' + d.rc + '，无任何输出。若预期有输出，再跑一次 —— 本机 ssh 偶发空 stdout）'
          : '（rc=' + d.rc + '，无输出）')
      } else if (d.rc !== 0) {
        push('meta', 'rc=' + d.rc + '（非 0，命令执行失败）')
      }
      if (d.cwd) cwd.value = d.cwd
      lastMs.value = d.elapsed_ms == null ? null : d.elapsed_ms
    }
  } catch (e) {
    push('err', '请求失败：' + (e && e.message ? e.message : e))
  } finally {
    busy.value = false
    nextTick(() => inputEl.value && inputEl.value.focus())
  }
}

function onKey(ev) {
  if (ev.key === 'Enter' && !ev.shiftKey) {
    ev.preventDefault()
    run(cmd.value)
    return
  }
  if (ev.key === 'ArrowUp') {
    if (!hist.value.length) return
    ev.preventDefault()
    if (histIdx.value < 0) histIdx.value = hist.value.length - 1
    else if (histIdx.value > 0) histIdx.value -= 1
    cmd.value = hist.value[histIdx.value] || ''
    resize()
    return
  }
  if (ev.key === 'ArrowDown') {
    if (histIdx.value < 0) return
    ev.preventDefault()
    histIdx.value += 1
    if (histIdx.value >= hist.value.length) { histIdx.value = -1; cmd.value = '' }
    else cmd.value = hist.value[histIdx.value] || ''
    resize()
  }
}

function resize() {
  nextTick(() => {
    const el = inputEl.value
    if (!el) return
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 132) + 'px'
  })
}

function onWinKey(ev) {
  if ((ev.ctrlKey || ev.metaKey) && (ev.key === 'l' || ev.key === 'L')) {
    ev.preventDefault()
    clearAll()
  }
}

onMounted(() => {
  // 不再 push 就绪 sys 行：欢迎面板已包含说明，留着会和面板叠在一起
  window.addEventListener('keydown', onWinKey)
  nextTick(() => inputEl.value && inputEl.value.focus())
})
onUnmounted(() => window.removeEventListener('keydown', onWinKey))
</script>

<template>
  <div class="ssh-wrap">
    <!-- 头部：图标块 + 标题/副标题 + 状态徽章 -->
    <div class="ssh-head">
      <div class="ssh-title">
        <span class="ssh-title-ico">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <rect x="2.8" y="4.2" width="18.4" height="15.6" rx="2.2" /><path d="M7 9.6l3.1 3.2L7 16" /><path d="M12.6 16h4.4" />
          </svg>
        </span>
        <div class="ssh-title-text">
          <b>SSH 控制端</b>
          <small>{{ HOST }} · 受控通道</small>
        </div>
        <span class="ssh-badge"><i :class="{ busy }"></i>{{ busy ? '执行中' : '已就绪' }}</span>
      </div>
      <div class="ssh-tools">
        <span class="ssh-ms" v-if="lastMs != null">{{ lastMs }} ms</span>
        <button class="ssh-btn" type="button" title="清屏（Ctrl+L）" @click="clearAll">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14" /></svg>
          清屏
        </button>
      </div>
    </div>

    <!-- 快捷命令条：带图标的 chip -->
    <div class="ssh-quick">
      <span class="ssh-quick-label">快捷</span>
      <button v-for="q in QUICK" :key="q.k" class="ssh-q" type="button"
              :title="q.k" :disabled="busy" @click="run(q.k)">
        <svg v-if="q.i === 'pulse'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12h4l3-7 4 14 3-7h4" /></svg>
        <svg v-else-if="q.i === 'disk'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="2.6" /><path d="M12 3v6" /></svg>
        <svg v-else-if="q.i === 'chip'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="1.8" /><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3" /></svg>
        <svg v-else-if="q.i === 'doc'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3h9l4 4v14H6z" /><path d="M14 3v5h5M9 13h7M9 17h7" /></svg>
        <svg v-else-if="q.i === 'net'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="6" rx="1.6" /><rect x="3" y="14" width="18" height="6" rx="1.6" /><circle cx="7" cy="7" r="1" fill="currentColor" stroke="none" /><circle cx="7" cy="17" r="1" fill="currentColor" stroke="none" /></svg>
        <svg v-else-if="q.i === 'list'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 6h13M8 12h13M8 18h13" /><circle cx="4.5" cy="6" r="1" fill="currentColor" stroke="none" /><circle cx="4.5" cy="12" r="1" fill="currentColor" stroke="none" /><circle cx="4.5" cy="18" r="1" fill="currentColor" stroke="none" /></svg>
        <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 3h11l3 3v15H5z" /><path d="M8 9h8M8 13h8M8 17h5" /></svg>
        {{ q.t }}
      </button>
    </div>

    <div ref="box" class="ssh-term" @click="inputEl && inputEl.focus()">
      <!-- 欢迎面板：无输出时展示，避免一大片空白 -->
      <div v-if="showWelcome && !busy" class="ssh-welcome">
        <span class="ssh-welcome-ico">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <rect x="2.8" y="4.2" width="18.4" height="15.6" rx="2.2" /><path d="M7 9.6l3.1 3.2L7 16" /><path d="M12.6 16h4.4" />
          </svg>
        </span>
        <h3>已连接到 {{ HOST }}</h3>
        <p>这是一条受控 SSH 通道：危险命令会被拦截，所有操作均记录审计。</p>
        <div class="ssh-welcome-tips">
          <div><kbd>Enter</kbd><span>执行命令</span></div>
          <div><kbd>Shift</kbd>+<kbd>Enter</kbd><span>换行（可粘贴多行脚本）</span></div>
          <div><kbd>↑</kbd><kbd>↓</kbd><span>翻阅历史命令</span></div>
          <div><kbd>Ctrl</kbd>+<kbd>L</kbd><span>清屏</span></div>
        </div>
        <p class="ssh-welcome-hint">点上方快捷按钮，或在下方输入命令开始 —— 输入 <code>help</code> 查看说明。</p>
      </div>
      <div v-for="r in rows" :key="r.id" class="ssh-row" :class="'is-' + r.kind">
        <pre v-if="r.kind === 'out' || r.kind === 'err'" class="ssh-pre">{{ r.text }}</pre>
        <div v-else-if="r.kind === 'cmd'" class="ssh-line">
          <span class="ssh-ps">{{ r.prompt }}</span> <span class="ssh-cmd">{{ r.text }}</span>
        </div>
        <div v-else class="ssh-line">{{ r.text }}</div>
      </div>
      <div v-if="busy" class="ssh-row is-meta"><div class="ssh-line">执行中…</div></div>
    </div>

    <div class="ssh-inputrow">
      <span class="ssh-prompt" :title="cwd">{{ promptText }}</span>
      <textarea
        ref="inputEl"
        v-model="cmd"
        class="ssh-input"
        rows="1"
        spellcheck="false"
        autocomplete="off"
        autocapitalize="off"
        placeholder="输入命令，Enter 执行"
        @keydown="onKey"
        @input="resize"
      ></textarea>
      <button class="ssh-run" type="button" :disabled="busy || !cmd.trim()" @click="run(cmd)">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m7 4 12 8-12 8z" /></svg>
        {{ busy ? '执行中' : '执行' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.ssh-wrap { flex:1; min-height:0; display:flex; flex-direction:column;
  border:1px solid var(--line); border-radius:12px; background:var(--card); overflow:hidden; }

/* ---- 头部：图标块 + 标题/副标题 + 状态徽章 + 工具 ---- */
.ssh-head { display:flex; align-items:center; gap:12px; padding:11px 14px;
  border-bottom:1px solid var(--line); }
.ssh-title { display:flex; align-items:center; gap:10px; min-width:0; }
.ssh-title-ico { width:36px; height:36px; flex-shrink:0; display:grid; place-items:center;
  border-radius:9px; background:var(--grad); color:#fff; box-shadow:0 2px 6px rgba(90,150,227,.28); }
.ssh-title-ico svg { width:19px; height:19px; }
.ssh-title-text { display:flex; flex-direction:column; gap:2px; min-width:0; }
.ssh-title-text b { font-size:14px; font-weight:600; color:var(--txt); letter-spacing:.2px; }
.ssh-title-text small { font-size:11px; color:var(--sub); white-space:nowrap; }
.ssh-badge { display:inline-flex; align-items:center; gap:5px; font-size:10.5px; padding:2px 8px;
  border-radius:20px; border:1px solid color-mix(in srgb, var(--green) 40%, transparent);
  background:color-mix(in srgb, var(--green) 10%, transparent); color:var(--green); margin-left:4px; }
.ssh-badge i { width:6px; height:6px; border-radius:50%; background:var(--green); }
.ssh-badge i.busy { background:var(--warn); }
.ssh-tools { margin-left:auto; display:flex; align-items:center; gap:8px; flex-shrink:0; }
.ssh-ms { font-size:11px; color:var(--sub); font-variant-numeric:tabular-nums; }
.ssh-btn { display:inline-flex; align-items:center; gap:5px; font-size:11.5px; padding:5px 10px;
  border-radius:7px; border:1px solid var(--line); background:var(--card-2); color:var(--txt);
  cursor:pointer; transition:var(--dur-fast); }
.ssh-btn svg { width:13px; height:13px; }
.ssh-btn:hover { border-color:var(--pur); color:var(--pur); }

/* ---- 快捷命令条 ---- */
.ssh-quick { display:flex; align-items:center; gap:6px; flex-wrap:wrap;
  padding:8px 12px; border-bottom:1px solid var(--line); background:var(--bg-2, var(--card)); }
.ssh-quick-label { font-size:10.5px; color:var(--sub); margin-right:2px; }
.ssh-q { display:inline-flex; align-items:center; gap:5px; font-size:11.5px; padding:3px 9px;
  border-radius:6px; border:1px solid var(--line); background:var(--card); color:var(--sub);
  cursor:pointer; transition:var(--dur-fast); white-space:nowrap; }
.ssh-q svg { width:13px; height:13px; }
.ssh-q:hover:not(:disabled) { color:var(--pur); border-color:var(--pur); }
.ssh-q:disabled { opacity:.45; cursor:default; }

/* ---- 输出区：等宽、可选中、滚到底 ---- */
.ssh-term { flex:1; min-height:0; overflow-y:auto; padding:10px 12px 14px;
  font-family:ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  font-size:12px; line-height:1.62; background:var(--card); }

/* 欢迎面板：无输出时的视觉锚点，避免大片空白 */
.ssh-welcome { display:flex; flex-direction:column; align-items:center; text-align:center;
  padding:36px 20px 28px; font-family:"Microsoft YaHei", "PingFang SC", system-ui, sans-serif; }
.ssh-welcome-ico { width:54px; height:54px; display:grid; place-items:center; border-radius:14px;
  background:var(--grad); color:#fff; box-shadow:0 4px 12px rgba(90,150,227,.3); }
.ssh-welcome-ico svg { width:27px; height:27px; }
.ssh-welcome h3 { margin:14px 0 5px; font-size:16px; font-weight:600; color:var(--txt); }
.ssh-welcome p { margin:0; font-size:12px; color:var(--sub); line-height:1.6; max-width:520px; }
.ssh-welcome-tips { display:grid; grid-template-columns:repeat(2,auto); gap:9px 22px;
  margin:20px 0 16px; padding:14px 20px; border:1px solid var(--line); border-radius:10px;
  background:var(--card-2); }
.ssh-welcome-tips > div { display:flex; align-items:center; gap:5px; font-size:11.5px; color:var(--sub); }
.ssh-welcome-tips kbd { font-family:inherit; font-size:10.5px; color:var(--txt); background:var(--card);
  border:1px solid var(--line); border-bottom-width:2px; border-radius:5px; padding:1px 6px; }
.ssh-welcome-hint { font-size:11.5px !important; }
.ssh-welcome code { font-family:ui-monospace, Menlo, Consolas, monospace; font-size:11px;
  color:var(--pur); background:color-mix(in srgb, var(--pur) 9%, var(--card));
  border:1px solid color-mix(in srgb, var(--pur) 25%, var(--line)); border-radius:4px; padding:1px 5px; }
.ssh-row { margin:0; }
.ssh-pre { margin:0; white-space:pre-wrap; word-break:break-word;
  color:var(--txt); font:inherit; }
.ssh-line { white-space:pre-wrap; word-break:break-word; }
/* 命令行：提示符主色、命令本体正常色，和纯输出区分开 */
.ssh-row.is-cmd { margin-top:7px; }
.ssh-row.is-cmd:first-child { margin-top:0; }
.ssh-ps { color:var(--pur); font-weight:600; }
.ssh-cmd { color:var(--txt); font-weight:600; }
.ssh-row.is-err .ssh-pre { color:var(--p5-red, var(--danger, #e5484d)); }
.ssh-row.is-sys .ssh-line { color:var(--sub); }
.ssh-row.is-meta .ssh-line { color:var(--sub); font-size:11.5px; }
.ssh-row + .ssh-row { margin-top:1px; }
.ssh-row.is-out { margin-top:2px; }

/* ---- 输入行 ---- */
.ssh-inputrow { display:flex; align-items:flex-end; gap:8px; padding:8px 12px;
  border-top:1px solid var(--line); background:var(--card-2); }
.ssh-prompt { flex-shrink:0; font-family:ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size:12px; color:var(--pur); line-height:1.6; padding-bottom:3px; max-width:46%;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.ssh-input { flex:1; min-width:0; resize:none; border:1px solid var(--line); border-radius:8px;
  background:var(--card); color:var(--txt); padding:5px 9px; line-height:1.55;
  font-family:ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size:12px;
  outline:none; transition:var(--dur-fast); max-height:132px; overflow-y:auto; }
.ssh-input:focus { border-color:var(--pur); box-shadow:0 0 0 3px color-mix(in srgb, var(--pur) 14%, transparent); }
.ssh-input::placeholder { color:var(--sub); opacity:.75; }
.ssh-run { display:inline-flex; align-items:center; gap:5px; flex-shrink:0; padding:5px 14px;
  border-radius:8px; border:1px solid var(--line); background:var(--card); color:var(--txt);
  font-size:12px; cursor:pointer; transition:var(--dur-fast); }
.ssh-run svg { width:13px; height:13px; }
.ssh-run:hover:not(:disabled) { border-color:var(--pur); color:var(--pur); }
.ssh-run:disabled { opacity:.5; cursor:default; }
</style>
