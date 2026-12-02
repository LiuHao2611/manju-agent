<script setup>
// ============================================================================
// QQ 机器人 · 对话页（2026-10-28 全量重构：桌面 QQ 三段式）
// ----------------------------------------------------------------------------
// 上一版的问题（真实截图取证）：
//   1) 左栏用「监听中的群 / 最近会话」两张卡片上下堆，空列表时满屏空框；
//   2) 中栏消息只占 72% 宽度中间一小块，两侧大片留白；
//   3) 完全没有输入区 —— 无法在会话里回话，只能去右侧弹窗私聊，谈何「和桌面版 QQ 一样」。
//
// 本次重构对齐桌面 QQ（NT / 9.x）的交互骨架：
//   · 左：单列会话列表（搜索 / 群聊·私聊筛选 / 未读角标 / 最后一条摘要 / 监听状态）
//   · 中：会话头（名称 + 群号人数 + 快捷操作图标条）→ 消息流 → 输入区（表情 / @ / 引用 / 字数 / 发送）
//   · 右：可折叠会话信息（群资料 / 身份 / 成员列表 + 右键群管）
//   交互细节：Enter 发送、Shift+Enter 换行、↑ 编辑上一条、Ctrl+F 搜索、Alt+↑↓ 切会话、
//   消息与成员右键菜单、hover 快捷动作、图片点击放大、新消息浮标。
//
// 布局数值参考 Stapxs-QQ-Lite-2.0（Vue + OneBot，2026 仍在维护）：
//   侧栏固定宽度、消息行 flex + 头像 35px、`.message-body` 限宽、输入容器 50px 起步。
//   本项目把它换算成 296 / 268 两栏 + 自适应中栏，并沿用自身的紫色主题令牌。
//
// 铁律（沿用）：禁用 window.confirm / ElMessageBox，统一走 useConfirm + toast。
// ============================================================================
import { ref, reactive, computed, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { useConfirm } from '../composables/useConfirm.js'
import { toast } from '../store.js'
import { BRIDGE_BASE } from '../qqEndpoint.js'

// 端点唯一真源 src/qqEndpoint.js：2026-11-29 起生产环境是手机（192.168.0.50:8081），
// 原来的 127.0.0.1:8080 是已废弃的 Windows Docker 容器。
const BRIDGE = BRIDGE_BASE
const PAGE_SIZE = 60        // 单页条数（与后端 limit 一致）
const NEAR_TOP = 40         // 距顶多少 px 触发加载更早
const NEAR_BOTTOM = 80      // 距底多少 px 内视为「在看最新」，才自动滚到底
const GROUP_GAP = 180       // 同人连续消息合并窗口（秒）
const TIME_GAP = 300        // 超过该间隔插一条时间（秒）

const confirm = useConfirm()

/* ---------------------------------------------------------------- 基础状态 */
const online = ref(false)
const selfId = ref('')
const errMsg = ref('')
const busy = ref(false)
const loading = ref(false)

/* ---------------------------------------------------------------- 数据源 */
const conversations = ref([])
const groups = ref([])
const members = ref([])
const profiles = ref({})     // peer_id -> { uid: {nickname, card, role} }（补全无昵称的历史消息）
const meta = ref({ watchlist: [], blacklist: [], owners: [], watch_all: true })
const memberMeta = ref({ from_cache: false, owner: null, admin_count: 0 })

/* ---------------------------------------------------------------- 当前会话 */
const current = ref({ scene: '', peer_id: 0, name: '' })
const messages = ref([])
const hasMore = ref(false)
const total = ref(0)
const loadingOlder = ref(false)
const hasNewMsg = ref(false)
const atBottom = ref(true)
const msgBox = ref(null)
const convCache = {}         // key -> { messages, ids:Set, hasMore }
let timer = null
let pollTick = 0

/* ---------------------------------------------------------------- 左栏 */
const sideQ = ref('')
const sideTab = ref('all')   // all | group | private
const TEST_GROUP_RE = /(e2e|test|测试)/i
const SHOW_TEST_KEY = 'qq_show_test_groups'
const showTestGroups = ref(localStorage.getItem(SHOW_TEST_KEY) === '1')
const autoRefresh = ref(true)
const unread = ref({})       // key -> 未读数（本地对比 count 增量得出）
const seenCount = {}         // key -> 上次看到的消息数

/* ---------------------------------------------------------------- 布局自适应 */
const rootEl = ref(null)
const compact = ref(false)   // 容器 <1240px：自动收起右栏
const infoOpen = ref(true)
let ro = null

/* ---------------------------------------------------------------- 消息搜索 */
const searchOpen = ref(false)
const searchQ = ref('')
const searchIdx = ref(0)
const searchInput = ref(null)

/* ---------------------------------------------------------------- 输入区 */
const draft = ref('')
const drafts = reactive({})   // key -> 草稿（桌面 QQ 同款：每个会话各留各的）
const sending = ref(false)
const taRef = ref(null)
const emojiOpen = ref(false)
const replyTo = ref(null)    // 被引用的消息
const atOpen = ref(false)
const atQ = ref('')

/* ---------------------------------------------------------------- 浮层 / 弹窗 */
const ctx = ref({ open: false, x: 0, y: 0, title: '', items: [], member: null, sub: '' })
const cardDialog = ref({ open: false, m: null, text: '' })
const blackDialog = ref({ open: false })
const previewImg = ref('')
const badAva = reactive({})  // 头像 URL -> 加载失败（退回首字色块）

/* ================================================================ 工具函数 */
const p2 = (x) => String(x).padStart(2, '0')
const isSameDay = (a, b) =>
  a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()

function fmtTime(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return `${p2(d.getHours())}:${p2(d.getMinutes())}`
}
function fmtFull(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())} ${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`
}
function fmtDay(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  const now = new Date()
  if (isSameDay(d, now)) return '今天'
  if (isSameDay(d, new Date(now.getTime() - 86400000))) return '昨天'
  return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月 ${d.getDate()} 日`
}
function fmtListTime(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  const now = new Date()
  if (isSameDay(d, now)) return fmtTime(ts)
  if (isSameDay(d, new Date(now.getTime() - 86400000))) return '昨天'
  if (d.getFullYear() === now.getFullYear()) return `${d.getMonth() + 1}月${d.getDate()}日`
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`
}

const AVATAR_COLORS = ['#8a5cff', '#4d9fff', '#3ddc84', '#ffb020', '#ff4d8d', '#6a82d8', '#00b3a4']
function initialOf(name) {
  const s = String(name || '').trim()
  if (!s) return '?'
  // 中文取首字，英文取首字母大写
  return /[a-zA-Z]/.test(s[0]) ? s[0].toUpperCase() : s[0]
}
function avaColor(name) {
  const s = String(name || '')
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 9973
  return AVATAR_COLORS[h % AVATAR_COLORS.length]
}
function onAvaErr(url) { if (url) badAva[url] = true }

const avatarOf = (uin) => {
  const n = parseInt(uin, 10) || 0
  return n > 0 ? `https://q1.qlogo.cn/g?b=qq&nk=${n}&s=100` : ''
}

// 自己发的消息：
//  · 私聊只有「对方」和「机器人」两个参与者 —— 不是对方发的就一定是自己（右侧），
//    这样历史里 user_id 记错/换了机器人账号的老数据也不会把机器人消息画到左边；
//  · 群聊按 direction=out + 发送者就是机器人本体判断（历史里存在别人消息被标 out 的脏数据）。
function isSelf(m) {
  if (!m) return false
  const cur = current.value
  if (cur.scene === 'private' && cur.peer_id) {
    if (!m.user_id) return m.direction === 'out'
    return String(m.user_id) !== String(cur.peer_id)
  }
  if (m.direction !== 'out') return false
  if (!m.user_id) return true
  return !selfId.value || String(m.user_id) === String(selfId.value)
}
function profileOf(uid) {
  const tab = profiles.value || {}
  return tab[String(uid)] || tab[uid] || null
}
function nameOfUid(uid) {
  const hit = members.value.find((m) => String(m.user_id) === String(uid))
  if (hit) return hit.card || hit.nickname || `QQ ${uid}`
  const p = profileOf(uid)
  if (p) return p.card || p.nickname || `QQ ${uid}`
  return `QQ ${uid}`
}
function displayName(m) {
  if (!m) return '未知'
  return m.card || m.nickname || nameOfUid(m.user_id) || `QQ ${m.user_id}`
}
function senderName(m) {
  if (isSelf(m)) return '我'
  const n = displayName(m)
  return n === `QQ ${m.user_id}` ? n : n
}
// 文本里的 [@12345] 转成人名，读起来才像 QQ
function renderText(m) {
  const raw = String((m && m.text) || '')
  if (!raw) return ''
  return raw.replace(/\[@(\d+)\]/g, (all, uid) => {
    if (uid === 'all') return '@全体成员'
    if (selfId.value && uid === String(selfId.value)) return '@我'
    return '@' + nameOfUid(uid).replace(/^QQ /, '')
  })
}
function mentionsMe(m) {
  if (!selfId.value || !m || !m.text) return false
  return String(m.text).includes(`[@${selfId.value}]`) || String(m.text).includes('[CQ:at,qq=all]')
}
function textOf(m) { return String((m && m.text) || '') }

// ---- 媒体渲染 helper ----
// http(s)/data 直链原样用；相对路径（/api/qq/file）补 BRIDGE；
// base64:// 或本地文件路径浏览器无法直接显示则返空（不渲染，避免裂图）
function imgUrl(u) {
  if (!u) return ''
  if (u.startsWith('http://') || u.startsWith('https://') || u.startsWith('data:')) return u
  if (u.startsWith('/')) return BRIDGE + u
  return ''
}
function videoUrl(m) {
  if (m.kind !== 'video') return ''
  for (const u of (m.images || [])) {
    const abs = imgUrl(u)
    if (abs) return abs
  }
  return ''
}
const shownImages = (m) => (m.images || []).filter((u) => imgUrl(u))
function onImgError(e) { e.target.style.visibility = 'hidden' }
// 图片/视频懒加载会把高度撑开：正在看底部时跟着贴底，否则会突然「离底」冒出浮标
function onBubbleImgLoad() {
  if (atBottom.value) scrollToBottom()
}
function previewImage(u) { if (u) previewImg.value = u }

/* ================================================================ 分组渲染 */
// 日期分段 + 同人连续消息合并 + 时间小条
const dayBlocks = computed(() => {
  const blocks = []
  let cur = null
  let lastKey = ''
  let lastTs = 0
  for (const m of messages.value) {
    const day = fmtDay(m.ts)
    if (!cur || cur.day !== day) {
      cur = { day, items: [] }
      blocks.push(cur)
      lastKey = ''
      lastTs = 0
    }
    const key = isSelf(m) ? 'self' : `in_${m.user_id}`
    const gap = lastTs ? m.ts - lastTs : Infinity
    const cont = !!lastKey && key === lastKey && gap < GROUP_GAP
    cur.items.push({
      m,
      self: isSelf(m),
      cont,
      showTime: gap !== Infinity && gap >= TIME_GAP,
      hit: searchQ.value.trim() ? matchText(m, searchQ.value) : false,
    })
    lastKey = key
    lastTs = m.ts
  }
  return blocks
})
function matchText(m, q) {
  const needle = String(q || '').trim().toLowerCase()
  if (!needle) return false
  return (textOf(m) + ' ' + senderName(m)).toLowerCase().includes(needle)
}
const hitList = computed(() => messages.value.filter((m) => matchText(m, searchQ.value)))
const curHitId = computed(() => (hitList.value[searchIdx.value] || {}).id || 0)
watch(searchQ, () => { searchIdx.value = 0 })

/* ================================================================ 会话列表 */
const visibleGroups = computed(() => (
  showTestGroups.value
    ? groups.value
    : groups.value.filter((g) => !TEST_GROUP_RE.test(String(g.name || '')))
))
const hiddenTestCount = computed(
  () => groups.value.filter((g) => TEST_GROUP_RE.test(String(g.name || ''))).length
)
function onToggleShowTest() {
  localStorage.setItem(SHOW_TEST_KEY, showTestGroups.value ? '1' : '0')
}

