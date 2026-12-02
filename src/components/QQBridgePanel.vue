<script setup>
import { ref, computed, onMounted, onUnmounted, nextTick } from 'vue'
import { useConfirm } from '../composables/useConfirm.js'
import { toast } from '../store.js'
import { BRIDGE_BASE, VNC_URL, LOGVIEW_URL } from '../qqEndpoint.js'
// 2026-11-29：**服务编排只列手机上的 4 个个人链路服务**（QQ 登录页 6081 / SnowLuma
// 协议端 5099 / 个人机器人 8082 / 日志面板 8091）+ 每服务的实时日志与启停。
// 官方机器人（qq-bridge 8081 / 斗破 Agent 8765）不进服务编排；但本页的四个页签
// （对话 / 机器人配置 / 任务中心 / Warframe）、配置分组、触发口令、主题编辑器等
// **功能模块全部保留**——它们不属于「官方机器人展示」，不得再删。
// 服务启停走主项目后端（7788）：后端经 SSH + OpenRC 直接操作手机上的真实服务。
import { qqBridgeService, qqBridgeServiceStatus, qqBridgeServiceLog } from '../api.js'
// 页签子面板（2026-11-29 还原：四个页签与各自面板均为本页常驻模块，不再外移）
import QQChatPanel from './QQChatPanel.vue'
import QQTaskCenter from './QQTaskCenter.vue'
import WarframeAdminPanel from './WarframeAdminPanel.vue'
// 表情包管理弹窗（2026-11-30）：自包含组件，读写个人机器人 8082 的 /api/qq/stickers*。
// 单独成文件的原因：本文件已 141KB，仓库有 200KB 单文件硬闸，再往里堆模板就提交不了了。
import StickerManager from './StickerManager.vue'

// ============================================================================
// QQ 机器人图形化管理后台（桥接 qq_bridge 配置接口，单向依赖，不污染主项目后端）
// ----------------------------------------------------------------------------
// 配置数据全部存于 qq_bridge/.env（由 8080 的配置接口读写），本页只做展示与编辑。
// 区分「常规参数」与「核心参数」：
//   - 核心参数（身份/权限/连接/通道/模板）：红色标识 + 保存时二次确认，改动风险高
//   - 常规参数：正常编辑保存；两类写入 .env 后均【需重启 QQ 机器人】生效
// ============================================================================
// 机器人地址来自唯一真源 src/qqEndpoint.js（手机 192.168.0.50:8081）
const BRIDGE = BRIDGE_BASE

const groups = ref([])
const original = ref([])
const loading = ref(false)
const saving = ref(false)
const bridgeOk = ref(false)
const showSecret = ref({})
const qqGroups = ref([])

async function loadGroups() {
  try {
    const r = await fetch(BRIDGE + '/api/qq/groups', { headers: { Accept: 'application/json' } })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    const data = await r.json()
    qqGroups.value = (data.groups || []).sort((a, b) => (b.monitored - a.monitored) || String(a.name).localeCompare(b.name))
  } catch (e) {
    qqGroups.value = []
  }
}

// 2026-09-16：拉取触发口令清单（内置暗号 + 可配关键词 + 自定义，只读展示）
async function loadIntents() {
  try {
    const r = await fetch(BRIDGE + '/api/qq/intents', { headers: { Accept: 'application/json' } })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    intents.value = await r.json()
    maidRaw.value = intents.value?.maid_raw || ''
    if (intents.value && intents.value.custom_raw !== undefined) {
      customRaw.value = intents.value.custom_raw
    } else {
      // 旧 bridge（无 custom_raw）：从自定义条目重建原文
      const lines = []
      for (const g of intents.value?.groups || []) {
        for (const it of g.items || []) {
          if (it.mode) lines.push(it.phrase + (it.mode === 'prefix' ? '!' : '') + ' => ' + it.command)
        }
      }
      customRaw.value = lines.join('\n')
    }
  } catch (e) {
    intents.value = null
  }
}

// ---- 服务启停（手机 OpenRC：qq-bridge / qq-doupo-agent / qq-snowluma / snowluma-native / logview / qq-login）----
// 2026-09-06 修复「状态显示不准确」：以前只看 bridge 是否在 8080 监听，bridge 活着
// 但协议端掉线 / QQ 未登录时页面照样显示"服务运行中"，实际机器人完全收不到消息。
// 现在后端返回分层事实：bridge_running(=个人机器人在跑) / napcat_running(=协议端在跑) / online，
// 只有 online 为真才代表协议端与 8082 已建立连接、能收能发。
const svc = ref({
  // ---- 手机生产环境（2026-11-29 起）----
  phone: { host: '192.168.0.50', user: 'pmos', ssh_ok: false, error: '' },
  personal: { online: false, running: false, port: 8082 },   // 个人机器人（snowluma 8082）
  vnc_url: 'http://192.168.0.50:6081/vnc.html',
  logview_url: 'http://192.168.0.50:8091/',
  // ---- 兼容旧字段（其它组件仍读 running / bridge_running）----
  bridge_running: false,
  napcat_running: false,
  online: false,
  self_id: null,
  connect_count: 0,
  napcat_port: 6081,
  webui_url: '',
  // 统一服务视图：后端 /qq-bridge/service/status 按手机 OpenRC 真实状态给出
  services: [],
})
const svcRunning = ref(false)
const svcBusy = ref(false)
// 状态接口是否拿得到（拿不到 → 顶部状态显示「未知」，而不是假装离线）
const svcFetchOk = ref(true)
let svcTimer = null

// 页签：chat=对话（聊天记录/群成员/黑白名单），config=机器人配置
const tab = ref('chat')

// 综合在线状态（页面主徽标）——只反映个人机器人链路：snowluma 8082 ← 协议端 5099 ← QQ 登录页
const botState = computed(() => {
  const s = svc.value
  if (!svcFetchOk.value) {
    return {
      key: 'unknown',
      text: '状态未知',
      tip: '连不上主项目后端（7788），服务状态暂时无法确认——请检查后端是否在运行',
    }
  }
  if (s.personal && s.personal.online) {
    return {
      key: 'online',
      text: '个人机器人在线',
      tip: '个人机器人（8082）已连上协议端，能正常收发私聊消息',
    }
  }
  if (!s.bridge_running) {
    return { key: 'offline', text: '服务已停止', tip: '手机上的个人机器人（qq-snowluma 8082）没在运行，点「全部启动」拉起整条链路' }
  }
  if (!s.napcat_running) {
    return { key: 'offline', text: '协议端未运行', tip: '个人机器人在跑，但 SnowLuma 协议端（snowluma-native 5099）没启动，消息通道是断的' }
  }
  return {
    key: 'wait',
    text: '等待 QQ 登录',
    tip: '协议端在跑，但还没和机器人连上——点「QQ 登录页」在 noVNC 里确认 QQ 是否掉线',
  }
})

const confirm = useConfirm()

function _normalize(groupsRaw) {
  // 把 int/float 的显示值规整为 number；intlist 解析为 number 数组便于多选下拉绑定
  // 2026-09-07 升级：兼容 select options 的两种形态——老格式 [str] 与新格式 [{value,label}]，
  // 一律归一化为 [{value,label}]，给 select 渲染一份统一逻辑；strlist 拆为字符串数组给 tag chip 用
  return groupsRaw.map((g) => ({
    ...g,
    items: g.items.map((it) => {
      let v = it.value
      if (it.type === 'int') v = parseInt(it.value, 10) || 0
      else if (it.type === 'float') v = parseFloat(it.value) || 0.0
      else if (it.type === 'bool') v = !!it.value
      else if (it.type === 'intlist') {
        v = String(it.value || '')
          .split(/[,，]/)
          .map((s) => parseInt(s.trim(), 10))
          .filter((n) => !isNaN(n))
      } else if (it.type === 'strlist') {
        // 关键词类（DRAW/TEST）拆为字符串数组，tag chip 直接绑 v-model
        v = String(it.value || '')
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean)
      }
      return {
        ...it,
        value: v,
        // 归一化 options：字符串数组 → {value,label}，对象数组透传
        options: Array.isArray(it.options)
          ? it.options.map((o) => (typeof o === 'string' ? { value: o, label: o } : o))
          : it.options,
      }
    }),
  }))
}

function _findItem(key) {
  for (const g of groups.value) {
    for (const it of g.items) {
      if (it.key === key) return it
    }
  }
  return null
}

// ---- 数字输入的「单位 + 预设按钮」辅助（2026-09-07 优化）----
const NUM_UNIT = {
  PRIVATE_COOLDOWN: '秒', GROUP_COOLDOWN: '秒', PROMPT_MAX_LEN: '字',
  DAILY_QUOTA: '次/天', STICKER_CHANCE: '概率', STICKER_COOLDOWN: '秒',
  LOCAL_QUEUE_TIMEOUT: '秒', LOCAL_QUEUE_INTERVAL: '秒',
  MANJU_HTTP_TIMEOUT: '秒', MANJU_HTTP_TIMEOUT_IMG: '秒', MANJU_HTTP_TIMEOUT_VIDEO: '秒',
  TASK_TIMEOUT: '秒', POLL_INTERVAL: '秒', REPLY_DELAY_MIN: '秒', REPLY_DELAY_MAX: '秒',
  SESSION_TTL: '秒', CHOICE_TIMEOUT: '秒', LOCAL_STEPS: '步', LOCAL_CFG: 'CFG',
  LOCAL_WIDTH: 'px', LOCAL_HEIGHT: 'px', LOCAL_STRENGTH: '重绘幅度',
}

const NUM_PRESETS = {
  VIDEO_MAX_BYTES: [
    { label: '100MB', value: 100 * 1024 * 1024 },
    { label: '500MB', value: 500 * 1024 * 1024 },
    { label: '1GB', value: 1024 * 1024 * 1024 },
    { label: '2GB', value: 2 * 1024 * 1024 * 1024 },
  ],
  PRIVATE_COOLDOWN: [{ label: '5s', value: 5 }, { label: '10s', value: 10 }, { label: '30s', value: 30 }, { label: '60s', value: 60 }],
  GROUP_COOLDOWN: [{ label: '3s', value: 3 }, { label: '5s', value: 5 }, { label: '10s', value: 10 }, { label: '30s', value: 30 }],
  TASK_TIMEOUT: [{ label: '5min', value: 300 }, { label: '15min', value: 900 }, { label: '30min', value: 1800 }, { label: '1h', value: 3600 }, { label: '2h', value: 7200 }, { label: '5h(上限)', value: 18000 }],
  CHOICE_TIMEOUT: [{ label: '30s', value: 30 }, { label: '60s', value: 60 }, { label: '2min', value: 120 }, { label: '5min', value: 300 }],
  SESSION_TTL: [{ label: '10min', value: 600 }, { label: '30min', value: 1800 }, { label: '1h', value: 3600 }, { label: '2h', value: 7200 }],
  POLL_INTERVAL: [{ label: '1s', value: 1.0 }, { label: '3s', value: 3.0 }, { label: '5s', value: 5.0 }, { label: '10s', value: 10.0 }],
  LOCAL_QUEUE_TIMEOUT: [{ label: '5min', value: 300 }, { label: '15min', value: 900 }, { label: '30min', value: 1800 }, { label: '1h', value: 3600 }],
  MANJU_HTTP_TIMEOUT: [{ label: '10s', value: 10.0 }, { label: '30s', value: 30.0 }, { label: '60s', value: 60.0 }, { label: '120s', value: 120.0 }],
  MANJU_HTTP_TIMEOUT_IMG: [{ label: '60s', value: 60.0 }, { label: '120s', value: 120.0 }, { label: '180s', value: 180.0 }, { label: '300s', value: 300.0 }],
  MANJU_HTTP_TIMEOUT_VIDEO: [{ label: '5min', value: 300.0 }, { label: '10min', value: 600.0 }, { label: '20min', value: 1200.0 }, { label: '30min', value: 1800.0 }],
  REPLY_DELAY_MIN: [{ label: '0.5s', value: 0.5 }, { label: '1s', value: 1.0 }, { label: '2s', value: 2.0 }, { label: '3s', value: 3.0 }],
  REPLY_DELAY_MAX: [{ label: '2s', value: 2.0 }, { label: '3s', value: 3.0 }, { label: '5s', value: 5.0 }, { label: '10s', value: 10.0 }],
  DAILY_QUOTA: [{ label: '20', value: 20 }, { label: '50', value: 50 }, { label: '100', value: 100 }, { label: '500', value: 500 }],
  STICKER_COOLDOWN: [{ label: '30s', value: 30 }, { label: '60s', value: 60 }, { label: '5min', value: 300 }, { label: '10min', value: 600 }],
  STICKER_CHANCE: [{ label: '关', value: 0 }, { label: '10%', value: 0.1 }, { label: '25%', value: 0.25 }, { label: '50%', value: 0.5 }],
  LOCAL_STEPS: [{ label: '8（蒸馏）', value: 8 }, { label: '20', value: 20 }, { label: '30', value: 30 }, { label: '50', value: 50 }],
  LOCAL_CFG: [{ label: '1.0（蒸馏）', value: 1.0 }, { label: '7.0', value: 7.0 }, { label: '9.0', value: 9.0 }, { label: '12.0', value: 12.0 }],
}

// VIDEO_MAX_BYTES 字节太大不便阅读，单独动态显示为人类单位（显示层，存储仍为字节）
function numUnitText(it) {
  if (it.key === 'VIDEO_MAX_BYTES') {
    const v = Number(it.value) || 0
    if (v >= 1024 * 1024 * 1024) return (v / 1024 / 1024 / 1024).toFixed(2) + ' GB'
    if (v >= 1024 * 1024) return (v / 1024 / 1024).toFixed(0) + ' MB'
    if (v >= 1024) return (v / 1024).toFixed(0) + ' KB'
    return v + ' B'
  }
  return NUM_UNIT[it.key] || ''
}
function numPresetsFor(key) { return NUM_PRESETS[key] || [] }

// ---- 回复语默认文案（与 config.py Config 保持一致）----
const DEFAULT_REPLIES = {
  TEST_REPLY: '在呢喵~ 想画图就发「生图 + 描述」（例：生图 夕阳下的猫），不懂咋使唤本喵就喊「你能干啥」瞅一眼。闲聊免开尊口哈。',
  GROUP_JOIN_REPLY: '哟，又双叒被丢进新群了。行吧行吧，看你们这么热情，本喵就勉为其难住下喵~ 正经事——画图——随时吩咐；闲聊嘛（微笑），别指望我陪你演哈。',
  GROUP_WELCOME_REPLY: '哟，来新人了？行吧，欢迎欢迎（勉强鼓掌）。本喵提前声明：只接画图这摊正经活，闲聊别来@我，要图直说就完事儿。',
}

// ---- 特殊按钮：测试连接 / 恢复默认 / 获取当前（2026-09-07）----
async function testApiConn() {
  const item = _findItem('MANJU_API_BASE')
  if (!item) return
  const url = String(item.value || '').trim().replace(/\/api\/v\d+\/?$/, '')
  if (!url) { toast.warn('请先填写主项目 API 地址'); return }
  toast.info('正在测试主项目连接…')
  try {
    // 优先试 /api/v1/templates（无副作用、有数据即代表 7788 在跑）
    const r = await fetch(url + '/api/v1/templates?size=1', { method: 'GET' })
    if (r.ok) {
      const j = await r.json().catch(() => null)
      const data = j && (j.data || j)
      const n = (data && (data.total || (data.list || []).length)) ?? '?'
      toast.success(`主项目连接正常（7788 在跑，模板接口返回正常：共 ${n} 条）`)
    } else {
      toast.error(`连接失败：HTTP ${r.status}（检查 7788 是否在跑）`)
    }
  } catch (e) {
    toast.error('连接异常：' + (e.message || e) + '（主项目未启 / 跨域 / 防火墙）')
  }
}

function resetReply(key) {
  const item = _findItem(key)
  const def = DEFAULT_REPLIES[key]
  if (!item || !def) return
  item.value = def
  toast.success('已恢复默认文案（保存后生效）')
}

async function getCurrentUin() {
  // 从 /api/qq/status 拿 self_id（机器人当前登录的 QQ），由 connector 实时记录
  try {
    const r = await fetch(BRIDGE + '/api/qq/status', { headers: { Accept: 'application/json' } })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    const data = await r.json()
    const sid = data.self_id
    if (!sid) {
      toast.warn('机器人未在线（NapCat 未连 / QQ 未登录），无法获取登录 QQ')
      return
    }
    const item = _findItem('BOT_UIN')
    if (item) {
      item.value = String(sid)
      toast.success(`已填入当前登录的 QQ：${sid}（保存后需重启 NapCat 生效）`)
    }
  } catch (e) {
    toast.error('获取失败：' + (e.message || e))
  }
}

function _findOriginal(groupName, key) {
  const g = original.value.find((x) => x.name === groupName)
  if (!g) return undefined
  const it = g.items.find((x) => x.key === key)
  return it ? it.value : undefined
}

const dirtyCount = computed(() => {
  let n = 0
  let core = 0
  for (const g of groups.value) {
    for (const it of g.items) {
      const o = _findOriginal(g.name, it.key)
      if (JSON.stringify(it.value) !== JSON.stringify(o)) {
        n++
        if (it.core) core++
      }
    }
  }
  return { total: n, core }
})

async function load() {
  loading.value = true
  try {
    const r = await fetch(BRIDGE + '/api/qq/config', { headers: { Accept: 'application/json' } })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    const data = await r.json()
    groups.value = _normalize(data.groups)
    original.value = JSON.parse(JSON.stringify(groups.value))
    bridgeOk.value = true
    // 默认高亮第一个分组
    activeGroup.value = groups.value[0]?.name || ''
    // 同时拉取机器人真实群列表，供监听群/黑白名单选择器使用
    await loadGroups()
    // 2026-09-16：拉取触发口令清单
    loadIntents()
    // 异步拉模板下拉（2026-09-07：避开 get_config_view 内联的 4s 同步阻塞）
    loadTemplatesAsync()
  } catch (e) {
    bridgeOk.value = false
    toast.error('无法连接 QQ 机器人服务（8080）：' + e.message)
  } finally {
    loading.value = false
  }
}

