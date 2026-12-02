<script setup>
// ============================================================================
// QQ 官方机器人 · 控制台（v3 · 2026-11-22 二次重构）
// ----------------------------------------------------------------------------
// 相对 v2 的修复（用户反馈）：
//   * 布局：去掉 max-width 挤中间，铺满可用宽度；充足 gap/padding，文本不贴边。
//   * 类名冲突：v2 的 .mini 同时用于「信息格」和「按钮」，后者覆盖前者 padding
//     导致信息格文字贴边重叠 —— 本版统一改为 .mini-stat / .btn-mini，杜绝覆盖。
//   * 硬件：详尽展示（SOC/每核频率/内存细分/分区/20 温控区/网络流量/内核/remoteproc/GPU）。
//   * 新增：日志页签、报表页签（趋势图）、SSH 终端页签。
//   * 主题：全程用 var(--*) 变量，深浅主题自动跟随。
// 与 NapCat /qq-bridge 页完全隔离：只读参考，未改其任何源码。
// ============================================================================
import { ref, onMounted, onUnmounted, computed, nextTick, watch } from 'vue'
import { useConfirm } from '../composables/useConfirm.js'
import { toast } from '../store.js'
import QQPhoneTrend from './QQPhoneTrend.vue'
import { BRIDGE_BASE } from '../qqEndpoint.js'

// 只留手机上的官方机器人（8081）。旧的 127.0.0.1:8080 是已废弃的 Windows Docker 容器，
// 留着它只会让每个请求先白等一次连接超时再回退。
const ENDPOINTS = [BRIDGE_BASE]
const API = '/api/phone'
const confirm = useConfirm()

const tab = ref('overview') // overview | hardware | logs | reports | ssh | config | notes
const st = ref({ enabled:false, configured:false, online:false, sandbox:true, bots:[], daily_limit:900, quota_used:{}, pid:0 })
const groups = ref([]), original = ref([])
const loading = ref(false), saving = ref(false), reachable = ref(false)
const apiBase = ref(ENDPOINTS[0]), showSecret = ref({}), groupQuery = ref('')
let statusTimer = null, phoneTimer = null

// ---- 手机状态 ----
const phone = ref(null), phoneLoading = ref(false), phoneAuto = ref(true), phoneLast = ref(null)
async function loadPhone() {
  phoneLoading.value = true
  try {
    const r = await fetch(API + '/status', { cache: 'no-store' })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    const d = await r.json()
    phone.value = d
    if (d?.ts) phoneLast.value = new Date(d.ts * 1000).toLocaleTimeString('zh-CN', { hour12: false })
  } catch (e) { phone.value = { ok:false, error:e.message || String(e) } }
  finally { phoneLoading.value = false }
}

// ---- 官方 bot 状态 / 配置（双端点探测）----
async function loadStatus() {
  for (const base of ENDPOINTS) {
    try {
      const r = await fetch(base + '/api/qqo/status', { cache:'no-store' })
      if (!r.ok) throw new Error('HTTP ' + r.status)
      st.value = await r.json(); reachable.value = true; apiBase.value = base; return
    } catch (e) { /* next */ }
  }
  reachable.value = false
  st.value = { enabled:false, configured:false, online:false, sandbox:true, bots:[], daily_limit:900, quota_used:{} }
}
async function loadConfig() {
  loading.value = true
  try {
    const r = await fetch(apiBase.value + '/api/qqo/config', { cache:'no-store' })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    const d = await r.json()
    groups.value = d.groups || []; original.value = JSON.parse(JSON.stringify(groups.value))
  } catch (e) { groups.value = []; toast.error('读取官方机器人配置失败：' + (e.message || e)) }
  finally { loading.value = false }
}
const dirty = computed(() => groups.value.some(g => g.items.some(it => {
  const o = (original.value.find(x => x.name === g.name)?.items || []).find(x => x.key === it.key)
  return JSON.stringify(it.value) !== JSON.stringify(o?.value)
})))
const dirtyCount = computed(() => {
  let n = 0
  groups.value.forEach(g => g.items.forEach(it => {
    const o = (original.value.find(x => x.name === g.name)?.items || []).find(x => x.key === it.key)
    if (JSON.stringify(it.value) !== JSON.stringify(o?.value)) n++
  }))
  return n
})
const filteredGroups = computed(() => {
  const q = groupQuery.value.trim().toLowerCase()
  if (!q) return groups.value
  return groups.value.map(g => ({ ...g, items: g.items.filter(it =>
    (it.label||'').toLowerCase().includes(q) || (it.key||'').toLowerCase().includes(q) || (it.desc||'').toLowerCase().includes(q))
  })).filter(g => g.items.length)
})
const quotaUsed = computed(() => Object.values(st.value.quota_used || {}).reduce((a,b)=>a+(Number(b)||0),0))
const quotaPct = computed(() => Math.min(100, Math.round(quotaUsed.value / (Number(st.value.daily_limit)||900) * 100)))
function serialize(it) {
  if (it.type === 'bool') return it.value ? 'true' : 'false'
  if (it.type === 'intlist' || it.type === 'strlist') return Array.isArray(it.value) ? it.value.join(',') : String(it.value ?? '')
  return String(it.value ?? '')
}
async function save() {
  const updates = {}; let core = 0
  groups.value.forEach(g => g.items.forEach(it => {
    const o = (original.value.find(x => x.name === g.name)?.items || []).find(x => x.key === it.key)
    if (JSON.stringify(it.value) !== JSON.stringify(o?.value)) { updates[it.key] = serialize(it); if (it.core) core++ }
  }))
  if (!Object.keys(updates).length) { toast('没有改动'); return }
  if (core > 0) {
    const ok = await confirm.open({ title:'修改核心参数', message:`即将修改 ${core} 个核心参数，需重启 QQ 机器人才生效。确认保存？`, danger:true, confirmText:'确认保存' })
    if (!ok) return
  }
  saving.value = true
  try {
    const r = await fetch(apiBase.value + '/api/qqo/config', { method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ updates }) })
    const res = await r.json()
    if (res.errors && Object.keys(res.errors).length) toast.error('保存失败：' + JSON.stringify(res.errors))
    else {
      let msg = `已保存 ${(res.saved||[]).length} 项`
      if ((res.requires_restart||[]).length) msg += '，重启后生效'
      toast.success(msg)
      original.value = JSON.parse(JSON.stringify(groups.value)); await loadStatus()
    }
  } catch (e) { toast.error('保存失败：' + (e.message||e)) }
  finally { saving.value = false }
}
function fmtUptime(s) { if (s==null) return '—'; const h=Math.floor(s/3600),m=Math.floor(s%3600/60); return h?`${h}小时${m}分`:`${m}分${s%60}秒` }
function fmtGB(g) { return g==null ? '—' : Number(g).toFixed(2) }
function cleanModel(m) { return (m||'').replace(/\x00/g,'').trim() || '未知' }
function refreshAll() { loadStatus(); loadPhone(); loadHistory(); if (tab.value==='logs') loadLogs() }
function toggleAuto() { phoneAuto.value = !phoneAuto.value; if (phoneAuto.value) loadPhone() }