// 单列会话：已有记录的会话按最后活跃排序；只有群、还没有任何消息的群排在下面
const sideItems = computed(() => {
  const rows = []
  const seen = new Set()
  for (const c of conversations.value) {
    const key = `${c.scene}_${c.peer_id}`
    if (seen.has(key)) continue
    seen.add(key)
    if (c.scene === 'group' && !showTestGroups.value && TEST_GROUP_RE.test(String(c.name || ''))) continue
    if (sideTab.value !== 'all' && sideTab.value !== c.scene) continue
    rows.push({
      key, scene: c.scene, peer_id: c.peer_id, name: c.name || `QQ ${c.peer_id}`,
      avatar: c.avatar, ts: c.last_ts || 0, count: c.count || 0,
      text: c.last_text || '', kind: c.last_kind || 'text', out: c.last_direction === 'out',
      monitored: true, all_mute: false, empty: false,
    })
  }
  for (const g of visibleGroups.value) {
    const key = `group_${g.group_id}`
    if (seen.has(key)) continue
    if (sideTab.value === 'private') continue
    rows.push({
      key, scene: 'group', peer_id: g.group_id, name: g.name || `群 ${g.group_id}`,
      avatar: g.avatar, ts: 0, count: 0, text: '', kind: 'text', out: false,
      monitored: !!g.monitored, all_mute: !!g.all_mute, empty: true,
    })
  }
  const q = sideQ.value.trim().toLowerCase()
  const filtered = q
    ? rows.filter((r) => (r.name + ' ' + r.peer_id).toLowerCase().includes(q))
    : rows
  // 有消息的按时间倒序在前；没消息的群按名称排后面
  const live = filtered.filter((r) => !r.empty).sort((a, b) => b.ts - a.ts)
  const rest = filtered.filter((r) => r.empty)
    .sort((a, b) => String(a.name).localeCompare(String(b.name), 'zh'))
  return live.concat(rest)
})
const sideCount = computed(() => ({
  all: conversations.value.length + visibleGroups.value.length,
  group: visibleGroups.value.length,
  private: conversations.value.filter((c) => c.scene === 'private').length,
}))

function sideLast(item) {
  if (item.empty) return '暂无消息'
  const body = item.text || (item.kind === 'image' ? '[图片]' : item.kind === 'video' ? '[视频]' : '')
  return (item.out ? '我：' : '') + (body || '[消息]')
}
function openSide(item) {
  openConversation({ scene: item.scene, peer_id: item.peer_id, name: item.name })
}

/* ================================================================ 群 / 成员派生 */
const currentGroup = computed(() => {
  if (current.value.scene !== 'group') return null
  return groups.value.find((g) => g.group_id === current.value.peer_id) || null
})
const ownerMember = computed(
  () => memberMeta.value.owner || members.value.find((m) => m.role === 'owner') || null,
)
const admins = computed(() => members.value.filter((m) => m.role === 'admin'))
const blackMembers = computed(() => members.value.filter((m) => m.blacklisted))
const blackIdSet = computed(() => new Set(meta.value.blacklist || []))
const blackCountOf = (uid) => blackIdSet.value.has(uid)
const memberFilter = ref('all')
const memberQuery = ref('')
const filteredMembers = computed(() => {
  let list = members.value
  if (memberFilter.value === 'admin') list = list.filter((m) => m.role === 'admin' || m.role === 'owner')
  else if (memberFilter.value === 'black') list = list.filter((m) => m.blacklisted)
  const q = memberQuery.value.trim().toLowerCase()
  if (!q) return list
  return list.filter(
    (m) => String(m.user_id).includes(q)
      || (m.nickname || '').toLowerCase().includes(q)
      || (m.card || '').toLowerCase().includes(q),
  )
})
const atCandidates = computed(() => {
  const q = atQ.value.trim().toLowerCase()
  const list = q
    ? members.value.filter((m) => (m.card || m.nickname || '').toLowerCase().includes(q) || String(m.user_id).includes(q))
    : members.value
  return list.slice(0, 24)
})

/* ================================================================ 数据请求 */
function keyOf(c) { return `${c.scene}_${c.peer_id}` }
function cacheOf(c) {
  const k = keyOf(c)
  if (!convCache[k]) convCache[k] = { messages: [], ids: new Set(), hasMore: false }
  return convCache[k]
}

async function api(path) {
  const r = await fetch(BRIDGE + path, { headers: { Accept: 'application/json' } })
  if (!r.ok) throw new Error('HTTP ' + r.status)
  return r.json()
}

// 统一写端点调用：503 离线 / 业务错误 / 网络异常都以弹窗告知，返回结果 dict 或 false
async function act(path, body, { okText = '操作成功', offlineHint = '请先在「机器人配置」启动 NapCat 并完成扫码登录' } = {}) {
  busy.value = true
  try {
    const r = await fetch(BRIDGE + path, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    const j = await r.json().catch(() => ({}))
    if (r.status === 503 || j.code === 'offline') {
      await confirm.alertError({ title: '机器人离线', message: j.error || offlineHint })
      return false
    }
    if (!j.ok) {
      await confirm.alertError({ title: '操作失败', message: j.error || ('HTTP ' + r.status) })
      return false
    }
    if (okText) toast.success(okText)
    return j
  } catch (e) {
    await confirm.alertError({ title: '网络错误', message: e.message })
    return false
  } finally {
    busy.value = false
  }
}

async function loadStatus() {
  try {
    const d = await api('/api/qq/status')
    online.value = !!d.online
    selfId.value = String(d.self_id || (d.bots && d.bots[0]) || '')
  } catch (e) {
    online.value = false
    errMsg.value = '无法连接 QQ 机器人服务（8080）：' + e.message
  }
}

async function loadConversations({ silent = false } = {}) {
  try {
    const d = await api('/api/qq/conversations')
    const list = d.conversations || []
    online.value = !!d.online
    // 未读角标：本地对比「上次看到的条数」，只给非当前会话累加
    for (const c of list) {
      const k = `${c.scene}_${c.peer_id}`
      const prev = seenCount[k]
      if (prev != null && c.count > prev) {
        const active = current.value.scene === c.scene && current.value.peer_id === c.peer_id
        if (!active) unread.value = { ...unread.value, [k]: (unread.value[k] || 0) + (c.count - prev) }
      }
      seenCount[k] = c.count || 0
    }
    conversations.value = list
  } catch (e) {
    if (!silent) errMsg.value = '无法连接 QQ 机器人服务（8080）：' + e.message
  }
}

async function loadGroups({ silent = false } = {}) {
  try {
    const d = await api('/api/qq/groups')
    groups.value = d.groups || []
    meta.value = {
      watchlist: d.watchlist || [], blacklist: d.blacklist || [], owners: d.owners || [],
      watch_all: !!d.watch_all,
    }
    if (typeof d.online === 'boolean') online.value = d.online
  } catch (e) {
    if (!silent) errMsg.value = '读取群列表失败：' + e.message
  }
}

async function loadMembers(gid) {
  if (!gid) { members.value = []; return }
  loading.value = loading.value || false
  const want = gid
  try {
    const d = await api(`/api/qq/group_members?group_id=${gid}`)
    if (current.value.peer_id !== want) return       // 切会话后丢弃过期响应
    members.value = d.members || []
    memberMeta.value = {
      from_cache: !!d.from_cache, owner: d.owner || null, admin_count: d.admin_count || 0,
    }
  } catch (e) {
    if (current.value.peer_id !== want) return
    members.value = []
    memberMeta.value = { from_cache: false, owner: null, admin_count: 0 }
  }
}

/** 回源 NapCat 补齐真实历史（机器人掉线/重启那段本地库是空的）
 *  quiet=false 时把结果用 toast 明说，供「刷新」按钮使用；轮询里的调用保持静默。 */
async function syncHistory({ quiet = true } = {}) {
  const cur = current.value
  if (!cur.peer_id || !online.value) return 0
  try {
    const d = await api(`/api/qq/history/sync?scene=${cur.scene}&peer_id=${cur.peer_id}&count=100`)
    if (!d.ok) {
      if (!quiet) toast.warn('同步失败：' + (d.error || 'NapCat 未返回历史'))
      return 0
    }
    const n = d.imported || 0
    if (n) await loadConversations({ silent: true })   // 左栏摘要/时间要跟着变
    if (!quiet) toast.success(n ? `已补齐 ${n} 条最新消息` : '已经是最新的了')
    return n
  } catch (e) {
    if (!quiet) toast.error('同步失败：' + e.message)
    return 0
  }
}

/** 拉最新一页并**合并**进当前列表（按 id 去重，不重排已有 DOM 顺序） */
async function loadLatest({ silent = false } = {}) {
  const cur = current.value
  if (!cur.peer_id) return
  const key = keyOf(cur)
  const st = cacheOf(cur)
  try {
    const d = await api(`/api/qq/history?scene=${cur.scene}&peer_id=${cur.peer_id}&limit=${PAGE_SIZE}`)
    if (key !== keyOf(current.value)) return       // 期间切了会话
    if (d.profiles) profiles.value = d.profiles
    const list = d.messages || []
    let added = 0
    for (const m of list) {
      if (st.ids.has(m.id)) continue
      st.ids.add(m.id)
      st.messages.push(m)
      added++
    }
    st.messages.sort((a, b) => a.ts - b.ts)
    // 必须赋新数组引用：缓存里的原数组直接赋回 ref 会被 Vue 判定「未变化」
    messages.value = st.messages.slice()
    hasMore.value = !!d.has_more
    st.hasMore = !!d.has_more
    total.value = d.total || st.messages.length
    await nextTick()
    // 只有「正在看底部」才自动跟随，否则给浮标（不打断翻历史）
    if (added > 0) {
      if (silent || isNearBottom()) { scrollToBottom(); hasNewMsg.value = false }
      else hasNewMsg.value = true
    }
  } catch (e) {
    errMsg.value = '读取对话历史失败：' + e.message
  }
}

/** 向上翻页：拉更早的消息，用 scrollHeight 差值保持视口不跳动 */
async function loadOlder() {
  const cur = current.value
  const st = cacheOf(cur)
  if (loadingOlder.value || !hasMore.value || !st.messages.length) return
  loadingOlder.value = true
  const box = msgBox.value
  const prevH = box ? box.scrollHeight : 0
  try {
    const d = await api(
      `/api/qq/history?scene=${cur.scene}&peer_id=${cur.peer_id}` +
      `&limit=${PAGE_SIZE}&before_ts=${st.messages[0].ts}`,
    )
    if (keyOf(current.value) !== keyOf(cur)) return
    const list = d.messages || []
    const fresh = list.filter((m) => !st.ids.has(m.id))
    for (const m of fresh) st.ids.add(m.id)
    if (fresh.length) st.messages.unshift(...fresh)
    st.messages.sort((a, b) => a.ts - b.ts)
    hasMore.value = !!d.has_more
    st.hasMore = !!d.has_more
    total.value = d.total || st.messages.length
    messages.value = st.messages.slice()
    await nextTick()
    if (box) box.scrollTop = box.scrollHeight - prevH
  } catch (e) {
    errMsg.value = '加载更早消息失败：' + e.message
  } finally {
    loadingOlder.value = false
  }
}

function isNearBottom() {
  const c = msgBox.value
  if (!c) return true
  return c.scrollHeight - (c.scrollTop + c.clientHeight) <= NEAR_BOTTOM
}
function scrollToBottom() {
  nextTick(() => {
    const c = msgBox.value
    if (c) c.scrollTop = c.scrollHeight
    atBottom.value = true
  })
}
function onScroll() {
  const c = msgBox.value
  if (!c) return
  atBottom.value = isNearBottom()
  if (atBottom.value) hasNewMsg.value = false
  if (c.scrollTop <= NEAR_TOP) loadOlder()
}

/* ================================================================ 打开会话 */
async function openConversation(c) {
  const oldKey = current.value.peer_id ? keyOf(current.value) : ''
  const newKey = keyOf(c)
  if (oldKey && oldKey !== newKey) drafts[oldKey] = draft.value     // 存下上个会话的草稿
  current.value = { scene: c.scene, peer_id: c.peer_id, name: c.name || `QQ ${c.peer_id}` }
  draft.value = drafts[newKey] || ''
  nextTick(autoGrow)
  replyTo.value = null
  atOpen.value = false
  emojiOpen.value = false
  searchQ.value = ''
  hasNewMsg.value = false
  const k = keyOf(c)
  if (unread.value[k]) unread.value = { ...unread.value, [k]: 0 }
  const st = cacheOf(c)
  messages.value = st.messages.slice()
  hasMore.value = st.hasMore
  total.value = st.messages.length
  // 打开会话 = 先回源 NapCat 补齐「机器人不在线时漏掉的聊天」，再读本地库。
  // 只读本地库会出现「同学/群友明明刚说过话，页面却停在昨天」的假象。
  loading.value = !st.messages.length
  await syncHistory()
  await loadLatest({ silent: true })
  loading.value = false
  if (c.scene === 'group') await loadMembers(c.peer_id)
  else { members.value = []; memberMeta.value = { from_cache: false, owner: null, admin_count: 0 } }
  if (unread.value[k]) unread.value = { ...unread.value, [k]: 0 }   // 回源带回新消息时别给自己挂角标
  nextTick(() => { if (taRef.value) taRef.value.focus() })
}

async function openPrivate(m) {
  const uid = typeof m === 'number' ? m : m.user_id
  const name = typeof m === 'number' ? `QQ ${m}` : displayName(m)
  const hit = conversations.value.find((c) => c.scene === 'private' && c.peer_id === uid)
  await openConversation({ scene: 'private', peer_id: uid, name: hit?.name || name })
}

async function refreshAll() {
  await Promise.all([loadStatus(), loadConversations(), loadGroups()])
  if (current.value.peer_id) {
    await loadLatest()
    if (current.value.scene === 'group') await loadMembers(current.value.peer_id)
  }
}
async function refreshCurrent() {
  await syncHistory({ quiet: false })
  await loadLatest({ silent: true })
  if (current.value.scene === 'group') await loadMembers(current.value.peer_id)
  toast.success('已刷新')
}

/* ================================================================ 发送 / 引用 */
function autoGrow() {
  const ta = taRef.value
  if (!ta) return
  ta.style.height = 'auto'
  ta.style.height = Math.min(ta.scrollHeight, 132) + 'px'
}
function insertAtCaret(text) {
  const ta = taRef.value
  if (!ta || document.activeElement !== ta) {
    draft.value += text
  } else {
    const s = ta.selectionStart ?? draft.value.length
    const e = ta.selectionEnd ?? s
    draft.value = draft.value.slice(0, s) + text + draft.value.slice(e)
    nextTick(() => {
      ta.focus()
      ta.selectionStart = ta.selectionEnd = s + text.length
      autoGrow()
    })
    return
  }
  nextTick(() => { if (ta) ta.focus(); autoGrow() })
}

function onComposerKey(e) {
  // 中文输入法选词时的 Enter 不能当发送
  if (e.isComposing || e.keyCode === 229) return
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); return }
  if (e.key === 'ArrowUp' && !draft.value.trim() && !e.shiftKey) { e.preventDefault(); editLast() }
}
function onComposerInput() {
  autoGrow()
  if (current.value.scene !== 'group') { atOpen.value = false; return }
  const v = draft.value
  if (/@[^\s@]*$/.test(v)) {
    atOpen.value = true
    atQ.value = (v.match(/@([^\s@]*)$/) || [])[1] || ''
  } else if (atOpen.value) {
    atOpen.value = false
  }
}
function pickAt(m) {
  const v = draft.value
  const idx = v.lastIndexOf('@')
  const head = idx >= 0 ? v.slice(0, idx) : v
  draft.value = head + `[CQ:at,qq=${m.user_id}] `
  atOpen.value = false
  nextTick(() => { if (taRef.value) { taRef.value.focus(); autoGrow() } })
}
function atAll() {
  if (current.value.scene !== 'group') return
  insertAtCaret('[CQ:at,qq=all] ')
  toast.info('已插入 @全体成员')
}