async function loadTemplatesAsync() {
  // 调 bridge 的 /api/qq/templates 代理（4s 超时，失败容错空 list）
  // 拿到 [{value,label}] 后替换 LOCAL_TEMPLATE_ID 的 options，select 立即可见模板列表
  try {
    const r = await fetch(BRIDGE + '/api/qq/templates')
    if (!r.ok) return
    const j = await r.json()
    if (!j || !j.ok || !Array.isArray(j.items) || j.items.length === 0) return
    const item = _findItem('LOCAL_TEMPLATE_ID')
    if (item) item.options = j.items
  } catch {
    // 静默：主项目未启时后端已容错，UI 不再二次报错
  }
}

function serialize(it) {
  if (it.type === 'bool') return it.value ? 'true' : 'false'
  if (it.type === 'intlist') return (it.value || []).join(',')
  return String(it.value ?? '')
}

async function save() {
  const updates = {}
  let coreCount = 0
  for (const g of groups.value) {
    for (const it of g.items) {
      const o = _findOriginal(g.name, it.key)
      if (JSON.stringify(it.value) !== JSON.stringify(o)) {
        updates[it.key] = serialize(it)
        if (it.core) coreCount++
      }
    }
  }
  if (!Object.keys(updates).length) {
    toast('没有改动')
    return
  }
  if (coreCount > 0) {
    const ok = await confirm.open({
      title: '修改核心参数',
      message: `即将修改 ${coreCount} 个核心参数（身份/权限/连接/通道），可能影响机器人运行甚至导致掉线。确认保存？保存后需重启 QQ 机器人生效。`,
      danger: true,
      confirmText: '确认保存',
    })
    if (!ok) return
  }
  saving.value = true
  try {
    const r = await fetch(BRIDGE + '/api/qq/config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ updates }),
    })
    const res = await r.json()
    if (res.errors && Object.keys(res.errors).length) {
      toast.error('保存失败：' + JSON.stringify(res.errors))
    } else {
      toast.success(`已保存 ${res.saved.length} 项，重启 QQ 机器人后生效`)
      original.value = JSON.parse(JSON.stringify(groups.value))
    }
  } catch (e) {
    toast.error('保存请求失败：' + e.message)
  } finally {
    saving.value = false
  }
}

function toggleSecret(key) {
  showSecret.value[key] = !showSecret.value[key]
}

// ---- 服务启停（2026-11-29：生产环境在手机，后端经 SSH + OpenRC 操作真实服务）----
// 打开手机上的 QQ 界面（noVNC）：扫码登录、查看在线状态都在这里
function openWebUI() {
  openExternal(svc.value.vnc_url || svc.value.webui_url || PHONE_UI.vnc)
}
// 打开手机侧自研日志面板（8091）
function openLogview() {
  openExternal(svc.value.logview_url || PHONE_UI.logs)
}

function applyStatus(s) {
  if (!s) return
  svc.value = {
    phone: s.phone || svc.value.phone,
    personal: s.personal || svc.value.personal,
    vnc_url: s.vnc_url || svc.value.vnc_url,
    logview_url: s.logview_url || svc.value.logview_url,
    bridge_running: !!(s.bridge_running ?? s.running),
    napcat_running: !!s.napcat_running,
    online: !!s.online,
    self_id: s.self_id ?? null,
    connect_count: s.connect_count || 0,
    napcat_port: s.napcat_port || 6081,
    webui_url: s.webui_url || svc.value.webui_url,
    services: Array.isArray(s.services) ? s.services : (svc.value.services || []),
  }
  svcRunning.value = svc.value.bridge_running
}

async function refreshSvc() {
  try {
    applyStatus((await qqBridgeServiceStatus()) || {})
    svcFetchOk.value = true
  } catch {
    svcFetchOk.value = false
    svcRunning.value = false
    svc.value = { ...svc.value, phone: { ...(svc.value.phone || {}), ssh_ok: false }, services: [] }
  }
}

// 服务卡片：直接用后端 services（手机 OpenRC 六个真实服务）。
// 后端没返回时不留假卡片——宁可空着显示「状态未知」，也不凭猜画卡片。
const svcCards = computed(() => svc.value.services || [])

// 卡片三态：在线 / 离线 / 未知（未知 = 后端没给该服务，或状态还没拿到）
function stateOf(s) {
  if (!s) return 'unknown'
  if (s.unknown) return 'unknown'
  if (s.running === true) return 'online'
  if (s.running === false) return 'offline'
  return 'unknown'
}

const STATE_TEXT = { online: '在线', offline: '离线', unknown: '未知' }
function stateText(s) {
  return STATE_TEXT[stateOf(s)] || '未知'
}

// ---------------------------------------------------------------------------
// 手机快捷入口（2026-11-29）
// 生产环境已迁到手机（小米6 / postmarketOS 纯 Linux 直跑）：扫码登录走 noVNC，
// 日志走自研面板 8091。NapCat 容器的「快速登录密码回退」机制彻底废弃。
// ---------------------------------------------------------------------------
const PHONE_UI = {
  vnc: VNC_URL,
  logs: LOGVIEW_URL,
}
const phoneHost = computed(() => (svc.value.phone && svc.value.phone.host) || '192.168.0.50')
const phoneOk = computed(() => !!(svc.value.phone && svc.value.phone.ssh_ok))
const phoneErr = computed(() => (svc.value.phone && svc.value.phone.error) || '')

function openExternal(url) {
  try { window.open(url, '_blank', 'noopener') } catch { /* 被浏览器拦截则忽略 */ }
}

const SVC_LABEL = { start: '启动', stop: '停止', restart: '重启' }
const SVC_NAME = {
  all: '全部服务',
  snowluma: '个人机器人',
  proto: 'SnowLuma 协议端',
  logview: '日志面板',
  qqlogin: 'QQ 登录页',
}

// ---------------------------------------------------------------------------
// 服务实时日志弹窗（服务卡右上角纯图标按钮触发）
// 打开即 2s 轮询 /qq-bridge/service/log?service=xxx，默认跟随最新行；
// 用户往上滚就暂停跟随（避免刚翻到报错就被拽回底部），再滚回底部自动恢复。
// ---------------------------------------------------------------------------
const logSvc = ref('')            // '' = 弹窗关闭，否则是服务卡片 id（bridge/agent/snowluma/proto/logview/qqlogin）
const logText = ref('')
const logMeta = ref({ file: '', hint: '', bytes: 0, tail: 300 })
const logErr = ref('')
const logAuto = ref(true)         // 是否自动滚到底
const logBusy = ref(false)
const logBody = ref(null)
let logTimer = null
let logInflight = false

const LOG_SVC_NAME = SVC_NAME

const logLines = computed(() => {
  const raw = (logText.value || '').replace(/[\s\u0000]+$/, '')
  if (!raw) return []
  return raw.split('\n').map((t, i) => {
    // 只做着色标记，不改原文；顺序有意义：先判致命/错误，再判告警。
    // 注：故意不匹配裸「Exception」——协议端每次重连都会打正常噪声，
    // 一染红整屏反而看不见真问题；真崩溃一定带 Traceback。
    let cls = ''
    if (/KickedOffLine|下线通知|Login Error|Traceback|\b(FATAL|CRITICAL|ERROR)\b/i.test(t)) cls = 'is-err'
    else if (/\b(WARN|WARNING|deprecated)\b/i.test(t)) cls = 'is-warn'
    return { n: i + 1, t, cls }
  })
})

const logSizeText = computed(() => {
  const b = logMeta.value.bytes || 0
  if (!b) return ''
  if (b >= 1048576) return (b / 1048576).toFixed(1) + ' MB'
  return Math.max(1, Math.round(b / 1024)) + ' KB'
})

async function scrollLogToEnd() {
  await nextTick()
  const el = logBody.value
  if (el) el.scrollTop = el.scrollHeight
}

async function fetchServiceLog() {
  if (!logSvc.value || logInflight) return
  logInflight = true
  logBusy.value = true
  try {
    const r = await qqBridgeServiceLog(logSvc.value, 300)
    logText.value = r.text || ''
    logMeta.value = { file: r.file || '', hint: r.hint || '', bytes: r.bytes || 0, tail: r.tail || 300 }
    logErr.value = ''
    if (logAuto.value) await scrollLogToEnd()
  } catch (e) {
    logErr.value = '拉取日志失败：' + (e.message || e)
  } finally {
    logInflight = false
    logBusy.value = false
  }
}

function onLogScroll() {
  const el = logBody.value
  if (!el) return
  logAuto.value = el.scrollHeight - el.scrollTop - el.clientHeight < 28
}

function toggleLogAuto() {
  logAuto.value = !logAuto.value
  if (logAuto.value) void scrollLogToEnd()
}

function onLogKeydown(e) {
  if (e.key === 'Escape') closeServiceLog()
}

function openServiceLog(id) {
  logSvc.value = id
  logText.value = ''
  logErr.value = ''
  logAuto.value = true
  void fetchServiceLog()
  if (logTimer) clearInterval(logTimer)
  logTimer = setInterval(fetchServiceLog, 2000)
  window.addEventListener('keydown', onLogKeydown)
}

function closeServiceLog() {
  logSvc.value = ''
  if (logTimer) clearInterval(logTimer)
  logTimer = null
  window.removeEventListener('keydown', onLogKeydown)
}

// ---------------------------------------------------------------------------
// 服务「物理位置」弹窗（2026-11-30，服务卡日志图标旁的纯图标按钮触发）
//
// 为什么要它：手机上这套服务散在 /home/pmos、/opt、/etc/init.d、/var/log 各处，
// 出问题时要去 SSH 里 ls 半天才知道东西在哪。这里把每个服务的脚本/程序/配置/
// 数据/日志/运行时位置一次列全，可单条复制、也可整段复制。
//
// 路径真源：后端 server/routers_qq.py::_QQ_PHONE_SERVICES[].paths（上机实测过的
// 绝对路径）。前端**不做任何路径拼接或猜测**，只渲染后端给的行 —— 否则一处
// 目录挪了，页面就会长期骗人。
// ---------------------------------------------------------------------------
const locSvc = ref('')      // '' = 关闭；否则是服务卡 id
const locCard = computed(() => svcCards.value.find((c) => c.id === locSvc.value) || null)
const locRows = computed(() => (locCard.value && locCard.value.paths) || [])

function openServiceLoc(id) {
  locSvc.value = id
  window.addEventListener('keydown', onLocKeydown)
}
function closeServiceLoc() {
  locSvc.value = ''
  window.removeEventListener('keydown', onLocKeydown)
}
function onLocKeydown(e) {
  if (e.key === 'Escape') closeServiceLoc()
}

// 复制：优先 Clipboard API（127.0.0.1 是安全上下文；从局域网 IP 打开时可能不可用），
// 失败退回 textarea + execCommand，两种情况都给出明确 toast，不静默失败。
async function copyText(text, okMsg) {
  const s = String(text || '')
  if (!s) return
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(s)
      toast.success(okMsg || '已复制')
      return
    }
    throw new Error('clipboard unavailable')
  } catch (e) {
    try {
      const ta = document.createElement('textarea')
      ta.value = s
      ta.setAttribute('readonly', '')
      ta.style.cssText = 'position:fixed;top:-1000px;left:-1000px;opacity:0'
      document.body.appendChild(ta)
      ta.select()
      const ok = document.execCommand('copy')
      document.body.removeChild(ta)
      if (!ok) throw new Error('execCommand copy failed')
      toast.success(okMsg || '已复制')
    } catch (e2) {
      toast.warn('复制失败，请手动选中路径复制')
    }
  }
}
// 当前正在操作的服务 id（'' = 空闲；'all' = 全部服务）。用来只禁用相关按钮，避免整页锁死。
const svcBusyId = ref('')

// 风险动作的二次确认文案：按「服务:动作」命中，未命中则不弹（如各服务的启动）
const SVC_CONFIRM = {
  'all:stop': {
    title: '停止全部服务',
    msg: '按反序停掉手机上的个人机器人整条链路（日志面板 → 个人机器人 → 协议端 → QQ 登录页）。\n注意：QQ 登录页（qq-login）会连 QQ 进程一起停，恢复需要重新扫码。确认停止？',
  },
  'all:start': {
    title: '启动全部服务',
    msg: '按依赖顺序启动：QQ 登录页 → SnowLuma 协议端 → 个人机器人 → 日志面板。约 10~30 秒。确认启动？',
  },
  'all:restart': {
    title: '重启全部服务',
    msg: '逐个安全重启个人机器人链路的服务。\n不会重启 QQ 登录页，所以 QQ 不会掉线。期间机器人离线约 10~30 秒。确认重启？',
  },
  'snowluma:stop': { title: '停止个人机器人', msg: '停止后你的私人 QQ 机器人下线，收不到也回不了消息。协议端与 QQ 登录页不受影响。确认停止？' },
  'snowluma:restart': { title: '重启个人机器人', msg: '只重启 8082 的机器人进程，不影响协议端与 QQ 登录态，几秒即恢复。确认重启？' },
  'proto:stop': { title: '停止 SnowLuma 协议端', msg: '停止后 OneBot 通道断开，个人机器人（8082）会显示离线；QQ 本体不受影响、登录态保留。确认停止？' },
  'proto:restart': { title: '重启 SnowLuma 协议端', msg: '会重启 node 并重新注入已登录的 QQ（QQ 不会掉线），上层机器人几秒内自动重连。确认重启？' },
  'logview:stop': { title: '停止日志面板', msg: '只影响 8091 看板，不影响机器人收发。确认停止？' },
  'logview:restart': { title: '重启日志面板', msg: '日志面板重启约 3~5 秒，期间看板短暂不可用。确认重启？' },
  'qqlogin:stop': { title: '停止 QQ 登录页', msg: '⚠️ 会停掉 Xvfb + QQ + noVNC 整套登录环境：QQ 进程被杀，登录态需要重新扫码。确认停止？' },
  'qqlogin:restart': { title: '重启 QQ 登录页', msg: '⚠️ 会杀掉 QQ 进程后重启（登录态需要重新扫码）。只在二维码打不开 / 登录卡死时使用。确认重启？' },
}

// 统一入口：service = all / bridge / agent / snowluma / proto / logview / qqlogin
async function runServiceAction(service, action) {
  if (svcBusy.value) return
  const label = SVC_LABEL[action] || action
  const name = SVC_NAME[service] || service
  const c = SVC_CONFIRM[service + ':' + action]
  if (c && (action === 'stop' || action === 'restart')) {
    const okay = await confirm.open({
      title: c.title,
      message: c.msg,
      danger: true,
      confirmText: '确认' + label,
    })
    if (!okay) return
  }
  svcBusy.value = true
  svcBusyId.value = service
  try {
    const r = await qqBridgeService(action, service)
    if (r.busy) {
      toast.warn('已有启停操作在执行，请稍后再试')
    } else if (r.success) {
      toast.success(`${name}已${label}`)
    } else {
      toast.error(`${name}${label}失败：` + (r.output || '未知错误'))
    }
    if (r && r.status) applyStatus(r.status)
    await refreshSvc()
    // 启动/重启后配置可能变化（如改了 .env 里的账号），重新拉一次
    if (action !== 'stop') await load()

    // 启动/重启后官方仍未在线 → 大概率要重新扫码，直接把 noVNC 登录页开出来
    if (action !== 'stop' && r && r.success && !svc.value.online
        && (service === 'all' || service === 'bridge')) {
      openWebUI()
      toast.warn('官方机器人尚未在线：已打开手机 QQ 登录页，扫码后即可恢复')
    }
  } catch (e) {
    toast.error(`${name}${label}失败：` + (e.message || e))
  } finally {
    svcBusy.value = false
    svcBusyId.value = ''
  }
}

// 顶部「全部启动 / 全部重启 / 全部停止」
function svcAction(action) {
  return runServiceAction('all', action)
}