// ---- 日志 ----
const LOG_SOURCES = [
  { id:'bot', label:'机器人' }, { id:'chat', label:'对话事件' }, { id:'error', label:'错误' },
  { id:'conn', label:'连接' }, { id:'agent', label:'问答' }, { id:'syslog', label:'系统' }, { id:'dmesg', label:'内核' },
]
const logSource = ref('bot'), logLines = ref(150), logText = ref(''), logLoading = ref(false), logAuto = ref(true)
let logTimer = null
async function loadLogs() {
  logLoading.value = true
  try {
    const r = await fetch(`${API}/logs?source=${logSource.value}&lines=${logLines.value}`, { cache:'no-store' })
    const d = await r.json()
    if (!d.ok) throw new Error(d.error || '读取失败')
    logText.value = d.text || ''
    await nextTick()
    if (logBox.value) logBox.value.scrollTop = logBox.value.scrollHeight
  } catch (e) { logText.value = '读取日志失败：' + (e.message||e) }
  finally { logLoading.value = false }
}
const logBox = ref(null)
function toggleLogAuto() { logAuto.value = !logAuto.value; if (logAuto.value) loadLogs() }

// ---- 报表 ----
const historyRows = ref([])
async function loadHistory() {
  try {
    const r = await fetch(API + '/history?limit=60', { cache:'no-store' })
    const d = await r.json()
    if (d.ok) historyRows.value = d.rows || []
  } catch (e) { /* ignore */ }
}
const anomalyCount = computed(() => {
  const d = phone.value?.dmesg || {}
  return Object.values(d).reduce((a,b)=>a+(Number(b)||0),0)
})

// ---- SSH 终端 ----
const sshCmd = ref(''), sshOut = ref([]), sshBusy = ref(false), sshHistory = ref([]), sshHistIdx = ref(-1)
const sshBox = ref(null)
const QUICK_CMDS = ['uptime', 'free -h', 'df -h', 'ip addr show wlan0', 'rc-status']
async function runSsh(cmd = sshCmd.value) {
  cmd = (cmd||'').trim()
  if (!cmd || sshBusy.value) return
  sshOut.value.push({ kind:'cmd', text:cmd })
  sshHistory.value.push(cmd); sshHistIdx.value = sshHistory.value.length
  sshCmd.value = ''; sshBusy.value = true
  await nextTick(); if (sshBox.value) sshBox.value.scrollTop = sshBox.value.scrollHeight
  try {
    const r = await fetch(API + '/ssh', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ command:cmd }) })
    const d = await r.json()
    if (d.stdout) sshOut.value.push({ kind:'out', text:d.stdout.replace(/\s+$/,'') })
    if (d.stderr) sshOut.value.push({ kind:'err', text:d.stderr.replace(/\s+$/,'') })
    if (!d.ok) sshOut.value.push({ kind:'err', text:'[错误] ' + (d.error||'执行失败') })
  } catch (e) { sshOut.value.push({ kind:'err', text:'[异常] ' + e.message }) }
  finally { sshBusy.value = false; await nextTick(); if (sshBox.value) sshBox.value.scrollTop = sshBox.value.scrollHeight }
}
function sshKey(e) {
  if (e.key === 'Enter') { e.preventDefault(); runSsh() }
  else if (e.key === 'ArrowUp') { e.preventDefault(); if (sshHistIdx.value>0) sshHistIdx.value--; sshCmd.value = sshHistory.value[sshHistIdx.value]||'' }
  else if (e.key === 'ArrowDown') { e.preventDefault(); if (sshHistIdx.value<sshHistory.value.length-1) sshHistIdx.value++; sshCmd.value = sshHistory.value[sshHistIdx.value]||'' }
}

const TABS = [
  { k:'overview', label:'总览', icon:'◈' },
  { k:'hardware', label:'硬件监控', icon:'▤' },
  { k:'logs', label:'日志', icon:'≡' },
  { k:'reports', label:'报表', icon:'▦' },
  { k:'ssh', label:'SSH 终端', icon:'⌘' },
  { k:'config', label:'配置', icon:'⚙' },
  { k:'notes', label:'须知', icon:'ⓘ' },
]

// 切到日志页立即拉取一次（否则首屏只有「加载中…」，要等 5s 定时器）
watch(tab, (t) => { if (t === 'logs') loadLogs() })

onMounted(async () => {
  await loadStatus(); await loadConfig(); await loadPhone(); await loadHistory()
  statusTimer = setInterval(loadStatus, 10000)
  phoneTimer = setInterval(() => { if (phoneAuto.value) loadPhone() }, 5000)
  logTimer = setInterval(() => { if (logAuto.value && tab.value==='logs') loadLogs() }, 5000)
  loadHistory(); setInterval(loadHistory, 30000)
})
onUnmounted(() => {
  [statusTimer, phoneTimer, logTimer].forEach(t => t && clearInterval(t))
  statusTimer = phoneTimer = logTimer = null
})
</script>