async function sendMessage() {
  const text = draft.value.trim()
  if (!text || sending.value) return
  if (!current.value.peer_id) { toast.warn('请先选择一个会话'); return }
  if (!online.value) { toast.error('机器人离线，消息没有发出去'); return }
  let payload = text
  if (replyTo.value) {
    if (!replyTo.value.message_id) { toast.warn('这条消息没有消息 ID，无法引用'); return }
    payload = `[CQ:reply,id=${replyTo.value.message_id}]` + payload
  }
  const body = { scene: current.value.scene, message: payload }
  if (current.value.scene === 'private') body.user_id = current.value.peer_id
  else body.group_id = current.value.peer_id
  sending.value = true
  try {
    const j = await act('/api/qq/send_msg', body, { okText: '' })
    if (!j) return
    draft.value = ''
    delete drafts[keyOf(current.value)]
    replyTo.value = null
    await nextTick()
    autoGrow()
    await loadLatest({ silent: true })
    scrollToBottom()
    await loadConversations({ silent: true })
  } finally {
    sending.value = false
  }
}

function startQuote(m) {
  if (!m.message_id) { toast.warn('这条消息没有消息 ID，无法引用'); return }
  replyTo.value = m
  nextTick(() => { if (taRef.value) taRef.value.focus() })
}
function editLast() {
  for (let i = messages.value.length - 1; i >= 0; i--) {
    const m = messages.value[i]
    if (isSelf(m) && textOf(m)) {
      draft.value = textOf(m)
      nextTick(() => {
        if (taRef.value) { taRef.value.focus(); taRef.value.selectionStart = taRef.value.selectionEnd = draft.value.length; autoGrow() }
      })
      toast.info('已载入上一条消息，改完再次发送即可')
      return
    }
  }
  toast.info('没有可编辑的历史消息')
}

const EMOJIS = [
  '😀', '😄', '😁', '😆', '😅', '😂', '🙂', '🙃', '😉', '😊', '😍', '🥰',
  '😘', '😜', '🤪', '😎', '🤔', '🤨', '😐', '😴', '😭', '😤', '😡', '🥺',
  '😱', '🤯', '🥳', '😇', '🤗', '🤫', '👍', '👎', '👏', '🙏', '💪', '🤝',
  '✨', '🔥', '💯', '🎉', '❤️', '💔', '🌹', '☕', '🐟', '🐱', '🍜', '⭐',
]
function pickEmoji(e) {
  insertAtCaret(e)
  emojiOpen.value = false
}

async function copyText(t) {
  const s = String(t || '')
  if (!s) return
  try {
    await navigator.clipboard.writeText(s)
    toast.success('已复制')
  } catch (e) {
    toast.error('复制失败：浏览器不允许访问剪贴板')
  }
}

/* ================================================================ 消息操作 */
async function recallMsg(m) {
  if (!m.message_id) {
    await confirm.alertError({
      title: '无法撤回',
      message: '该消息未记录 OneBot 消息 ID（历史记录早于本次更新，或系统消息），无法定位撤回。新产生的消息可正常撤回。',
    })
    return
  }
  const ok = await confirm.open({
    title: '撤回消息', confirmText: '确认撤回',
    message: '将撤回这条消息。注意：撤回他人消息需机器人为管理员且消息在 2 分钟内。',
  })
  if (!ok) return
  const j = await act('/api/qq/recall_msg', { message_id: m.message_id }, { okText: '已撤回' })
  if (!j) return
  const st = cacheOf(current.value)
  st.messages = st.messages.filter((x) => x.id !== m.id)
  st.ids.delete(m.id)
  messages.value = st.messages.slice()
}

async function toggleWholeBan(g) {
  if (!g) return
  const enable = !g.all_mute
  if (enable) {
    const ok = await confirm.open({
      title: '全员禁言', danger: true, confirmText: '确认开启',
      message: '将对本群开启「全员禁言」：除群主 / 管理员外所有人无法发言。可再次点击解除。',
    })
    if (!ok) return
  }
  const j = await act('/api/qq/group/whole_ban',
    { group_id: g.group_id, enable },
    { okText: enable ? '已开启全员禁言' : '已解除全员禁言' })
  if (j) g.all_mute = enable
}

const BAN_PRESETS = [
  { label: '禁言 10 分钟', duration: 600 },
  { label: '禁言 1 小时', duration: 3600 },
  { label: '禁言 24 小时', duration: 86400 },
  { label: '禁言 7 天', duration: 604800 },
  { label: '禁言 30 天（上限）', duration: 2592000 },
  { label: '解除禁言', duration: 0 },
]
async function doBan(duration) {
  const m = ctx.value.member
  closeCtx()
  if (!m) return
  await act('/api/qq/group_member/ban',
    { group_id: current.value.peer_id, user_id: m.user_id, duration },
    { okText: duration > 0 ? `已禁言 ${displayName(m)}` : `已解除 ${displayName(m)} 禁言` })
}
async function kickMember(m) {
  const ok = await confirm.open({
    title: '踢出群聊', danger: true, confirmText: '确认踢出',
    message: `将把「${displayName(m)}（${m.user_id}）」移出本群，并拒绝其再次加入。此操作不可撤销。`,
  })
  if (!ok) return
  await act('/api/qq/group_member/kick',
    { group_id: current.value.peer_id, user_id: m.user_id },
    { okText: `已踢出 ${displayName(m)}` })
}
function openCard(m) { cardDialog.value = { open: true, m, text: m.card || '' } }
async function saveCard() {
  const d = cardDialog.value
  if (!d.m) return
  const j = await act('/api/qq/group_member/card',
    { group_id: current.value.peer_id, user_id: d.m.user_id, card: d.text.trim() },
    { okText: '群名片已更新' })
  if (j) { d.m.card = d.text.trim(); cardDialog.value.open = false }
}
async function toggleBlack(m) {
  const target = !m.blacklisted
  if (target) {
    const j = await act('/api/qq/group_member/blacklist',
      { user_id: m.user_id, blacklisted: true },
      { okText: `已拉黑 ${displayName(m)}（立即生效，下次收到消息即拒）` })
    if (j) { m.blacklisted = true; await syncBlacklist() }
  } else {
    const ok = await confirm.open({
      title: '移出黑名单', confirmText: '确认移出',
      message: `将把「${displayName(m)}（${m.user_id}）」移出黑名单，之后其消息恢复响应。`,
    })
    if (!ok) return
    const j = await act('/api/qq/group_member/blacklist',
      { user_id: m.user_id, blacklisted: false },
      { okText: '已移出黑名单' })
    if (j) { m.blacklisted = false; await syncBlacklist() }
  }
}
async function syncBlacklist() {
  try {
    const d = await api('/api/qq/groups')
    meta.value = {
      ...meta.value,
      blacklist: d.blacklist || [], watchlist: d.watchlist || [], owners: d.owners || [],
    }
  } catch (e) { /* 忽略：角标刷新失败不影响主流程 */ }
}
async function openBlackDialog() { await syncBlacklist(); blackDialog.value.open = true }
function blackRemove(uid) {
  toggleBlack({ user_id: uid, blacklisted: true, card: '', nickname: '' })
}

async function clearHistory() {
  const ok = await confirm.open({
    title: '清空对话记录', danger: true, confirmText: '确认清空',
    message: '将删除所有会话的消息记录、成员档案与群缓存（不影响 QQ 实际聊天）。此操作不可撤销。',
  })
  if (!ok) return
  try {
    const r = await fetch(BRIDGE + '/api/qq/clear_history', { method: 'POST' })
    const j = await r.json().catch(() => ({}))
    if (!j.ok) { await confirm.alertError({ title: '清空失败', message: j.error || ('HTTP ' + r.status) }); return }
    toast.success('已清空对话记录')
    for (const k of Object.keys(convCache)) delete convCache[k]
    messages.value = []
    unread.value = {}
    for (const k of Object.keys(seenCount)) delete seenCount[k]
    await refreshAll()
  } catch (e) {
    await confirm.alertError({ title: '网络错误', message: e.message })
  }
}

/* ================================================================ 右键菜单 */
function openCtx(ev, { title = '', items = [], member = null } = {}) {
  const W = 208
  const H = items.length * 34 + (title ? 34 : 0) + 16
  const x = Math.max(8, Math.min(ev.clientX || 0, window.innerWidth - W - 10))
  const y = Math.max(8, Math.min(ev.clientY || 0, window.innerHeight - H - 10))
  ctx.value = { open: true, x, y, title, items, member, sub: '' }
}
function closeCtx() { ctx.value = { ...ctx.value, open: false, sub: '' } }
function openCtxAt(el, opts) {
  const r = el.getBoundingClientRect()
  openCtx({ clientX: r.right - 8, clientY: r.bottom + 6 }, opts)
}
function runItem(it) {
  if (it.sub) { ctx.value = { ...ctx.value, sub: it.sub }; return }
  closeCtx()
  if (it.run) it.run()
}

