<script setup>
// 手机 WiFi 管理（官方页第三个页签）—— 视觉三次重做：Windows 11 / Fluent 2 设置页语言
//
// 设计来源：Microsoft Fluent Design（learn.microsoft.com/windows/apps/design）
//   * 圆角几何：顶层容器 8px、控件 4px；
//   * Mica 材质：半透明中性卡片 + 轻 backdrop-blur；
//   * 字阶：Segoe UI Variable / 标题-副标题-正文-说明 六级；
//   * 系统强调色：克制的蓝（亮色 #0067c0 / 暗色 #4cc2ff），只在选中/主操作/信号上出现；
//   * 弹簧缓动：hover / 展开用 cubic-bezier 轻微位移，不做花哨渐变。
//   刻意去掉上一版的 Material 式大紫渐变（那不像 Win11）。
// 交互守门（勿动 class）：.wf-hero/.wf-hero-ssid/.wf-badge、.wf-metric×4、.wf-net、
//   .wf-link、.wf-netlist(自身滚)、.wf-pwinput(列表顶+聚焦)、.wf-card-title small(扫描于)。
//
// 通道：POST /api/phone/wifi → server/phone_ops.wifi_status / wifi_connect。
//   * 链路固定为这台手机的 WiFi / USB 两个地址，前端只能选，不能填任意 host；
//   * 连接名白名单由后端校验，密码只经请求体交给 nmcli、不回显、不进日志；
//   * 来源门禁与 SSH 控制端共用（默认只许本机）。
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'

const LINKS = [
  { v: 'auto', t: '自动', ip: '智能选择', icon: 'magic' },
  { v: 'wifi', t: 'WiFi', ip: '192.168.0.50', icon: 'wifi' },
  { v: 'usb', t: 'USB 救急', ip: '172.16.42.1', icon: 'usb' },
]

const link = ref('auto')
const busy = ref(false)
const data = ref(null)          // wifi_status 返回体
const err = ref('')
const msg = ref('')             // 一行操作回执
const msgKind = ref('ok')       // ok | err
const connecting = ref('')      // 正在连接的 SSID（行内 spinner）
let pollTimer = null
const POLL_MS = 15000

// Win11 内核①：主开关是真控件 —— 控制「显示可用网络」列表显隐（不是装饰）
const showNetworks = ref(true)
// Win11 内核②：逐级披露 —— 网络行默认收起，点 chevron 才展开细节
const expandedSsid = ref('')
function toggleRow(ssid) { expandedSsid.value = expandedSsid.value === ssid ? '' : ssid }

const query = ref('')
const sortBy = ref('signal')    // signal | name
const SORTS = [
  { v: 'signal', t: '信号' },
  { v: 'name', t: '名称' },
]

const pending = ref(null)
const pwBusy = ref(false)

// 重启手机：两步确认（先点按钮→弹对话框→输入 REBOOT 或点确认），后端还有 armed 闸
const rebootOpen = ref(false)
const rebootArmed = ref(false)   // 对话框里的确认勾选
const rebootBusy = ref(false)
const diagOpen = ref(false)
const diagBusy = ref(false)
const diag = ref(null)           // connect_diagnose 返回体

function openReboot() { rebootArmed.value = false; rebootOpen.value = true; setMsg('') }
function closeReboot() { rebootOpen.value = false }

const networks = computed(() => data.value?.networks || [])
const wlan = computed(() => (data.value?.devices || []).find(d => d.device === 'wlan0'))
const savedSet = computed(() => new Set((data.value?.connections || []).map(c => c.name)))
const wifiReachable = computed(() => data.value?.wifi_reachable !== false)
const linked = computed(() => !!wlan.value && wlan.value.state === 'connected')
const currentSsid = computed(() => (wlan.value && wlan.value.connection) || '')
const signal = computed(() => {
  const hit = networks.value.find(n => n.in_use)
  return hit ? hit.signal : null
})
const secureCount = computed(() => networks.value.filter(n => n.security && n.security !== '--').length)

// 当前连接置顶；其余按所选排序。名称排序纯 A→Z，信号排序已保存优先。
const visibleNetworks = computed(() => {
  const q = query.value.trim().toLowerCase()
  const rows = networks.value.filter(n => !q || (n.ssid || '').toLowerCase().includes(q))
  const rank = n => (n.in_use ? 0 : 1)
  return rows.slice().sort((a, b) => {
    const r = rank(a) - rank(b)
    if (r) return r
    if (sortBy.value === 'name') return (a.ssid || '').localeCompare(b.ssid || '')
    const sa = savedSet.value.has(a.ssid) ? 1 : 0
    const sb = savedSet.value.has(b.ssid) ? 1 : 0
    if (sa !== sb) return sb - sa
    return (b.signal || 0) - (a.signal || 0)
  })
})

const savedNetworks = computed(() => {
  const hit = networks.value.filter(n => savedSet.value.has(n.ssid))
  return hit.slice().sort((a, b) => {
    if (a.in_use) return -1
    if (b.in_use) return 1
    return (b.signal || 0) - (a.signal || 0)
  })
})

function linkMeta(v) { return LINKS.find(l => l.v === v) || LINKS[0] }
function linkLabel(v) { return linkMeta(v).t }
function signalCls(n) { return n >= 65 ? 'sig-good' : n >= 35 ? 'sig-mid' : 'sig-low' }
function signalText(n) { return n >= 65 ? '优秀' : n >= 35 ? '一般' : n > 0 ? '较弱' : '无信号' }
function bars(n) { return n >= 75 ? 4 : n >= 50 ? 3 : n >= 25 ? 2 : n > 0 ? 1 : 0 }

function setMsg(text, kind = 'ok') {
  msg.value = text
  msgKind.value = kind
}

function scanTime(ts) {
  if (!ts) return '—'
  const d = new Date(ts * 1000)
  return d.toTimeString().slice(0, 8)
}

async function load(silent = false, force = false) {
  if (busy.value) return
  if (!silent) busy.value = true
  err.value = ''
  try {
    const r = await fetch('/api/phone/wifi', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'status', link: link.value, scan: true, force_scan: force }),
    })
    const j = await r.json()
    if (!j.ok && j.error) {
      err.value = j.error
    } else {
      data.value = j
      if (!silent) setMsg((force ? '已重新扫描' : '已刷新') + ' · 链路 ' + linkLabel(j.link)
                          + ' · ' + (j.networks || []).length + ' 个网络')
    }
  } catch (e) {
    err.value = '请求失败：' + (e && e.message ? e.message : e)
  } finally {
    busy.value = false
  }
}

function rescan() { load(false, true) }

function switchLink(v) {
  if (link.value === v) return
  link.value = v
  pending.value = null
  load(false)
}

async function connectSaved(name) {
  if (busy.value || pwBusy.value) return
  busy.value = true
  connecting.value = name
  err.value = ''
  setMsg('正在连接 ' + name + ' …')
  try {
    const r = await fetch('/api/phone/wifi', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'connect', link: link.value, name }),
    })
    const j = await r.json()
    if (j.ok) {
      setMsg('✓ 已连接 ' + name + '（' + linkLabel(j.link) + ' · ' + j.elapsed_ms + 'ms）')
      await load(true)
    } else {
      setMsg('✗ 连接失败：' + (j.error || ('rc=' + j.rc)), 'err')
    }
  } catch (e) {
    err.value = '请求失败：' + (e && e.message ? e.message : e)
  } finally {
    busy.value = false
    connecting.value = ''
  }
}