<template>
  <div class="qqo">
    <!-- Hero -->
    <header class="hero">
      <div class="hero-main">
        <div class="hero-mark"><svg viewBox="0 0 24 24" width="27" height="27"><path fill="currentColor" d="M12 2a7 7 0 0 1 7 7c0 3-.6 5-2 7l1 3-3.5-1.5A7 7 0 0 1 12 19a7 7 0 0 1-7-7 7 7 0 0 1 7-7zm0 2a5 5 0 1 0 0 10 5 5 0 0 0 0-10zM9 8.5a1 1 0 1 1 0 2 1 1 0 0 1 0-2zm6 0a1 1 0 1 1 0 2 1 1 0 0 1 0-2z"/></svg></div>
        <div><h1>QQ 官方机器人 <span class="ver">控制台</span></h1><p class="sub">独立 APPID 应用 · 官方接口合规 · 与 NapCat 挂机小号完全隔离</p></div>
      </div>
      <div class="hero-side">
        <div class="stat-chips">
          <span class="chip" :class="st.online?'ok':'off'"><i></i>{{ st.online?'在线':'离线' }}</span>
          <span class="chip" :class="st.enabled?'ok':'off'">{{ st.enabled?'已启用':'未启用' }}</span>
          <span class="chip" :class="st.configured?'ok':'warn'">{{ st.configured?'凭据正常':'缺凭据' }}</span>
          <span class="chip" v-if="st.sandbox">沙箱</span>
        </div>
        <button class="icon-btn" title="刷新全部" @click="refreshAll"><svg viewBox="0 0 24 24" width="16" height="16"><path fill="none" stroke="currentColor" stroke-width="2" d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/></svg></button>
      </div>
    </header>

    <div v-if="!reachable" class="notice warn-n"><span>⚠</span> 官方 bot 端点不可达（已试 {{ ENDPOINTS.join(' / ') }}）。生产端点应为手机 <b>192.168.0.50:8081</b>；手机状态仍可独立刷新。</div>

    <!-- Tabs -->
    <nav class="tabs">
      <button v-for="t in TABS" :key="t.k" :class="['tab',{active:tab===t.k}]" @click="tab=t.k">
        <span class="ti">{{ t.icon }}</span>{{ t.label }}
        <em v-if="t.k==='config'&&dirtyCount">{{ dirtyCount }}</em>
        <i v-if="t.k==='hardware'&&phone?.ok" class="live-dot"></i>
      </button>
    </nav>

    <!-- ===== 总览 ===== -->
    <section v-if="tab==='overview'" class="pane">
      <div class="metric-grid">
        <div class="metric accent-pur"><div class="m-label">机器人状态</div><div class="m-value" :class="st.online?'good':'muted'">{{ st.online?'在线':'离线' }}</div><div class="m-foot">APPID {{ st.bots?.[0]||'—' }}</div></div>
        <div class="metric accent-blue"><div class="m-label">今日主动消息</div><div class="m-value">{{ quotaUsed }} <small>/ {{ st.daily_limit }}</small></div><div class="ring-line"><span class="bar"><i :style="{width:quotaPct+'%'}"></i></span><b>{{ quotaPct }}%</b></div></div>
        <div class="metric accent-green"><div class="m-label">运行环境</div><div class="m-value">{{ st.sandbox?'沙箱':'正式' }}</div><div class="m-foot">{{ st.sandbox?'不受频控 · 调试中':'正式环境 · 受平台限频' }}</div></div>
        <div class="metric accent-pink"><div class="m-label">设备 / 进程</div><div class="m-value small-v">{{ cleanModel(phone?.model) }}</div><div class="m-foot">bot PID {{ st.pid||phone?.bot_pid||'—' }}</div></div>
      </div>
      <div class="two-col">
        <div class="panel-card"><div class="pc-head"><h3>服务与数据源</h3><span class="tag">只读</span></div>
          <div class="kv">
            <div><span>数据端点</span><b>{{ apiBase.replace('http://','') }}</b></div>
            <div><span>配置凭据</span><b :class="st.configured?'good':'bad'">{{ st.configured?'已配置':'缺失' }}</b></div>
            <div><span>手机连接</span><b :class="phone?.ok?'good':'bad'">{{ phone?.ok?'正常':'异常' }}</b></div>
            <div><span>设备温度</span><b>{{ phone?.temp_c??'—' }} °C</b></div>
            <div><span>内存占用</span><b>{{ phone?.mem_percent??'—' }}%</b></div>
            <div><span>开机时长</span><b>{{ fmtUptime(phone?.uptime_s) }}</b></div>
          </div>
        </div>
        <div class="panel-card"><div class="pc-head"><h3>快捷入口</h3></div>
          <div class="quick-grid">
            <button class="quick" @click="tab='hardware'"><span class="q-ico">▤</span><b>硬件监控</b><small>详尽设备状态</small></button>
            <button class="quick" @click="tab='logs'"><span class="q-ico">≡</span><b>日志</b><small>实时排查</small></button>
            <button class="quick" @click="tab='reports'"><span class="q-ico">▦</span><b>报表</b><small>历史趋势</small></button>
            <button class="quick" @click="tab='ssh'"><span class="q-ico">⌘</span><b>SSH 终端</b><small>操作手机</small></button>
            <a class="quick" href="http://192.168.0.50:8091" target="_blank" rel="noopener"><span class="q-ico">▥</span><b>日志面板</b><small>logview :8091</small></a>
            <button class="quick" @click="tab='config'"><span class="q-ico">⚙</span><b>参数配置</b><small>AppID / 凭据</small></button>
          </div>
        </div>
      </div>
      <div class="hint-line">被动回复（5 分钟内）不占日额度；出图较慢时会自动转主动消息并计数。</div>
    </section>

    <!-- ===== 硬件监控 ===== -->
    <section v-if="tab==='hardware'" class="pane">
      <div class="device-bar">
        <div class="dev-id"><span class="dev-ico">▣</span><div><b>{{ cleanModel(phone?.model) }} · postmarketOS</b><small>{{ phone?.compatible||'—' }} · 纯 Linux 直跑 · {{ phone?.kernel?.split(' ')[2]||'' }}</small></div></div>
        <div class="dev-ctl">
          <span v-if="phone?.ok" class="conn ok"><i></i>已连接</span><span v-else class="conn bad"><i></i>连接失败</span>
          <span class="upd" v-if="phoneLast">更新 {{ phoneLast }}</span>
          <button class="btn-mini" @click="loadPhone" :disabled="phoneLoading">{{ phoneLoading?'…':'刷新' }}</button>
          <button class="btn-mini" :class="{on:phoneAuto}" @click="toggleAuto">{{ phoneAuto?'自动 5s':'已暂停' }}</button>
        </div>
      </div>

      <div v-if="!phone||!phone.ok" class="empty-dev"><div class="empty-ico">⚠</div><b>手机状态采集失败</b><p>{{ phone?.error||'正在连接…' }}</p><small>通过本机 <code>/api/phone/status</code> 只读 SSH 采集，不执行任何写操作或重启。</small></div>

      <template v-else>
        <!-- 核心指标 -->
        <div class="gauge-grid">
          <div class="gauge-card"><svg viewBox="0 0 80 80" width="80" height="80"><circle cx="40" cy="40" r="32" class="g-track"/><circle cx="40" cy="40" r="32" class="g-val" :style="{stroke:phone.mem_percent>80?'var(--warn)':'var(--blue)',strokeDasharray:(phone.mem_percent||0)*2.01+' 201'}"/></svg><div class="g-center"><b>{{ phone.mem_percent??'—' }}<small>%</small></b><span>内存</span></div><div class="g-foot">{{ phone.mem_used_mb??'—' }} / {{ phone.mem_total_mb??'—' }} MB</div></div>
          <div class="gauge-card"><svg viewBox="0 0 80 80" width="80" height="80"><circle cx="40" cy="40" r="32" class="g-track"/><circle cx="40" cy="40" r="32" class="g-val" :style="{stroke:phone.cpu_percent>80?'var(--warn)':'var(--pur)',strokeDasharray:(phone.cpu_percent||0)*2.01+' 201'}"/></svg><div class="g-center"><b>{{ phone.cpu_percent??'—' }}<small>%</small></b><span>CPU</span></div><div class="g-foot">{{ phone.cpu_cores??'—' }} 核 · load {{ phone.load1??'—' }}</div></div>
          <div class="gauge-card"><svg viewBox="0 0 80 80" width="80" height="80"><circle cx="40" cy="40" r="32" class="g-track"/><circle cx="40" cy="40" r="32" class="g-val" :style="{stroke:phone.temp_c>70?'var(--warn)':'var(--green)',strokeDasharray:Math.min(100,(phone.temp_c||0)/80*100)*2.01+' 201'}"/></svg><div class="g-center"><b>{{ phone.temp_c??'—' }}<small>°C</small></b><span>温度</span></div><div class="g-foot">最高温区</div></div>
          <div class="gauge-card"><svg viewBox="0 0 80 80" width="80" height="80"><circle cx="40" cy="40" r="32" class="g-track"/><circle cx="40" cy="40" r="32" class="g-val" :style="{stroke:phone.disk_percent>85?'var(--warn)':'var(--pink)',strokeDasharray:(phone.disk_percent||0)*2.01+' 201'}"/></svg><div class="g-center"><b>{{ phone.disk_percent??'—' }}<small>%</small></b><span>磁盘</span></div><div class="g-foot">{{ fmtGB(phone.disk_used_gb) }} / {{ fmtGB(phone.disk_total_gb) }} GB</div></div>
        </div>

        <!-- SOC / CPU -->
        <div class="hw-grid">
          <div class="panel-card"><div class="pc-head"><h3>处理器 · SOC</h3><span class="tag">MSM8998 · 8 核</span></div>
            <div class="kv tight">
              <div><span>设备型号</span><b>{{ cleanModel(phone.model) }}</b></div>
              <div><span>兼容标识</span><b class="mono">{{ phone.compatible||'—' }}</b></div>
              <div><span>CPU 频率</span><b>{{ phone.cpu_freq_mhz??'—' }} MHz</b></div>
              <div><span>最大频率</span><b>{{ phone.cpu_freq_max_mhz??'—' }} MHz</b></div>
              <div><span>调度策略</span><b>{{ phone.cpu_governor||'—' }}</b></div>
              <div><span>负载 1/5/15</span><b>{{ phone.load1??'—' }} / {{ phone.load5??'—' }} / {{ phone.load15??'—' }}</b></div>
            </div>
            <div class="sub-label">每核当前频率 (MHz)</div>
            <div class="core-bars"><div v-for="(f,i) in (phone.cpu_per_core_mhz||[])" :key="i" class="core"><span>核{{ i }}</span><div class="core-track"><i :style="{width:Math.min(100,f/2600*100)+'%'}"></i></div><b>{{ f }}</b></div></div>
          </div>
          <div class="panel-card"><div class="pc-head"><h3>内存 · 存储</h3></div>
            <div class="kv tight">
              <div><span>物理内存</span><b>{{ phone.mem_total_mb }} MB</b></div>
              <div><span>可用 / 空闲</span><b>{{ phone.mem_avail_mb }} / {{ phone.mem_free_mb }} MB</b></div>
              <div><span>缓冲 / 缓存</span><b>{{ phone.mem_buffers_mb }} / {{ phone.mem_cached_mb }} MB</b></div>
              <div><span>Swap</span><b>{{ phone.swap_total_mb }} MB（用 {{ phone.swap_total_mb-(phone.swap_free_mb||0) }}）</b></div>
            </div>
            <div class="sub-label">分区挂载</div>
            <div class="mount-list"><div v-for="m in (phone.mounts||[])" :key="m.mount" class="mount"><span class="mono">{{ m.fs }}</span><span>{{ m.mount }}</span><b>{{ fmtGB(m.used_gb) }}/{{ fmtGB(m.size_gb) }} GB</b><i :style="{width:m.percent+'%'}"></i></div></div>
          </div>
        </div>

        <!-- 温度 / 内核 -->
        <div class="hw-grid">
          <div class="panel-card"><div class="pc-head"><h3>温度传感器</h3><span class="tag">{{ (phone.thermals||[]).length }} 区</span></div>
            <div class="thermal-list"><div v-for="t in (phone.thermals||[])" :key="t.name" class="thermal"><span>{{ t.name }}</span><div class="core-track"><i :style="{width:Math.min(100,t.temp_c/60*100)+'%',background:t.temp_c>60?'var(--warn)':'var(--green)'}"></i></div><b>{{ t.temp_c }}°C</b></div></div>
          </div>
          <div class="panel-card"><div class="pc-head"><h3>内核 · 系统</h3></div>
            <div class="kv tight">
              <div><span>内核版本</span><b class="mono sm">{{ phone.kernel||'—' }}</b></div>
              <div><span>开机时长</span><b>{{ fmtUptime(phone.uptime_s) }}</b></div>
              <div><span>本地时间</span><b>{{ phone.local_time||'—' }}</b></div>
              <div><span>主机名</span><b>{{ phone.hostname||'—' }}</b></div>
              <div><span>电池</span><b :class="phone.battery_available?'':'muted'">{{ phone.battery_available?phone.battery_percent+'%':'内核未暴露' }}</b></div>
              <div><span>运行进程</span><b>{{ phone.procs_running??'—' }}</b></div>
            </div>
            <div class="sub-label">Remote processors</div>
            <div class="rp-list"><span v-for="r in (phone.remoteprocs||[])" :key="r.name" class="rp" :class="{ok:r.state==='running'}"><i></i>{{ r.name }} · {{ r.state }}</span></div>
            <div class="sub-label">GPU / DRM</div><div class="rp-list"><span v-for="d in (phone.drm||[])" :key="d" class="rp ok"><i></i>{{ d }}</span></div>
          </div>
        </div>

        <!-- 网络 / 服务 / WiFi 健康 -->
        <div class="hw-grid">
          <div class="panel-card"><div class="pc-head"><h3>网络接口</h3></div>
            <div class="net-list">
              <div class="net"><b>WiFi (wlan0)</b><span>{{ phone.wlan0?.ip||'无 IP' }} · {{ phone.wlan0?.mac||'—' }}</span><span :class="phone.wlan0?.up?'good':'bad'">{{ phone.wlan0?.up?'UP':'DOWN' }} · RX {{ phone.wlan0?.rx_mb??'—' }} / TX {{ phone.wlan0?.tx_mb??'—' }} MB</span></div>
              <div class="net"><b>USB (usb0)</b><span>{{ phone.usb0?.ip||'—' }} · {{ phone.usb0?.mac||'—' }}</span><span>{{ phone.usb0?.up?'UP':'DOWN' }} · 救命通道</span></div>
              <div class="net"><b>默认网关</b><span class="mono">{{ phone.gateway||'—' }}</span><span>—</span></div>
            </div>
            <div class="sub-label">系统服务</div>
            <div class="svc-grid"><div v-for="(v,k) in (phone.services||{})" :key="k" class="svc" :class="{up:v==='started'}"><i></i><span>{{ k }}</span><b>{{ v }}</b></div></div>
          </div>
          <div class="panel-card"><div class="pc-head"><h3>WiFi 健康度</h3><span class="tag">本次开机累计</span></div>
            <div class="health-grid"><div v-for="it in [{k:'amsdu',l:'A-MSDU 停摆'},{k:'recovered',l:'链路恢复'},{k:'crashed',l:'固件崩溃'},{k:'vdev_hang',l:'vdev 卡死'},{k:'msa_rejected',l:'MSA 拒绝'}]" :key="it.k" class="health" :class="{bad:(phone.dmesg?.[it.k]||0)>0}"><b>{{ phone.dmesg?.[it.k]??'—' }}</b><span>{{ it.l }}</span></div></div>
            <div class="hint-line small">全 0 = 本次开机 WiFi 无异常。非零项见生产手册 §6.4 / §8。</div>
          </div>
        </div>
      </template>
    </section>

    <!-- ===== 日志 ===== -->
    <section v-if="tab==='logs'" class="pane">
      <div class="panel-card log-panel">
        <div class="pc-head"><h3>手机日志</h3><div class="log-ctl">
          <select v-model="logSource" @change="loadLogs"><option v-for="s in LOG_SOURCES" :key="s.id" :value="s.id">{{ s.label }}</option></select>
          <select v-model.number="logLines" @change="loadLogs"><option :value="80">80 行</option><option :value="150">150 行</option><option :value="300">300 行</option><option :value="500">500 行</option></select>
          <label class="chk"><input type="checkbox" v-model="logAuto" @change="toggleLogAuto"/> 自动</label>
          <button class="btn-mini" @click="loadLogs" :disabled="logLoading">{{ logLoading?'…':'刷新' }}</button>
        </div></div>
        <div ref="logBox" class="log-box"><pre>{{ logText||'加载中…' }}</pre></div>
      </div>
    </section>

    <!-- ===== 报表 ===== -->
    <section v-if="tab==='reports'" class="pane">
      <div class="panel-card"><div class="pc-head"><h3>实时概览</h3><button class="btn-mini" @click="loadHistory">刷新</button></div>
        <div class="mini-grid">
          <div class="mini-stat"><span>采样点数</span><b>{{ historyRows.length }}</b></div>
          <div class="mini-stat"><span>WiFi 在线率</span><b class="good">{{ historyRows.length?Math.round(historyRows.filter(r=>r.wifi_ok).length/historyRows.length*100):'—' }}%</b></div>
          <div class="mini-stat"><span>bot 在线率</span><b class="good">{{ historyRows.length?Math.round(historyRows.filter(r=>r.bot_ok).length/historyRows.length*100):'—' }}%</b></div>
          <div class="mini-stat"><span>当前告警</span><b :class="anomalyCount?'bad':'good'">{{ anomalyCount }}</b></div>
        </div>
      </div>
      <div class="chart-grid">
        <QQPhoneTrend :rows="historyRows" field="cpu" label="CPU 占用" unit="%" color="#8a5cff" :max="100"/>
        <QQPhoneTrend :rows="historyRows" field="mem" label="内存占用" unit="%" color="#4d9fff" :max="100"/>
        <QQPhoneTrend :rows="historyRows" field="temp" label="温度" unit="°C" color="#3ddc84" :max="80"/>
        <QQPhoneTrend :rows="historyRows" field="load1" label="负载 (1min)" unit="" color="#ff4d8d" :max="8"/>
      </div>
      <div class="hint-line">每 30 秒自动采样一次，存于本机 <code>data/phone_status_history.sqlite</code>；刚才打开的页面已开始记录。</div>
    </section>

    <!-- ===== SSH 终端 ===== -->
    <section v-if="tab==='ssh'" class="pane">
      <div class="panel-card ssh-panel">
        <div class="pc-head"><h3>SSH 终端 · {{ phone?.wifi_ip||'192.168.0.50' }}</h3><span class="tag danger">危险命令已拦截 · 全部审计</span></div>
        <div class="quick-cmds"><span>快捷：</span><button v-for="c in QUICK_CMDS" :key="c" class="btn-mini" @click="runSsh(c)">{{ c }}</button></div>
        <div ref="sshBox" class="ssh-box"><div v-for="(o,i) in sshOut" :key="i" class="ssh-line" :class="o.kind"><pre>{{ o.text }}</pre></div><div v-if="!sshOut.length" class="ssh-hint">输入命令并回车，在手机上执行（主机固定，不可更改）。↑↓ 翻历史。</div></div>
        <div class="ssh-input"><span>$</span><input v-model="sshCmd" @keydown="sshKey" placeholder="输入命令，例如：uptime" autocomplete="off" spellcheck="false"/><button class="btn-mini primary" @click="runSsh()" :disabled="sshBusy">{{ sshBusy?'执行中…':'执行' }}</button></div>
      </div>
    </section>

    <!-- ===== 配置 ===== -->
    <section v-if="tab==='config'" class="pane">
      <div class="config-bar">
        <div class="search"><span>⌕</span><input v-model="groupQuery" placeholder="搜索配置项 / 说明"/></div>
        <div class="acts"><span v-if="dirty" class="dirty-tip">● {{ dirtyCount }} 项未保存</span><button class="btn-mini" :disabled="loading" @click="loadConfig">重新加载</button><button class="btn-mini primary" :disabled="saving||!dirty" @click="save">{{ saving?'保存中…':'保存改动' }}</button></div>
      </div>
      <div v-for="g in filteredGroups" :key="g.name" class="panel-card cfg-group"><div class="pc-head"><h3>{{ g.name }}</h3><span class="tag">{{ g.items.length }} 项</span></div>
        <div v-for="it in g.items" :key="it.key" class="item" :class="{core:it.core}"><label>{{ it.label }}<em v-if="it.core">核心</em></label>
          <div class="field">
            <select v-if="it.type==='bool'" v-model="it.value"><option :value="true">开启</option><option :value="false">关闭</option></select>
            <select v-else-if="it.type==='select'" v-model="it.value"><option v-for="o in it.options||[]" :key="o.value" :value="o.value">{{ o.label }}</option></select>
            <textarea v-else-if="it.type==='textarea'" v-model="it.value" rows="3" :placeholder="it.placeholder"></textarea>
            <template v-else><input :type="it.secret&&!showSecret[it.key]?'password':'text'" v-model="it.value" :placeholder="it.placeholder"/><button v-if="it.secret" class="btn-mini" @click="showSecret[it.key]=!showSecret[it.key]">{{ showSecret[it.key]?'隐藏':'显示' }}</button></template>
          </div>
          <p class="desc" v-if="it.desc">{{ it.desc }}</p>
        </div>
      </div>
      <div v-if="!filteredGroups.length&&!loading" class="empty-dev"><b>无可配置项</b><p>官方 bot 端点不可达，或没有匹配「{{ groupQuery }}」的配置。</p></div>
    </section>

    <!-- ===== 须知 ===== -->
    <section v-if="tab==='notes'" class="pane">
      <div class="panel-card notes-card"><div class="pc-head"><h3>官方平台客观限制</h3><span class="tag">必读</span></div>
        <ol class="notes">
          <li>官方通道<b>拿不到用户 QQ 号</b>（只有 openid），按 QQ 号配的白/黑名单无效，访问控制依赖平台「服务范围」与群主邀请。</li>
          <li>机器人<b>不能主动加群</b>，需群主拉入；出图走主动消息，群主需打开「允许机器人主动发言」。</li>
          <li>消息<b>不能包含未配置的 URL</b>（错误码 40054010），视频等链接改为提示去任务中心查看。</li>
          <li>主动消息限频：60 条/分钟（全局）、单群 20 条/分钟、<b>1000 条/群/天</b>。</li>
          <li>被动回复仅 5 分钟内有效、每条用户消息最多回 5 次，超时自动转主动消息。</li>
          <li>生产 bot 在手机 <b>192.168.0.50:8081</b>；本机 8080 为历史回落端点，通常不可达属正常。</li>
        </ol>
      </div>
    </section>
  </div>