function openMsgMenu(m, ev) {
  const items = []
  const t = textOf(m)
  if (t) items.push({ icon: 'copy', label: '复制文本', run: () => copyText(t) })
  items.push({ icon: 'quote', label: '引用回复', run: () => startQuote(m) })
  if (m.user_id) items.push({ icon: 'uid', label: '复制 QQ 号', run: () => copyText(String(m.user_id)) })
  if (m.user_id && !isSelf(m)) {
    const hit = members.value.find((x) => x.user_id === m.user_id)
    if (hit) items.push({ icon: 'chat', label: '发私聊', run: () => openPrivate(hit) })
  }
  items.push({ icon: 'recall', label: '撤回消息', danger: true, run: () => recallMsg(m) })
  openCtx(ev, { title: senderName(m), items })
}

function openMemberMenu(m, ev) {
  openCtx(ev, {
    title: displayName(m),
    member: m,
    items: [
      { icon: 'chat', label: '发私聊', run: () => openPrivate(m) },
      { icon: 'mute', label: '设置禁言', sub: 'ban' },
      { icon: 'card', label: '设置群名片', run: () => openCard(m) },
      { icon: 'kick', label: '踢出群聊', danger: true, run: () => kickMember(m) },
      { icon: 'black', label: m.blacklisted ? '移出黑名单' : '拉入黑名单', danger: !m.blacklisted, run: () => toggleBlack(m) },
    ],
  })
}

function openSideMenu(item, ev) {
  const items = []
  if (item.scene === 'group') {
    items.push({ icon: 'uid', label: '复制群号', run: () => copyText(String(item.peer_id)) })
    items.push({ icon: 'info', label: '打开群资料', run: () => { openSide(item); infoOpen.value = true } })
  } else {
    items.push({ icon: 'uid', label: '复制 QQ 号', run: () => copyText(String(item.peer_id)) })
    items.push({ icon: 'chat', label: '打开会话', run: () => openSide(item) })
  }
  openCtx(ev, { title: item.name, items })
}

function openMoreMenu(el) {
  openCtxAt(el, {
    title: '更多操作',
    items: [
      { icon: 'refresh', label: '刷新当前会话', run: refreshCurrent },
      { icon: 'filter', label: showTestGroups.value ? '隐藏测试群' : `显示测试群${hiddenTestCount.value ? '（' + hiddenTestCount.value + '）' : ''}`, run: () => { showTestGroups.value = !showTestGroups.value; onToggleShowTest() } },
      { icon: 'black', label: `黑名单管理（${(meta.value.blacklist || []).length}）`, run: openBlackDialog },
      { icon: 'trash', label: '清空所有记录', danger: true, run: clearHistory },
    ],
  })
}

/* ================================================================ 消息搜索 */
function toggleSearch() {
  searchOpen.value = !searchOpen.value
  if (searchOpen.value) nextTick(() => { if (searchInput.value) searchInput.value.focus() })
  else searchQ.value = ''
}
function jumpHit(step) {
  if (!hitList.value.length) return
  const n = hitList.value.length
  searchIdx.value = (searchIdx.value + step + n) % n
  nextTick(() => {
    const id = curHitId.value
    const el = msgBox.value && msgBox.value.querySelector(`[data-mid="${id}"]`)
    if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' })
  })
}

/* ================================================================ 键盘 */
function onDocKey(e) {
  // Esc：逐层关闭浮层
  if (e.key === 'Escape') {
    if (ctx.value.open) { closeCtx(); return }
    if (emojiOpen.value) { emojiOpen.value = false; return }
    if (atOpen.value) { atOpen.value = false; return }
    if (replyTo.value) { replyTo.value = null; return }
    if (searchOpen.value) { searchOpen.value = false; searchQ.value = ''; return }
  }
  // Ctrl+F：搜索消息
  if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === 'f') {
    e.preventDefault()
    if (!searchOpen.value) toggleSearch()
    else if (searchInput.value) searchInput.value.focus()
    return
  }
  // Alt + ↑/↓：切换会话
  if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
    const list = sideItems.value.filter((r) => !r.empty)
    if (!list.length) return
    e.preventDefault()
    const idx = list.findIndex((r) => r.scene === current.value.scene && r.peer_id === current.value.peer_id)
    const next = e.key === 'ArrowDown'
      ? list[Math.min(list.length - 1, idx + 1)]
      : list[Math.max(0, idx - 1)]
    if (next && next.key !== `${current.value.scene}_${current.value.peer_id}`) openSide(next)
  }
}
function onDocClick() {
  if (ctx.value.open) closeCtx()
  if (emojiOpen.value) emojiOpen.value = false
  if (atOpen.value) atOpen.value = false
}
function onResize() {
  const w = rootEl.value ? rootEl.value.clientWidth : window.innerWidth
  const next = w < 1240
  if (next !== compact.value) {
    compact.value = next
    if (next) infoOpen.value = false
    else if (!infoOpen.value) infoOpen.value = true
  }
}

/* ================================================================ 图标 */
const ICONS = {
  copy: 'M9.5 9.5h9V20h-9z M15 9.5V4.5H5v10.5h4.5',
  quote: 'M9 7.5 4.5 12 9 16.5 M4.5 12H13a6 6 0 0 1 6 6v1',
  recall: 'M4.5 10.5a7.5 7.5 0 1 1 2.2 5.3 M4.5 5.5v5h5',
  uid: 'M9.6 4 8 20 M16.4 4 14.8 20 M4.4 9.2h15.2 M3.6 15h15.2',
  mute: 'M4 9.5h3L11 6v12l-4-3.5H4z M15.5 9.5 20.5 14.5 M20.5 9.5 15.5 14.5',
  kick: 'M10 5H5v14h5 M14.5 8.5 18.5 12l-4 3.5 M9.5 12h9',
  card: 'M4 6.5h16v11H4z M4 10.5h16 M8 14.5h4',
  chat: 'M4 5.5h16v10H9.5L5 19v-3.5H4z',
  black: 'M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15z M6.2 17.8 17.8 6.2',
  refresh: 'M4 11a8 8 0 0 1 13.7-5.6L20 8 M20 4v4h-4 M20 13a8 8 0 0 1-13.7 5.6L4 16 M4 20v-4h4',
  search: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z M15.4 15.4 20.5 20.5',
  at: 'M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z M15.5 8.5v3.7a2.3 2.3 0 0 0 4.6 0V12a8.1 8.1 0 1 0-3.6 6.8',
  info: 'M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15z M12 11v5 M12 8.2h.01',
  trash: 'M5 7.5h14 M9.5 7.5V4.5h5v3 M7 7.5 8 20h8l1-12.5',
  emoji: 'M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15z M8.8 13.8a4 4 0 0 0 6.4 0 M9.3 9.8h.01 M14.7 9.8h.01',
  send: 'M4 12 20.5 4 14 20l-3-6.5z',
  x: 'M6 6l12 12 M18 6 6 18',
  down: 'M12 5v13 M6 12l6 6 6-6',
  filter: 'M4 6.5h16 M7 12h10 M10 17.5h4',
  dots: 'M6 12h.01 M12 12h.01 M18 12h.01',
  chevron: 'M9.5 7 14.5 12l-5 5',
}

/* ================================================================ 生命周期 */
onMounted(async () => {
  loading.value = true
  await loadStatus()
  await loadConversations()
  await loadGroups()
  const first = sideItems.value.find((r) => !r.empty) || sideItems.value[0]
  if (first) await openSide(first)
  loading.value = false
  onResize()
  if (typeof ResizeObserver !== 'undefined') {
    ro = new ResizeObserver(onResize)
    if (rootEl.value) ro.observe(rootEl.value)
  }
  timer = setInterval(async () => {
    if (!autoRefresh.value) return
    pollTick += 1
    await loadStatus()
    await loadConversations({ silent: true })
    await loadGroups({ silent: true })
    if (current.value.peer_id) {
      // 每 8 拍（约 64s）回源一次：WS 只在机器人活着时给消息，回源能补上缺口
      if (pollTick % 8 === 0) await syncHistory()
      await loadLatest()
    }
  }, 8000)
  document.addEventListener('click', onDocClick)
  document.addEventListener('keydown', onDocKey)
  window.addEventListener('resize', onResize)
})

onUnmounted(() => {
  if (timer) clearInterval(timer)
  timer = null
  if (ro) { ro.disconnect(); ro = null }
  document.removeEventListener('click', onDocClick)
  document.removeEventListener('keydown', onDocKey)
  window.removeEventListener('resize', onResize)
})
</script>