// ============================================================================
// UI 优化新增：搜索过滤 + 左侧分组导航 + 分组折叠（参考 2026 年后台配置页设计）
//   - 搜索：按 label / key / desc 即时过滤（配置项多时快速定位）
//   - 左侧导航：分组锚点，点击平滑滚动 + 高亮 + 该组改动数徽标
//   - 折叠：每个分组头部可折叠/展开，降低首屏信息密度
// ============================================================================
const query = ref('')
const activeGroup = ref('')
const groupRefs = ref({})
const collapsed = ref({})
// 2026-09-16：触发口令清单（只读查看，/api/qq/intents）
const intents = ref(null)
const intentsOpen = ref(false)
// 2026-09-16 重构：口令清单按指令聚合，自定义口令可就地增删（写回 .env 热生效）
const customRaw = ref('')
const customDraft = ref('')
const addingCmd = ref('')
const cmdFilter = ref('')
const CFG_NAMES = { DRAW_KEYWORDS: '生图关键词', TEST_KEYWORDS: '测试对话词' }
// 2026-09-16：命令用途注释（口令清单卡片头展示：分类 chip + 一句话说明）
const CMD_META = {
  '/help':     { cat: '帮助', desc: '查看机器人功能清单与口令' },
  '/status':   { cat: '状态', desc: '查看机器人运行状态' },
  '/ping':     { cat: '状态', desc: '连通性测试（在吗/醒醒）' },
  '/hw':       { cat: '状态', desc: '查看服务器硬件占用' },
  '/quota':    { cat: '状态', desc: '查看今日生图额度' },
  '/task':     { cat: '任务', desc: '查看我的任务进度' },
  '/recent':   { cat: '任务', desc: '查看最近任务' },
  '/queue':    { cat: '任务', desc: '查看排队情况' },
  '/cancel':   { cat: '任务', desc: '取消自己的任务' },
  '/promote':  { cat: '任务', desc: '任务插队 / 优先' },
  '/clear':    { cat: '任务', desc: '清空任务队列' },
  '/monitor':  { cat: '任务', desc: '开关生图监控推送' },
  '/mtasks':   { cat: '任务', desc: '查看主项目后台任务' },
  '/mlisten':  { cat: '任务', desc: '开关主项目任务监听' },
  '/gallery':  { cat: '绘图', desc: '历史画廊：口令后接 分类[文生图/图生图] + 页码' },
  '/video':    { cat: '绘图', desc: '生成视频：口令后接视频描述' },
  '/upscale':  { cat: '绘图', desc: '高清放大图片' },
  '/outpaint': { cat: '绘图', desc: '扩图：向四周扩展画面' },
  '/again':    { cat: '绘图', desc: '重跑上一次任务' },
  '/theme':    { cat: '外观', desc: '切换主题：深色 / 浅色 / 自动' },
  '/mode':     { cat: '外观', desc: '切换生图 / 视频模式' },
  '生图关键词': { cat: '绘图', desc: '触发词后接提示词直接生图' },
  '测试对话词': { cat: '对话', desc: '问候语触发固定闲聊回复' },
  // ---- 游戏攻略（game_tools：口令+参数，前缀触发）----
  '配队推荐': { cat: '攻略', desc: '配队推荐（成员/思路/手法/装备）' },
  '养成路线': { cat: '攻略', desc: '毕业养成路线（武器/圣遗物/声骸）' },
  '当期副本': { cat: '攻略', desc: '当期深渊/混沌回忆/危局强袭' },
  '当期活动': { cat: '攻略', desc: '当期活动一览' },
  // ---- 星际战甲（国际服）----
  '星际战甲': { cat: '星际战甲', desc: '攻略帮助（#wf 或直接说口令）' },
  '星际战甲·突击': { cat: '星际战甲', desc: '今日突击：阵营/Boss/奖励池/剩余' },
  '星际战甲·虚空商人': { cat: '星际战甲', desc: '奸商 Baro：来了没/地点/剩余' },
  '星际战甲·每日特惠': { cat: '星际战甲', desc: '商城每日特惠（-x%）' },
  '星际战甲·虚空裂隙': { cat: '星际战甲', desc: '虚空裂缝（按纪元分组）' },
  '星际战甲·入侵': { cat: '星际战甲', desc: '入侵进度与阵营优劣势' },
  '星际战甲·仲裁': { cat: '星际战甲', desc: '当前仲裁任务与剩余时间' },
  '星际战甲·电波': { cat: '星际战甲', desc: '电波赛季与本周挑战' },
  '星际战甲·平原': { cat: '星际战甲', desc: '夜灵平原昼夜切换' },
  '星际战甲·钢铁之路': { cat: '星际战甲', desc: '钢铁之路信息' },
  '星际战甲·市价': { cat: '星际战甲', desc: '市价：价格/市价/赤毒/信条' },
  '星际战甲·紫卡': { cat: '星际战甲', desc: '紫卡市价（起拍/一口价）' },
  '星际战甲·紫卡分析': { cat: '星际战甲', desc: '紫卡评估：武器面板+倾向+洗卡建议' },
  '星际战甲·Wiki': { cat: '星际战甲', desc: '灰机 Wiki 搜索' },
  '星际战甲·翻译': { cat: '星际战甲', desc: '战甲/武器 中英名+外号 双向互译' },
  '星际战甲·战甲信息': { cat: '星际战甲', desc: '战甲面板/被动/技能（例：战甲 圣剑）' },
  '星际战甲·MOD': { cat: '星际战甲', desc: 'MOD 类型/耗能/满级效果（例：mod 聚精会神）' },
  '星际战甲·赋能': { cat: '星际战甲', desc: '赋能满级效果（例：赋能 充沛）' },
}
// 内置口令覆盖层原文（.env MAID_ALIASES，首次编辑前为空=用代码内置）
const maidRaw = ref('')
// 编辑态：{ source:'builtin'|'custom', phrase, mode, command }；null=未编辑
const editing = ref(null)
const editDraft = ref({ phrase: '', mode: 'exact', command: '' })
// 聚合：每个命令一张卡片，内置/可配/自定义口令同卡分列；可配关键词两张卡置底
const cmdCards = computed(() => {
  const map = new Map()
  for (const g of intents.value?.groups || []) {
    for (const it of g.items || []) {
      if (it.config_key) {
        const key = 'config:' + it.config_key
        if (!map.has(key)) map.set(key, { command: CFG_NAMES[it.config_key] || it.config_key, cfgKey: it.config_key, builtin: [], config: [], custom: [] })
        map.get(key).config.push({ text: it.phrase, mode: 'exact' })
        continue
      }
      const cmd = it.command || ''
      if (!cmd) continue
      const kind = it.mode ? 'custom' : 'builtin'
      if (!map.has(cmd)) map.set(cmd, { command: cmd, builtin: [], config: [], custom: [] })
      map.get(cmd)[kind].push({ text: it.phrase, mode: it.mode || 'exact' })
    }
  }
  const all = Array.from(map.values())
  const normal = all.filter((c) => !c.cfgKey)
  const cfg = all.filter((c) => c.cfgKey)
  normal.sort((a, b) => a.command.localeCompare(b.command))
  const out = [...normal, ...cfg].map((c) => ({ ...c, meta: CMD_META[c.command] || { cat: '其它', desc: '' } }))
  const q = cmdFilter.value.trim().toLowerCase()
  if (!q) return out
  return out.filter((c) =>
    c.command.toLowerCase().includes(q) ||
    [...c.builtin, ...c.config, ...c.custom].some((p) => p.text.toLowerCase().includes(q)))
})
// 口令原文行处理（保留注释与顺序）
function customLines() {
  return (customRaw.value || '').split(/\r?\n/)
}
// 内置口令原文行：.env 未写 MAID_ALIASES 时，从当前生效清单重建（首次编辑带入）
function builtinLines() {
  if ((maidRaw.value || '').trim()) return maidRaw.value.split(/\r?\n/)
  const lines = []
  for (const g of intents.value?.groups || []) {
    for (const it of g.items || []) {
      if (it.config_key) continue
      if (it.mode) lines.push(it.phrase + (it.mode === 'prefix' ? '!' : '') + ' => ' + it.command)
    }
  }
  return lines
}
function rebuildText(lines) {
  return lines.filter((l) => l.trim()).join('\n')
}
// 通用写回：key = CUSTOM_MAID_ALIASES（自定义）或 MAID_ALIASES（内置覆盖），热生效
async function putConfig(key, text) {
  const r = await fetch(BRIDGE + '/api/qq/config', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ updates: { [key]: text } }),
  })
  return r.json()
}
function phraseLine(phrase, mode, command) {
  return phrase + (mode === 'prefix' ? '!' : '') + ' => ' + command
}
async function addCustomPhrase(cmd) {
  const phrase = customDraft.value.trim()
  if (!phrase) return
  const res = await putConfig('CUSTOM_MAID_ALIASES', rebuildText([...customLines(), phraseLine(phrase, phrase.endsWith('!') ? 'prefix' : 'exact', cmd)]))
  if (res.errors && Object.keys(res.errors).length) {
    toast.error('添加失败：' + JSON.stringify(res.errors))
    return
  }
  toast.success('已添加口令「' + phrase.replace(/!$/, '') + '」→ ' + cmd)
  customDraft.value = ''
  addingCmd.value = ''
  await loadIntents()
}
async function removePhrase(source, phrase, mode, command) {
  const target = phraseLine(phrase, mode, command)
  const lines = source === 'custom' ? customLines() : builtinLines()
  const key = source === 'custom' ? 'CUSTOM_MAID_ALIASES' : 'MAID_ALIASES'
  const keep = lines.filter((l) => {
    const s = l.trim()
    return !s || s.startsWith('#') || s !== target
  })
  const res = await putConfig(key, rebuildText(keep))
  if (res.errors && Object.keys(res.errors).length) {
    toast.error('删除失败：' + JSON.stringify(res.errors))
    return
  }
  toast.success('已删除口令「' + phrase + '」')
  await loadIntents()
}
function startEdit(source, phrase, mode, command) {
  editing.value = { source, phrase, mode, command }
  editDraft.value = { phrase, mode, command }
}
async function saveEdit() {
  const e = editing.value
  if (!e) return
  const d = editDraft.value
  const newPhrase = (d.phrase || '').trim()
  const newCmd = (d.command || '').trim()
  if (!newPhrase || !newCmd.startsWith('/')) {
    toast.error('口令不能为空，命令须以 / 开头')
    return
  }
  const lines = e.source === 'custom' ? customLines() : builtinLines()
  const key = e.source === 'custom' ? 'CUSTOM_MAID_ALIASES' : 'MAID_ALIASES'
  const oldLine = phraseLine(e.phrase, e.mode, e.command)
  const newLine = phraseLine(newPhrase, d.mode, newCmd)
  let replaced = false
  const next = lines.map((l) => {
    if (l.trim() === oldLine) {
      replaced = true
      return newLine
    }
    return l
  })
  if (!replaced) next.push(newLine)
  const res = await putConfig(key, rebuildText(next))
  if (res.errors && Object.keys(res.errors).length) {
    toast.error('保存失败：' + JSON.stringify(res.errors))
    return
  }
  toast.success('已更新口令「' + newPhrase + '」→ ' + newCmd)
  editing.value = null
  await loadIntents()
}

const filteredGroups = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return groups.value
  return groups.value
    .map((g) => ({
      ...g,
      items: g.items.filter(
        (it) =>
          (it.label || '').toLowerCase().includes(q) ||
          (it.key || '').toLowerCase().includes(q) ||
          (it.desc || '').toLowerCase().includes(q),
      ),
    }))
    .filter((g) => g.items.length)
})

const totalItems = computed(() => groups.value.reduce((s, g) => s + g.items.length, 0))
const matchedItems = computed(() => filteredGroups.value.reduce((s, g) => s + g.items.length, 0))

// 每个分组的改动数（左侧导航徽标用）
const groupDirty = computed(() => {
  const m = {}
  for (const g of groups.value) {
    let n = 0
    for (const it of g.items) {
      const o = _findOriginal(g.name, it.key)
      if (JSON.stringify(it.value) !== JSON.stringify(o)) n++
    }
    m[g.name] = n
  }
  return m
})

function setGroupRef(name, el) {
  if (el) groupRefs.value[name] = el
  else delete groupRefs.value[name]
}