</template>

<style scoped>
.qqo { width:100%; box-sizing:border-box; padding:14px 20px 60px; color:var(--txt); }
.good { color:var(--green)!important; } .bad { color:var(--p5-red,var(--warn))!important; } .muted { color:var(--sub); }
.mono { font-family:var(--font-mono,monospace); font-size:11px; } .sm { font-size:11px; word-break:break-word; }
.hero { display:flex; align-items:center; justify-content:space-between; gap:18px; flex-wrap:wrap; padding:18px 22px; border:1px solid var(--line); border-radius:14px; background:linear-gradient(120deg,var(--card),var(--card-2)); position:relative; overflow:hidden; }
.hero::before { content:''; position:absolute; inset:0 auto 0 0; width:3px; background:linear-gradient(180deg,var(--pink),var(--pur),var(--blue)); }
.hero-main { display:flex; align-items:center; gap:14px; } .hero-mark { width:48px;height:48px;display:grid;place-items:center;border-radius:13px;background:var(--card-2);border:1px solid var(--line); }
.hero h1 { margin:0;font-size:21px; } .hero h1 .ver { font-size:12px;font-weight:400;color:var(--sub);margin-left:6px; }
.sub { margin:5px 0 0;font-size:12.5px;color:var(--sub); }
.hero-side { display:flex;align-items:center;gap:12px; } .stat-chips { display:flex;gap:7px;flex-wrap:wrap; }
.chip { display:inline-flex;align-items:center;gap:5px;padding:5px 11px;font-size:12px;border-radius:999px;border:1px solid var(--line);color:var(--sub);background:var(--bg-2); }
.chip.ok { color:var(--green);border-color:color-mix(in srgb,var(--green) 45%,transparent); } .chip.warn { color:var(--warn);border-color:color-mix(in srgb,var(--warn) 45%,transparent); }
.chip i { width:7px;height:7px;border-radius:50%;background:currentColor; }
.icon-btn { width:36px;height:36px;display:grid;place-items:center;border-radius:10px;border:1px solid var(--line);background:var(--card-2);color:var(--sub);cursor:pointer; } .icon-btn:hover { color:var(--txt);border-color:var(--pur); }
.notice { display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:14px;padding:11px 14px;border-radius:10px;font-size:12.5px; }
.warn-n { background:color-mix(in srgb,var(--warn) 10%,transparent);border:1px solid color-mix(in srgb,var(--warn) 30%,transparent);color:var(--warn); }
.tabs { display:flex;gap:5px;margin:16px 0;padding:6px;border:1px solid var(--line);border-radius:12px;background:var(--panel);flex-wrap:wrap; }
.tab { position:relative;display:inline-flex;align-items:center;gap:7px;padding:9px 16px;border:0;border-radius:8px;background:transparent;color:var(--sub);font-size:13px;cursor:pointer;transition:var(--dur-fast);white-space:nowrap; }
.tab:hover { color:var(--txt); } .tab.active { color:var(--txt);background:var(--card-2);box-shadow:0 1px 0 var(--pur) inset; }
.tab .ti { font-size:14px;opacity:.8; } .tab em { font-style:normal;font-size:10px;padding:1px 6px;border-radius:8px;background:var(--warn);color:#111; }
.live-dot { width:6px;height:6px;border-radius:50%;background:var(--green);animation:pulse 1.8s infinite; }
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.4} }
.pane { animation:fade .25s var(--ease-out); } @keyframes fade { from{opacity:0;transform:translateY(6px)} to{opacity:1;transform:none} }