<template>
  <div ref="rootEl" class="qqc" :class="{ compact }">
    <div v-if="errMsg" class="qqc-err" @click="errMsg = ''">
      <span>⚠️ {{ errMsg }}</span>
      <span class="x">✕</span>
    </div>

    <!-- ============================ 左：会话列表 ============================ -->
    <aside class="side">
      <div class="side-head">
        <div class="side-search">
          <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.search" /></svg>
          <input v-model="sideQ" placeholder="搜索群 / 好友 / QQ号" spellcheck="false" />
          <button v-if="sideQ" class="clr" title="清空" @click="sideQ = ''">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.x" /></svg>
          </button>
        </div>
        <div class="side-tabs">
          <button :class="{ on: sideTab === 'all' }" @click="sideTab = 'all'">全部</button>
          <button :class="{ on: sideTab === 'group' }" @click="sideTab = 'group'">
            群聊 <em v-if="visibleGroups.length">{{ visibleGroups.length }}</em>
          </button>
          <button :class="{ on: sideTab === 'private' }" @click="sideTab = 'private'">
            私聊 <em v-if="sideCount.private">{{ sideCount.private }}</em>
          </button>
        </div>
      </div>

      <div class="side-list">
        <div v-if="!sideItems.length" class="side-empty">
          <div class="empty-ico">💬</div>
          <p v-if="sideQ">没有匹配的会话</p>
          <p v-else-if="sideTab === 'private'">还没有私聊记录</p>
          <p v-else>暂无会话<br /><span>机器人未加群，或还没有收到消息</span></p>
        </div>

        <div
          v-for="it in sideItems" :key="it.key" class="cv"
          :class="{ active: current.scene === it.scene && current.peer_id === it.peer_id, nomsg: it.empty }"
          @click="openSide(it)" @contextmenu.prevent="openSideMenu(it, $event)"
        >
          <div class="cv-ava" :style="{ background: avaColor(it.name) }">
            <img v-if="it.avatar && !badAva[it.avatar]" :src="it.avatar" alt="" @error="onAvaErr(it.avatar)" />
            <b v-else>{{ initialOf(it.name) }}</b>
            <i v-if="it.scene === 'group'" class="cv-tag">群</i>
          </div>
          <div class="cv-main">
            <div class="cv-line1">
              <span class="cv-name">{{ it.name }}</span>
              <span class="cv-time">{{ fmtListTime(it.ts) }}</span>
            </div>
            <div class="cv-line2">
              <span class="cv-last">{{ sideLast(it) }}</span>
              <span v-if="unread[it.key]" class="cv-badge">{{ unread[it.key] > 99 ? '99+' : unread[it.key] }}</span>
              <span v-else-if="it.scene === 'group' && it.monitored && !it.empty" class="cv-live" title="正在监听">●</span>
            </div>
          </div>
          <button class="cv-more" title="更多" @click.stop="openSideMenu(it, $event)">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.dots" /></svg>
          </button>
        </div>
      </div>

      <div class="side-foot">
        <span class="status" :class="{ on: online }">
          <i></i>{{ online ? '机器人在线' : '机器人离线' }}
        </span>
        <label class="sw" title="每 8 秒自动刷新会话与消息">
          <input v-model="autoRefresh" type="checkbox" /><span>自动刷新</span>
        </label>
        <label v-if="hiddenTestCount || showTestGroups" class="sw" title="群名含 e2e / test / 测试 的群">
          <input v-model="showTestGroups" type="checkbox" @change="onToggleShowTest" /><span>测试群</span>
        </label>
      </div>
    </aside>

    <!-- ============================ 中：会话主体 ============================ -->
    <section class="qc-main">
      <header class="main-head">
        <div class="head-l">
          <div class="head-title">
            <span class="head-name">{{ current.name || '未选择会话' }}</span>
            <span v-if="current.scene === 'group' && currentGroup?.monitored" class="live-chip">监听中</span>
            <span v-else-if="current.scene === 'group'" class="live-chip off">未监听</span>
          </div>
          <div class="head-sub">
            <template v-if="current.peer_id">
              <span>{{ current.scene === 'group' ? '群号 ' + current.peer_id : 'QQ ' + current.peer_id }}</span>
              <span v-if="current.scene === 'group'">· {{ currentGroup?.member_count || members.length || '?' }} 人</span>
              <span v-if="total">· {{ total }} 条记录</span>
              <span v-if="current.scene === 'group' && currentGroup?.all_mute" class="mute-chip">全员禁言中</span>
            </template>
            <span v-else>从左侧选择一个会话开始</span>
          </div>
        </div>
        <div class="head-r">
          <button class="ibtn" :class="{ on: searchOpen }" title="搜索消息（Ctrl+F）" @click="toggleSearch">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.search" /></svg>
          </button>
          <button v-if="current.scene === 'group'" class="ibtn" title="插入 @全体成员" @click="atAll">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.at" /></svg>
          </button>
          <button v-if="current.scene === 'group' && currentGroup" class="ibtn"
                  :class="{ on: currentGroup.all_mute }" :disabled="busy"
                  :title="currentGroup.all_mute ? '解除全员禁言' : '开启全员禁言'"
                  @click="toggleWholeBan(currentGroup)">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.mute" /></svg>
          </button>
          <button class="ibtn" :disabled="loading" title="刷新当前会话" @click="refreshCurrent">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.refresh" /></svg>
          </button>
          <button class="ibtn" :class="{ on: infoOpen }" title="会话信息"
                  @click="infoOpen = !infoOpen">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.info" /></svg>
          </button>
          <button class="ibtn" title="更多操作" @click.stop="openMoreMenu($event.currentTarget)">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.dots" /></svg>
          </button>
        </div>
      </header>

      <div v-if="searchOpen" class="main-search">
        <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.search" /></svg>
        <input ref="searchInput" v-model="searchQ" placeholder="在本会话中搜索…（Enter 下一个）"
               spellcheck="false" @keydown.enter.prevent="jumpHit(1)"
               @keydown.esc.prevent="toggleSearch" />
        <span class="hit-n">{{ searchQ ? (hitList.length ? searchIdx + 1 : 0) + ' / ' + hitList.length : '—' }}</span>
        <button class="sq" :disabled="!hitList.length" title="上一个" @click="jumpHit(-1)">↑</button>
        <button class="sq" :disabled="!hitList.length" title="下一个" @click="jumpHit(1)">↓</button>
        <button class="sq" title="关闭" @click="toggleSearch">
          <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.x" /></svg>
        </button>
      </div>

      <div class="msg-wrap">
      <div ref="msgBox" class="msg-box" @scroll.passive="onScroll">
        <div v-if="loadingOlder" class="tip">正在加载更早的消息…</div>
        <div v-else-if="!hasMore && messages.length" class="tip dim">—— 已经到最早一条 ——</div>

        <div v-if="!messages.length && !loading" class="msg-empty">
          <div class="me-ico">
            <svg viewBox="0 0 24 24"><path d="M4 5.5h16v10H9.5L5 19v-3.5H4z" /></svg>
          </div>
          <h4>{{ current.peer_id ? '还没有消息记录' : '开始一段对话' }}</h4>
          <p v-if="current.peer_id">
            机器人只记录 <b>@它</b> 的群消息与私聊；<br />
            也可以直接用下方输入框主动发一条。
          </p>
          <p v-else>从左侧选择群聊或好友，右侧会展开群资料与成员管理。</p>
        </div>

        <template v-for="(b, i) in dayBlocks" :key="'d' + i">
          <div class="day-sep"><span>{{ b.day }}</span></div>
          <template v-for="it in b.items" :key="'m' + it.m.id">
            <div v-if="it.showTime" class="time-sep"><span>{{ fmtTime(it.m.ts) }}</span></div>
            <div
              class="row" :class="{ out: it.self, cont: it.cont, hit: it.hit, cur: it.m.id === curHitId && searchQ }"
              :data-mid="it.m.id" @contextmenu.prevent="openMsgMenu(it.m, $event)"
            >
              <div v-if="!it.cont" class="r-ava" :style="{ background: avaColor(senderName(it.m)) }">
                <img v-if="(it.m.avatar || avatarOf(it.m.user_id)) && !badAva[it.m.avatar || avatarOf(it.m.user_id)]"
                     :src="it.m.avatar || avatarOf(it.m.user_id)" alt=""
                     @error="onAvaErr(it.m.avatar || avatarOf(it.m.user_id))" />
                <b v-else>{{ initialOf(senderName(it.m)) }}</b>
              </div>
              <div v-else class="r-ava-gap"></div>

              <div class="r-col">
                <div v-if="!it.cont" class="r-meta">
                  <span class="r-nick">{{ senderName(it.m) }}</span>
                  <span v-if="it.m.role === 'owner'" class="badge owner">群主</span>
                  <span v-else-if="it.m.role === 'admin'" class="badge admin">管理员</span>
                  <span v-if="blackCountOf(it.m.user_id)" class="badge black">黑名单</span>
                  <span v-if="mentionsMe(it.m)" class="badge at">@我</span>
                  <span class="r-time" :title="fmtFull(it.m.ts)">{{ fmtTime(it.m.ts) }}</span>
                </div>

                <div class="bubble" :class="{ me: it.self, media: shownImages(it.m).length || videoUrl(it.m) }">
                  <video v-if="videoUrl(it.m)" class="b-video" :src="videoUrl(it.m)" controls preload="metadata"></video>
                  <div v-if="shownImages(it.m).length" class="b-imgs" :class="'n' + Math.min(4, shownImages(it.m).length)">
                    <img v-for="(u, n) in shownImages(it.m)" :key="n" :src="imgUrl(u)" alt=""
                         loading="lazy" @error="onImgError" @load="onBubbleImgLoad"
                         @click="previewImage(imgUrl(u))" />
                  </div>
                  <div v-if="it.m.text" class="b-text">{{ renderText(it.m) }}</div>
                  <div v-if="!it.m.text && !shownImages(it.m).length && !videoUrl(it.m)" class="b-text dim">
                    [{{ it.m.kind === 'image' ? '图片已失效' : it.m.kind === 'video' ? '视频' : '消息' }}]
                  </div>
                </div>
              </div>

              <div class="r-acts">
                <button v-if="it.m.text" class="ract" title="复制" @click.stop="copyText(textOf(it.m))">
                  <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.copy" /></svg>
                </button>
                <button class="ract" title="引用回复" @click.stop="startQuote(it.m)">
                  <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.quote" /></svg>
                </button>
                <button class="ract" title="撤回" @click.stop="recallMsg(it.m)">
                  <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.recall" /></svg>
                </button>
              </div>
            </div>
          </template>
        </template>
      </div>

        <button v-if="!atBottom" class="float-down" :class="{ hot: hasNewMsg }"
                @click="scrollToBottom(); hasNewMsg = false">
          <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.down" /></svg>
          <span>{{ hasNewMsg ? '有新消息' : '回到底部' }}</span>
        </button>
      </div>

      <!-- ---------------------------- 输入区 ---------------------------- -->
      <!-- 结构对齐桌面 QQ：输入框在上，工具条 + 字数 + 发送在下（右下角一键发出） -->
      <div class="composer">
        <div v-if="replyTo" class="quote">
          <div class="q-body">
            <span class="q-name">回复 {{ senderName(replyTo) }}</span>
            <span class="q-text">{{ textOf(replyTo).slice(0, 90) || '[图片/媒体]' }}</span>
          </div>
          <button class="q-x" title="取消引用（Esc）" @click="replyTo = null">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.x" /></svg>
          </button>
        </div>

        <textarea
          ref="taRef" v-model="draft" class="comp-input" rows="1"
          :disabled="!current.peer_id"
          :placeholder="!current.peer_id ? '先选择一个会话' : (online ? '输入消息…' : '机器人离线，暂时无法发送')"
          @input="onComposerInput" @keydown="onComposerKey"
        ></textarea>

        <div class="comp-bar">
          <div class="tool-wrap">
            <button class="tbtn" :class="{ on: emojiOpen }" title="表情"
                    @click.stop="emojiOpen = !emojiOpen; atOpen = false">
              <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.emoji" /></svg>
            </button>
            <div v-if="emojiOpen" class="pop-emoji" @click.stop>
              <button v-for="e in EMOJIS" :key="e" class="em" @click="pickEmoji(e)">{{ e }}</button>
            </div>
          </div>

          <div v-if="current.scene === 'group'" class="tool-wrap">
            <button class="tbtn" :class="{ on: atOpen }" title="提及成员（输入 @ 也能唤起）"
                    @click.stop="atOpen = !atOpen; emojiOpen = false; atQ = ''">
              <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.at" /></svg>
            </button>
            <div v-if="atOpen" class="pop-at" @click.stop>
              <div class="at-hint">选择要 @ 的成员</div>
              <div class="at-list">
                <button v-for="m in atCandidates" :key="m.user_id" class="at-item" @click="pickAt(m)">
                  <span class="at-ava" :style="{ background: avaColor(displayName(m)) }">
                    <img v-if="m.avatar && !badAva[m.avatar]" :src="m.avatar" alt="" @error="onAvaErr(m.avatar)" />
                    <b v-else>{{ initialOf(displayName(m)) }}</b>
                  </span>
                  <span class="at-nm">{{ displayName(m) }}</span>
                  <span class="at-uid">{{ m.user_id }}</span>
                </button>
                <div v-if="!atCandidates.length" class="at-hint">没有匹配成员</div>
              </div>
            </div>
          </div>

          <span class="hint" title="Enter 发送 · Shift+Enter 换行 · ↑ 编辑上一条 · Ctrl+F 搜索">
            {{ online ? 'Enter 发送 · Shift+Enter 换行' : '离线 · 消息无法发出' }}
          </span>

          <span class="spacer"></span>
          <span class="count" :class="{ warn: draft.length > 1800 }">{{ draft.length }}/2000</span>
          <button class="send-btn" :disabled="!draft.trim() || sending || !online || !current.peer_id"
                  @click="sendMessage">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.send" /></svg>
            <span>{{ sending ? '发送中' : '发送' }}</span>
          </button>
        </div>
      </div>
    </section>

    <!-- ============================ 右：会话信息 ============================ -->
    <aside class="info" :class="{ off: !infoOpen }">
      <div class="info-inner">
        <template v-if="current.scene === 'group'">
          <div class="info-head">
            <div class="info-ava" :style="{ background: avaColor(currentGroup?.name || current.name) }">
              <img v-if="currentGroup?.avatar && !badAva[currentGroup.avatar]" :src="currentGroup.avatar" alt=""
                   @error="onAvaErr(currentGroup.avatar)" />
              <b v-else>{{ initialOf(currentGroup?.name || current.name) }}</b>
            </div>
            <div class="info-txt">
              <div class="info-name">{{ currentGroup?.name || current.name || '群 ' + current.peer_id }}</div>
              <div class="info-sub">{{ current.peer_id }} · {{ currentGroup?.member_count || members.length || '?' }} 人</div>
            </div>
          </div>

          <div class="info-quick">
            <button class="qbtn" :class="{ on: currentGroup?.all_mute }" :disabled="busy || !currentGroup"
                    @click="toggleWholeBan(currentGroup)">
              <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.mute" /></svg>
              {{ currentGroup?.all_mute ? '解除全员禁言' : '全员禁言' }}
            </button>
            <button class="qbtn" @click="openBlackDialog">
              <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.black" /></svg>
              黑名单 {{ (meta.blacklist || []).length }}
            </button>
          </div>

          <div class="info-block">
            <div class="info-title">群身份</div>
            <div v-if="ownerMember" class="mrow">
              <span class="m-ava" :style="{ background: avaColor(displayName(ownerMember)) }">
                <img v-if="ownerMember.avatar && !badAva[ownerMember.avatar]" :src="ownerMember.avatar" alt=""
                     @error="onAvaErr(ownerMember.avatar)" />
                <b v-else>{{ initialOf(displayName(ownerMember)) }}</b>
              </span>
              <span class="m-nm">{{ displayName(ownerMember) }}</span>
              <span class="badge owner">群主</span>
            </div>
            <div v-for="a in admins" :key="a.user_id" class="mrow">
              <span class="m-ava" :style="{ background: avaColor(displayName(a)) }">
                <img v-if="a.avatar && !badAva[a.avatar]" :src="a.avatar" alt="" @error="onAvaErr(a.avatar)" />
                <b v-else>{{ initialOf(displayName(a)) }}</b>
              </span>
              <span class="m-nm">{{ displayName(a) }}</span>
              <span class="badge admin">管理员</span>
            </div>
            <div v-if="!ownerMember && !admins.length" class="info-empty">未获取到群主 / 管理员</div>
          </div>

          <div class="info-block grow">
            <div class="info-title">
              群成员 <em>{{ members.length }}</em>
              <span v-if="memberMeta.from_cache" class="cache-chip">缓存</span>
              <button class="title-btn" title="刷新成员" @click="loadMembers(current.peer_id)">
                <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.refresh" /></svg>
              </button>
            </div>
            <div class="mtabs">
              <button :class="{ on: memberFilter === 'all' }" @click="memberFilter = 'all'">全部</button>
              <button :class="{ on: memberFilter === 'admin' }" @click="memberFilter = 'admin'">
                管理{{ admins.length ? ' ' + (admins.length + (ownerMember ? 1 : 0)) : '' }}
              </button>
              <button :class="{ on: memberFilter === 'black' }" @click="memberFilter = 'black'">
                黑名单{{ blackMembers.length ? ' ' + blackMembers.length : '' }}
              </button>
            </div>
            <div class="msearch">
              <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.search" /></svg>
              <input v-model="memberQuery" placeholder="搜昵称 / 群名片 / QQ号" spellcheck="false" />
            </div>
            <div class="mlist">
              <div v-for="m in filteredMembers" :key="m.user_id" class="mrow member"
                   @contextmenu.prevent="openMemberMenu(m, $event)" @dblclick="openPrivate(m)">
                <span class="m-ava" :style="{ background: avaColor(displayName(m)) }">
                  <img v-if="m.avatar && !badAva[m.avatar]" :src="m.avatar" alt="" @error="onAvaErr(m.avatar)" />
                  <b v-else>{{ initialOf(displayName(m)) }}</b>
                </span>
                <span class="m-nm">{{ displayName(m) }}</span>
                <span v-if="m.role === 'owner'" class="badge owner">群主</span>
                <span v-else-if="m.role === 'admin'" class="badge admin">管</span>
                <span v-if="m.blacklisted" class="badge black">黑</span>
                <span v-if="m.is_owner" class="badge master">主人</span>
                <div class="m-acts">
                  <button class="mact" title="禁言" @click.stop="openCtx($event, { title: displayName(m), member: m, items: [{ icon: 'mute', label: '设置禁言', sub: 'ban' }] })">
                    <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.mute" /></svg>
                  </button>
                  <button class="mact" title="私聊" @click.stop="openPrivate(m)">
                    <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.chat" /></svg>
                  </button>
                  <button class="mact" title="更多" @click.stop="openMemberMenu(m, $event)">
                    <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.dots" /></svg>
                  </button>
                </div>
              </div>
              <div v-if="!filteredMembers.length" class="info-empty">
                {{ members.length ? '没有匹配的成员' : (online ? '没有取到成员列表（机器人可能不在该群，或没有拉取权限）' : '成员列表为空（离线时只能看缓存）') }}
              </div>
            </div>
          </div>
        </template>

        <template v-else-if="current.peer_id">
          <div class="info-head">
            <div class="info-ava" :style="{ background: avaColor(current.name) }">
              <img v-if="avatarOf(current.peer_id) && !badAva[avatarOf(current.peer_id)]"
                   :src="avatarOf(current.peer_id)" alt="" @error="onAvaErr(avatarOf(current.peer_id))" />
              <b v-else>{{ initialOf(current.name) }}</b>
            </div>
            <div class="info-txt">
              <div class="info-name">{{ current.name }}</div>
              <div class="info-sub">QQ {{ current.peer_id }}</div>
            </div>
          </div>
          <div class="info-quick">
            <button class="qbtn" @click="copyText(String(current.peer_id))">
              <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.copy" /></svg>
              复制 QQ 号
            </button>
            <button class="qbtn" :disabled="busy" @click="toggleBlack({ user_id: current.peer_id, blacklisted: blackCountOf(current.peer_id), card: current.name, nickname: '' })">
              <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS.black" /></svg>
              {{ blackCountOf(current.peer_id) ? '移出黑名单' : '拉入黑名单' }}
            </button>
          </div>
          <div class="info-block grow">
            <div class="info-title">会话信息</div>
            <div class="kv"><span>会话类型</span><b>私聊</b></div>
            <div class="kv"><span>消息条数</span><b>{{ total || messages.length }}</b></div>
            <div class="kv"><span>机器人状态</span><b :class="online ? 'ok' : 'bad'">{{ online ? '在线' : '离线' }}</b></div>
          </div>
        </template>

        <div v-else class="info-empty pad">没有选中的会话</div>
      </div>
    </aside>

    <!-- ============================ 右键菜单 ============================ -->
    <Teleport to="body">
      <div v-if="ctx.open" class="ctx" :style="{ left: ctx.x + 'px', top: ctx.y + 'px' }" @click.stop>
        <div v-if="ctx.title && !ctx.sub" class="ctx-title">{{ ctx.title }}</div>
        <template v-if="!ctx.sub">
          <button v-for="(it, i) in ctx.items" :key="i" class="ctx-item" :class="{ danger: it.danger }" @click="runItem(it)">
            <svg class="ico" viewBox="0 0 24 24"><path :d="ICONS[it.icon]" /></svg>
            <span>{{ it.label }}</span>
            <svg v-if="it.sub" class="ico chev" viewBox="0 0 24 24"><path :d="ICONS.chevron" /></svg>
          </button>
        </template>
        <template v-else>
          <button class="ctx-back" @click="ctx.sub = ''">‹ 返回</button>
          <button v-for="p in BAN_PRESETS" :key="p.label" class="ctx-item" @click="doBan(p.duration)">
            <span>{{ p.label }}</span>
          </button>
        </template>
      </div>
    </Teleport>

    <!-- ============================ 轻量弹窗 ============================ -->
    <div v-if="cardDialog.open" class="pop-mask" @click.self="cardDialog.open = false">
      <div class="pop">
        <div class="pop-t">设置群名片 · {{ cardDialog.m ? displayName(cardDialog.m) : '' }}</div>
        <input v-model="cardDialog.text" class="pop-input" placeholder="留空 = 清除群名片" @keyup.enter="saveCard" />
        <div class="pop-btns">
          <button class="mini" @click="cardDialog.open = false">取消</button>
          <button class="mini ok" :disabled="busy" @click="saveCard">保存</button>
        </div>
      </div>
    </div>

    <div v-if="blackDialog.open" class="pop-mask" @click.self="blackDialog.open = false">
      <div class="pop">
        <div class="pop-t">用户黑名单（{{ (meta.blacklist || []).length }}）· 改完立即生效</div>
        <div class="black-list">
          <div v-for="uid in meta.blacklist" :key="uid" class="black-item">
            <span class="uid">{{ uid }}</span>
            <span class="uid-sub">{{ nameOfUid(uid) }}</span>
            <button class="mini" :disabled="busy" @click="blackRemove(uid)">移出</button>
          </div>
          <div v-if="!meta.blacklist.length" class="info-empty">暂无黑名单用户</div>
        </div>
        <div class="pop-btns">
          <button class="mini" @click="blackDialog.open = false">关闭</button>
        </div>
      </div>
    </div>

    <div v-if="previewImg" class="lightbox" @click="previewImg = ''">
      <img :src="previewImg" alt="" @click.stop />
    </div>
  </div>