function scrollToGroup(name) {
  activeGroup.value = name
  const el = groupRefs.value[name]
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function toggleCollapse(name) {
  collapsed.value[name] = !collapsed.value[name]
}

function resetSearch() {
  query.value = ''
}

// ---- 自绘图片主题编辑器入口（2026-09-07）----
// 编辑器是 bridge 8080 自己挂的独立页面（/pic/theme-editor），与本页配置体系无关，
// 此前管理页完全没有入口，用户只能靠记端口才找得到，故在此显式暴露。
const themeActive = ref('')
async function refreshTheme() {
  try {
    const r = await fetch(BRIDGE + '/api/pic/themes', { headers: { Accept: 'application/json' } })
    if (!r.ok) throw new Error('HTTP ' + r.status)
    const j = await r.json()
    themeActive.value = j.active || ''
  } catch (e) {
    themeActive.value = '' // 8080 未起：不清零会一直显示上一次的激活态，误导用户
  }
}
async function openThemeEditor() {
  await refreshTheme()
  if (!svc.value.bridge_running) {
    toast.warn('QQ 机器人（bridge 8080）未运行，请先点「启动」')
    return
  }
  window.open(BRIDGE + '/pic/theme-editor', '_blank', 'noopener')
}
const themeTip = computed(() =>
  themeActive.value
    ? `打开自绘图片主题编辑器（当前自定义主题：${themeActive.value}）`
    : '打开自绘图片主题编辑器（当前用内置 neon / light）',
)

// ---- 表情包管理弹窗开关（2026-11-30）----
// 弹窗本体在 StickerManager.vue，自己负责加载/上传/改分类/删除；
// 本页只持有一个布尔量。**不预加载**：不打开就不发请求，避免每次进页面都打一次 8082。
const stickerOpen = ref(false)

// ==================== 标题旁的小机器人 ====================
// 原理一句话：图形是死的，位置靠 --bx/--by 两个 CSS 变量 + transition 走，
// 姿态靠 .st-* 类挂关键帧。所有坐标运行时用 offsetLeft 量，不写死像素，
// 所以改字号、改文案、换字体、缩放页面都不会错位。
//
// 五个动作由一个乱序背包轮流抽，每轮不重复，间隔随机；
// 动作里每一步都是 await，随时可以被 stopBot 掐断（清掉定时器 → await 永不返回）。
const BOT_CHARS = ['Q', 'Q', '\u00A0', '机', '器', '人', '管', '理']
const BOT_STEALABLE = [3, 4, 5, 6, 7] // 只偷中文；Q 要留着当洞
const BOT_PERCHABLE = [0, 1, 3, 4, 5, 6, 7] // 空格上没有落脚点
const BOT_MID = 16 // 32 栅格中心
// 图形在 svg 里套了一层 translate(-2.4,-2.4) scale(1.15) 用来把个头撑满一点，
// 所以「视觉坐标 = 设计坐标 × 1.15 - 2.4」。这两个常数必须跟那层 transform 对齐，
// 改缩放就要一起改，否则它站到字上时会陷进去或悬空。
const BOT_SCALE = 1.15
const BOT_SHIFT = -2.4
const BOT_FEET = 26.7 * BOT_SCALE + BOT_SHIFT // 起落架底端的视觉 y ≈ 28.3
const BOT_PERCH_SCALE = 0.8 // 爬到字上时缩小，否则 32px 的个头比 18px 的字还大，整个盖住
const BOT_PERCH_TOP = 7 // 脚踩在字框顶端往下几像素（字框顶部 4px 是行距，7 落在字面上沿）

const titleEl = ref(null)
const rigEl = ref(null)
const headEl = ref(null)
const scanEl = ref(null)
const ringEl = ref(null)
const carryEl = ref(null)

const botAct = ref('idle')
const botWalking = ref(false)
const stolen = ref(-1)
const carryChar = ref('')

let botTimer = 0
let botStopped = true

const pick = (a) => a[(Math.random() * a.length) | 0]
const pause = (ms) => new Promise((r) => { botTimer = setTimeout(r, ms) })

function boxOf(el) {
  if (!el) return null
  const w = el.offsetWidth, h = el.offsetHeight
  return w && h ? { x: el.offsetLeft, y: el.offsetTop, w, h } : null
}
function charBox(i) {
  return headEl.value ? boxOf(headEl.value.children[i]) : null
}
// 把「想让机器人中心落在标题坐标系里的哪个点」换算成位移
function deltaTo(px, py) {
  const r = boxOf(rigEl.value)
  return r ? { x: px - (r.x + BOT_MID), y: py - (r.y + BOT_MID) } : null
}

function moveTo(x, y, dur) {
  const rig = rigEl.value
  if (!rig) return Promise.resolve()
  // 先改时长并强制回流，再改坐标，保证这次位移用的是新时长
  rig.style.setProperty('--dur', (dur || 0) + 'ms')
  void rig.offsetHeight
  rig.style.setProperty('--bx', x.toFixed(1) + 'px')
  rig.style.setProperty('--by', y.toFixed(1) + 'px')
  return pause(dur || 0)
}

function pulseRing(x, y) {
  const el = ringEl.value
  if (!el) return
  el.style.left = x.toFixed(1) + 'px'
  el.style.top = y.toFixed(1) + 'px'
  el.classList.remove('is-run')
  void el.offsetWidth
  el.classList.add('is-run')
}

// —— 动作 1：爬到某个字上坐一会，再爬回去 ——
async function actClimb() {
  const c = charBox(pick(BOT_PERCHABLE))
  const r = boxOf(rigEl.value)
  if (!c || !r) return
  botAct.value = 'perch' // 一边走过去一边缩小，到地方时已经是小个子
  botWalking.value = true
  // 缩放原点在脚底，所以脚的可视位置是"盒底 - 3.4×scale"而不是死的 28.6
  const feet = 32 - (32 - BOT_FEET) * BOT_PERCH_SCALE
  await moveTo(c.x + c.w / 2 - (r.x + BOT_MID), c.y + BOT_PERCH_TOP - (r.y + feet), 1050)
  botWalking.value = false
  botAct.value = 'rest' // 屁股一沉，蹲在上面
  await pause(2600 + Math.random() * 1100)
  botAct.value = 'idle'
  await moveTo(0, 0, 900)
}

// —— 动作 2：抢走一个字，扛回自己地盘，藏到背后，再扔回去 ——
async function actSteal() {
  const idx = pick(BOT_STEALABLE)
  const c = charBox(idx)
  const d = c && deltaTo(c.x + c.w / 2, c.y + c.h / 2)
  if (!d) return
  botWalking.value = true
  await moveTo(d.x, d.y, 950)
  botWalking.value = false
  botAct.value = 'grab' // 伸出两条胳膊
  await pause(380)
  botAct.value = 'idle'
  stolen.value = idx // 原地留空但不塌陷，所以用 visibility 而不是 display
  carryChar.value = BOT_CHARS[idx]
  await nextTick()
  if (carryEl.value) {
    void carryEl.value.offsetWidth
    carryEl.value.style.opacity = '1'
  }
  botWalking.value = true
  await moveTo(0, 0, 1050) // 扛着跑回来
  botWalking.value = false
  await pause(220)
  // 藏到背后：缩小 + 往身体后面塞
  if (carryEl.value) {
    carryEl.value.style.transform = 'translate(8px, 4px) scale(.5)'
    carryEl.value.style.opacity = '.45'
  }
  await pause(1250)
  // 扔回去：从背后直接丢到那个字的原位
  const ch = headEl.value && headEl.value.children[idx]
  if (carryEl.value && ch) {
    const a = carryEl.value.getBoundingClientRect()
    const b = ch.getBoundingClientRect()
    carryEl.value.style.transition = 'opacity .2s ease, transform .34s cubic-bezier(.3,.8,.35,1)'
    carryEl.value.style.opacity = '1'
    carryEl.value.style.transform =
      'translate(' + (b.left - a.left).toFixed(1) + 'px, ' + (b.top - a.top).toFixed(1) + 'px) scale(1)'
    await pause(520)
  }
  // 这两句必须无条件执行：上面那段一旦没跑成（比如 carry 元素正好被重渲染掉），
  // 标题就会永久少一个字。字先回来，正好被手里那个盖住，看不出切换。
  stolen.value = -1
  if (carryEl.value) carryEl.value.style.opacity = '0'
  await pause(340)
  carryChar.value = ''
}

// —— 动作 3：钻进第一个 Q 的圆圈里，再从右边冒出来 ——
async function actDive() {
  const q = charBox(0)
  if (!q) return
  // Q 的碗心：圆在字框里偏左，尾巴甩在右下，所以横向取 0.44
  // 碗心不能用行框中心：24px 行框里有 6px 是行距，字面中心比行框中心低 3.4px，
  // 直接取 0.5 波纹会飘在字的左上角（量过）。0.64 是按 18px 的 cap 高度倒推的。
  const cx = q.x + q.w * 0.5
  const cy = q.y + q.h * 0.64
  // 从正上方俯冲进洞：横着凑过去会停在两个 Q 中间，糊成一团（试过）
  const above = deltaTo(cx, cy - 16)
  const hole = deltaTo(cx, cy)
  if (!above || !hole) return
  await moveTo(above.x, above.y, 620) // 先飘到洞口正上方
  botAct.value = 'dive' // 然后边转边缩边下坠，下坠和缩小同时结束
  moveTo(hole.x, hole.y, 480)
  await pause(480)
  pulseRing(cx, cy) // 洞口荡开一圈波纹
  await pause(200)
  moveTo(above.x, above.y, 0) // 从原路冒出来
  botAct.value = 'pop'
  await pause(480)
  botAct.value = 'idle'
  await moveTo(0, 0, 900)
}

// —— 动作 4：扫一遍标题，扫到哪个字哪个字亮一下 ——
async function actScan() {
  const h = boxOf(headEl.value)
  const el = scanEl.value
  if (!h || !el) return
  el.style.left = h.x + 'px'
  el.style.top = h.y + 2 + 'px'
  el.style.height = h.h - 4 + 'px'
  el.style.setProperty('--scan-w', h.w + 'px')
  botAct.value = 'scan' // 眼睛压成一条缝
  el.classList.remove('is-run')
  void el.offsetWidth
  el.classList.add('is-run')
  const cs = headEl.value.children
  for (let i = 0; i < cs.length; i++) {
    cs[i].style.animationDelay = i * 85 + 'ms'
    cs[i].classList.add('is-blip')
  }
  await pause(1300)
  for (let i = 0; i < cs.length; i++) {
    cs[i].classList.remove('is-blip')
    cs[i].style.animationDelay = ''
  }
  el.classList.remove('is-run')
  await pause(180)
  botAct.value = 'idle'
}

// —— 动作 5：跳到文字右边的空地上，空中翻一圈 ——
// 不在字上面翻，否则转起来的头会把三个字一起盖住（试过，糊成一团）
async function actFlip() {
  const h = boxOf(headEl.value)
  const far = h && deltaTo(h.x + h.w + 24, h.y + h.h / 2)
  if (!far) return
  botAct.value = 'flip'
  await moveTo(far.x, far.y, 720)
  await moveTo(0, 0, 780)
  botAct.value = 'idle'
}

const BOT_ACTS = { climb: actClimb, steal: actSteal, dive: actDive, scan: actScan, flip: actFlip }
let botBag = []

function nextActName() {
  if (!botBag.length) {
    botBag = Object.keys(BOT_ACTS)
    for (let i = botBag.length - 1; i > 0; i--) {
      const j = (Math.random() * (i + 1)) | 0
      const t = botBag[i]; botBag[i] = botBag[j]; botBag[j] = t
    }
  }
  return botBag.pop()
}

// 动作半路抛异常时把可见状态收回原位，否则机器人会一直悬在标题上
function staleReset() {
  stolen.value = -1
  carryChar.value = ''
  const rig = rigEl.value
  if (rig && (rig.style.getPropertyValue('--bx') !== '0.0px' || rig.style.getPropertyValue('--by') !== '0.0px')) {
    moveTo(0, 0, 600)
  }
}

async function botLoop() {
  await pause(2200) // 首屏先稳一下，别一进页面就抽
  while (!botStopped) {
    if (document.hidden) { await pause(3000); continue } // 页面在后台就别演了
    const name = nextActName()
    try {
      await BOT_ACTS[name]()
    } catch (e) {
      console.warn('[qq-bot] 动作失败', name, e)
    }
    if (botStopped) break
    botAct.value = 'idle'
    botWalking.value = false
    staleReset()
    await pause(5000 + Math.random() * 4000) // 间隔随机，不然像节拍器；5~9 秒才来一个动作
  }
}

function startBot() {
  if (!botStopped) return
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return // 系统说别动就别动
  botStopped = false
  botLoop()
}
function stopBot() {
  botStopped = true
  clearTimeout(botTimer)
  botTimer = 0
}

onMounted(() => {
  // 只在 ?botdebug 下挂调试入口，正常页面不往 window 上写东西
  if (new URLSearchParams(window.location.search).has('botdebug')) {
    window.__qqBotPlay = (n) => (BOT_ACTS[n] ? BOT_ACTS[n]() : Promise.resolve('unknown'))
    window.__qqBotStop = stopBot
  }
  // 等一帧，保证 h2 里的 span 排完版，offsetLeft 才是准数
  requestAnimationFrame(() => setTimeout(startBot, 320))
})
onUnmounted(stopBot)

onMounted(() => {
  // 2026-11-29 还原：配置项（load）与卡片主题（refreshTheme）在挂载时各拉一次——
  // 「机器人配置」页签的分组表单依赖 load() 才有数据，缺了它就是一片空白。
  load()
  refreshSvc()
  refreshTheme()
  // NapCat 掉线/重连、QQ 被踢下线都是随时发生的，状态必须跟着变，
  // 否则页面会一直停留在"在线"的假象上。10s 轮询保持真实。
  svcTimer = setInterval(refreshSvc, 10000)
})

onUnmounted(() => {
  if (svcTimer) clearInterval(svcTimer)
  svcTimer = null
  closeServiceLog()
  closeServiceLoc() // 两个弹窗都各自挂 window keydown，卸载时必须一起摘
})
</script>

<template>
  <div class="qq-panel">
    <!-- 顶部操作栏：标题 + 状态徽标 + 启停/保存 -->
    <div class="qq-bar">
      <div class="qq-title" ref="titleEl">
        <!-- 图标：32 栅格线稿小机器人。它会跟标题文字互动——爬到字上歇一会、
             偷走一个字藏到背后再扔回去、钻进第一个 Q 的圆圈里、扫一遍标题、翻个跟头。
             图形本身是死的，动作全靠两样东西驱动：
               1) --bx / --by 两个 CSS 变量 → 位移，走 transition，天然可打断
               2) .st-* 状态类 → 姿态关键帧（坐下/抓取/旋转/扫描/翻转）
             坐标一律运行时用 offsetLeft 量，所以改字号、改文案、换字体都不会错位。 -->
        <div class="qq-bot-rig" ref="rigEl" :class="'st-' + botAct">
          <span v-if="carryChar" class="qq-carry" ref="carryEl">{{ carryChar }}</span>
          <div class="qq-bot-pose">
            <div class="qq-bot-spin">
              <!-- 造型取自载人舱侧影：正圆壳 + 一道平底切边 + 两条起落架。
                   平底是全图唯一的记忆点，也是它爬上文字后能站住的支点；
                   除此之外没有任何装饰线条 —— SpaceX 的规矩是砍到只剩必需的那一笔。
                   眼是唯一的光：青色小方块，其余一律 currentColor。 -->
              <svg class="qq-logo" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
                <g transform="translate(-2.4 -2.4) scale(1.15)">
                <path class="bot-shell" d="M10.7 24A8 8 0 1 1 21.3 24Z" />
                <path class="bot-antenna" d="M16 10V8" />
                <rect class="bot-tip" x="14.8" y="5.6" width="2.4" height="2.4" />
                <g class="bot-eyes">
                  <rect x="12" y="16.5" width="2.5" height="2.5" />
                  <rect x="17.5" y="16.5" width="2.5" height="2.5" />
                </g>
                <path class="bot-arm bot-arm-l" d="M8 18H5.2" />
                <path class="bot-arm bot-arm-r" d="M24 18h2.8" />
                <path class="bot-leg bot-leg-l" d="M12.5 24v2.7" />
                <path class="bot-leg bot-leg-r" d="M19.5 24v2.7" />
                </g>
              </svg>
            </div>
          </div>
        </div>
        <div>
          <h2 ref="headEl"><span v-for="(c, i) in BOT_CHARS" :key="i" class="qq-ch" :class="{ 'is-stolen': stolen === i }">{{ c }}</span></h2>
        </div>
        <i class="qq-scan" ref="scanEl"></i>
        <i class="qq-ring" ref="ringEl"></i>
      </div>
      <div class="qq-actions">
        <!-- 改动徽标：只在配置页签显示，避免其它页签看到数字却找不到对应项 -->
        <span v-if="dirtyCount.total && tab === 'config'" class="qq-dirty">
          未保存改动 {{ dirtyCount.total }} 项<span v-if="dirtyCount.core">（含 {{ dirtyCount.core }} 核心）</span>
        </span>

        <!-- 唯一状态指示（在线 / 等待登录 / 离线 / 未知，四态动效） -->
        <div class="qq-status" :class="'is-' + botState.key" :title="botState.tip">
          <span class="st-orb">
            <i class="st-ring"></i>
            <i class="st-ring st-ring2"></i>
            <i class="st-core"></i>
          </span>
          <span class="st-text">{{ botState.text }}</span>
        </div>
        <button class="qq-btn ghost" @click="openWebUI" title="打开手机上的 QQ 界面（noVNC 6081）：扫码登录 / 查看在线状态">QQ 登录页</button>
        <button class="qq-btn ghost" @click="openLogview" title="手机侧日志面板（8091）">日志面板</button>
        <button class="qq-btn ghost" @click="openThemeEditor" :title="themeTip">
          🎨 主题编辑器<span v-if="themeActive" class="qq-btn-tag">{{ themeActive }}</span>
        </button>
        <button
          class="qq-btn ghost"
          @click="stickerOpen = true"
          title="管理个人机器人的表情包：查看 / 上传 / 删除，给每张标情绪和备注（直接读写手机 8082 的表情库）"
        >🖼 表情包</button>
        <template v-if="tab === 'config'">
          <button class="qq-btn ghost" @click="load" :disabled="loading">重新加载</button>
          <button class="qq-btn primary" @click="save" :disabled="saving || !dirtyCount.total">保存配置</button>
        </template>
      </div>
    </div>

    <!-- 四个页签：对话 / 机器人配置 / 任务中心 / Warframe -->
    <div class="qq-tabs">
      <button :class="{ active: tab === 'chat' }" @click="tab = 'chat'">💬 对话</button>
      <button :class="{ active: tab === 'config' }" @click="tab = 'config'">⚙️ 机器人配置</button>
      <button :class="{ active: tab === 'task' }" @click="tab = 'task'">📋 任务中心</button>
      <button :class="[{ active: tab === 'warframe' }, 'wf-tab-btn']" @click="tab = 'warframe'">
        <img class="wf-tab-lotus" src="data:image/png;base64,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" alt="" />Warframe
      </button>
    </div>

    <!-- 对话页签：整块交给 QQChatPanel，自带滚动与输入区 -->
    <QQChatPanel v-if="tab === 'chat'" />
    <QQTaskCenter v-else-if="tab === 'task'" />
    <WarframeAdminPanel v-else-if="tab === 'warframe'" />
    <div v-else-if="loading" class="qq-loading">加载中…</div>

    <section v-else class="qq-body">
      <!-- 左侧配置分组导航（改动数徽标 + 核心标记） -->
      <nav class="qq-nav">
        <div class="qq-nav-title">配置分组</div>
        <button
          v-for="g in groups"
          :key="'nav-' + g.name"
          class="qq-nav-item"
          :class="{ active: activeGroup === g.name, core: g.core }"
          @click="scrollToGroup(g.name)"
        >
          <span v-if="g.core" class="qq-nav-dot"></span>
          <span class="qq-nav-label">{{ g.name }}</span>
          <span v-if="groupDirty[g.name]" class="qq-nav-badge">{{ groupDirty[g.name] }}</span>
        </button>
      </nav>

      <!-- 右侧主区：服务编排 → 配置项搜索 → 配置分组 -->
      <div class="qq-main">
        <!-- 服务编排：状态与按钮只在这里出现（顶部栏不再重复） -->
        <div class="qq-svchead">
          <div class="qq-svchead-l">
            <span class="qq-svchead-title">服务编排</span>
          </div>
          <div class="qq-svchead-r">
            <button class="qq-btn svc" :disabled="svcBusy" @click="svcAction('start')"
                    title="按依赖顺序启动手机上全部服务（QQ 登录页 → 协议端 → 官方机器人 → 斗破 Agent → 个人机器人 → 日志面板）">全部启动</button>
            <button class="qq-btn svc" :disabled="svcBusy" @click="svcAction('restart')"
                    title="逐个安全重启手机上的服务；官方机器人走 qq-service-restart-all 唯一出口（不破坏 QQ 登录态）">全部重启</button>
            <button class="qq-btn svc danger" :disabled="svcBusy" @click="svcAction('stop')"
                    title="反序停止全部服务；QQ 登录页会连 QQ 一起停（需重新扫码），非必要别用">全部停止</button>
          </div>
        </div>

        <div class="qq-dash">
          <div
            v-for="s in svcCards"
            :key="s.id"
            class="svc-card"
            :class="['is-' + stateOf(s), { busy: svcBusyId === s.id }]"
            :title="s.hint"
          >
            <div class="svc-head">
              <span class="svc-orb">
                <i class="orb-ring"></i>
                <i class="orb-ring orb-ring2"></i>
                <svg class="svc-glyph" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                     stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <!-- 官方机器人：拱桥 + 桥面 + 吊索 -->
                  <g v-if="s.id === 'bridge'">
                    <path d="M2.5 17.6h19" />
                    <path d="M4.5 17.6c0-5.2 3.4-8.7 7.5-8.7s7.5 3.5 7.5 8.7" />
                    <path d="M8.3 17.6v-4.5M12 17.6v-6.2M15.7 17.6v-4.5" />
                  </g>
                  <!-- 斗破问答 Agent：芯片 + 引脚 -->
                  <g v-else-if="s.id === 'agent'">
                    <rect x="7" y="7" width="10" height="10" rx="2.2" />
                    <rect x="10.4" y="10.4" width="3.2" height="3.2" rx="0.8" />
                    <path d="M10 3.6v3.4M14 3.6v3.4M10 17v3.4M14 17v3.4M3.6 10h3.4M3.6 14h3.4M17 10h3.4M17 14h3.4" />
                  </g>
                  <!-- 个人机器人：对话气泡 + 三个点 -->
                  <g v-else-if="s.id === 'snowluma'">
                    <path d="M20.4 12.4c0 3.6-3.8 6.5-8.4 6.5-1.1 0-2.2-.16-3.2-.45L4.2 20.4l1.1-3.4C3.9 15.8 3 14.2 3 12.4c0-3.6 3.8-6.5 8.4-6.5s9 2.9 9 6.5z" />
                    <circle cx="8.6" cy="12.3" r="0.95" fill="currentColor" stroke="none" />
                    <circle cx="12" cy="12.3" r="0.95" fill="currentColor" stroke="none" />
                    <circle cx="15.4" cy="12.3" r="0.95" fill="currentColor" stroke="none" />
                  </g>
                  <!-- SnowLuma 协议端：插头 + 线缆 -->
                  <g v-else-if="s.id === 'proto'">
                    <path d="M9 3.4v4.2M15 3.4v4.2" />
                    <path d="M6.2 7.6h11.6v3.1a5.8 5.8 0 0 1-11.6 0z" />
                    <path d="M12 16.5v4.1" />
                  </g>
                  <!-- 日志面板：终端窗 + 提示符 + 行 -->
                  <g v-else-if="s.id === 'logview'">
                    <rect x="3.2" y="4.6" width="17.6" height="14.8" rx="2.4" />
                    <path d="M7.2 10 9.6 12.2 7.2 14.4" />
                    <path d="M12.6 14.6h4" />
                  </g>
                  <!-- QQ 登录页：钥匙 -->
                  <g v-else>
                    <circle cx="8.4" cy="12" r="3.6" />
                    <path d="M12 12h8.4" />
                    <path d="M17.4 12v3.4M20.4 12v2.4" />
                  </g>
                </svg>
              </span>
              <span class="svc-name">{{ s.name }}</span>
              <!-- 纯图标按钮：打开该服务的实时日志弹窗 -->
              <button
                class="svc-logbtn"
                type="button"
                :title="'查看 ' + s.name + ' 实时日志'"
                :aria-label="s.name + ' 实时日志'"
                @click="openServiceLog(s.id)"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
                     stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <rect x="3.2" y="4.6" width="17.6" height="14.8" rx="2.6" />
                  <path d="M7.4 10.2 10 12.4l-2.6 2.2" />
                  <path d="M13 14.6h3.6" />
                </svg>
              </button>
              <!-- 纯图标按钮（无文字）：弹窗列出该服务在手机上的物理位置
                   （脚本 / 程序 / 配置 / 数据 / 日志的真实绝对路径，可复制） -->
              <button
                class="svc-logbtn svc-locbtn"
                type="button"
                :title="'查看 ' + s.name + ' 的物理位置（程序 / 配置 / 数据 / 日志路径）'"
                :aria-label="s.name + ' 物理位置'"
                @click="openServiceLoc(s.id)"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
                     stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="M12 21.2s6.6-5.6 6.6-10.4a6.6 6.6 0 1 0-13.2 0C5.4 15.6 12 21.2 12 21.2z" />
                  <circle cx="12" cy="10.6" r="2.4" />
                </svg>
              </button>
            </div>
            <!-- 状态胶囊下移到第二行，让服务名独占第一行（多卡时名字不再被截断） -->
            <div class="svc-meta">
              <span class="svc-pill" :class="'is-' + stateOf(s)">
                <i class="pill-dot"></i>{{ stateText(s) }}
              </span>
              <span class="svc-detail" :title="s.detail">{{ s.detail }}</span>
            </div>
            <div class="svc-btns">
              <button class="svc-mini" :disabled="svcBusy || stateOf(s) === 'online'"
                      @click="runServiceAction(s.id, 'start')">启动</button>
              <button class="svc-mini" :disabled="svcBusy"
                      @click="runServiceAction(s.id, 'restart')">重启</button>
              <button class="svc-mini danger" :disabled="svcBusy || stateOf(s) !== 'online'"
                      @click="runServiceAction(s.id, 'stop')">停止</button>
            </div>
          </div>
        </div>

        <!-- 手机侧运维入口（2026-11-29）：
             生产环境已迁到手机（小米6 / postmarketOS 纯 Linux 直跑），
             NapCat 容器那套「快速登录密码回退」已彻底废弃，换成手机真实入口。 -->
        <div class="qq-phone" :class="{ bad: !phoneOk }">
          <div class="qq-phone-line">
            <span class="qq-phone-title">
              <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"
                   stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
                <rect x="6.5" y="2.6" width="11" height="18.8" rx="2.4" />
                <path d="M10.6 5.6h2.8" />
                <path d="M10.4 18.6h3.2" />
              </svg>
              手机 {{ phoneHost }}
            </span>
            <span class="qq-phone-state" :class="phoneOk ? 'on' : 'off'">
              <i class="pill-dot"></i>{{ phoneOk ? 'SSH 已连接 · OpenRC 实时状态' : 'SSH 不可达' }}
            </span>
            <button class="qq-btn" @click="openWebUI" title="打开手机上的 QQ 界面（noVNC 6081）：扫码登录 / 查看在线状态">QQ 登录页</button>
            <button class="qq-btn" @click="openLogview" title="手机侧日志面板（8091）">日志面板</button>
            <button class="qq-btn ghost" :disabled="svcBusy" @click="refreshSvc" title="立即重新采集一次手机服务状态">刷新状态</button>
          </div>
          <div v-if="!phoneOk" class="qq-phone-err">
            后端无法通过 SSH 连到手机：{{ phoneErr || '手机可能不在线，或 SSH 公钥失效、.env 里 QQ_PHONE_HOST 配错。' }}
          </div>
        </div>

        <!-- 配置项搜索：只过滤分组内的条目，分组标题与左侧导航不受影响 -->
        <div class="qq-toolbar">
          <div class="qq-search">
            <span class="qq-search-ico">🔍</span>
            <input v-model="query" class="qq-search-input" type="text" placeholder="搜索配置项（名称 / 变量名 / 说明）…" />
            <button v-if="query" class="qq-search-clear" @click="resetSearch" title="清空">✕</button>
          </div>
          <div class="qq-toolbar-info">
            <template v-if="query">匹配 {{ matchedItems }} 项 / 共 {{ totalItems }} 项</template>
            <template v-else>共 {{ groups.length }} 组 · {{ totalItems }} 项配置</template>
          </div>
        </div>

        <div class="qq-scroll">
          <section
            v-for="g in filteredGroups"
            :key="g.name"
            :ref="(el) => setGroupRef(g.name, el)"
            class="qq-group"
            :class="{ core: g.core }"
          >
            <header class="qq-group-head" @click="toggleCollapse(g.name)">
              <span class="qq-group-name">{{ g.name }}</span>
              <span class="qq-group-head-right">
                <span v-if="g.core" class="qq-core-badge">核心 · 谨慎修改</span>
                <span v-else class="qq-normal-badge">常规</span>
                <span v-if="groupDirty[g.name]" class="qq-group-dirty">● {{ groupDirty[g.name] }}</span>
                <span class="qq-collapse-ico">{{ collapsed[g.name] ? '▸' : '▾' }}</span>
              </span>
            </header>
            <Transition name="qf">
              <div v-show="!collapsed[g.name]" class="qq-items">
                <div
                  v-for="it in g.items"
                  :key="it.key"
                  class="qq-row"
                  :class="{ core: it.core, full: it.type === 'textarea' || it.type === 'secret' }"
                >
                  <div class="qq-row-info">
                    <div class="qq-row-head">
                      <label class="qq-label" :title="it.key">{{ it.label }}</label>
                      <code class="qq-key">{{ it.key }}</code>
                      <span v-if="it.core" class="qq-row-core">核心</span>
                    </div>
                    <div v-if="it.desc" class="qq-desc">{{ it.desc }}</div>
                  </div>
                  <div class="qq-ctrl">
                    <!-- 布尔：滑块开关 -->
                    <label v-if="it.type === 'bool'" class="qq-switch">
                      <input type="checkbox" v-model="it.value" />
                      <span class="qq-slider"></span>
                      <span class="qq-switch-txt">{{ it.value ? '开' : '关' }}</span>
                    </label>
                    <!-- 枚举 -->
                    <select v-else-if="it.type === 'select'" v-model="it.value" class="qq-input">
                      <option v-for="o in it.options || []" :key="o.value" :value="o.value">{{ o.label }}</option>
                    </select>
                    <!-- 多行文本（回复语），可一键恢复出厂文案 -->
                    <div v-else-if="it.type === 'textarea'" class="qq-textarea-wrap">
                      <textarea v-model="it.value" class="qq-input qq-textarea" :placeholder="it.placeholder" rows="3"></textarea>
                      <button v-if="DEFAULT_REPLIES[it.key]" type="button" class="qq-action-btn reset"
                              @click="resetReply(it.key)" title="把回复语重置为 config.py 里的出厂文案">恢复默认</button>
                    </div>
                    <!-- 密钥：默认打码，点「显示」才明文 -->
                    <div v-else-if="it.secret" class="qq-secret">
                      <input :type="showSecret[it.key] ? 'text' : 'password'" v-model="it.value" class="qq-input"
                             :placeholder="it.placeholder" autocomplete="off" />
                      <button class="qq-eye" @click="toggleSecret(it.key)">{{ showSecret[it.key] ? '隐藏' : '显示' }}</button>
                    </div>
                    <!-- 数字：带单位与常用预设 -->
                    <div v-else-if="it.type === 'int' || it.type === 'float'" class="qq-num-wrap">
                      <div class="qq-num-row">
                        <input type="number" v-model.number="it.value" class="qq-input qq-num"
                               :step="it.type === 'float' ? 0.1 : 1" :placeholder="it.placeholder" />
                        <span v-if="numUnitText(it)" class="qq-num-unit">{{ numUnitText(it) }}</span>
                      </div>
                      <div v-if="numPresetsFor(it.key).length" class="qq-num-presets">
                        <button v-for="p in numPresetsFor(it.key)" :key="p.label" type="button" class="qq-num-preset"
                                :class="{ on: Number(it.value) === Number(p.value) }" @click="it.value = p.value">{{ p.label }}</button>
                      </div>
                    </div>
                    <!-- 群号多选：只有 GROUP_WHITELIST 给完整群列表 + 禁言态 -->
                    <el-select
                      v-else-if="it.type === 'intlist' && it.key === 'GROUP_WHITELIST'"
                      :model-value="it.value"
                      @update:model-value="it.value = $event"
                      multiple filterable :allow-create="false" :reserve-keyword="false"
                      :placeholder="it.placeholder || '选择要监听的群，不选=监听所有群'"
                      class="qq-input qq-select" popper-class="qq-select-dropdown"
                    >
                      <el-option disabled value="" label="">
                        <span class="qq-g-hint">不选 = 监听所有群（与空值语义一致）</span>
                      </el-option>
                      <el-option
                        v-for="gd in qqGroups"
                        :key="gd.group_id"
                        :label="`${gd.name} (${gd.group_id})`"
                        :value="gd.group_id"
                      >
                        <div class="qq-group-option">
                          <span class="qq-g-name">{{ gd.name }}</span>
                          <code class="qq-g-id">{{ gd.group_id }}</code>
                          <span v-if="gd.bot_mute" class="qq-g-tag mute" title="机器人在该群当前被禁言">🤐 我被禁言</span>
                          <span v-else-if="gd.bot_mute === false" class="qq-g-tag ok">可发言</span>
                          <span v-if="gd.all_mute" class="qq-g-tag mute-all" title="该群当前全员禁言">🔇 全员禁言</span>
                        </div>
                      </el-option>
                      <el-option v-if="!qqGroups.length" disabled value="" label="暂无群列表">
                        <span class="qq-g-empty">暂无群列表，请确认机器人在线并已加入群</span>
                      </el-option>
                    </el-select>
                    <!-- 其余数字列表：手输回车即加 -->
                    <el-select
                      v-else-if="it.type === 'intlist'"
                      :model-value="it.value"
                      @update:model-value="it.value = $event"
                      multiple filterable allow-create :reserve-keyword="false"
                      :placeholder="it.placeholder || '输入后按回车添加'"
                      class="qq-input qq-select" popper-class="qq-select-dropdown"
                    ></el-select>
                    <!-- 字符串列表：tag chip -->
                    <el-select
                      v-else-if="it.type === 'strlist'"
                      :model-value="it.value"
                      @update:model-value="it.value = $event"
                      multiple filterable allow-create default-first-option :reserve-keyword="false"
                      :placeholder="it.placeholder || '输入后按回车添加为标签'"
                      class="qq-input qq-select" popper-class="qq-select-dropdown"
                    ></el-select>
                    <!-- 普通文本：MANJU_API_BASE / BOT_UIN 各有专属按钮 -->
                    <div v-else class="qq-text-with-actions">
                      <input type="text" v-model="it.value" class="qq-input" :placeholder="it.placeholder" />
                      <button v-if="it.key === 'MANJU_API_BASE'" type="button" class="qq-action-btn"
                              @click="testApiConn" title="向主项目 7788 发起一次健康检查">测试连接</button>
                      <button v-if="it.key === 'BOT_UIN'" type="button" class="qq-action-btn"
                              @click="getCurrentUin" title="从 NapCat 当前连接中读取登录的 QQ">获取当前</button>
                    </div>
                  </div>
                </div>
              </div>
            </Transition>
          </section>

          <div v-if="!filteredGroups.length" class="qq-empty">没有匹配「{{ query }}」的配置项</div>

          <!-- 触发口令总览：内置 / 可配 / 自定义三类同卡分列，可增删改 -->
          <section class="qq-group qq-intents-wrap">
            <header class="qq-group-head" @click="intentsOpen = !intentsOpen">
              <span class="qq-group-name">
                🔑 触发口令<template v-if="intents">（{{ cmdCards.length }} 个指令 · {{ intents.total }} 条口令）</template>
              </span>
              <span class="qq-group-head-right">{{ intentsOpen ? '收起 ▲' : '展开 ▼' }}</span>
            </header>
            <Transition name="qq-fade">
              <div v-if="intentsOpen" class="qq-intents">
                <template v-if="intents">
                  <div class="qq-intents-filter">
                    <input v-model="cmdFilter" class="qq-input" placeholder="过滤：命令或口令关键词…" />
                  </div>
                  <div class="qq-intents-tip">点击口令可修改，✕ 删除，＋ 添加新口令；修改内置口令会写入 .env（重启不丢）</div>
                  <div v-for="c in cmdCards" :key="c.command" class="qq-cmd-card">
                    <div class="qq-cmd-head">
                      <span v-if="c.meta && c.meta.cat" class="qq-cmd-cat">{{ c.meta.cat }}</span>
                      <span class="qq-cmd-name">{{ c.command }}</span>
                      <span v-if="c.meta && c.meta.desc" class="qq-cmd-desc">{{ c.meta.desc }}</span>
                    </div>
                    <!-- 内置口令 -->
                    <div v-if="c.builtin.length" class="qq-ph-row">
                      <span
                        v-for="(p, i) in c.builtin"
                        :key="'b' + i"
                        class="qq-ph-tag editable"
                        :class="{ prefix: p.mode === 'prefix', editing: editing && editing.source === 'builtin' && editing.phrase === p.text && editing.command === c.command }"
                        :title="(p.mode === 'prefix' ? '前缀触发' : '整句触发') + '｜点击修改'"
                        @click="startEdit('builtin', p.text, p.mode, c.command)"
                      >
                        {{ p.text }}
                        <button class="qq-ph-del" title="删除口令"
                                @click.stop="removePhrase('builtin', p.text, p.mode, c.command)">✕</button>
                      </span>
                    </div>
                    <!-- 可配关键词（在「关键词与话术」组里改） -->
                    <div v-if="c.config.length" class="qq-ph-row">
                      <span v-for="(p, i) in c.config" :key="'c' + i" class="qq-ph-tag config"
                            title="在「关键词与话术」配置组修改">{{ p.text }}</span>
                    </div>
                    <!-- 自定义口令 + 新增入口 -->
                    <div v-if="c.custom.length || c.command.startsWith('/')" class="qq-ph-row">
                      <span
                        v-for="(p, i) in c.custom"
                        :key="'x' + i"
                        class="qq-ph-tag custom editable"
                        :class="{ editing: editing && editing.source === 'custom' && editing.phrase === p.text && editing.command === c.command }"
                        :title="(p.mode === 'prefix' ? '前缀触发（自定义）' : '整句触发（自定义）') + '｜点击修改'"
                        @click="startEdit('custom', p.text, p.mode, c.command)"
                      >
                        {{ p.text }}
                        <button class="qq-ph-del" title="删除口令"
                                @click.stop="removePhrase('custom', p.text, p.mode, c.command)">✕</button>
                      </span>
                      <template v-if="c.command.startsWith('/')">
                        <span v-if="addingCmd === c.command" class="qq-ph-add">
                          <input v-model="customDraft" class="qq-input" placeholder="口令，!结尾=前缀触发"
                                 @keyup.enter="addCustomPhrase(c.command)" @blur="addingCmd = ''" />
                          <button class="qq-action-btn" @mousedown.prevent="addCustomPhrase(c.command)">添加</button>
                        </span>
                        <button v-else class="qq-ph-add-btn"
                                @click="addingCmd = c.command; customDraft = ''">＋ 添加口令</button>
                      </template>
                    </div>
                    <!-- 行内编辑态 -->
                    <div v-if="editing && editing.command === c.command" class="qq-ph-edit">
                      <input v-model="editDraft.phrase" class="qq-input" placeholder="口令"
                             @keyup.enter="saveEdit()" />
                      <label class="qq-ph-mode">
                        <input type="checkbox" :checked="editDraft.mode === 'prefix'"
                               @change="editDraft.mode = $event.target.checked ? 'prefix' : 'exact'" /> 前缀触发
                      </label>
                      <input v-model="editDraft.command" class="qq-input" placeholder="/命令"
                             @keyup.enter="saveEdit()" />
                      <button class="qq-action-btn" @mousedown.prevent="saveEdit()">保存</button>
                      <button class="qq-action-btn" @click="editing = null">取消</button>
                    </div>
                  </div>
                </template>
                <div v-else class="qq-intents-tip">口令清单加载失败（bridge 重启后可用）</div>
              </div>
            </Transition>
          </section>
        </div>
      </div>
    </section>

    <div v-if="tab === 'config'" class="qq-foot-note">
      ⚠️ 所有改动写入 <code>qq_bridge/.env</code> 后，<b>需重启 QQ 机器人（bridge 容器）</b>才会生效。核心参数（身份/权限/连接/通道/模板）修改会直接影响机器人运行，请谨慎。
    </div>

    <!-- 服务实时日志弹窗（卡片图标按钮触发；Teleport 到 body，避开面板 overflow 裁切） -->
    <Teleport to="body">
      <div v-if="logSvc" class="qq-logmask" @click.self="closeServiceLog">
        <div class="qq-logmodal" role="dialog" aria-modal="true" :aria-label="LOG_SVC_NAME[logSvc] + ' 实时日志'">
          <div class="qq-loghead">
            <span class="log-ico">
              <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor"
                   stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                <rect x="3.2" y="4.6" width="17.6" height="14.8" rx="2.6" />
                <path d="M7.4 10.2 10 12.4l-2.6 2.2" />
                <path d="M13 14.6h3.6" />
              </svg>
            </span>
            <span class="log-title">{{ LOG_SVC_NAME[logSvc] }} · 实时日志</span>
            <span class="log-live" :class="{ on: logAuto }"><i></i>{{ logAuto ? 'LIVE' : 'PAUSED' }}</span>
            <button class="log-x" type="button" title="关闭（Esc）" @click="closeServiceLog">✕</button>
          </div>
          <div class="log-sub">
            <span class="log-file" :title="logMeta.file">{{ logMeta.hint || logMeta.file || '—' }}</span>
            <span v-if="logSizeText" class="log-chip">{{ logSizeText }}</span>
            <span class="log-chip">末 {{ logMeta.tail }} 行</span>
            <span class="log-chip">每 2s 刷新</span>
          </div>
          <div ref="logBody" class="log-body" @scroll.passive="onLogScroll">
            <div v-if="logErr" class="log-err">{{ logErr }}</div>
            <div v-for="l in logLines" :key="l.n" class="log-line" :class="l.cls">
              <span class="log-n">{{ l.n }}</span><span class="log-t">{{ l.t }}</span>
            </div>
            <div v-if="!logLines.length && !logErr" class="log-empty">暂无日志输出</div>
          </div>
          <div class="qq-logfoot">
            <span class="log-count">{{ logLines.length }} 行</span>
            <button class="log-btn" :class="{ on: logAuto }" type="button" @click="toggleLogAuto">
              {{ logAuto ? '跟随最新' : '已暂停跟随' }}
            </button>
            <button class="log-btn" type="button" :disabled="logBusy" @click="fetchServiceLog">
              {{ logBusy ? '刷新中…' : '立即刷新' }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- 服务物理位置弹窗（服务卡 📍 图标触发）：该服务在手机上的真实绝对路径 -->
    <Teleport to="body">
      <div v-if="locCard" class="qq-logmask" @click.self="closeServiceLoc">
        <div class="qq-logmodal qq-locmodal" role="dialog" aria-modal="true"
             :aria-label="locCard.name + ' 物理位置'">
          <div class="qq-loghead">
            <span class="log-ico">
              <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor"
                   stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                <path d="M12 21.2s6.6-5.6 6.6-10.4a6.6 6.6 0 1 0-13.2 0C5.4 15.6 12 21.2 12 21.2z" />
                <circle cx="12" cy="10.6" r="2.4" />
              </svg>
            </span>
            <span class="log-title">{{ locCard.name }} · 物理位置</span>
            <span class="log-live"><i></i>{{ locCard.svc }}</span>
            <button class="log-x" type="button" title="关闭（Esc）" @click="closeServiceLoc">✕</button>
          </div>
          <div class="log-sub">
            <span class="log-file">主机 {{ phoneHost }} · 运行身份 pmos:pmos · 监听端口 {{ locCard.port }}</span>
            <span class="log-chip">{{ locCard.role }}</span>
            <span class="log-chip">{{ locRows.length }} 条路径</span>
          </div>
          <div class="loc-body">
            <div v-if="!locRows.length" class="loc-empty">
              后端没有下发该服务的路径清单（可能是后端版本较旧），请刷新页面或检查 7788 后端。
            </div>
            <template v-else>
              <div v-for="(r, i) in locRows" :key="i" class="loc-row" :class="'k-' + (r.kind || 'file')">
                <span class="loc-label">{{ r.label }}</span>
                <code class="loc-path" :title="r.path">{{ r.path }}</code>
                <button class="loc-copy" type="button" @click="copyText(r.path, '已复制：' + r.label)">复制</button>
              </div>
            </template>
          </div>
          <div class="qq-logfoot">
            <span class="log-count">绝对路径，2026-11-30 逐条上机核对</span>
            <button class="log-btn" type="button" :disabled="!locRows.length"
                    @click="copyText(locRows.map(r => r.path).join('\n'), '已复制全部 ' + locRows.length + ' 条路径')">
              复制全部
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- 表情包管理弹窗：自带 Teleport，未打开时不渲染任何 DOM、不发请求 -->
    <StickerManager v-model:open="stickerOpen" />
  </div>
</template>

<style scoped>
/* ============================================================================
 * 布局策略（2026-09-06 重构·左侧导航 + 右侧行型表单 + 状态 dashboard）
 * --------------------------------------------------------------------------
 * - 顶部 bar：标题 + 真实在线状态徽标 + 启停/保存（沿用原状态分层逻辑）
 * - 主体两栏：左侧分组导航（sticky 锚点 + 改动数徽标）/ 右侧主区
 *   - 右侧顶部：搜索框（按 label/key/desc 即时过滤）+ 命中统计
 *   - 状态 dashboard：4 张卡（在线总览 / bridge / NapCat / 连接数）
 *   - 配置分组：每个 group 一张卡片，头部可折叠；组内每行「说明在左、控件在右」
 *     这种行型布局（GitHub/Vercel Settings 风格）比上下堆叠密集文本框清晰得多，
 *     说明文字不会被淹没，控件整齐右对齐，便于逐项核对
 * - 核心参数：左侧红色竖点（nav）+ 卡片红边 + 行内「核心」徽标，视觉强提醒
 * - 窄屏（<1080px）：隐藏左侧 nav，分组卡片纵向堆叠，搜索框仍可用
 * ========================================================================== */
.qq-panel {
  flex: 1; min-height: 0;
  display: flex; flex-direction: column;
  width: 100%;
  padding: 0;
}

/* ---- 顶部操作栏 ---- */
.qq-bar {
  flex-shrink: 0;
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 14px 18px; margin: 0 0 14px;
  background: var(--panel); border: 1px solid var(--line); border-radius: 14px;
  box-shadow: 0 6px 20px rgba(0, 0, 0, .25);
}
.qq-title { display: flex; align-items: center; gap: 8px; position: relative; }
.qq-title h2 { margin: 0; font-size: 18px; font-weight: 800; }
.qq-ch { display: inline-block; }
.qq-ch.is-stolen { visibility: hidden; }

/* ---- 小机器人：位移只用一个 transform，姿态交给 .st-* ----
   --bx/--by 由 script 写入，transition 负责把「瞬移」变成「走过去」；
   改了坐标但要瞬间到位时，把 --dur 设成 0ms 就行。
   三层结构各管一件事，互不打架：
     .qq-bot-rig   → 只管平移
     .qq-bot-pose  → 只管缩放/下沉，原点在脚底
     .qq-bot-spin  → 只管旋转/翻转，原点在中心 */
.qq-panel { --bot-accent: var(--nc-cyan, #00F0FF); }
html.light .qq-panel { --bot-accent: #0a8fa0; } /* 亮底上 #00F0FF 基本看不见，压深一档 */
.qq-bot-rig {
  position: relative; flex: none; width: 32px; height: 32px; z-index: 3;
  transform: translate(var(--bx, 0px), var(--by, 0px));
  transition: transform var(--dur, 800ms) cubic-bezier(.34, .02, .35, 1);
}
/* 必须 position+z-index，否则扛在手里的字会盖到机器人脸上 */
.qq-bot-pose {
  position: relative; z-index: 1; width: 100%; height: 100%;
  transform-origin: 50% 100%;
  transition: transform .26s cubic-bezier(.3, 1.2, .4, 1);
}
.qq-bot-spin { width: 100%; height: 100%; transform-origin: 50% 50%; }
.qq-logo {
  display: block; width: 32px; height: 32px; overflow: visible;
  fill: none; stroke: currentColor; stroke-width: 1.6;
  stroke-linecap: butt; stroke-linejoin: miter;
  color: var(--txt);
}
/* 线宽分三档：外壳 1.7 撑住形体，起落架 1.6 跟上，天线/胳膊 1.5 退后。
   以前全部 1.25 一根粗细，摆在 800 字重的标题旁边像根头发。 */
.qq-logo .bot-shell { stroke-width: 1.48; }
.qq-logo .bot-antenna,
.qq-logo .bot-arm { stroke-width: 1.3; }
.qq-logo .bot-leg { stroke-width: 1.39; }
/* 全图唯一的光：眼睛。其余（含天线顶那颗方块）都是白的，两个彩色会互相打架 */
.qq-logo .bot-eyes rect { fill: var(--bot-accent); stroke: none; }
/* 眨眼走 steps(1)，硬切不补间，机器感全在这里 */
.qq-logo .bot-eyes {
  transform-box: fill-box; transform-origin: center;
  animation: botBlink 5.4s steps(1, end) infinite;
}
/* 天线顶那颗灯是全图唯一一处彩色，用主题的霓虹青 */
.qq-logo .bot-tip { fill: var(--txt); stroke: none; animation: tipPulse 3.2s ease-in-out infinite; }
.qq-logo .bot-arm { opacity: 0; transform-box: fill-box; transition: opacity .14s ease; }
.qq-logo .bot-arm-l { transform-origin: 100% 50%; }
.qq-logo .bot-arm-r { transform-origin: 0% 50%; }
.qq-logo .bot-leg { transform-box: fill-box; transform-origin: 50% 0%; }

@keyframes botBlink {
  0%, 90% { transform: scaleY(1); }
  91%, 94% { transform: scaleY(.1); }
  95%, 100% { transform: scaleY(1); }
}
@keyframes tipPulse {
  0%, 100% { opacity: .45; }
  50% { opacity: 1; }
}
/* 走路：身子一颠一颠 + 两条腿交替摆，全是 2 帧硬切，不做曲线 */
@keyframes botBob {
  0% { transform: translateY(0); }
  50% { transform: translateY(-1.4px); }
  100% { transform: translateY(0); }
}
@keyframes legL {
  0% { transform: rotate(-22deg); }
  50% { transform: rotate(16deg); }
  100% { transform: rotate(-22deg); }
}
@keyframes legR {
  0% { transform: rotate(16deg); }
  50% { transform: rotate(-22deg); }
  100% { transform: rotate(16deg); }
}
.qq-bot-rig.is-walk .qq-bot-spin { animation: botBob .3s steps(2, end) infinite; }
.qq-bot-rig.is-walk .bot-leg-l { animation: legL .3s steps(2, end) infinite; }
.qq-bot-rig.is-walk .bot-leg-r { animation: legR .3s steps(2, end) infinite; }

/* 爬上字：缩到 0.8（不缩的话 32px 的个头比 18px 的字还大，直接把字盖住） */
.qq-bot-rig.st-perch .qq-bot-pose { transform: scale(.8); }
/* 蹲在字上：再往下沉一点、压扁一点 */
.qq-bot-rig.st-rest .qq-bot-pose { transform: translateY(2px) scale(.8) scaleY(.9); }
/* 抓东西：胳膊甩出来 */
.qq-bot-rig.st-grab .bot-arm { opacity: 1; }
.qq-bot-rig.st-grab .bot-arm-l { transform: rotate(32deg); }
.qq-bot-rig.st-grab .bot-arm-r { transform: rotate(-32deg); }
/* 钻洞：边转边缩到看不见。时长和 script 里那段位移对齐，两个一起结束 */
.qq-bot-rig.st-dive .qq-bot-spin { animation: botDive .48s cubic-bezier(.55, 0, .85, .4) forwards; }
@keyframes botDive {
  to { transform: rotate(300deg) scale(.04); opacity: 0; }
}
.qq-bot-rig.st-pop .qq-bot-spin { animation: botPop .48s cubic-bezier(.2, 1.5, .45, 1); }
@keyframes botPop {
  from { transform: scale(.12); opacity: 0; }
  to { transform: scale(1); opacity: 1; }
}
/* 空翻一圈 */
.qq-bot-rig.st-flip .qq-bot-spin { animation: botFlip 1.55s cubic-bezier(.45, .05, .35, 1); }
@keyframes botFlip {
  0% { transform: rotate(0); }
  55% { transform: rotate(-200deg) scale(.86); }
  100% { transform: rotate(-360deg) scale(1); }
}
/* 扫描时眼睛压成一条缝 */
.qq-bot-rig.st-scan .bot-eyes { animation: none; transform: scaleY(.16) scaleX(1.06); }

/* 扛在手里的那个字。压到身体后下方，被机器人挡在背后；
   注意 left 不能给负数，否则字会飘到面板的左边距里去（试过，很脏） */
.qq-carry {
  position: absolute; left: 17px; bottom: -7px; z-index: 0;
  font-size: 18px; font-weight: 800; line-height: 1;
  color: var(--bot-accent); opacity: 0; pointer-events: none;
  transform-origin: 100% 100%;
  transition: opacity .18s ease, transform .26s ease;
}

/* 扫描线：1.5px 竖条横着扫过去，全图只有这条允许带辉光 */
.qq-scan {
  position: absolute; width: 1.5px; z-index: 4; opacity: 0; pointer-events: none;
  background: var(--bot-accent); box-shadow: 0 0 7px var(--bot-accent);
}
.qq-scan.is-run { animation: scanRun 1.35s cubic-bezier(.4, .05, .3, 1); }
@keyframes scanRun {
  0% { transform: translateX(0); opacity: 0; }
  10% { opacity: 1; }
  85% { opacity: 1; }
  100% { transform: translateX(var(--scan-w, 120px)); opacity: 0; }
}

/* 钻洞时荡开的波纹 */
.qq-ring {
  position: absolute; width: 14px; height: 14px; margin: -7px 0 0 -7px; z-index: 4;
  border: 1.5px solid var(--bot-accent); border-radius: 50%;
  opacity: 0; pointer-events: none;
}
.qq-ring.is-run { animation: ringPulse .9s cubic-bezier(.2, .7, .4, 1); }
@keyframes ringPulse {
  0% { transform: scale(.3); opacity: .95; }
  100% { transform: scale(2.4); opacity: 0; }
}

/* 扫描时逐个字亮一下，delay 由 script 按索引写 */
.qq-ch.is-blip { animation: charBlip .6s ease-out both; }
@keyframes charBlip {
  0% { color: var(--txt); }
  30% { color: var(--bot-accent); }
  100% { color: var(--txt); }
}

/* 系统开了「减少动态效果」：一律不动，只留静态图标 */
@media (prefers-reduced-motion: reduce) {
  .qq-bot-rig, .qq-bot-pose, .qq-carry { transition: none; }
  .qq-logo *, .qq-bot-pose, .qq-bot-spin, .qq-ch { animation: none !important; }
}
.qq-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.qq-dirty { font-size: 12px; color: #ffb347; }
.qq-btn {
  border: 1px solid var(--line); border-radius: 9px; padding: 8px 16px;
  font-size: 13px; cursor: pointer; background: var(--card-2); color: var(--txt);
  transition: .15s;
}
.qq-btn:hover:not(:disabled) { border-color: var(--pur); }
.qq-btn.primary { background: var(--grad); color: #fff; border: none; font-weight: 700; }
.qq-btn.primary:disabled { opacity: .45; cursor: not-allowed; }
.qq-btn.ghost:disabled { opacity: .45; cursor: not-allowed; }

/* 顶部「全部启动/重启/停止」按钮（唯一一组，位于服务编排头） */
.qq-btn.svc { padding: 8px 13px; font-size: 12.5px; white-space: nowrap; letter-spacing: .5px; }
.qq-btn.svc.danger { color: #ff6b9d; border-color: rgba(255,77,141,.38); }
.qq-btn.svc.danger:not(:disabled):hover { border-color: #ff4d8d; color: #ff4d8d; background: rgba(255,77,141,.1); }

/* 页签（对话 / 机器人配置） */
.qq-tabs {
  display: flex; gap: 6px; flex-shrink: 0; margin-bottom: 10px;
  border-bottom: 1px solid var(--line);
}
.qq-tabs button {
  border: none; background: transparent; color: var(--sub);
  padding: 8px 14px; font-size: 13px; cursor: pointer; border-radius: 8px 8px 0 0;
  border-bottom: 2px solid transparent; transition: .15s;
}
.qq-tabs button:hover { color: var(--txt); }
.qq-tabs button.active {
  color: var(--txt); font-weight: 700;
  border-bottom-color: var(--pur); background: rgba(124,92,255,.08);
}

.qq-loading {
  flex: 1; min-height: 0;
  display: flex; align-items: center; justify-content: center;
  color: var(--sub);
}

/* ---- 主体两栏 ---- */
.qq-body {
  flex: 1; min-height: 0;
  display: flex; gap: 16px;
}

/* 左侧分组导航 */
.qq-nav {
  width: 212px; flex-shrink: 0;
  overflow-y: auto;
  position: sticky; top: 0; align-self: flex-start;
  max-height: 100%;
  padding-right: 4px;
  scrollbar-gutter: stable;
}
.qq-nav::-webkit-scrollbar { width: 6px; }
.qq-nav::-webkit-scrollbar-thumb { background: var(--line); border-radius: 4px; }
.qq-nav-title {
  font-size: 11px; color: var(--sub); padding: 4px 10px 8px;
  letter-spacing: 1px; text-transform: uppercase;
}
.qq-nav-item {
  display: flex; align-items: center; gap: 8px;
  width: 100%; text-align: left;
  background: transparent; border: 1px solid transparent; border-radius: 9px;
  padding: 9px 11px; color: var(--txt); cursor: pointer; font-size: 13px;
  transition: .15s; margin-bottom: 4px;
}
.qq-nav-item:hover { background: var(--card-2); }
.qq-nav-item.active { background: rgba(138,92,255,.14); border-color: rgba(138,92,255,.4); color: #fff; }
.qq-nav-dot { width: 7px; height: 7px; border-radius: 50%; background: #ff6b9d; flex: 0 0 7px; }
.qq-nav-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.qq-nav-badge {
  font-size: 11px; background: #ffb347; color: #222;
  border-radius: 999px; padding: 1px 7px; font-weight: 700;
  font-variant-numeric: tabular-nums;
}

/* 右侧主区 */
.qq-main {
  flex: 1; min-width: 0;
  display: flex; flex-direction: column; gap: 12px;
}

/* 工具栏 */
.qq-toolbar { display: flex; align-items: center; gap: 14px; flex-shrink: 0; }
.qq-search { position: relative; flex: 1; max-width: 480px; display: flex; align-items: center; }
.qq-search-ico { position: absolute; left: 11px; font-size: 13px; opacity: .6; pointer-events: none; }
.qq-search-input {
  width: 100%; background: var(--panel); border: 1px solid var(--line); color: var(--txt);
  border-radius: 10px; padding: 9px 32px 9px 32px; font-size: 13px; transition: .15s;
}
.qq-search-input:focus { outline: none; border-color: var(--pur); box-shadow: 0 0 0 2px rgba(138,92,255,.2); }
.qq-search-clear { position: absolute; right: 8px; border: none; background: transparent; color: var(--sub); cursor: pointer; font-size: 13px; }
.qq-toolbar-info { font-size: 12px; color: var(--sub); white-space: nowrap; }

/* =========================================================================
   服务编排区
   设计基调：SpaceX / Tesla / xAI 那类「遥测仪表盘」——纯色底、1px 发丝线、
   宽字距小标题、克制的状态色，状态图标一律为「同心轨道环 + 发光核」的动效件。
   状态唯一化：顶部只留一枚四态指示灯；启动/重启/停止只留一组（服务编排头）。
   ========================================================================= */

/* ---- 顶部唯一状态指示：双轨道环 + 发光核（四态各有独立动效） ---- */
.qq-status {
  --acc: var(--sub);
  position: relative;
  display: inline-flex; align-items: center; gap: 9px;
  height: 30px; padding: 0 14px 0 12px; border-radius: 999px;
  border: 1px solid var(--line); background: var(--card-2);
  color: var(--acc); white-space: nowrap;
  transition: color .25s, border-color .25s, background .25s, box-shadow .25s;
}
.qq-status .st-text {
  font-size: 12px; font-weight: 700; letter-spacing: 1.1px;
  font-variant-numeric: tabular-nums;
}
.st-orb { position: relative; width: 16px; height: 16px; flex: 0 0 16px; color: var(--acc); }
.st-ring {
  position: absolute; inset: 0; border-radius: 50%;
  border: 1.3px solid currentColor;
  border-top-color: transparent; border-right-color: transparent;
  opacity: .62; animation: qb-rot 3.4s linear infinite;
}
.st-ring2 {
  inset: -3.5px; border-width: 1px; border-color: currentColor;
  border-bottom-color: transparent; opacity: .3;
  animation: qb-rot-rev 9s linear infinite;
}
.st-core {
  position: absolute; inset: 5px; border-radius: 50%;
  background: currentColor; box-shadow: 0 0 9px currentColor;
  animation: qb-breathe 1.9s ease-in-out infinite;
}

/* 在线：常亮呼吸 + 轨道高速自转 + 外圈辉光 */
.qq-status.is-online {
  --acc: #3ddc84;
  border-color: rgba(61,220,132,.46); background: rgba(61,220,132,.09);
  box-shadow: 0 0 16px rgba(61,220,132,.14), inset 0 0 12px rgba(61,220,132,.08);
}
.qq-status.is-online .st-ring { animation-duration: 2.4s; }
.qq-status.is-online .st-core { animation-duration: 1.7s; }
/* 待登录：转得更快，提示需要人工扫码/验证 */
.qq-status.is-wait {
  --acc: #ffb020;
  border-color: rgba(255,176,32,.46); background: rgba(255,176,32,.09);
  box-shadow: 0 0 16px rgba(255,176,32,.12), inset 0 0 12px rgba(255,176,32,.07);
}
.qq-status.is-wait .st-ring { animation-duration: 1.2s; }
.qq-status.is-wait .st-ring2 { animation-duration: 3s; }
.qq-status.is-wait .st-core { animation-duration: .95s; }
/* 离线：慢速自转 + 无辉光（仍然动，只是「静默运转」） */
.qq-status.is-offline { --acc: #8b93a7; }
.qq-status.is-offline .st-ring { animation-duration: 11s; opacity: .4; }
.qq-status.is-offline .st-ring2 { animation-duration: 20s; opacity: .18; }
.qq-status.is-offline .st-core { animation: none; box-shadow: none; opacity: .5; }
/* 未知：闪烁 + 中速自转（表示读数不可信） */
.qq-status.is-unknown {
  --acc: #a78bfa;
  border-color: rgba(167,139,250,.44); background: rgba(167,139,250,.09);
}
.qq-status.is-unknown .st-ring { animation-duration: 6s; }
.qq-status.is-unknown .st-core { animation: qb-flicker 2.4s steps(1, end) infinite; }

/* ---- 服务编排头：标题 + 唯一一组全部启动/重启/停止（单行，窄屏自动换行不裁切） ---- */
.qq-svchead {
  flex-shrink: 0; position: relative;
  display: flex; align-items: center; justify-content: space-between;
  gap: 12px; padding: 0 0 8px;
  border-bottom: 1px solid var(--line);
}
.qq-svchead::after {
  content: ''; position: absolute; left: 0; bottom: -1px; width: 96px; height: 1px;
  background: linear-gradient(90deg, var(--pur), transparent);
}
.qq-svchead-l { display: flex; align-items: baseline; gap: 12px; min-width: 0; flex: 1 1 auto; }
.qq-svchead-title { font-size: 13px; font-weight: 800; letter-spacing: 2.4px; color: var(--txt); white-space: nowrap; }
.qq-svchead-r { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; flex-wrap: wrap; justify-content: flex-end; }

/* ---- 手机运维入口（2026-11-29 替换 NapCat 快速登录密码条） ---- */
.qq-phone {
  margin: 10px 0 12px;
  padding: 10px 12px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--qq-accent, #6aa9ff) 7%, transparent);
  border: 1px solid color-mix(in srgb, var(--qq-accent, #6aa9ff) 26%, transparent);
}
.qq-phone.bad {
  background: color-mix(in srgb, #e05c5c 9%, transparent);
  border-color: color-mix(in srgb, #e05c5c 40%, transparent);
}
.qq-phone-line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.qq-phone-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  font-size: 13px;
}
.qq-phone-state {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 999px;
  background: color-mix(in srgb, currentColor 10%, transparent);
}
.qq-phone-state.on { color: #3fbf6f; }
.qq-phone-state.off { color: #e05c5c; }
.qq-phone-err {
  margin-top: 8px;
  font-size: 12px;
  line-height: 1.5;
  color: #e05c5c;
  word-break: break-all;
}

/* ---- 服务卡片（手机 OpenRC 六个真实服务） ---- */
.qq-dash { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; flex-shrink: 0; }
.svc-card {
  --acc: #8b93a7;
  position: relative; overflow: hidden;
  display: flex; flex-direction: column; gap: 7px;
  padding: 10px 12px 9px; border-radius: 12px;
  border: 1px solid var(--line); background: var(--card-2);
  transition: border-color .22s, transform .22s;
}
/* 顶沿状态发丝线 */
.svc-card::before {
  content: ''; position: absolute; left: 13px; right: 13px; top: 0; height: 1px;
  background: linear-gradient(90deg, transparent, var(--acc), transparent);
  opacity: .5; transition: opacity .3s;
}
/* 右上角柔光：像信号源 */
.svc-card::after {
  content: ''; position: absolute; top: -46%; right: -18%;
  width: 168px; height: 168px; border-radius: 50%;
  background: radial-gradient(circle, var(--acc) 0%, transparent 64%);
  opacity: .07; pointer-events: none; transition: opacity .3s;
}
.svc-card.is-online { --acc: #3ddc84; }
.svc-card.is-wait { --acc: #ffb020; }
.svc-card.is-unknown { --acc: #a78bfa; }
.svc-card.is-online::before { opacity: .95; }
.svc-card.is-online::after { opacity: .13; }
.svc-card.is-wait::before { opacity: .85; }
.svc-card.is-wait::after { opacity: .1; }
.svc-card:hover { border-color: var(--acc); transform: translateY(-2px); }
.svc-card.is-offline:hover { border-color: rgba(138,92,255,.55); }
.svc-card.busy { opacity: .58; }
.svc-card.busy::before { animation: qb-scan 1.2s ease-in-out infinite; }

.svc-head { display: flex; align-items: center; gap: 8px; min-width: 0; }
.svc-orb { position: relative; width: 26px; height: 26px; flex: 0 0 26px; color: var(--acc); }
.orb-ring {
  position: absolute; inset: 0; border-radius: 50%;
  border: 1px solid currentColor;
  border-top-color: transparent; border-right-color: transparent;
  opacity: .5; animation: qb-rot 6s linear infinite;
}
.orb-ring2 {
  inset: -3.5px; border-width: 1px; border-color: currentColor;
  border-left-color: transparent; opacity: .16;
  animation: qb-rot 14s linear infinite;
}
.svc-glyph {
  position: absolute; left: 50%; top: 50%; width: 16px; height: 16px;
  transform: translate(-50%, -50%);
  transition: filter .3s, opacity .3s;
}
.svc-card.is-online .orb-ring { animation-duration: 3.2s; opacity: .8; }
.svc-card.is-online .orb-ring2 { animation-duration: 10s; opacity: .3; }
.svc-card.is-online .svc-glyph { filter: drop-shadow(0 0 5px currentColor); }
.svc-card.is-wait .orb-ring { animation-duration: 1.6s; opacity: .78; }
.svc-card.is-wait .orb-ring2 { animation-duration: 5s; opacity: .26; }
.svc-card.is-wait .svc-glyph { animation: qb-glow 1.5s ease-in-out infinite; }
.svc-card.is-offline .orb-ring { animation-duration: 12s; opacity: .34; }
.svc-card.is-offline .orb-ring2 { animation-duration: 24s; opacity: .12; }
.svc-card.is-unknown .orb-ring { animation-duration: 7s; opacity: .45; }
.svc-card.is-unknown .svc-glyph { animation: qb-flicker 2.6s steps(1, end) infinite; }

.svc-name {
  flex: 1; min-width: 0;
  font-size: 12px; font-weight: 800; letter-spacing: .5px; color: var(--txt);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.svc-pill {
  flex-shrink: 0; display: inline-flex; align-items: center; gap: 4px;
  font-size: 9.5px; font-weight: 700; letter-spacing: .8px;
  padding: 2px 7px; border-radius: 999px;
  border: 1px solid var(--line); color: var(--sub);
  transition: color .25s, border-color .25s, background .25s;
}
.pill-dot { width: 5px; height: 5px; border-radius: 50%; flex: 0 0 5px; background: currentColor; }
.svc-pill.is-online { color: #3ddc84; border-color: rgba(61,220,132,.42); background: rgba(61,220,132,.1); }
.svc-pill.is-online .pill-dot { animation: qb-dot 1.5s ease-in-out infinite; }
.svc-pill.is-wait { color: #ffb020; border-color: rgba(255,176,32,.42); background: rgba(255,176,32,.1); }
.svc-pill.is-wait .pill-dot { animation: qb-dot 1.1s ease-in-out infinite; }
.svc-pill.is-offline { color: var(--sub); }
.svc-pill.is-unknown { color: #a78bfa; border-color: rgba(167,139,250,.4); background: rgba(167,139,250,.09); }
.svc-pill.is-unknown .pill-dot { animation: qb-flicker 2s steps(1, end) infinite; }

/* 第二行：状态胶囊 + 详情（胶囊不再和名字抢第一行宽度） */
.svc-meta { display: flex; align-items: center; gap: 6px; min-width: 0; }
.svc-meta .svc-pill { flex: 0 0 auto; }
.svc-detail {
  font-size: 10.5px; color: var(--sub); line-height: 1.4;
  min-height: 14px; letter-spacing: .2px; font-variant-numeric: tabular-nums;
  flex: 1 1 auto; min-width: 0;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.svc-btns { display: flex; gap: 5px; }
.svc-mini {
  flex: 1; padding: 4px 0; border-radius: 7px; cursor: pointer;
  font-size: 11px; letter-spacing: .6px;
  background: transparent; color: var(--txt); opacity: .74;
  border: 1px solid var(--line); transition: .16s;
}
.svc-mini:hover:not(:disabled) { opacity: 1; border-color: var(--pur); background: rgba(138,92,255,.1); }
.svc-mini.danger { color: #ff6b9d; border-color: rgba(255,77,141,.3); }
.svc-mini.danger:hover:not(:disabled) { opacity: 1; border-color: rgba(255,77,141,.6); background: rgba(255,77,141,.08); }
.svc-mini:disabled { opacity: .22; cursor: not-allowed; }
/* 离线卡上的「启动」是本卡唯一该点的按钮，用状态绿把它推到眼前 */
.svc-card.is-offline .svc-btns .svc-mini:first-child:not(:disabled) {
  color: #3ddc84; border-color: rgba(61,220,132,.3);
}
.svc-card.is-offline .svc-btns .svc-mini:first-child:not(:disabled):hover {
  border-color: rgba(61,220,132,.65); background: rgba(61,220,132,.12);
}

/* ---- 快速登录密码回退（单行紧凑：标题 + 状态 + 输入 + 保存/清除/重建） ---- */
.qq-pwd {
  flex-shrink: 0; position: relative;
  padding: 8px 12px; border-radius: 12px;
  border: 1px solid var(--line); background: var(--card-2);
  transition: border-color .22s;
}
.qq-pwd::before {
  content: ''; position: absolute; left: 12px; right: 12px; top: 0; height: 1px;
  background: linear-gradient(90deg, transparent, var(--pur), transparent);
  opacity: .55;
}
.qq-pwd.on { border-color: rgba(61,220,132,.3); }
.qq-pwd.on::before { background: linear-gradient(90deg, transparent, #3ddc84, transparent); opacity: .75; }
.qq-pwd-line { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.qq-pwd-title {
  display: inline-flex; align-items: center; gap: 6px;
  font-size: 12px; font-weight: 800; letter-spacing: .8px; color: var(--txt);
  white-space: nowrap;
}
.qq-pwd-title svg { color: var(--sub); transition: color .25s; }
.qq-pwd.on .qq-pwd-title svg { color: #3ddc84; }
.qq-pwd-state {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 9.5px; font-weight: 700; letter-spacing: .8px;
  padding: 2px 7px; border-radius: 999px;
  border: 1px solid var(--line); color: var(--sub);
  font-variant-numeric: tabular-nums; white-space: nowrap;
}
.qq-pwd.on .qq-pwd-state { color: #3ddc84; border-color: rgba(61,220,132,.4); background: rgba(61,220,132,.09); }
.qq-pwd.on .qq-pwd-state .pill-dot { animation: qb-dot 1.8s ease-in-out infinite; }
.qq-pwd-input {
  flex: 0 1 210px; min-width: 148px;
  background: var(--panel); border: 1px solid var(--line); color: var(--txt);
  border-radius: 8px; padding: 5px 10px; font-size: 12px;
  letter-spacing: 1.2px; transition: .15s;
}
.qq-pwd-input::placeholder { letter-spacing: .2px; color: var(--sub); }
.qq-pwd-input:focus { outline: none; border-color: var(--pur); box-shadow: 0 0 0 2px rgba(138,92,255,.2); }
.qq-pwd .qq-btn { padding: 5px 11px; font-size: 11.5px; border-radius: 8px; }
.qq-pwd-tipbtn {
  width: 20px; height: 20px; flex: 0 0 20px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 11px; font-weight: 700; cursor: pointer;
  border: 1px solid var(--line); background: transparent; color: var(--sub);
  transition: .16s;
}
.qq-pwd-tipbtn:hover, .qq-pwd-tipbtn[aria-expanded="true"] {
  color: var(--pur); border-color: rgba(138,92,255,.55); background: rgba(138,92,255,.1);
}
.qq-pwd-desc {
  font-size: 11px; color: var(--sub); line-height: 1.7;
  margin-top: 8px; padding-top: 8px; border-top: 1px dashed var(--line);
}
.qq-pwd-desc code {
  font-size: 10.5px; color: var(--txt); background: rgba(138,92,255,.14);
  border: 1px solid rgba(138,92,255,.22); border-radius: 5px; padding: 0 5px;
}

/* ---- 卡片上的日志按钮（纯图标、无文字） ---- */
.svc-logbtn {
  flex: 0 0 24px; width: 24px; height: 24px; padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: 7px; cursor: pointer;
  border: 1px solid var(--line); background: transparent; color: var(--sub);
  transition: color .16s, border-color .16s, background .16s;
}
.svc-logbtn svg { width: 14px; height: 14px; }
.svc-logbtn:hover { color: var(--acc); border-color: var(--acc); background: rgba(138,92,255,.1); }
.svc-logbtn:focus-visible { outline: none; border-color: var(--pur); box-shadow: 0 0 0 2px rgba(138,92,255,.22); }

/* ---- 服务实时日志弹窗 ---- */
.qq-logmask {
  position: fixed; inset: 0; z-index: 3000;
  display: flex; align-items: center; justify-content: center; padding: 42px;
  background: rgba(4, 6, 10, .66);
  animation: qb-fade .16s ease-out;
}
.qq-logmodal {
  width: min(1060px, 94vw); max-height: min(780px, 86vh);
  display: flex; flex-direction: column; overflow: hidden;
  background: var(--panel); border: 1px solid var(--line); border-radius: 16px;
  box-shadow: 0 26px 72px rgba(0, 0, 0, .55);
  animation: qb-pop .18s ease-out;
}
.qq-loghead {
  position: relative; flex-shrink: 0;
  display: flex; align-items: center; gap: 10px;
  padding: 12px 14px; border-bottom: 1px solid var(--line);
}
.qq-loghead::after {
  content: ''; position: absolute; left: 14px; right: 14px; bottom: -1px; height: 1px;
  background: linear-gradient(90deg, var(--pur), transparent); opacity: .55;
}
.log-ico { display: inline-flex; color: var(--pur); }
.log-title { font-size: 13px; font-weight: 800; letter-spacing: .9px; color: var(--txt); }
.log-live {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 10px; font-weight: 700; letter-spacing: 1.4px;
  padding: 2px 8px; border-radius: 999px;
  border: 1px solid var(--line); color: var(--sub);
}
.log-live i { width: 5px; height: 5px; border-radius: 50%; background: currentColor; }
.log-live.on { color: #3ddc84; border-color: rgba(61,220,132,.42); background: rgba(61,220,132,.09); }
.log-live.on i { animation: qb-dot 1.2s ease-in-out infinite; }
.log-x {
  margin-left: auto; width: 26px; height: 26px; flex: 0 0 26px;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: 8px; cursor: pointer; font-size: 12px;
  border: 1px solid var(--line); background: transparent; color: var(--sub);
  transition: .16s;
}
.log-x:hover { color: var(--txt); border-color: rgba(255,77,141,.55); background: rgba(255,77,141,.1); }
.log-sub {
  flex-shrink: 0; display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 8px 14px; border-bottom: 1px solid var(--line);
  font-size: 11px; color: var(--sub);
}
.log-file { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 62%; }
.log-chip {
  font-size: 10px; letter-spacing: .6px; padding: 1px 7px; border-radius: 999px;
  border: 1px solid var(--line); color: var(--sub);
  font-variant-numeric: tabular-nums;
}
.log-body {
  flex: 1; min-height: 0; overflow: auto;
  padding: 10px 0 12px;
  background: rgba(0, 0, 0, .2);
  font-family: ui-monospace, "Cascadia Code", "JetBrains Mono", Consolas, "Courier New", monospace;
  font-size: 11.5px; line-height: 1.6;
}
.log-body::-webkit-scrollbar { width: 9px; }
.log-body::-webkit-scrollbar-thumb { background: var(--line); border-radius: 5px; }
.log-body::-webkit-scrollbar-thumb:hover { background: var(--pur); }
.log-line { display: flex; gap: 10px; padding: 0 14px; white-space: pre-wrap; word-break: break-word; }
.log-line:hover { background: rgba(138,92,255,.07); }
.log-n {
  flex: 0 0 38px; text-align: right; color: var(--sub); opacity: .42;
  user-select: none; font-variant-numeric: tabular-nums;
}
.log-t { flex: 1; min-width: 0; color: var(--txt); }
.log-line.is-err .log-t { color: #ff6b9d; }
.log-line.is-warn .log-t { color: #ffb020; }
.log-err { padding: 6px 14px; color: #ff6b9d; font-size: 11.5px; }
.log-empty { padding: 18px 14px; color: var(--sub); font-size: 12px; text-align: center; }
.qq-logfoot {
  flex-shrink: 0; display: flex; align-items: center; gap: 8px;
  padding: 9px 14px; border-top: 1px solid var(--line);
}
.log-count { margin-right: auto; font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums; }
.log-btn {
  font-size: 11.5px; letter-spacing: .5px; padding: 4px 11px; border-radius: 8px; cursor: pointer;
  border: 1px solid var(--line); background: transparent; color: var(--txt); opacity: .8;
  transition: .16s;
}
.log-btn:hover:not(:disabled) { opacity: 1; border-color: var(--pur); background: rgba(138,92,255,.1); }
.log-btn.on { color: #3ddc84; border-color: rgba(61,220,132,.4); }
.log-btn:disabled { opacity: .35; cursor: not-allowed; }

/* ---- 服务物理位置弹窗（复用日志弹窗的遮罩/头/脚，只换主体与宽度）---- */
.qq-locmodal { width: min(780px, 94vw); }
.loc-body { flex: 1; min-height: 0; overflow: auto; padding: 10px 12px 12px; }
.loc-empty {
  padding: 30px 14px; text-align: center; font-size: 12.5px;
  color: var(--sub); line-height: 1.85;
}
.loc-row {
  display: flex; align-items: center; gap: 10px;
  padding: 7px 9px; border-radius: 8px;
  border: 1px solid transparent;
}
.loc-row:hover { background: var(--card-2); border-color: var(--line); }
/* 标签列定宽：路径都从同一条竖线开始，扫读时才不会左一眼右一眼 */
.loc-label {
  flex: 0 0 128px; font-size: 11.5px; color: var(--sub);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
/* 类型只靠标签文字色区分，正文路径永远是主色，避免一屏里三种彩色打架 */
.loc-row.k-dir .loc-label { color: #8fb8ff; }
.loc-row.k-env .loc-label { color: #ffb347; }
.loc-row.k-log .loc-label { color: #8ce6a8; }
.loc-row.k-other .loc-label { color: #b6a4e8; }
.loc-path {
  flex: 1 1 auto; min-width: 0;
  font-family: ui-monospace, Consolas, monospace; font-size: 12px;
  color: var(--txt); letter-spacing: .2px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.loc-copy {
  flex: 0 0 auto; opacity: 0;
  font-size: 11px; padding: 2px 8px; border-radius: 6px; cursor: pointer;
  border: 1px solid var(--line); background: var(--card-2); color: var(--sub);
  transition: opacity .14s, color .14s, border-color .14s;
}
.loc-row:hover .loc-copy, .loc-copy:focus-visible { opacity: 1; }
.loc-copy:hover { color: var(--txt); border-color: var(--pur); }

/* ---- 动效关键帧 ---- */
@keyframes qb-rot { to { transform: rotate(360deg); } }
@keyframes qb-rot-rev { to { transform: rotate(-360deg); } }
@keyframes qb-breathe {
  0%, 100% { opacity: .55; transform: scale(.82); }
  50% { opacity: 1; transform: scale(1.08); }
}
@keyframes qb-flicker {
  0%, 100% { opacity: 1; }
  42% { opacity: .18; }
  50% { opacity: .9; }
  58% { opacity: .25; }
  70% { opacity: 1; }
}
@keyframes qb-dot {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .3; transform: scale(.7); }
}
/* 只动透明度、不动 transform：用于已经靠 transform 居中的 SVG glyph */
@keyframes qb-glow {
  0%, 100% { opacity: .5; }
  50% { opacity: 1; }
}
@keyframes qb-scan {
  0%, 100% { opacity: .18; }
  50% { opacity: 1; }
}
@keyframes qb-fade { from { opacity: 0; } to { opacity: 1; } }
@keyframes qb-pop {
  from { opacity: 0; transform: translateY(10px) scale(.985); }
  to { opacity: 1; transform: none; }
}

@media (max-width: 1400px) { .qq-dash { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 860px) {
  .qq-dash { grid-template-columns: minmax(0, 1fr); }
  .qq-svchead { flex-wrap: wrap; }
  .qq-logmask { padding: 12px; }
  .qq-logmodal { width: 100%; max-height: 92vh; }
}

/* 配置滚动区 */
.qq-scroll {
  flex: 1; min-height: 0; overflow-y: auto;
  padding-right: 4px; scrollbar-gutter: stable;
}
.qq-scroll::-webkit-scrollbar { width: 8px; }
.qq-scroll::-webkit-scrollbar-thumb { background: var(--line); border-radius: 4px; }
.qq-scroll::-webkit-scrollbar-thumb:hover { background: var(--pur); }

/* 分组卡片 */
.qq-group {
  background: var(--card-2); border: 1px solid var(--line); border-radius: 14px; overflow: hidden;
  margin-bottom: 14px; scroll-margin-top: 10px;
}
.qq-group.core { border-color: rgba(255,77,141,.45); box-shadow: 0 0 0 1px rgba(255,77,141,.12); }
.qq-group-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 13px 18px; border-bottom: 1px solid var(--line);
  background: rgba(255,255,255,.03); cursor: pointer; user-select: none;
}
.qq-group.core .qq-group-head { background: rgba(255,77,141,.06); }
.qq-group-name { font-size: 15px; font-weight: 800; letter-spacing: .5px; }
.qq-group-head-right { display: flex; align-items: center; gap: 10px; }
.qq-collapse-ico { font-size: 12px; color: var(--sub); width: 14px; text-align: center; }
.qq-core-badge {
  font-size: 11px; color: #ff6b9d; border: 1px solid rgba(255,77,141,.5);
  border-radius: 999px; padding: 3px 10px; background: rgba(255,77,141,.08);
}
.qq-normal-badge {
  font-size: 11px; color: var(--sub); border: 1px solid var(--line);
  border-radius: 999px; padding: 3px 10px;
}
.qq-group-dirty { font-size: 11px; color: #ffb347; }

/* 行型配置项：说明在左、控件在右 */
.qq-items { padding: 6px 8px 10px; }
.qq-row {
  display: flex; align-items: flex-start; gap: 18px;
  padding: 14px 14px; border-bottom: 1px dashed var(--line);
  border-radius: 10px;
  transition: background-color .14s ease, box-shadow .14s ease, border-color .14s ease;
  position: relative;
}
.qq-row:last-child { border-bottom: none; }
/* 2026-09-07 编辑中高亮：当前行任意 input/select/textarea 被 focus 时该行边框高亮
   ——用 :focus-within 纯 CSS，无 JS 监听；reason：用户刷新页面后必须能立刻看
   见当前正在编辑哪一栏（之前只是 input 框内轻微描边，看不出改的是哪一行） */
.qq-row:focus-within {
  background: rgba(138, 92, 255, .08);
  box-shadow: 0 0 0 1.5px rgba(138, 92, 255, .55), 0 4px 14px rgba(138, 92, 255, .12);
}
.qq-row:focus-within::before {
  content: '';
  position: absolute; left: -2px; top: 12px; bottom: 12px;
  width: 3px; border-radius: 999px;
  background: linear-gradient(180deg, var(--pur), #6f8cff);
}
/* 核心行：focus 时叠加红色边更醒目（既保留高亮又保留核心定位） */
.qq-row.core:focus-within {
  background: linear-gradient(90deg, rgba(255,77,141,.10), rgba(138,92,255,.10));
  box-shadow: 0 0 0 1.5px rgba(255,77,141,.55), 0 4px 14px rgba(255,77,141,.12);
}
.qq-row.core { background: linear-gradient(90deg, rgba(255,77,141,.05), transparent); border-radius: 8px; }
.qq-row-info { flex: 1; min-width: 0; padding-top: 2px; }
.qq-row-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.qq-label { font-size: 13.5px; font-weight: 600; color: var(--txt); }
.qq-row-core { font-size: 10px; color: #ff6b9d; border: 1px solid rgba(255,77,141,.5); border-radius: 999px; padding: 1px 7px; }
.qq-desc { font-size: 11.5px; color: var(--sub); line-height: 1.5; margin-top: 4px; }
.qq-key {
  display: inline-block; font-size: 10.5px; color: var(--pur); opacity: .8;
  background: rgba(138,92,255,.1); padding: 1px 6px; border-radius: 5px;
  font-family: ui-monospace, "JetBrains Mono", Consolas, monospace;
}
.qq-ctrl { width: 320px; flex-shrink: 0; display: flex; }
.qq-row.full { flex-direction: column; gap: 10px; }
.qq-row.full .qq-ctrl { width: 100%; }

/* 折叠动画 */
.qf-enter-active, .qf-leave-active { transition: max-height .25s ease, opacity .2s ease; overflow: hidden; }
.qf-enter-from, .qf-leave-to { max-height: 0; opacity: 0; }
.qf-enter-to, .qf-leave-from { max-height: 2400px; opacity: 1; }

.qq-empty { text-align: center; color: var(--sub); padding: 40px; font-size: 13px; }
/* 2026-09-16：触发口令清单（只读） */
.qq-intents-wrap { margin-top: 8px; }
.qq-intents { padding: 12px 16px 16px; }
.qq-intents-tip { color: var(--sub); font-size: 12px; padding: 8px 0; }
.qq-intents-filter { margin-bottom: 10px; }
.qq-intents-filter .qq-input { width: 280px; }
.qq-cmd-card { background: var(--card-2); border: 1px solid var(--line); border-radius: 10px; padding: 8px 12px 9px; margin-bottom: 7px; }
.qq-cmd-head { display: flex; align-items: center; gap: 8px; margin-bottom: 5px; }
.qq-cmd-name { font-weight: 700; color: var(--txt); font-size: 12.5px; font-family: ui-monospace, Consolas, 'Courier New', monospace; }
.qq-cmd-cat { font-size: 10.5px; color: var(--pur); background: color-mix(in srgb, var(--pur) 10%, transparent); border: 1px solid color-mix(in srgb, var(--pur) 35%, var(--line)); border-radius: 4px; padding: 0 5px; line-height: 15px; white-space: nowrap; }
.qq-cmd-desc { font-size: 11px; color: var(--sub); }
.qq-cmd-note { font-size: 11px; color: var(--sub); }
.qq-ph-row { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }
.qq-ph-row + .qq-ph-row { margin-top: 6px; }
.qq-ph-tag { display: inline-flex; align-items: center; gap: 3px; background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 1px 7px; font-size: 11.5px; color: var(--txt); line-height: 18px; }
.qq-ph-tag.prefix::after { content: '…'; color: var(--sub); }
.qq-ph-tag.config { border-style: dashed; }
.qq-ph-tag.custom { border-color: color-mix(in srgb, var(--pur) 45%, var(--line)); background: color-mix(in srgb, var(--pur) 8%, var(--card)); }
.qq-ph-tag.editable { cursor: pointer; }
.qq-ph-tag.editable:hover { border-color: var(--pur); }
.qq-ph-tag.editing { border-color: var(--pur); box-shadow: 0 0 0 1px var(--pur); }
.qq-ph-edit { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 8px; padding-top: 8px; border-top: 1px dashed var(--line); }
.qq-ph-edit .qq-input { width: 150px; height: 24px; }
.qq-ph-edit .qq-input:first-child { width: 180px; }
.qq-ph-mode { display: inline-flex; align-items: center; gap: 3px; font-size: 11.5px; color: var(--sub); cursor: pointer; }
.qq-ph-del { border: none; background: transparent; color: var(--sub); cursor: pointer; font-size: 10px; padding: 0 1px; line-height: 1; }
.qq-ph-del:hover { color: var(--pink); }
.qq-ph-add-btn { border: 1px dashed var(--line); background: transparent; color: var(--sub); border-radius: 6px; padding: 0 8px; font-size: 11.5px; cursor: pointer; height: 22px; }
.qq-ph-add-btn:hover { color: var(--pur); border-color: var(--pur); }
.qq-ph-add { display: inline-flex; gap: 4px; align-items: center; }
.qq-ph-add .qq-input { width: 190px; height: 24px; }

/* 窄屏：隐藏左侧导航 */
@media (max-width: 1080px) { .qq-nav { display: none; } }

/* ---- 复用控件样式（与业务逻辑共用，保持原交互） ---- */
.qq-input {
  width: 100%; background: var(--panel); border: 1px solid var(--line); color: var(--txt);
  border-radius: 8px; padding: 7px 10px; font-size: 13px; transition: .15s;
  min-width: 0;
}
.qq-input:focus { outline: none; border-color: var(--pur); box-shadow: 0 0 0 2px rgba(138,92,255,.2); }
.qq-textarea { resize: vertical; font-family: inherit; min-height: 70px; }
.qq-num { font-variant-numeric: tabular-nums; }

/* ---- 2026-09-07 优化：数字单位 + 预设按钮 ---- */
.qq-num-wrap { display: flex; flex-direction: column; gap: 6px; width: 100%; }
.qq-num-row { display: flex; align-items: center; gap: 6px; }
.qq-num-row .qq-input { flex: 1; }
.qq-num-unit {
  font-size: 12px; color: var(--sub);
  padding: 0 4px; white-space: nowrap;
  background: rgba(138,92,255,.08); border: 1px solid rgba(138,92,255,.25);
  border-radius: 6px; line-height: 24px; min-width: 36px; text-align: center;
}
.qq-num-presets { display: flex; gap: 4px; flex-wrap: wrap; }
.qq-num-preset {
  border: 1px solid var(--line); background: var(--card-2);
  color: var(--sub); border-radius: 6px; padding: 2px 9px;
  font-size: 11.5px; cursor: pointer; transition: .12s;
  font-variant-numeric: tabular-nums;
}
.qq-num-preset:hover { border-color: var(--pur); color: var(--txt); }
.qq-num-preset.on {
  background: var(--grad); color: #fff; border-color: transparent; font-weight: 700;
}

/* ---- 2026-09-07 优化：特殊动作按钮（测试连接 / 获取当前 / 恢复默认）---- */
.qq-text-with-actions, .qq-textarea-wrap { display: flex; gap: 6px; align-items: stretch; width: 100%; }
.qq-text-with-actions .qq-input { flex: 1; }
.qq-textarea-wrap { align-items: flex-start; flex-direction: row; }
.qq-textarea-wrap .qq-textarea { flex: 1; }
/* 按钮内的小徽标：显示当前生效的自定义主题名（无自定义主题时不渲染） */
.qq-btn-tag {
  margin-left: 6px; padding: 1px 6px; border-radius: 999px;
  background: rgba(138, 92, 255, .18); color: var(--pur);
  font-size: 11px; font-weight: 700;
}

.qq-action-btn {
  flex-shrink: 0; align-self: stretch;
  border: 1px solid var(--line); background: var(--card-2); color: var(--txt);
  border-radius: 8px; padding: 0 12px; font-size: 12px; cursor: pointer; white-space: nowrap;
  transition: .12s;
}
.qq-action-btn:hover { border-color: var(--pur); color: #fff; background: rgba(138,92,255,.15); }
.qq-action-btn.reset:hover { border-color: #ffb347; color: #ffb347; background: rgba(255,179,71,.12); }
.qq-textarea-wrap .qq-action-btn { align-self: flex-start; min-height: 32px; }

.qq-secret { display: flex; gap: 6px; width: 100%; }
.qq-secret .qq-input { flex: 1; }
.qq-eye { border: 1px solid var(--line); background: var(--card-2); color: var(--sub); border-radius: 8px; padding: 0 10px; font-size: 12px; cursor: pointer; }

.qq-switch { display: inline-flex; align-items: center; gap: 10px; cursor: pointer; user-select: none; }
.qq-switch input { display: none; }
.qq-slider {
  width: 38px; height: 22px; border-radius: 999px; background: #444; position: relative; transition: .2s; flex: 0 0 38px;
}
.qq-slider::before {
  content: ''; position: absolute; top: 3px; left: 3px; width: 16px; height: 16px;
  border-radius: 50%; background: #fff; transition: .2s;
}
.qq-switch input:checked + .qq-slider { background: var(--pur); }
.qq-switch input:checked + .qq-slider::before { transform: translateX(16px); }
.qq-switch-txt { font-size: 12px; color: var(--sub); width: 22px; }

.qq-foot-note {
  flex-shrink: 0;
  margin-top: 10px; padding: 10px 14px; font-size: 12px; color: #ffb347;
  background: rgba(255,179,71,.07); border: 1px solid rgba(255,179,71,.25); border-radius: 10px; line-height: 1.6;
}
.qq-foot-note code { color: #ffd9a0; }

/* Element Plus select 多选下拉：融入暗色主题 */
:deep(.qq-select) { width: 100%; }
:deep(.qq-select .el-select__wrapper) {
  background: var(--panel); border: 1px solid var(--line); border-radius: 8px; box-shadow: none;
}
:deep(.qq-select .el-select__wrapper.is-focused) {
  border-color: var(--pur); box-shadow: 0 0 0 2px rgba(138,92,255,.2);
}
:deep(.qq-select .el-select__placeholder) { color: #777; }
:deep(.qq-select .el-tag) {
  background: rgba(138,92,255,.15); border-color: rgba(138,92,255,.35); color: #d8d2ff;
}
:deep(.qq-select .el-tag__close) { color: #a090ff; }
:deep(.qq-select .el-tag__close:hover) { color: #fff; background: #ff4d8d; }
:deep(.qq-select-dropdown) {
  background: #1e1e24; border: 1px solid var(--line); border-radius: 10px;
  box-shadow: 0 10px 30px rgba(0,0,0,.35);
}
:deep(.qq-select-dropdown .el-select-dropdown__item) {
  color: var(--txt); border-bottom: 1px solid rgba(255,255,255,.04);
}
:deep(.qq-select-dropdown .el-select-dropdown__item.hover),
:deep(.qq-select-dropdown .el-select-dropdown__item:hover) { background: rgba(138,92,255,.12); }
:deep(.qq-select-dropdown .el-select-dropdown__item.selected) { color: #d8d2ff; font-weight: 600; }
:deep(.qq-select-dropdown .el-select-dropdown__item.is-disabled) { color: #666; }

.qq-group-option {
  display: flex; align-items: center; gap: 8px; width: 100%; min-width: 0;
}
.qq-g-name {
  flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px;
}
.qq-g-id {
  font-size: 11px; color: var(--sub); background: rgba(138,92,255,.1);
  padding: 1px 6px; border-radius: 5px; font-family: ui-monospace, Consolas, monospace;
}
.qq-g-tag {
  font-size: 11px; padding: 1px 7px; border-radius: 999px; white-space: nowrap;
}
.qq-g-tag.mute {
  color: #ff9aa8; background: rgba(255,77,141,.12); border: 1px solid rgba(255,77,141,.35);
}
.qq-g-tag.ok {
  color: #8ce6a8; background: rgba(63,185,80,.1); border: 1px solid rgba(63,185,80,.3);
}
.qq-g-tag.mute-all {
  color: #ffd0a0; background: rgba(255,176,32,.1); border: 1px solid rgba(255,176,32,.3);
}
.qq-g-hint { font-size: 12px; color: var(--sub); font-style: italic; }
.qq-g-empty { font-size: 12px; color: #888; }

.wf-tab-lotus { display: inline-block; height: 13px; width: auto; margin-right: 5px; vertical-align: -2px; }
</style>