.metric-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px; }
.metric { position:relative;padding:17px 20px;border:1px solid var(--line);border-radius:13px;background:var(--card);overflow:hidden;min-width:0; }
.metric::after { content:'';position:absolute;top:-40px;right:-40px;width:110px;height:110px;border-radius:50%;filter:blur(32px);opacity:.12; }
.accent-pur::after{background:var(--pur)} .accent-blue::after{background:var(--blue)} .accent-green::after{background:var(--green)} .accent-pink::after{background:var(--pink)}
.m-label { font-size:12px;color:var(--sub); } .m-value { margin:9px 0 5px;font-size:28px;font-weight:600;line-height:1.1; }
.m-value.small-v { font-size:19px; } .m-value small { font-size:14px;color:var(--sub);font-weight:400; } .m-foot { font-size:11.5px;color:var(--sub); }
.ring-line { display:flex;align-items:center;gap:8px;margin-top:11px; } .ring-line b { font-size:12px;color:var(--sub); } .bar { flex:1;height:6px;border-radius:4px;background:var(--card-2);overflow:hidden; }
.bar i { display:block;height:100%;background:linear-gradient(90deg,var(--blue),var(--pur));border-radius:4px;transition:width .4s var(--ease-out); }
.two-col { display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:14px; }
.panel-card { padding:18px 20px;border:1px solid var(--line);border-radius:13px;background:var(--card);min-width:0; }
.pc-head { display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px; }
.pc-head h3 { margin:0;font-size:14.5px; } .tag { font-size:11px;color:var(--sub);padding:3px 9px;border:1px solid var(--line);border-radius:6px;white-space:nowrap; }
.tag.danger { color:var(--warn);border-color:color-mix(in srgb,var(--warn) 40%,transparent); }
.kv { display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px; }
.kv div { display:flex;flex-direction:column;gap:4px;padding:11px 13px;border-radius:9px;background:var(--bg-2);min-width:0; }
.kv span { font-size:11.5px;color:var(--sub); } .kv b { font-size:13px;font-weight:500;word-break:break-word; }
.kv.tight div { padding:9px 11px; }
.quick-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px; }
.quick { display:flex;flex-direction:column;align-items:flex-start;gap:4px;padding:13px;border:1px solid var(--line);border-radius:10px;background:var(--bg-2);color:var(--txt);text-decoration:none;cursor:pointer;transition:var(--dur-fast);text-align:left; }
.quick:hover { border-color:var(--pur);transform:translateY(-2px); } .q-ico { font-size:19px;color:var(--pur); } .quick b { font-size:12.5px; } .quick small { font-size:10.5px;color:var(--sub); }
.hint-line { margin-top:14px;font-size:12px;color:var(--sub);line-height:1.6; } .hint-line.small { font-size:11px;margin-top:12px; } .hint-line code { color:var(--blue); }