</template>

<style scoped>
/* ==========================================================================
   对话页 · 桌面 QQ 三段式
   左 296（会话列表）/ 中 flex（消息 + 输入）/ 右 268（会话信息，可折叠）
   ========================================================================== */
.qqc {
  position: relative;
  flex: 1; min-height: 0; height: 100%;
  display: flex;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  overflow: hidden;
  color: var(--txt);
  font-size: 13px;
}

.qqc-err {
  position: absolute; top: 10px; left: 50%; transform: translateX(-50%);
  z-index: 30; display: flex; align-items: center; gap: 10px;
  max-width: 70%;
  background: rgba(255, 77, 141, .14); border: 1px solid rgba(255, 77, 141, .45);
  color: #ff8fb0; font-size: 12px; padding: 7px 12px; border-radius: 10px;
  cursor: pointer; backdrop-filter: blur(6px);
}
.qqc-err .x { opacity: .7; }

/* 通用图标 */
.ico { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; flex: 0 0 auto; }

/* 细滚动条（QQ 桌面端同款观感） */
.side-list, .msg-box, .mlist, .at-list, .black-list { scrollbar-width: thin; scrollbar-color: rgba(138, 92, 255, .45) transparent; }
.side-list::-webkit-scrollbar, .msg-box::-webkit-scrollbar, .mlist::-webkit-scrollbar,
.at-list::-webkit-scrollbar, .black-list::-webkit-scrollbar { width: 8px; height: 8px; }
.side-list::-webkit-scrollbar-thumb, .msg-box::-webkit-scrollbar-thumb,
.mlist::-webkit-scrollbar-thumb, .at-list::-webkit-scrollbar-thumb,
.black-list::-webkit-scrollbar-thumb { background: rgba(138, 92, 255, .32); border-radius: 4px; border: 2px solid transparent; background-clip: content-box; }
.side-list::-webkit-scrollbar-thumb:hover, .msg-box::-webkit-scrollbar-thumb:hover { background: rgba(138, 92, 255, .6); background-clip: content-box; }

/* ============================================================ 左：会话列表 */
.side {
  width: 296px; flex: 0 0 296px; min-width: 0;
  display: flex; flex-direction: column;
  background: var(--panel);
  border-right: 1px solid var(--line);
}
.compact .side { width: 252px; flex-basis: 252px; }

.side-head { padding: 12px 12px 8px; display: flex; flex-direction: column; gap: 8px; }
.side-search {
  display: flex; align-items: center; gap: 7px;
  background: var(--card-2); border: 1px solid var(--line);
  border-radius: 9px; padding: 0 9px; height: 32px; transition: .15s;
}
.side-search:focus-within { border-color: var(--pur); box-shadow: 0 0 0 3px rgba(138, 92, 255, .12); }
.side-search .ico { color: var(--sub); width: 14px; height: 14px; }
.side-search input { flex: 1; min-width: 0; border: none; outline: none; background: none; color: var(--txt); font-size: 12.5px; }
.side-search input::placeholder { color: var(--sub); }
.side-search .clr { border: none; background: none; color: var(--sub); cursor: pointer; display: flex; padding: 2px; }
.side-search .clr:hover { color: var(--txt); }

.side-tabs { display: flex; gap: 4px; }
.side-tabs button {
  flex: 1; border: 1px solid transparent; background: transparent; color: var(--sub);
  font-size: 12px; padding: 5px 0; border-radius: 8px; cursor: pointer; transition: .15s;
  display: flex; align-items: center; justify-content: center; gap: 4px;
}
.side-tabs button:hover { color: var(--txt); background: var(--card-2); }
.side-tabs button.on { color: var(--txt); background: var(--card-2); border-color: var(--line); font-weight: 600; }
.side-tabs em { font-style: normal; font-size: 10.5px; color: var(--sub); }

.side-list { flex: 1; min-height: 0; overflow: auto; padding: 2px 8px 8px; }

.cv {
  position: relative;
  display: flex; align-items: center; gap: 10px;
  padding: 9px 8px; border-radius: 10px; cursor: pointer;
  transition: background .14s;
}
.cv:hover { background: var(--card-2); }
.cv.active { background: rgba(138, 92, 255, .16); }
.cv.active::before {
  content: ''; position: absolute; left: 0; top: 12px; bottom: 12px; width: 3px;
  border-radius: 0 3px 3px 0; background: var(--pur);
}
/* 类名用 cv-nomsg 前缀：全局 style.css 里 `.empty{text-align:center}` 会把整行文字居中 */
.cv.nomsg .cv-last { color: var(--sub); opacity: .75; }

.cv-ava {
  position: relative; width: 40px; height: 40px; flex: 0 0 40px;
  border-radius: 11px; overflow: visible;
  display: flex; align-items: center; justify-content: center;
  color: #fff; font-size: 15px; font-weight: 700;
}
.cv-ava img { width: 40px; height: 40px; border-radius: 11px; object-fit: cover; display: block; }
.cv-ava b { line-height: 1; }
.cv-tag {
  position: absolute; right: -3px; bottom: -3px;
  font-style: normal; font-size: 9px; line-height: 1;
  padding: 2px 3px; border-radius: 4px;
  background: var(--card); color: var(--sub); border: 1px solid var(--line);
}