const listEl = ref(null)
const pwEl = ref(null)

function openPw(ssid) {
  pending.value = { ssid, password: '' }
  nextTick(() => {
    if (listEl.value) listEl.value.scrollTop = 0
    if (pwEl.value) pwEl.value.focus()
  })
}
function cancelPw() { pending.value = null }

async function connectNew() {
  if (!pending.value || pwBusy.value) return
  const ssid = pending.value.ssid
  const password = pending.value.password
  if (!password) { setMsg('请输入该网络的密码', 'err'); return }
  pwBusy.value = true
  connecting.value = ssid
  setMsg('正在连接 ' + ssid + ' …')
  try {
    const r = await fetch('/api/phone/wifi', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'connect', link: link.value, name: ssid, password }),
    })
    const j = await r.json()
    if (j.ok) {
      setMsg('✓ 已连接 ' + ssid + '（' + linkLabel(j.link) + '）')
      pending.value = null
      await load(true)
    } else {
      setMsg('✗ 连接失败：' + (j.error || ('rc=' + j.rc)), 'err')
    }
  } catch (e) {
    err.value = '请求失败：' + (e && e.message ? e.message : e)
  } finally {
    pwBusy.value = false
    connecting.value = ''
  }
}

async function doReboot() {
  if (rebootBusy.value || !rebootArmed.value) return
  rebootBusy.value = true
  try {
    const r = await fetch('/api/phone/wifi', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'reboot', armed: true, delay: 1 }),
    })
    const j = await r.json()
    if (j.ok && j.sent) {
      setMsg('✓ 重启命令已送达（USB 链路）。手机约 1~2 分钟重新上线，QQ 通道需 4~6 分钟')
      rebootOpen.value = false
      rebootArmed.value = false
    } else {
      setMsg('✗ 重启失败：' + (j.error || j.message || ('rc=' + j.rc)), 'err')
    }
  } catch (e) {
    setMsg('请求失败：' + (e && e.message ? e.message : e), 'err')
  } finally {
    rebootBusy.value = false
  }
}

async function doDiagnose() {
  if (diagBusy.value) return
  diagBusy.value = true
  diagOpen.value = true
  diag.value = null
  try {
    const r = await fetch('/api/phone/wifi', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'diagnose' }),
    })
    diag.value = await r.json()
  } catch (e) {
    diag.value = { ok: false, error: '请求失败：' + (e && e.message ? e.message : e) }
  } finally {
    diagBusy.value = false
  }
}

onMounted(() => {
  load(false)
  pollTimer = setInterval(() => load(true), POLL_MS)
})
onUnmounted(() => { if (pollTimer) clearInterval(pollTimer) })
</script>