.device-bar { display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;padding:14px 18px;margin-bottom:14px;border:1px solid var(--line);border-radius:12px;background:linear-gradient(90deg,var(--card),var(--card-2)); }
.dev-id { display:flex;align-items:center;gap:12px; } .dev-ico { width:40px;height:40px;display:grid;place-items:center;border-radius:10px;background:var(--card-2);border:1px solid var(--line);color:var(--green);font-size:21px; }
.dev-id b { display:block;font-size:14px; } .dev-id small { color:var(--sub);font-size:11px; }
.dev-ctl { display:flex;align-items:center;gap:9px;flex-wrap:wrap; } .conn { display:inline-flex;align-items:center;gap:6px;font-size:12px; } .conn i { width:8px;height:8px;border-radius:50%; }
.conn.ok { color:var(--green); } .conn.ok i { background:var(--green);box-shadow:0 0 0 3px color-mix(in srgb,var(--green) 18%,transparent); } .conn.bad { color:var(--p5-red,var(--warn)); } .conn.bad i { background:currentColor; }
.upd { font-size:11px;color:var(--sub); }
.btn-mini { padding:7px 13px;font-size:12px;border-radius:8px;border:1px solid var(--line);background:var(--card-2);color:var(--txt);cursor:pointer;transition:var(--dur-fast);white-space:nowrap; }
.btn-mini:hover:not(:disabled) { border-color:var(--pur); } .btn-mini:disabled { opacity:.5;cursor:not-allowed; }
.btn-mini.on { color:var(--green);border-color:color-mix(in srgb,var(--green) 40%,transparent); } .btn-mini.primary { background:var(--pur);border-color:var(--pur);color:#fff; }
.empty-dev { display:flex;flex-direction:column;align-items:center;gap:9px;padding:60px 20px;border:1px dashed var(--line);border-radius:13px;text-align:center; }
.empty-ico { font-size:34px;color:var(--warn); } .empty-dev b { font-size:15px; } .empty-dev p { margin:0;font-size:12.5px;color:var(--p5-red,var(--warn));word-break:break-all; } .empty-dev small { font-size:11px;color:var(--sub); }

.gauge-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px; }
.gauge-card { position:relative;display:flex;flex-direction:column;align-items:center;padding:18px 12px 14px;border:1px solid var(--line);border-radius:13px;background:var(--card); }
.g-track { fill:none;stroke:var(--card-2);stroke-width:7; } .g-val { fill:none;stroke-width:7;stroke-linecap:round;transform:rotate(-90deg);transform-origin:40px 40px;transition:stroke-dasharray .5s var(--ease-out); }
.g-center { position:absolute;top:24px;left:0;right:0;display:flex;flex-direction:column;align-items:center;pointer-events:none; }
.g-center b { font-size:19px; } .g-center b small { font-size:11px;font-weight:400;color:var(--sub); } .g-center span { font-size:10.5px;color:var(--sub); }
.g-foot { margin-top:8px;font-size:11px;color:var(--sub); }
.hw-grid { display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:14px; }
.sub-label { margin:15px 0 8px;font-size:11.5px;color:var(--sub);font-weight:500; }
.core-bars { display:flex;flex-direction:column;gap:6px; }
.core,.thermal { display:flex;align-items:center;gap:9px;font-size:11px; }
.core span,.thermal span { width:52px;color:var(--sub);flex:none; } .core b,.thermal b { width:46px;text-align:right;font-weight:500; }
.core-track { flex:1;height:6px;border-radius:4px;background:var(--card-2);overflow:hidden; }
.core-track i { display:block;height:100%;background:var(--pur);border-radius:4px; }
.mount-list { display:flex;flex-direction:column;gap:8px; }
.mount { display:grid;grid-template-columns:auto auto auto;gap:8px;align-items:center;font-size:11px;position:relative;padding-bottom:7px; }
.mount span:nth-child(2) { color:var(--sub); } .mount b { margin-left:auto;font-weight:500; } .mount i { position:absolute;left:0;bottom:0;height:2px;background:var(--blue);border-radius:2px; }
.thermal-list { display:flex;flex-direction:column;gap:5px;max-height:340px;overflow:auto; }
.thermal span { width:120px; } .rp-list { display:flex;gap:7px;flex-wrap:wrap; }
.rp { display:inline-flex;align-items:center;gap:6px;padding:5px 9px;border-radius:7px;background:var(--bg-2);font-size:10.5px; } .rp i { width:7px;height:7px;border-radius:50%;background:var(--sub); } .rp.ok i { background:var(--green); }
.net-list { display:flex;flex-direction:column;gap:9px; }
.net { display:flex;flex-direction:column;gap:3px;padding:10px 12px;border-radius:9px;background:var(--bg-2);font-size:11.5px; } .net b { font-size:12.5px; } .net span { color:var(--sub); }
.svc-grid { display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:8px; }
.svc { display:flex;align-items:center;gap:8px;padding:9px 11px;border-radius:9px;background:var(--bg-2);font-size:11.5px; }
.svc i { width:8px;height:8px;border-radius:50%;background:var(--sub);flex:none; } .svc.up i { background:var(--green);box-shadow:0 0 0 3px color-mix(in srgb,var(--green) 15%,transparent); }
.svc span { flex:1;word-break:break-all; } .svc b { font-size:10px;color:var(--sub);font-weight:400; }
.health-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:9px; }
.health { display:flex;flex-direction:column;align-items:center;gap:5px;padding:13px 8px;border-radius:10px;background:var(--bg-2);border:1px solid var(--line); }
.health b { font-size:22px;color:var(--green); } .health span { font-size:10.5px;color:var(--sub);text-align:center; } .health.bad b { color:var(--p5-red,var(--warn)); }