.cv-main { flex: 1; min-width: 0; }
.cv-line1 { display: flex; align-items: baseline; gap: 8px; }
.cv-name { flex: 1; min-width: 0; font-size: 13px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cv-time { flex: 0 0 auto; font-size: 10.5px; color: var(--sub); }
.cv-line2 { display: flex; align-items: center; gap: 6px; margin-top: 3px; }
.cv-last { flex: 1; min-width: 0; font-size: 11.5px; color: var(--sub); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cv-badge {
  flex: 0 0 auto; min-width: 16px; height: 16px; padding: 0 5px;
  border-radius: 8px; background: var(--pink); color: #fff;
  font-size: 10px; line-height: 16px; text-align: center; font-weight: 700;
}
.cv-live { flex: 0 0 auto; font-size: 8px; color: var(--green); animation: qc-breathe 2.6s ease-in-out infinite; }
@keyframes qc-breathe { 0%, 100% { opacity: .35; } 50% { opacity: 1; } }

.cv-more {
  position: absolute; right: 6px; top: 50%; transform: translateY(-50%);
  width: 22px; height: 22px; display: flex; align-items: center; justify-content: center;
  border: none; border-radius: 6px; background: var(--card-2); color: var(--sub);
  cursor: pointer; opacity: 0; pointer-events: none; transition: .14s;
}
.cv:hover .cv-more { opacity: 1; pointer-events: auto; }
.cv-more:hover { color: var(--txt); background: rgba(138, 92, 255, .2); }

.side-empty { text-align: center; color: var(--sub); font-size: 12px; padding: 48px 12px; line-height: 1.7; }
.side-empty .empty-ico { font-size: 26px; opacity: .5; margin-bottom: 6px; }
.side-empty span { font-size: 11px; opacity: .75; }

.side-foot {
  flex: 0 0 auto; display: flex; align-items: center; gap: 10px;
  padding: 8px 12px; border-top: 1px solid var(--line); font-size: 11px; color: var(--sub);
}
.side-foot .status { display: flex; align-items: center; gap: 5px; }
.side-foot .status i { width: 6px; height: 6px; border-radius: 50%; background: #8b93a7; }
.side-foot .status.on i { background: var(--green); box-shadow: 0 0 0 3px rgba(61, 220, 132, .16); animation: qc-breathe 2.4s ease-in-out infinite; }
.side-foot .sw { margin-left: auto; display: flex; align-items: center; gap: 4px; cursor: pointer; white-space: nowrap; }
.side-foot .sw + .sw { margin-left: 8px; }
.side-foot input { accent-color: var(--pur); width: 12px; height: 12px; }

/* ============================================================ 中：会话主体 */
/* 类名带 qc- 前缀：全局 style.css 里 .main 是 App 外壳的规则，别撞上 */
.qc-main { flex: 1; min-width: 0; display: flex; flex-direction: column; background: var(--card); position: relative; }

.main-head {
  flex: 0 0 auto; height: 58px; padding: 0 12px 0 16px;
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  border-bottom: 1px solid var(--line);
}
.head-l { min-width: 0; }
.head-title { display: flex; align-items: center; gap: 8px; }
.head-name { font-size: 15px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.live-chip {
  flex: 0 0 auto; font-size: 10px; padding: 1px 6px; border-radius: 5px;
  color: var(--green); border: 1px solid rgba(61, 220, 132, .42); background: rgba(61, 220, 132, .1);
}
.live-chip.off { color: var(--warn); border-color: rgba(255, 176, 32, .42); background: rgba(255, 176, 32, .1); }
.head-sub { display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--sub); margin-top: 3px; }
.mute-chip { color: var(--warn); }

.head-r { display: flex; align-items: center; gap: 3px; flex: 0 0 auto; }
.ibtn .ico { width: 16px; height: 16px; }
.ibtn {
  width: 30px; height: 30px; display: flex; align-items: center; justify-content: center;
  border: 1px solid transparent; border-radius: 8px; background: transparent;
  color: var(--sub); cursor: pointer; transition: .14s;
}
.ibtn:hover:not(:disabled) { color: var(--txt); background: var(--card-2); border-color: var(--line); }
.ibtn.on { color: var(--pur); background: rgba(138, 92, 255, .14); border-color: rgba(138, 92, 255, .4); }
.ibtn:disabled { opacity: .4; cursor: not-allowed; }

.main-search {
  flex: 0 0 auto; display: flex; align-items: center; gap: 8px;
  padding: 8px 16px; border-bottom: 1px solid var(--line); background: var(--panel);
}
.main-search .ico { color: var(--sub); }
.main-search input {
  flex: 1; min-width: 0; background: transparent; border: none; outline: none;
  color: var(--txt); font-size: 12.5px;
}
.main-search input::placeholder { color: var(--sub); }
.hit-n { font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums; }
.sq {
  width: 24px; height: 24px; display: flex; align-items: center; justify-content: center;
  border: 1px solid var(--line); border-radius: 6px; background: var(--card-2);
  color: var(--sub); cursor: pointer; font-size: 12px;
}
.sq:hover:not(:disabled) { color: var(--txt); border-color: var(--pur); }
.sq:disabled { opacity: .35; cursor: not-allowed; }

/* 消息区容器：浮标按钮贴消息区右下角，不随输入区高度变化错位 */
.msg-wrap { position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column; }
.msg-box { flex: 1; min-height: 0; overflow: auto; padding: 14px 18px 10px; }

.tip { text-align: center; font-size: 11.5px; color: var(--sub); padding: 8px 0; }
.tip.dim { opacity: .55; }

.msg-empty { text-align: center; color: var(--sub); padding: 60px 20px; line-height: 1.8; }
.me-ico { width: 54px; height: 54px; margin: 0 auto 12px; border-radius: 16px;
  display: flex; align-items: center; justify-content: center;
  background: var(--card-2); border: 1px solid var(--line); color: var(--pur); }
.me-ico svg { width: 26px; height: 26px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linejoin: round; }
.msg-empty h4 { margin: 0 0 6px; font-size: 14px; color: var(--txt); font-weight: 600; }
.msg-empty p { margin: 0; font-size: 12px; }
.msg-empty b { color: var(--pur); font-weight: 600; }

.day-sep { text-align: center; margin: 14px 0 8px; }
.day-sep span {
  font-size: 10.5px; color: var(--sub); background: var(--card-2);
  border: 1px solid var(--line); padding: 2px 10px; border-radius: 999px;
}
.time-sep { text-align: center; margin: 10px 0 6px; }
.time-sep span { font-size: 10.5px; color: var(--sub); opacity: .7; }

/* ---- 消息行 ---- */
.row {
  position: relative; display: flex; align-items: flex-start; gap: 10px;
  padding: 2px 0; animation: qc-in .18s ease-out;
}
.row.cont { padding-top: 0; }
@keyframes qc-in { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }

.r-ava, .r-ava-gap { width: 34px; height: 34px; flex: 0 0 34px; border-radius: 9px; }
.r-ava {
  margin-top: 2px; overflow: hidden; display: flex; align-items: center; justify-content: center;
  color: #fff; font-size: 13px; font-weight: 700;
}
.r-ava img { width: 34px; height: 34px; object-fit: cover; display: block; }
.r-ava b { line-height: 1; }
.row.cont .r-ava-gap { height: 0; }

.r-col { min-width: 0; max-width: 66%; display: flex; flex-direction: column; align-items: flex-start; }
.row.out { flex-direction: row-reverse; }
.row.out .r-col { align-items: flex-end; }

.r-meta { display: flex; align-items: center; gap: 6px; margin-bottom: 4px; font-size: 11px; color: var(--sub); }
.r-nick { color: var(--sub); font-weight: 500; }
.row.out .r-nick { color: var(--pur); }
.r-time { font-size: 10px; opacity: .6; font-variant-numeric: tabular-nums; }

.badge { font-size: 9.5px; line-height: 1.5; padding: 0 5px; border-radius: 4px; border: 1px solid transparent; }
.badge.owner { color: var(--warn); border-color: rgba(255, 176, 32, .42); }
.badge.admin { color: var(--blue); border-color: rgba(77, 159, 255, .42); }
.badge.black { color: var(--pink); border-color: rgba(255, 77, 141, .42); }
.badge.master { color: var(--pur); border-color: rgba(138, 92, 255, .48); }
.badge.at { color: #fff; background: var(--pink); border-color: var(--pink); }

/* 气泡：桌面 QQ NT 风格，无小三角、圆角 + 极轻阴影 */
.bubble {
  position: relative; display: inline-block; max-width: 100%;
  padding: 8px 12px; border-radius: 12px;
  background: var(--card-2); border: 1px solid var(--line);
  font-size: 13.5px; line-height: 1.62; color: var(--txt);
  word-break: break-word; white-space: pre-wrap;
  box-shadow: 0 1px 2px rgba(0, 0, 0, .14);
  transition: box-shadow .15s, border-color .15s;
}
.bubble + .bubble { margin-top: 3px; }
.row:hover .bubble { border-color: rgba(138, 92, 255, .3); }
.bubble.me {
  background: linear-gradient(135deg, rgba(138, 92, 255, .3), rgba(106, 130, 216, .2));
  border-color: rgba(138, 92, 255, .42);
}
.bubble.media { padding: 6px; }
.b-text.dim { color: var(--sub); font-size: 12.5px; }

.b-imgs { display: grid; gap: 4px; }
.b-imgs.n1 { grid-template-columns: 1fr; }
.b-imgs.n2, .b-imgs.n3, .b-imgs.n4 { grid-template-columns: repeat(2, 1fr); }
.b-imgs img {
  display: block; width: 100%; max-width: 240px; height: auto; max-height: 240px;
  object-fit: cover; border-radius: 8px; cursor: zoom-in; background: var(--card);
}
/* 单图按原比例展示（竖图不再被裁掉下半截） */
.b-imgs.n1 img { width: auto; max-width: 320px; max-height: 340px; object-fit: contain; }
.b-video { display: block; max-width: 320px; max-height: 320px; border-radius: 8px; background: #000; }

/* 命中高亮 */
.row.hit .bubble { box-shadow: 0 0 0 1px rgba(255, 176, 32, .55); }
.row.hit.cur .bubble { box-shadow: 0 0 0 2px var(--warn), 0 0 14px rgba(255, 176, 32, .35); }

/* hover 动作条：出现在气泡外侧空白区 */
.r-acts {
  position: absolute; top: 0; right: 6px;
  display: flex; gap: 2px; padding: 2px;
  border-radius: 8px; background: var(--card);
  border: 1px solid var(--line); box-shadow: 0 4px 14px rgba(0, 0, 0, .3);
  opacity: 0; pointer-events: none; transition: .14s; z-index: 2;
}
.row.out .r-acts { right: auto; left: 6px; }
.row:hover .r-acts { opacity: 1; pointer-events: auto; }
.ract {
  width: 24px; height: 24px; display: flex; align-items: center; justify-content: center;
  border: none; border-radius: 6px; background: transparent; color: var(--sub); cursor: pointer;
}
.ract:hover { background: rgba(138, 92, 255, .2); color: var(--txt); }
.ract .ico { width: 14px; height: 14px; }

/* 回到底部 / 新消息浮标 */
.float-down {
  position: absolute; right: 18px; bottom: 12px; z-index: 6;
  display: flex; align-items: center; gap: 5px;
  border: 1px solid var(--line); background: var(--card-2); color: var(--sub);
  border-radius: 999px; padding: 6px 12px; font-size: 11.5px; cursor: pointer;
  box-shadow: 0 6px 18px rgba(0, 0, 0, .28); transition: .15s;
}
.float-down:hover { color: var(--txt); border-color: var(--pur); }
.float-down.hot { color: #fff; background: var(--pur); border-color: var(--pur); }
.float-down .ico { width: 13px; height: 13px; }

/* ============================================================ 输入区 */
.composer {
  flex: 0 0 auto; padding: 8px 14px 10px;
  border-top: 1px solid var(--line); background: var(--card);
  display: flex; flex-direction: column; gap: 6px;
}

.quote {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 10px; border-radius: 9px;
  background: rgba(138, 92, 255, .1); border: 1px solid rgba(138, 92, 255, .28);
  border-left: 3px solid var(--pur);
}
.q-body { flex: 1; min-width: 0; display: flex; align-items: baseline; gap: 8px; }
.q-name { flex: 0 0 auto; font-size: 11px; color: var(--pur); font-weight: 600; }
.q-text { min-width: 0; font-size: 11.5px; color: var(--sub); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.q-x { border: none; background: none; color: var(--sub); cursor: pointer; display: flex; padding: 2px; }
.q-x:hover { color: var(--txt); }

.comp-bar { display: flex; align-items: center; gap: 6px; }
.tool-wrap { position: relative; }
.tbtn {
  width: 30px; height: 30px; display: flex; align-items: center; justify-content: center;
  border: 1px solid transparent; border-radius: 7px; background: transparent;
  color: var(--sub); cursor: pointer; transition: .14s;
}
.tbtn:hover { color: var(--txt); background: var(--card-2); }
.tbtn .ico { width: 16px; height: 16px; }
.tbtn.on { color: var(--pur); background: rgba(138, 92, 255, .14); border-color: rgba(138, 92, 255, .36); }
.spacer { flex: 1; }
.count { font-size: 10.5px; color: var(--sub); font-variant-numeric: tabular-nums; margin-right: 6px; }
.count.warn { color: var(--pink); }
.send-btn {
  display: flex; align-items: center; gap: 5px;
  border: none; border-radius: 8px; padding: 6px 14px;
  background: var(--pur); color: #fff; font-size: 12.5px; font-weight: 600;
  cursor: pointer; transition: .15s;
}
.send-btn:hover:not(:disabled) { filter: brightness(1.12); transform: translateY(-1px); }
.send-btn:disabled { opacity: .42; cursor: not-allowed; transform: none; }
.send-btn .ico { width: 14px; height: 14px; }

.comp-input {
  width: 100%; min-height: 40px; max-height: 132px; resize: none;
  padding: 9px 12px; border-radius: 10px;
  background: var(--card-2); border: 1px solid var(--line);
  color: var(--txt); font-size: 13.5px; line-height: 1.6;
  font-family: inherit; outline: none; transition: .15s; overflow-y: auto;
}
.comp-input:focus { border-color: var(--pur); box-shadow: 0 0 0 3px rgba(138, 92, 255, .1); }
.comp-input::placeholder { color: var(--sub); }
.comp-input:disabled { opacity: .55; cursor: not-allowed; }

.comp-bar .hint { font-size: 10.5px; color: var(--sub); opacity: .8; margin-left: 4px; cursor: default; }

/* 表情 / @ 面板 */
.pop-emoji, .pop-at {
  position: absolute; bottom: 36px; left: 0; z-index: 20;
  background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  box-shadow: 0 12px 34px rgba(0, 0, 0, .42); padding: 8px;
}
.pop-emoji { width: 320px; display: grid; grid-template-columns: repeat(8, 1fr); gap: 2px; }
.pop-emoji .em {
  border: none; background: transparent; font-size: 18px; line-height: 1;
  padding: 4px 0; border-radius: 7px; cursor: pointer;
}
.pop-emoji .em:hover { background: var(--card-2); }

.pop-at { width: 268px; }
.at-hint { font-size: 11px; color: var(--sub); padding: 4px 6px 6px; }
.at-list { max-height: 220px; overflow: auto; display: flex; flex-direction: column; gap: 1px; }
.at-item {
  display: flex; align-items: center; gap: 8px; width: 100%;
  border: none; background: transparent; color: var(--txt);
  padding: 5px 6px; border-radius: 7px; cursor: pointer; text-align: left; font-size: 12.5px;
}
.at-item:hover { background: rgba(138, 92, 255, .16); }
.at-ava { width: 22px; height: 22px; flex: 0 0 22px; border-radius: 6px; overflow: hidden;
  display: flex; align-items: center; justify-content: center; color: #fff; font-size: 10px; font-weight: 700; }
.at-ava img { width: 22px; height: 22px; object-fit: cover; display: block; }
.at-nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.at-uid { font-size: 10px; color: var(--sub); font-variant-numeric: tabular-nums; }

/* ============================================================ 右：会话信息 */
.info {
  width: 268px; flex: 0 0 268px; overflow: hidden;
  border-left: 1px solid var(--line); background: var(--panel);
  transition: width .2s ease, flex-basis .2s ease;
}
.info.off { width: 0; flex-basis: 0; border-left-width: 0; }
.info-inner { width: 268px; height: 100%; padding: 12px 12px 14px; display: flex; flex-direction: column; gap: 10px; overflow: auto; }

.info-head { display: flex; gap: 10px; align-items: center; }
.info-ava {
  width: 44px; height: 44px; flex: 0 0 44px; border-radius: 12px; overflow: hidden;
  display: flex; align-items: center; justify-content: center; color: #fff; font-size: 16px; font-weight: 700;
}
.info-ava img { width: 44px; height: 44px; object-fit: cover; display: block; }
.info-txt { min-width: 0; }
.info-name { font-size: 13.5px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.info-sub { font-size: 11px; color: var(--sub); margin-top: 3px; }

.info-quick { display: flex; gap: 6px; }
.qbtn {
  flex: 1; display: flex; align-items: center; justify-content: center; gap: 4px;
  border: 1px solid var(--line); background: var(--card); color: var(--txt);
  border-radius: 8px; padding: 6px 4px; font-size: 11px; cursor: pointer; transition: .14s;
  white-space: nowrap;
}
.qbtn:hover:not(:disabled) { border-color: var(--pur); color: var(--pur); }
.qbtn.on { border-color: rgba(255, 176, 32, .5); color: var(--warn); background: rgba(255, 176, 32, .1); }
.qbtn:disabled { opacity: .45; cursor: not-allowed; }
.qbtn .ico { width: 13px; height: 13px; }

.info-block {
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 10px; display: flex; flex-direction: column; min-height: 0;
}
.info-block.grow { flex: 1; }
.info-title {
  display: flex; align-items: center; gap: 6px;
  font-size: 11.5px; color: var(--sub); margin-bottom: 8px;
}
.info-title em { font-style: normal; color: var(--txt); font-weight: 600; }
.cache-chip { font-size: 9.5px; color: var(--warn); border: 1px solid rgba(255, 176, 32, .42); border-radius: 4px; padding: 0 4px; }
.title-btn { margin-left: auto; border: none; background: none; color: var(--sub); cursor: pointer; display: flex; padding: 2px; }
.title-btn:hover { color: var(--pur); }
.title-btn .ico { width: 12px; height: 12px; }
.info-empty { font-size: 11px; color: var(--sub); padding: 6px 0; }
.info-empty.pad { padding: 20px 8px; }

.mrow { display: flex; align-items: center; gap: 7px; padding: 4px 0; font-size: 12px; position: relative; }
.m-ava { width: 22px; height: 22px; flex: 0 0 22px; border-radius: 6px; overflow: hidden;
  display: flex; align-items: center; justify-content: center; color: #fff; font-size: 10px; font-weight: 700; }
.m-ava img { width: 22px; height: 22px; object-fit: cover; display: block; }
.m-nm { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.mtabs { display: flex; gap: 4px; margin-bottom: 7px; }
.mtabs button {
  flex: 1; border: 1px solid var(--line); background: var(--card-2); color: var(--sub);
  border-radius: 7px; padding: 4px 0; font-size: 11px; cursor: pointer; transition: .14s;
}
.mtabs button.on { color: var(--txt); border-color: rgba(138, 92, 255, .5); background: rgba(138, 92, 255, .14); font-weight: 600; }

.msearch {
  display: flex; align-items: center; gap: 6px; margin-bottom: 7px;
  background: var(--card-2); border: 1px solid var(--line); border-radius: 8px; padding: 0 8px; height: 28px;
}
.msearch:focus-within { border-color: var(--pur); }
.msearch .ico { width: 12px; height: 12px; color: var(--sub); }
.msearch input { flex: 1; min-width: 0; border: none; outline: none; background: none; color: var(--txt); font-size: 11.5px; }

.mlist { flex: 1; min-height: 0; overflow: auto; }
.mrow.member { cursor: pointer; border-radius: 7px; padding-right: 4px; }
.mrow.member:hover { background: var(--card-2); }
.m-acts {
  position: absolute; right: 2px; top: 50%; transform: translateY(-50%);
  display: flex; gap: 2px; padding: 2px; border-radius: 7px;
  background: var(--card); border: 1px solid var(--line);
  opacity: 0; pointer-events: none; transition: .14s;
}
.mrow.member:hover .m-acts { opacity: 1; pointer-events: auto; }
.mact {
  width: 20px; height: 20px; display: flex; align-items: center; justify-content: center;
  border: none; border-radius: 5px; background: transparent; color: var(--sub); cursor: pointer;
}
.mact:hover { background: rgba(138, 92, 255, .2); color: var(--txt); }
.mact .ico { width: 12px; height: 12px; }

.kv { display: flex; align-items: center; justify-content: space-between; font-size: 11.5px; color: var(--sub); padding: 4px 0; }
.kv b { color: var(--txt); font-weight: 600; }
.kv b.ok { color: var(--green); }
.kv b.bad { color: var(--pink); }

/* ============================================================ 右键菜单 */
.ctx {
  position: fixed; z-index: 9500; min-width: 188px; padding: 5px;
  background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  box-shadow: 0 14px 40px rgba(0, 0, 0, .48);
  animation: qc-menu .12s ease-out;
}
@keyframes qc-menu { from { opacity: 0; transform: scale(.97); } to { opacity: 1; transform: none; } }
.ctx-title {
  font-size: 10.5px; color: var(--sub); padding: 5px 9px 6px;
  border-bottom: 1px solid var(--line); margin-bottom: 4px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.ctx-item {
  display: flex; align-items: center; gap: 8px; width: 100%;
  border: none; background: none; color: var(--txt);
  padding: 7px 9px; border-radius: 7px; font-size: 12.5px; cursor: pointer; text-align: left;
}
.ctx-item:hover { background: rgba(138, 92, 255, .2); }
.ctx-item.danger { color: #ff7aa2; }
.ctx-item.danger:hover { background: rgba(255, 77, 141, .16); }
.ctx-item .ico { width: 13px; height: 13px; opacity: .8; }
.ctx-item span { flex: 1; }
.ctx-item .chev { width: 12px; height: 12px; opacity: .5; }
.ctx-back {
  width: 100%; border: none; background: none; color: var(--sub);
  padding: 6px 9px; border-radius: 7px; font-size: 11.5px; cursor: pointer; text-align: left;
}
.ctx-back:hover { background: var(--card-2); color: var(--txt); }

/* ============================================================ 弹窗 / 灯箱 */
.pop-mask {
  position: fixed; inset: 0; z-index: 9200; display: flex;
  align-items: center; justify-content: center; background: rgba(0, 0, 0, .48);
}
.pop {
  width: 360px; max-width: 92vw; background: var(--card); color: var(--txt);
  border: 1px solid var(--line); border-radius: 12px; padding: 16px;
  box-shadow: 0 16px 46px rgba(0, 0, 0, .5);
}
.pop-t { font-size: 13px; font-weight: 700; margin-bottom: 10px; }
.pop-input {
  width: 100%; box-sizing: border-box; background: var(--card-2); color: var(--txt);
  border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px;
  font-size: 13px; outline: none; font-family: inherit;
}
.pop-input:focus { border-color: var(--pur); }
.pop-btns { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }
.mini {
  border: 1px solid var(--line); background: var(--card-2); color: var(--txt);
  border-radius: 8px; padding: 5px 13px; font-size: 12px; cursor: pointer;
}
.mini:hover { border-color: var(--pur); }
.mini.ok { background: var(--pur); color: #fff; border-color: var(--pur); }
.mini:disabled { opacity: .45; cursor: not-allowed; }

.black-list { max-height: 280px; overflow: auto; display: flex; flex-direction: column; gap: 6px; }
.black-item {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 10px; background: var(--card-2); border: 1px solid var(--line); border-radius: 8px;
}
.black-item .uid { font-size: 12px; font-variant-numeric: tabular-nums; }
.black-item .uid-sub { flex: 1; min-width: 0; font-size: 11px; color: var(--sub); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.lightbox {
  position: fixed; inset: 0; z-index: 9600; background: rgba(0, 0, 0, .86);
  display: flex; align-items: center; justify-content: center; cursor: zoom-out;
}
.lightbox img { max-width: 92vw; max-height: 92vh; border-radius: 8px; cursor: default; }

/* ============================================================ 窄屏收窄 */
@media (max-width: 1360px) {
  .side { width: 264px; flex-basis: 264px; }
  .info, .info-inner { width: 248px; }
  .info { flex-basis: 248px; }
  .info-inner { width: 248px; }
}
</style>