<template>
  <div class="wf-wrap">
    <!-- Win11 设置页式命令栏：面包屑 + 标题 + 分段控件 + 操作 -->
    <div class="wf-head">
      <div class="wf-title">
        <span class="wf-title-ico">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M2.5 8.5a15 15 0 0 1 19 0" /><path d="M5.5 12a10.5 10.5 0 0 1 13 0" />
            <path d="M8.7 15.4a5.6 5.6 0 0 1 6.6 0" /><circle cx="12" cy="18.6" r="1.1" fill="currentColor" stroke="none" />
          </svg>
        </span>
        <div class="wf-title-text">
          <div class="wf-crumb">网络和 Internet <span>›</span> Wi-Fi</div>
          <b>Wi-Fi 管理</b>
        </div>
      </div>
      <div class="wf-tools">
        <div class="wf-links" role="group" aria-label="连接链路">
          <button v-for="l in LINKS" :key="l.v" type="button" class="wf-link"
                  :class="{ on: link === l.v }" :disabled="busy" :title="l.ip" @click="switchLink(l.v)">
            <svg v-if="l.icon === 'magic'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20 14 10" /><path d="m15 4 1 2 2 1-2 1-1 2-1-2-2-1 2-1z" /><path d="m6 5 .6 1.4L8 7l-1.4.6L6 9l-.6-1.4L4 7l1.4-.6z" /></svg>
            <svg v-else-if="l.icon === 'wifi'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 8.5a15 15 0 0 1 19 0" /><path d="M5.5 12a10.5 10.5 0 0 1 13 0" /><circle cx="12" cy="18.6" r="1.1" fill="currentColor" stroke="none" /></svg>
            <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="7" y="2.5" width="10" height="19" rx="2.2" /><path d="M10 5.5h4" /><path d="M10 18.5h4" /></svg>
            {{ l.t }}
          </button>
        </div>
        <button type="button" class="wf-btn wf-scan" :disabled="busy" title="主动重新扫描附近网络（约 5 秒）" @click="rescan">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7" /><path d="M20 5v6h-6" /></svg>
          <span>{{ busy ? '扫描中…' : '重新扫描' }}</span>
        </button>
      </div>
    </div>

    <div v-if="err" class="wf-alert">{{ err }}</div>
    <div v-if="data && !wifiReachable" class="wf-alert">
      ⚠ 手机 WiFi 当前不可达（192.168.0.50 连不上）。请插上 USB 线并把链路切到
      <b>USB 救急</b>，即可在断网状态下重连 WiFi。
    </div>
    <div v-if="!data && !err" class="wf-empty">正在读取手机网络状态…</div>

    <div v-if="data" class="wf-body">
      <!-- 主连接卡：Win11 中性卡片（非大渐变），左侧 Fluent 图标 + 标题层级，右侧 Win11 开关 + 信号 -->
      <div class="wf-hero" :class="{ offline: !linked }">
        <span class="wf-hero-ico">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M2.5 8.5a15 15 0 0 1 19 0" /><path d="M5.5 12a10.5 10.5 0 0 1 13 0" />
            <path d="M8.7 15.4a5.6 5.6 0 0 1 6.6 0" /><circle cx="12" cy="18.6" r="1.1" fill="currentColor" stroke="none" />
          </svg>
        </span>
        <div class="wf-hero-main">
          <div class="wf-hero-top">
            <span class="wf-hero-label">当前连接</span>
            <span class="wf-badge" :class="linked ? 'badge-ok' : 'badge-off'">
              <i></i>{{ linked ? '已连接' : '未连接' }}
            </span>
          </div>
          <div class="wf-hero-ssid">{{ currentSsid || '未连接任何网络' }}</div>
          <div class="wf-hero-meta">
            <span>sagit</span><em>·</em><span>wlan0</span><em>·</em><span>5GHz</span>
            <span v-if="signal != null" class="wf-hero-quality" :class="signalCls(signal)">{{ signalText(signal) }}</span>
          </div>
        </div>
        <div class="wf-hero-signal" v-if="signal != null">
          <div class="wf-arc" :class="signalCls(signal)">
            <svg viewBox="0 0 120 66" aria-hidden="true">
              <path class="arc-bg" d="M10 60 A50 50 0 0 1 110 60" />
              <path class="arc-fg" :stroke-dasharray="(signal / 100 * 157) + ' 157'" d="M10 60 A50 50 0 0 1 110 60" />
            </svg>
            <span class="wf-arc-num">{{ signal }}<small>%</small></span>
          </div>
          <div class="wf-arc-label">信号强度</div>
        </div>
        <!-- Win11「Wi-Fi」主开关：真控件，控制下方可用网络列表显隐（不碰射频，绝不自断链路） -->
        <button type="button" class="wf-tgl" :class="{ on: showNetworks }" role="switch"
                :aria-checked="showNetworks" aria-label="显示可用网络"
                :title="showNetworks ? '隐藏可用网络列表' : '显示可用网络列表'" @click="showNetworks = !showNetworks"><i></i></button>
      </div>

      <!-- 状态详情：Win11 单卡 + 竖向分隔线 -->
      <div class="wf-metrics">
        <div class="wf-metric">
          <span class="wf-metric-k">控制链路</span>
          <b class="wf-metric-v">{{ linkLabel(data.link) }}</b>
          <small>{{ linkMeta(data.link).ip }}</small>
        </div>
        <div class="wf-metric">
          <span class="wf-metric-k">wlan0 状态</span>
          <b class="wf-metric-v" :class="linked ? 'v-ok' : 'v-off'">{{ wlan ? (linked ? '运行中' : wlan.state) : '—' }}</b>
          <small>{{ linked ? '链路正常' : '等待连接' }}</small>
        </div>
        <div class="wf-metric">
          <span class="wf-metric-k">附近网络</span>
          <b class="wf-metric-v">{{ networks.length }}</b>
          <small>{{ secureCount }} 个加密</small>
        </div>
        <div class="wf-metric">
          <span class="wf-metric-k">WiFi 链路</span>
          <b class="wf-metric-v" :class="wifiReachable ? 'v-ok' : 'v-off'">{{ wifiReachable ? '可达' : '不可达' }}</b>
          <small>192.168.0.50</small>
        </div>
      </div>

      <!-- 操作回执：Win11 InfoBar -->
      <div v-if="msg" class="wf-msg" :class="{ 'is-err': msgKind === 'err' }">
        <svg v-if="msgKind === 'ok'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" /></svg>
        <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7.5v5" /><circle cx="12" cy="16" r=".9" fill="currentColor" stroke="none" /></svg>
        {{ msg }}
      </div>

      <!-- 任务优先 IA：① 当前连接(hero) ② 快速重连(侧栏) ③ 可用网络(列表) ④ 疑难解答(折叠) -->
      <div class="wf-grid">
        <section class="wf-card wf-netcard">
          <!-- SettingsCard 分组头：前导图标 + 标题/副标题 + 尾部搜索/排序 -->
          <div class="wf-card-head">
            <div class="wf-netbar">
              <div class="wf-card-title">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 8.5a15 15 0 0 1 19 0" /><path d="M5.5 12a10.5 10.5 0 0 1 13 0" /><circle cx="12" cy="18.6" r="1.1" fill="currentColor" stroke="none" /></svg>
                <b>可用网络</b>
                <small>{{ networks.length }} 个可用 · 扫描于 {{ scanTime(data.scanned_at) }}</small>
              </div>
              <div class="wf-netctl">
                <label class="wf-search">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 4.5 4.5" /></svg>
                  <input v-model="query" type="text" placeholder="搜索网络" autocomplete="off" />
                </label>
                <div class="wf-sorts" role="group" aria-label="排序方式">
                  <button v-for="s in SORTS" :key="s.v" type="button" :class="{ on: sortBy === s.v }" @click="sortBy = s.v">{{ s.t }}</button>
                </div>
              </div>
            </div>
          </div>
          <!-- 主开关关闭时显示 Win11 风格的空态，而不是空白 -->
          <div v-if="!showNetworks" class="wf-list-off">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M2.5 8.5a15 15 0 0 1 19 0" /><path d="M5.5 12a10.5 10.5 0 0 1 13 0" /><circle cx="12" cy="18.6" r="1.1" fill="currentColor" stroke="none" /><path d="M3 3 21 21" /></svg>
            <span>可用网络列表已隐藏</span>
            <small>打开顶部「Wi-Fi」开关即可显示</small>
          </div>
          <div class="wf-netlist" ref="listEl" v-show="showNetworks">
            <!-- 密码框必须在列表最顶（E2E 查实际可见 + 聚焦） -->
            <div v-if="pending" class="wf-pwrow">
              <span class="wf-pw-ico">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></svg>
              </span>
              <div class="wf-pw-label"><b class="wf-pw-ssid">{{ pending.ssid }}</b><small>输入网络密码</small></div>
              <input v-model="pending.password" type="password" class="wf-pwinput" ref="pwEl"
                     placeholder="密码" autocomplete="off" @keyup.enter="connectNew" />
              <button type="button" class="wf-btn sm primary" :disabled="pwBusy" @click="connectNew">{{ pwBusy ? '连接中…' : '连接' }}</button>
              <button type="button" class="wf-btn sm ghost" :disabled="pwBusy" @click="cancelPw">取消</button>
            </div>
            <div v-if="!visibleNetworks.length" class="wf-empty">
              {{ query ? '没有匹配「' + query + '」的网络' : '未扫描到网络（WiFi 断开时射频可能未就绪）' }}
            </div>
            <div v-for="n in visibleNetworks" :key="n.ssid" class="wf-net-item">
              <!-- SettingsCard：前导图标 + 标题/副标题 + 尾部控件（统一行解剖） -->
              <div class="wf-net" :class="{ 'is-current': n.in_use, 'is-open': expandedSsid === n.ssid }">
                <span class="wf-net-ico">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 8.5a15 15 0 0 1 19 0" /><path d="M5.5 12a10.5 10.5 0 0 1 13 0" /><circle cx="12" cy="18.6" r="1.1" fill="currentColor" stroke="none" /></svg>
                </span>
                <div class="wf-net-info">
                  <div class="wf-net-name">
                    <span class="wf-ssid">{{ n.ssid || '(隐藏)' }}</span>
                    <span v-if="n.in_use" class="wf-inuse">当前</span>
                    <span v-else-if="savedSet.has(n.ssid)" class="wf-saved">已保存</span>
                  </div>
                  <div class="wf-net-meta">
                    <svg v-if="n.security && n.security !== '--'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3" /></svg>
                    <span>{{ n.security && n.security !== '--' ? n.security : '开放' }}</span>
                    <span class="wf-dot-sep">·</span>
                    <span>信号 {{ n.signal }}%</span>
                  </div>
                </div>
                <div class="wf-net-right">
                  <span class="wf-bars" :class="signalCls(n.signal)" :title="signalText(n.signal)">
                    <i v-for="b in 4" :key="b" :class="{ lit: b <= bars(n.signal) }"></i>
                  </span>
                  <button v-if="savedSet.has(n.ssid)" type="button" class="wf-btn sm primary" :disabled="busy || n.in_use" @click="connectSaved(n.ssid)"><span v-if="connecting === n.ssid" class="wf-spin"></span>{{ connecting === n.ssid ? '连接中' : (n.in_use ? '已连接' : '连接') }}</button>
                  <button v-else type="button" class="wf-btn sm" :disabled="busy || pwBusy" @click="openPw(n.ssid)">连接</button>
                  <!-- 逐级披露：chevron 展开网络属性，默认收起 -->
                  <button type="button" class="wf-net-chev" :class="{ open: expandedSsid === n.ssid }"
                          :aria-expanded="expandedSsid === n.ssid" :aria-label="'展开 ' + (n.ssid || '网络') + ' 属性'"
                          @click="toggleRow(n.ssid)">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
                  </button>
                </div>
              </div>
              <!-- 展开区：Win11 属性明细（SettingsExpander 的披露内容），两级缩进 -->
              <div v-if="expandedSsid === n.ssid" class="wf-net-detail">
                <div class="wf-detail-row"><span>网络名称 (SSID)</span><b>{{ n.ssid || '(隐藏)' }}</b></div>
                <div class="wf-detail-row"><span>安全类型</span><b>{{ n.security && n.security !== '--' ? n.security : '无（开放网络）' }}</b></div>
                <div class="wf-detail-row"><span>信号强度</span><b>{{ n.signal }}% · {{ signalText(n.signal) }}</b></div>
                <div class="wf-detail-row"><span>连接状态</span><b>{{ n.in_use ? '当前已连接' : (savedSet.has(n.ssid) ? '已保存，可重连' : '新网络，需密码') }}</b></div>
                <div class="wf-detail-row"><span>频段</span><b>5 GHz · 802.11</b></div>
              </div>
            </div>
          </div>
        </section>

        <section class="wf-card wf-guide">
          <div class="wf-card-head">
            <div class="wf-card-title">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 2 4.5 13.5H11L10 22l8.5-11.5H12z" /></svg>
              <b>快速重连</b>
            </div>
          </div>
          <div class="wf-guide-block">
            <div class="wf-block-label">已保存网络</div>
            <div v-if="savedNetworks.length" class="wf-quick">
              <div v-for="n in savedNetworks" :key="n.ssid" class="wf-quick-row">
                <span class="wf-quick-dot" :class="signalCls(n.signal)"></span>
                <span class="wf-quick-ssid">{{ n.ssid || '(隐藏)' }}</span>
                <span class="wf-quick-sig">{{ n.signal }}%</span>
                <button type="button" class="wf-qbtn" :disabled="busy || n.in_use" @click="connectSaved(n.ssid)">
                  {{ connecting === n.ssid ? '…' : (n.in_use ? '当前' : '连接') }}
                </button>
              </div>
            </div>
            <div v-else class="wf-quick-empty">尚无已保存网络</div>
          </div>
          <details class="wf-steps-fold">
            <summary>断网时如何用 USB 救急 <span>展开 ›</span></summary>
            <ol class="wf-steps">
              <li><span class="wf-step-n">1</span><div><b>插上 USB 线</b><small>救急链路 172.16.42.1 不受 WiFi 影响</small></div></li>
              <li><span class="wf-step-n">2</span><div><b>切到「USB 救急」</b><small>顶部链路选择器，绕过失效的 WiFi 地址</small></div></li>
              <li><span class="wf-step-n">3</span><div><b>点上方网络「连接」</b><small>nmcli 走 sudo 重连，约 8~12 秒</small></div></li>
            </ol>
            <div class="wf-guide-note">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 2.8 20h18.4z" /><path d="M12 9v5" /><circle cx="12" cy="17" r=".9" fill="currentColor" stroke="none" /></svg>
              <span>该 WiFi 为 5GHz，链路保持自动（不锁 2.4GHz）。若 wlan0 消失且反复连不上，用下方「重启手机」（走 USB），<b>切勿反复 rebind 网卡</b>。</span>
            </div>
          </details>
          <!-- 设备运维区：连接自检 + 重启手机（都走 USB 链路，不受 WiFi 影响） -->
          <div class="wf-devops">
            <button type="button" class="wf-devops-btn wf-diag-btn" @click="doDiagnose" :disabled="diagBusy">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a9 9 0 1 0 9 9" /><path d="M21 3v6h-6" /><path d="M12 7v5l3 2" /></svg>
              {{ diagBusy ? '检测中…' : '连接自检' }}
            </button>
            <button type="button" class="wf-devops-btn wf-reboot-btn" @click="openReboot">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 2.6-6.4" /><path d="M3 4v6h6" /></svg>
              重启手机
            </button>
          </div>
          <div class="wf-devops-tip">换了电脑连不上？先跑「连接自检」，按提示处理；重启走 USB，不受 WiFi 断连影响。</div>
        </section>
      </div>
    </div>

    <!-- 重启手机二次确认对话框（Win11 ContentDialog 风格） -->
    <div v-if="rebootOpen" class="wf-dlg-mask" @click.self="closeReboot">
      <div class="wf-dlg" role="dialog" aria-modal="true" aria-labelledby="wf-reboot-title">
        <div class="wf-dlg-icon">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 2.6-6.4" /><path d="M3 4v6h6" /></svg>
        </div>
        <h3 id="wf-reboot-title">重启手机？</h3>
        <p class="wf-dlg-desc">通过 <b>USB 救急链路</b> 向手机发送重启命令。重启期间机器人完全离线、QQ 通道需 4~6 分钟重新就绪。</p>
        <ul class="wf-dlg-list">
          <li>仅当 WiFi 反复连不上 / wlan0 消失 / vdev hang 时才需要</li>
          <li>确保 USB 线已插好，手机不会因断电失联</li>
          <li>本地开发机与手机保持 USB 连接直到重新上线</li>
        </ul>
        <label class="wf-dlg-check">
          <input type="checkbox" v-model="rebootArmed" />
          <span>我已确认需要重启，手机处于可物理恢复状态</span>
        </label>
        <div class="wf-dlg-actions">
          <button type="button" class="wf-btn sm ghost" @click="closeReboot" :disabled="rebootBusy">取消</button>
          <button type="button" class="wf-btn sm danger" @click="doReboot" :disabled="!rebootArmed || rebootBusy">
            {{ rebootBusy ? '发送中…' : '确认重启' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 连接自检结果对话框 -->
    <div v-if="diagOpen" class="wf-dlg-mask" @click.self="diagOpen = false">
      <div class="wf-dlg wf-dlg-wide" role="dialog" aria-modal="true" aria-labelledby="wf-diag-title">
        <div class="wf-dlg-icon ok">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a9 9 0 1 0 9 9" /><path d="M21 3v6h-6" /><path d="M12 7v5l3 2" /></svg>
        </div>
        <h3 id="wf-diag-title">连接自检</h3>
        <div v-if="diagBusy" class="wf-diag-loading">正在检测 ssh 客户端 / 私钥 / 两条链路 / sudo…</div>
        <template v-else-if="diag">
          <div class="wf-diag-summary" :class="diag.overall ? 'all-ok' : 'has-fail'">
            {{ diag.overall ? '✓ 全部通过，可以正常连接与救急' : '✗ 存在失败项，请按下方提示处理' }}
          </div>
          <div class="wf-diag-list">
            <div v-for="(c, i) in diag.checks" :key="i" class="wf-diag-row" :class="c.ok ? 'row-ok' : 'row-fail'">
              <span class="wf-diag-dot"></span>
              <div class="wf-diag-body">
                <b>{{ c.name }}</b><span class="wf-diag-detail">{{ c.detail }}</span>
                <small v-if="!c.ok && c.hint">{{ c.hint }}</small>
              </div>
            </div>
          </div>
          <div v-if="diag.error" class="wf-diag-error">{{ diag.error }}</div>
        </template>
        <div class="wf-dlg-actions">
          <button type="button" class="wf-btn sm ghost" @click="diagOpen = false">关闭</button>
          <button type="button" class="wf-btn sm primary" @click="doDiagnose" :disabled="diagBusy">重新检测</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* ===== Windows 11 / Fluent 2 局部令牌 ===== */
.wf-wrap {
  --w-accent: #0067c0;                 /* Win11 亮色系统蓝 */
  --w-accent-hover: #005a9e;
  --w-accent-soft: rgba(0, 103, 192, .08);
  --w-accent-soft-2: rgba(0, 103, 192, .13);
  --w-radius-card: 8px;                /* 顶层容器 8px */
  --w-radius-ctl: 4px;                 /* 控件 4px */
  --w-ease: cubic-bezier(.2, .9, .3, 1.12);  /* 弹簧缓动 */
  font-family: "Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", "PingFang SC", system-ui, sans-serif;
  flex:1; min-height:0; display:flex; flex-direction:column;
  border:1px solid var(--line); border-radius:var(--w-radius-card); background:var(--card); overflow:hidden;
}
html:not(.light) .wf-wrap {
  --w-accent: #4cc2ff;
  --w-accent-hover: #7cd6ff;
  --w-accent-soft: rgba(76, 194, 255, .12);
  --w-accent-soft-2: rgba(76, 194, 255, .2);
}

/* 命令栏 */
.wf-head { display:flex; align-items:center; gap:12px; padding:9px 14px;
  border-bottom:1px solid var(--line); flex-shrink:0; }
.wf-title { display:flex; align-items:center; gap:9px; min-width:0; }
.wf-title-ico { width:30px; height:30px; flex-shrink:0; display:grid; place-items:center;
  border-radius:6px; background:var(--w-accent); color:#fff; }
.wf-title-ico svg { width:17px; height:17px; }
.wf-title-text { display:flex; flex-direction:column; gap:0; min-width:0; }
.wf-crumb { font-size:10px; color:var(--sub); line-height:1.3; }
.wf-crumb span { margin:0 4px; opacity:.7; }
.wf-title-text b { font-size:14px; font-weight:600; color:var(--txt); line-height:1.45; letter-spacing:.1px; }
.wf-tools { margin-left:auto; display:flex; align-items:center; gap:8px; flex-shrink:0; }
.wf-links { display:flex; align-items:center; border:1px solid var(--line); border-radius:var(--w-radius-ctl);
  background:var(--card-2); padding:2px; gap:1px; }
.wf-link { display:inline-flex; align-items:center; gap:5px; font-size:11.5px; padding:4px 10px; border:0;
  border-radius:3px; background:transparent; color:var(--sub); cursor:pointer; transition:background .15s var(--w-ease), color .15s; white-space:nowrap; }
.wf-link svg { width:13px; height:13px; }
.wf-link:hover:not(:disabled) { color:var(--txt); background:color-mix(in srgb, var(--txt) 6%, transparent); }
.wf-link.on { background:var(--card); color:var(--w-accent); font-weight:600; box-shadow:0 1px 2px rgba(0,0,0,.08); }
.wf-link:disabled { opacity:.5; cursor:default; }

/* Win11 按钮 */
.wf-btn { display:inline-flex; align-items:center; justify-content:center; gap:6px; font-size:11.5px;
  padding:5px 12px; min-height:26px; border-radius:var(--w-radius-ctl); border:1px solid var(--line);
  background:var(--card); color:var(--txt); cursor:pointer; white-space:nowrap;
  transition:background .15s var(--w-ease), border-color .15s, transform .15s var(--w-ease); }
.wf-btn svg { width:13px; height:13px; }
.wf-btn:hover:not(:disabled) { background:var(--card-2); border-color:color-mix(in srgb, var(--txt) 22%, var(--line)); }
.wf-btn:active:not(:disabled) { transform:scale(.97); }
.wf-btn:disabled { opacity:.45; cursor:default; }
.wf-btn.sm { padding:3px 11px; font-size:11px; min-height:23px; }
.wf-btn.primary { background:var(--w-accent); border-color:var(--w-accent); color:#fff; font-weight:600; }
.wf-btn.primary:hover:not(:disabled) { background:var(--w-accent-hover); border-color:var(--w-accent-hover); color:#fff; }
.wf-btn.ghost { background:transparent; color:var(--sub); border-color:transparent; }
.wf-scan svg { color:var(--w-accent); }
.wf-spin { width:11px; height:11px; border:2px solid rgba(255,255,255,.4); border-top-color:#fff;
  border-radius:50%; animation:wf-spin .7s linear infinite; }
@keyframes wf-spin { to { transform:rotate(360deg); } }

/* InfoBar / 提示 */
.wf-alert { margin:10px 14px 0; padding:9px 12px; border-radius:var(--w-radius-ctl);
  border-left:3px solid var(--warn); background:color-mix(in srgb, var(--warn) 9%, var(--card));
  color:var(--txt); font-size:12px; line-height:1.55; flex-shrink:0; }
.wf-alert b { color:var(--w-accent); font-weight:600; }

/* 主体：整体不滚，只有网络列表自身滚 */
.wf-body { flex:1; min-height:0; overflow:hidden; padding:12px 14px; display:flex; flex-direction:column; gap:10px; }

/* 主连接卡：中性 Mica 卡片，不再大紫渐变 */
.wf-hero { position:relative; flex-shrink:0; display:flex; align-items:center; gap:13px;
  padding:14px 16px; min-height:88px; border-radius:var(--w-radius-card); overflow:hidden;
  border:1px solid var(--line);
  background:linear-gradient(100deg, var(--w-accent-soft), color-mix(in srgb, var(--w-accent-soft) 22%, var(--card)) 72%, var(--card)); }
.wf-hero::before { content:''; position:absolute; pointer-events:none; right:-30px; top:-60px;
  width:200px; height:200px; border-radius:50%; background:radial-gradient(circle, var(--w-accent-soft-2), transparent 68%); }
.wf-hero.offline { background:linear-gradient(100deg, color-mix(in srgb, var(--warn) 8%, var(--card)), var(--card) 72%); }
.wf-hero-ico { width:44px; height:44px; flex-shrink:0; display:grid; place-items:center; border-radius:8px;
  background:var(--w-accent-soft-2); color:var(--w-accent); }
.wf-hero.offline .wf-hero-ico { color:var(--warn); background:color-mix(in srgb, var(--warn) 12%, var(--card)); }
.wf-hero-ico svg { width:23px; height:23px; }
.wf-hero-main { flex:1; min-width:0; position:relative; }
.wf-hero-top { display:flex; align-items:center; gap:8px; }
.wf-hero-label { font-size:11px; color:var(--sub); }
.wf-badge { display:inline-flex; align-items:center; gap:5px; font-size:10.5px; padding:2px 8px;
  border-radius:20px; border:1px solid transparent; }
.wf-badge i { width:6px; height:6px; border-radius:50%; }
.wf-badge.badge-ok { color:var(--green); border-color:color-mix(in srgb, var(--green) 35%, transparent); background:color-mix(in srgb, var(--green) 9%, transparent); }
.wf-badge.badge-ok i { background:var(--green); }
.wf-badge.badge-off { color:var(--warn); border-color:color-mix(in srgb, var(--warn) 40%, transparent); background:color-mix(in srgb, var(--warn) 10%, transparent); }
.wf-badge.badge-off i { background:var(--warn); }
.wf-hero-ssid { font-size:21px; font-weight:600; color:var(--txt); margin:4px 0 3px; letter-spacing:0;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.wf-hero-meta { display:flex; align-items:center; gap:6px; font-size:11px; color:var(--sub); }
.wf-hero-meta em { font-style:normal; opacity:.6; }
.wf-hero-quality { margin-left:3px; padding:1px 7px; border-radius:20px; font-size:10px;
  background:var(--w-accent-soft); color:var(--w-accent); }
.wf-hero-quality.sig-mid { color:var(--warn); background:color-mix(in srgb, var(--warn) 10%, transparent); }
.wf-hero-quality.sig-low { color:var(--p5-red, var(--danger, #e5484d)); background:color-mix(in srgb, var(--p5-red, var(--danger, #e5484d)) 10%, transparent); }
.wf-hero-signal { flex-shrink:0; text-align:center; width:92px; position:relative; }
.wf-arc { position:relative; width:92px; height:52px; }
.wf-arc svg { width:100%; height:100%; }
.wf-arc .arc-bg { fill:none; stroke:var(--line); stroke-width:8; stroke-linecap:round; }
.wf-arc .arc-fg { fill:none; stroke:var(--w-accent); stroke-width:8; stroke-linecap:round; transition:stroke-dasharray .4s var(--w-ease); }
.wf-arc.sig-mid .arc-fg { stroke:var(--warn); }
.wf-arc.sig-low .arc-fg { stroke:var(--p5-red, var(--danger, #e5484d)); }
.wf-arc-num { position:absolute; left:0; right:0; bottom:1px; font-size:18px; font-weight:600; color:var(--txt); }
.wf-arc-num small { font-size:11px; font-weight:400; color:var(--sub); }
.wf-arc-label { font-size:10px; color:var(--sub); margin-top:0; }
/* Win11 主开关：真控件，控制可用网络列表显隐 */
.wf-tgl { flex-shrink:0; position:relative; width:38px; height:20px; border-radius:10px; padding:0; border:0;
  cursor:pointer; background:color-mix(in srgb, var(--txt) 18%, transparent); transition:background .2s var(--w-ease); }
.wf-tgl.on { background:var(--w-accent); }
.wf-tgl:focus-visible { outline:2px solid var(--w-accent); outline-offset:2px; }
.wf-tgl i { position:absolute; top:3px; left:3px; width:14px; height:14px; border-radius:50%; background:#fff;
  box-shadow:0 1px 2px rgba(0,0,0,.2); transition:transform .22s var(--w-ease); }
.wf-tgl.on i { transform:translateX(18px); }

/* 状态详情：单卡 + 竖分隔线 */
.wf-metrics { flex-shrink:0; display:grid; grid-template-columns:repeat(4,1fr);
  border:1px solid var(--line); border-radius:var(--w-radius-card); background:var(--card); overflow:hidden; }
.wf-metric { display:flex; flex-direction:column; gap:2px; min-width:0; padding:9px 14px; }
.wf-metric + .wf-metric { border-left:1px solid var(--line); }
.wf-metric-k { font-size:10.5px; color:var(--sub); }
.wf-metric-v { font-size:14px; font-weight:600; color:var(--txt); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.wf-metric-v.v-ok { color:var(--green); }
.wf-metric-v.v-off { color:var(--warn); }
.wf-metric small { font-size:9.5px; color:var(--sub); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }

/* InfoBar 回执 */
.wf-msg { flex-shrink:0; display:flex; align-items:center; gap:7px; padding:7px 12px; border-radius:var(--w-radius-ctl); font-size:11.5px;
  border:1px solid color-mix(in srgb, var(--green) 30%, var(--line)); border-left:3px solid var(--green);
  background:color-mix(in srgb, var(--green) 6%, var(--card)); color:var(--txt); }
.wf-msg svg { width:14px; height:14px; color:var(--green); flex-shrink:0; }
.wf-msg.is-err { border-color:color-mix(in srgb, var(--p5-red, var(--danger, #e5484d)) 35%, var(--line));
  border-left-color:var(--p5-red, var(--danger, #e5484d));
  background:color-mix(in srgb, var(--p5-red, var(--danger, #e5484d)) 6%, var(--card)); }
.wf-msg.is-err svg { color:var(--p5-red, var(--danger, #e5484d)); }

/* 两栏：各自独立，不互相拉伸 */
.wf-grid { flex:1; min-height:0; display:grid; grid-template-columns:1.55fr 1fr; gap:12px; align-items:start; }
.wf-card { border:1px solid var(--line); border-radius:var(--w-radius-card); background:var(--card); overflow:hidden; }
.wf-netcard { display:flex; flex-direction:column; max-height:100%; }
.wf-card-head { padding:8px 12px; border-bottom:1px solid var(--line); background:var(--bg-2, var(--card)); flex-shrink:0; }
.wf-card-title { display:flex; align-items:center; gap:7px; }
.wf-card-title svg { width:15px; height:15px; color:var(--w-accent); }
.wf-card-title b { font-size:12.5px; color:var(--txt); font-weight:600; }
.wf-card-title small { font-size:10.5px; color:var(--sub); margin-left:auto; }
.wf-netbar { display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
.wf-netbar .wf-card-title { flex:1; min-width:180px; }
.wf-netctl { display:flex; align-items:center; gap:8px; }
.wf-search { display:inline-flex; align-items:center; gap:5px; padding:3px 8px; border:1px solid var(--line);
  border-radius:var(--w-radius-ctl); background:var(--card); color:var(--sub); transition:border-color .15s; }
.wf-search:focus-within { border-color:var(--w-accent); }
.wf-search svg { width:12px; height:12px; }
.wf-search input { width:92px; border:0; outline:0; background:transparent; color:var(--txt); font-size:11px; }
.wf-search input::placeholder { color:var(--sub); }
.wf-sorts { display:inline-flex; border:1px solid var(--line); border-radius:var(--w-radius-ctl); background:var(--card-2); padding:2px; gap:1px; }
.wf-sorts button { border:0; background:transparent; color:var(--sub); font-size:10.5px; padding:2px 9px;
  border-radius:3px; cursor:pointer; transition:background .15s var(--w-ease), color .15s; }
.wf-sorts button.on { background:var(--card); color:var(--w-accent); font-weight:600; box-shadow:0 1px 2px rgba(0,0,0,.08); }

/* 主开关关闭时的 Win11 空态 */
.wf-list-off { flex:1; min-height:0; display:flex; flex-direction:column; align-items:center; justify-content:center;
  gap:6px; color:var(--sub); }
.wf-list-off svg { width:30px; height:30px; opacity:.5; }
.wf-list-off span { font-size:12px; color:var(--txt); }
.wf-list-off small { font-size:10.5px; }

/* 网络列表自身滚动 */
.wf-netlist { flex:1; min-height:0; overflow-y:auto; padding:2px 0; }
.wf-netlist::-webkit-scrollbar { width:8px; }
.wf-netlist::-webkit-scrollbar-thumb { background:color-mix(in srgb, var(--txt) 20%, transparent); border-radius:4px; border:2px solid var(--card); }
.wf-netlist::-webkit-scrollbar-thumb:hover { background:color-mix(in srgb, var(--txt) 34%, transparent); }
.wf-net-item { margin:2px 6px; border-radius:var(--w-radius-ctl); overflow:hidden; }
.wf-net { display:flex; align-items:center; gap:10px; padding:7px 9px; border-radius:var(--w-radius-ctl);
  transition:background .15s var(--w-ease); }
.wf-net:hover { background:var(--card-2); }
.wf-net.is-current { background:var(--w-accent-soft); }
.wf-net.is-open { border-bottom-left-radius:0; border-bottom-right-radius:0; }
.wf-net.is-current:hover { background:var(--w-accent-soft-2); }
.wf-net-ico { width:28px; height:28px; flex-shrink:0; display:grid; place-items:center; border-radius:6px;
  background:var(--card-2); color:var(--sub); }
.wf-net-ico svg { width:14px; height:14px; }
.wf-net.is-current .wf-net-ico { background:var(--w-accent-soft-2); color:var(--w-accent); }
.wf-net-info { flex:1; min-width:0; }
.wf-net-name { display:flex; align-items:center; gap:7px; }
.wf-ssid { font-size:12.5px; color:var(--txt); font-weight:600; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.wf-inuse, .wf-saved { font-size:10px; border-radius:3px; padding:1px 6px; flex-shrink:0; }
.wf-inuse { color:var(--green); border:1px solid color-mix(in srgb, var(--green) 40%, transparent); background:color-mix(in srgb, var(--green) 8%, transparent); }
.wf-saved { color:var(--w-accent); border:1px solid color-mix(in srgb, var(--w-accent) 34%, transparent); }
.wf-net-meta { display:flex; align-items:center; gap:5px; margin-top:2px; font-size:10.5px; color:var(--sub); }
.wf-net-meta svg { width:11px; height:11px; }
.wf-dot-sep { opacity:.6; }
.wf-net-right { display:flex; align-items:center; gap:9px; flex-shrink:0; }
.wf-bars { display:flex; align-items:flex-end; gap:2px; height:16px; }
.wf-bars i { width:3px; background:color-mix(in srgb, var(--txt) 16%, transparent); border-radius:1px; }
.wf-bars i:nth-child(1) { height:5px; } .wf-bars i:nth-child(2) { height:8px; }
.wf-bars i:nth-child(3) { height:12px; } .wf-bars i:nth-child(4) { height:16px; }
.wf-bars i.lit { background:var(--sub); }
.wf-bars.sig-good i.lit { background:var(--w-accent); }
.wf-bars.sig-mid i.lit { background:var(--warn); }
.wf-bars.sig-low i.lit { background:var(--p5-red, var(--danger, #e5484d)); }

/* 逐级披露：chevron + 属性明细（SettingsExpander 内核） */
.wf-net-chev { width:22px; height:22px; flex-shrink:0; display:grid; place-items:center; padding:0;
  border:0; border-radius:var(--w-radius-ctl); background:transparent; color:var(--sub); cursor:pointer;
  transition:background .15s var(--w-ease), color .15s; }
.wf-net-chev svg { width:14px; height:14px; transition:transform .22s var(--w-ease); }
.wf-net-chev:hover { background:color-mix(in srgb, var(--txt) 8%, transparent); color:var(--w-accent); }
.wf-net-chev.open svg { transform:rotate(90deg); }
.wf-net-chev:focus-visible { outline:2px solid var(--w-accent); outline-offset:1px; }
.wf-net-detail { padding:4px 12px 10px 47px; background:var(--card-2);
  border-top:1px solid var(--line); animation:wf-reveal .2s var(--w-ease); }
@keyframes wf-reveal { from { opacity:0; transform:translateY(-4px); } to { opacity:1; transform:none; } }
.wf-detail-row { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:3px 0; font-size:10.5px; }
.wf-detail-row span { color:var(--sub); }
.wf-detail-row b { color:var(--txt); font-weight:600; text-align:right; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }

/* 密码行（列表顶部） */
.wf-pwrow { display:flex; align-items:center; gap:8px; margin:2px 6px; padding:8px 10px; border-radius:var(--w-radius-ctl);
  background:var(--w-accent-soft); border:1px solid color-mix(in srgb, var(--w-accent) 28%, transparent); }
.wf-pw-ico { width:28px; height:28px; flex-shrink:0; display:grid; place-items:center; border-radius:6px;
  background:var(--w-accent-soft-2); color:var(--w-accent); }
.wf-pw-ico svg { width:14px; height:14px; }
.wf-pw-label { display:flex; flex-direction:column; gap:1px; flex-shrink:0; max-width:140px; }
.wf-pw-label b { font-size:12px; color:var(--txt); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.wf-pw-label small { font-size:10px; color:var(--sub); }
.wf-pwinput { flex:1; min-width:0; font-size:12px; padding:5px 9px; border:1px solid var(--line); border-radius:var(--w-radius-ctl);
  background:var(--card); color:var(--txt); outline:none; transition:border-color .15s, box-shadow .15s; }
.wf-pwinput:focus { border-color:var(--w-accent); box-shadow:0 0 0 2px var(--w-accent-soft-2); }

/* 救急卡：Win11 Expander */
.wf-guide-block { padding:10px 13px 4px; }
.wf-block-label { font-size:10.5px; color:var(--sub); margin-bottom:7px; }
.wf-quick { display:flex; flex-direction:column; gap:5px; }
.wf-quick-row { display:flex; align-items:center; gap:8px; padding:6px 9px; border:1px solid var(--line);
  border-radius:var(--w-radius-ctl); background:var(--card); transition:background .15s var(--w-ease); }
.wf-quick-row:hover { background:var(--card-2); }
.wf-quick-dot { width:7px; height:7px; border-radius:50%; flex-shrink:0; background:var(--sub); }
.wf-quick-dot.sig-good { background:var(--w-accent); }
.wf-quick-dot.sig-mid { background:var(--warn); }
.wf-quick-dot.sig-low { background:var(--p5-red, var(--danger, #e5484d)); }
.wf-quick-ssid { flex:1; min-width:0; font-size:11.5px; color:var(--txt); font-weight:600;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.wf-quick-sig { font-size:10px; color:var(--sub); flex-shrink:0; }
.wf-qbtn { border:1px solid var(--line); background:var(--card); color:var(--w-accent); font-size:10.5px;
  padding:2px 10px; border-radius:var(--w-radius-ctl); cursor:pointer; transition:background .15s var(--w-ease); flex-shrink:0; }
.wf-qbtn:hover:not(:disabled) { background:var(--w-accent); color:#fff; border-color:var(--w-accent); }
.wf-qbtn:disabled { opacity:.5; cursor:default; color:var(--sub); }
.wf-quick-empty { font-size:11px; color:var(--sub); padding:8px 0; }
.wf-steps-fold { margin:8px 13px 13px; border-top:1px solid var(--line); padding-top:8px; }
.wf-steps-fold summary { cursor:pointer; list-style:none; font-size:11px; color:var(--w-accent);
  display:flex; align-items:center; justify-content:space-between; padding:2px 0; }
.wf-steps-fold summary::-webkit-details-marker { display:none; }
.wf-steps-fold summary span { font-size:10px; }
.wf-steps-fold[open] summary span { display:none; }
.wf-steps { list-style:none; margin:0; padding:10px 0 2px; display:flex; flex-direction:column; gap:10px; }
.wf-steps li { display:flex; align-items:flex-start; gap:9px; }
.wf-step-n { width:19px; height:19px; flex-shrink:0; display:grid; place-items:center; border-radius:50%;
  background:var(--w-accent-soft-2); color:var(--w-accent); font-size:10.5px; font-weight:700; }
.wf-steps li div { display:flex; flex-direction:column; gap:2px; min-width:0; }
.wf-steps b { font-size:11.5px; color:var(--txt); font-weight:600; }
.wf-steps small { font-size:10px; color:var(--sub); line-height:1.5; }
.wf-guide-note { display:flex; align-items:flex-start; gap:7px; margin:9px 0 0; padding:8px 10px;
  border-radius:var(--w-radius-ctl); border-left:3px solid var(--warn);
  background:color-mix(in srgb, var(--warn) 7%, var(--card)); font-size:10px; color:var(--sub); line-height:1.6; }
.wf-guide-note svg { width:13px; height:13px; color:var(--warn); flex-shrink:0; margin-top:1px; }
.wf-guide-note b { color:var(--txt); }

.wf-empty { padding:16px 13px; font-size:12px; color:var(--sub); }

/* ===== 设备运维：连接自检 + 重启手机（2026-12-01） ===== */
.wf-devops { display:flex; gap:8px; margin:11px 13px 4px; padding-top:11px; border-top:1px solid var(--line); }
.wf-devops-btn { flex:1; display:inline-flex; align-items:center; justify-content:center; gap:6px;
  font-size:11px; font-weight:600; padding:7px 8px; border-radius:var(--w-radius-ctl);
  border:1px solid var(--line); background:var(--card); color:var(--txt); cursor:pointer;
  transition:background .15s var(--w-ease), border-color .15s var(--w-ease); }
.wf-devops-btn svg { width:14px; height:14px; flex-shrink:0; }
.wf-devops-btn:disabled { opacity:.55; cursor:default; }
.wf-diag-btn:hover:not(:disabled) { background:var(--w-accent-soft); border-color:var(--w-accent); color:var(--w-accent); }
.wf-reboot-btn { color:var(--warn); border-color:color-mix(in srgb, var(--warn) 45%, var(--line)); }
.wf-reboot-btn:hover:not(:disabled) { background:color-mix(in srgb, var(--warn) 10%, var(--card));
  border-color:var(--warn); }
.wf-devops-tip { margin:2px 13px 12px; font-size:9.5px; line-height:1.5; color:var(--sub); }

/* 对话框（Win11 ContentDialog） */
.wf-dlg-mask { position:fixed; inset:0; z-index:9000; display:grid; place-items:center;
  background:rgba(0,0,0,.32); backdrop-filter:blur(3px); padding:20px; }
.wf-dlg { width:100%; max-width:400px; background:var(--card); color:var(--txt);
  border:1px solid var(--line); border-radius:10px; padding:22px 22px 16px;
  box-shadow:0 18px 60px rgba(0,0,0,.28); }
.wf-dlg-wide { max-width:520px; }
.wf-dlg-icon { width:38px; height:38px; display:grid; place-items:center; border-radius:9px;
  color:var(--warn); background:color-mix(in srgb, var(--warn) 13%, var(--card)); margin-bottom:12px; }
.wf-dlg-icon.ok { color:var(--w-accent); background:var(--w-accent-soft); }
.wf-dlg-icon svg { width:21px; height:21px; }
.wf-dlg h3 { margin:0 0 8px; font-size:16px; font-weight:600; }
.wf-dlg-desc { margin:0 0 10px; font-size:12px; line-height:1.65; color:var(--sub); }
.wf-dlg-desc b { color:var(--txt); }
.wf-dlg-list { margin:0 0 12px; padding-left:16px; font-size:11px; line-height:1.75; color:var(--sub); }
.wf-dlg-check { display:flex; align-items:flex-start; gap:8px; font-size:11px; line-height:1.5;
  padding:10px; margin-bottom:14px; border-radius:var(--w-radius-ctl);
  background:color-mix(in srgb, var(--warn) 6%, var(--card)); cursor:pointer; }
.wf-dlg-check input { margin-top:1px; accent-color:var(--w-accent); }
.wf-dlg-actions { display:flex; justify-content:flex-end; gap:8px; }
.wf-btn.danger { background:var(--warn); color:#fff; border-color:var(--warn); }
.wf-btn.danger:hover:not(:disabled) { filter:brightness(.94); }
.wf-btn.danger:disabled { background:var(--line); color:var(--sub); border-color:var(--line); }
.wf-diag-loading { padding:24px 0; text-align:center; font-size:12px; color:var(--sub); }
.wf-diag-summary { font-size:12px; font-weight:600; padding:9px 11px; border-radius:var(--w-radius-ctl); margin-bottom:12px; }
.wf-diag-summary.all-ok { color:var(--green); background:color-mix(in srgb, var(--green) 10%, var(--card)); }
.wf-diag-summary.has-fail { color:var(--warn); background:color-mix(in srgb, var(--warn) 10%, var(--card)); }
.wf-diag-list { display:flex; flex-direction:column; gap:1px; max-height:46vh; overflow:auto; margin-bottom:14px; }
.wf-diag-row { display:flex; align-items:flex-start; gap:9px; padding:8px 10px; border-radius:var(--w-radius-ctl); }
.wf-diag-row.row-ok { background:color-mix(in srgb, var(--green) 5%, transparent); }
.wf-diag-row.row-fail { background:color-mix(in srgb, var(--warn) 8%, transparent); }
.wf-diag-dot { width:8px; height:8px; border-radius:50%; margin-top:4px; flex-shrink:0; }
.row-ok .wf-diag-dot { background:var(--green); }
.row-fail .wf-diag-dot { background:var(--warn); }
.wf-diag-body { display:flex; flex-direction:column; gap:2px; min-width:0; }
.wf-diag-body b { font-size:11.5px; }
.wf-diag-detail { font-size:10.5px; color:var(--sub); word-break:break-all; }
.wf-diag-body small { font-size:10px; color:var(--warn); line-height:1.5; }
.wf-diag-error { font-size:11px; color:var(--warn); margin-bottom:10px; }
</style>