.log-panel { padding-bottom:14px; }
.log-ctl { display:flex;align-items:center;gap:9px;flex-wrap:wrap; }
.log-ctl select { padding:6px 10px;border-radius:8px;border:1px solid var(--line);background:var(--bg-2);color:var(--txt);font-size:12px; }
.chk { display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--sub); }
.log-box { height:560px;overflow:auto;border:1px solid var(--line);border-radius:10px;background:var(--bg-2);padding:12px 14px; }
.log-box pre { margin:0;font-family:var(--font-mono,monospace);font-size:11.5px;line-height:1.55;color:var(--txt);white-space:pre-wrap;word-break:break-all; }

.mini-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:11px; }
.mini-stat { padding:13px 15px;border:1px solid var(--line);border-radius:10px;background:var(--bg-2); }
.mini-stat span { display:block;font-size:11px;color:var(--sub);margin-bottom:6px; } .mini-stat b { font-size:17px;font-weight:600; }
.chart-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;margin-top:14px; }

.ssh-panel { padding-bottom:16px; }
.quick-cmds { display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin-bottom:12px; } .quick-cmds span { font-size:11px;color:var(--sub); }
.ssh-box { height:440px;overflow:auto;border:1px solid var(--line);border-radius:10px;background:var(--bg-2);padding:13px 15px; }
.ssh-line pre { margin:0 0 2px;font-family:var(--font-mono,monospace);font-size:11.5px;line-height:1.5;white-space:pre-wrap;word-break:break-all; }
.ssh-line.cmd pre { color:var(--pur); } .ssh-line.out pre { color:var(--txt); } .ssh-line.err pre { color:var(--p5-red,var(--warn)); }
.ssh-hint { font-size:12px;color:var(--sub); }
.ssh-input { display:flex;align-items:center;gap:9px;margin-top:11px;padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg-2); }
.ssh-input span { color:var(--green);font-family:var(--font-mono,monospace); } .ssh-input input { flex:1;border:0;outline:0;background:transparent;color:var(--txt);font-family:var(--font-mono,monospace);font-size:12.5px; }

.config-bar { display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px; }
.search { display:flex;align-items:center;gap:7px;flex:1;min-width:220px;max-width:380px;padding:8px 13px;border:1px solid var(--line);border-radius:9px;background:var(--card); }
.search span { color:var(--sub);font-size:17px; } .search input { flex:1;border:0;outline:0;background:transparent;color:var(--txt);font-size:13px; }
.acts { display:flex;align-items:center;gap:8px; } .dirty-tip { font-size:12px;color:var(--warn); }
.cfg-group { margin-bottom:14px; }
.item { display:grid;grid-template-columns:220px 1fr;gap:7px 16px;align-items:center;padding:12px 0;border-top:1px solid var(--line); }
.item.core label { color:var(--pink); } .item label { font-size:13px; } .item em { font-style:normal;font-size:10px;margin-left:6px;padding:1px 6px;border-radius:6px;background:color-mix(in srgb,var(--pink) 15%,transparent); }
.field { display:flex;gap:8px;align-items:center;min-width:0; }
.field input,.field select,.field textarea { flex:1;min-width:0;padding:8px 11px;border-radius:8px;border:1px solid var(--line);background:var(--bg-2);color:var(--txt);box-sizing:border-box;font-size:13px; }
.desc { grid-column:2;margin:0;font-size:11.5px;color:var(--sub);line-height:1.5; }

.notes-card { max-width:none; } .notes { margin:0;padding-left:22px;font-size:13px;line-height:2;color:var(--sub); } .notes b { color:var(--txt);font-weight:500; }

@media (max-width: 900px) {
  .two-col,.hw-grid { grid-template-columns:1fr; }
}
@media (max-width: 560px) {
  .health-grid,.mini-grid { grid-template-columns:repeat(2,1fr); }
  .item { grid-template-columns:1fr; } .desc { grid-column:1; }
  .qqo { padding:12px 12px 50px; }
}
</style>
