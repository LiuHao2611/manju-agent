<script setup>
defineOptions({ name: 'PlanningPhase' })
import { ref, reactive, computed, onMounted, onBeforeUnmount, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useProject } from '../composables/useProject'
import { usePersistedState } from '../composables/usePersist'
import { toast } from '../store'
import { splitStory, createSegment, putShots, getLocalModels, getOllamaStatus, getStoryVersion, matchAssets } from '../api'
import { saveDraft, loadDraft, clearDraft as clearDraftByKey, draftAge, draftKey } from '../composables/useDraft'
import { pushHistory, genKey } from '../composables/useGenHistory'
import ProjectModelBar from './ProjectModelBar.vue'
import { pushGeneration } from '../composables/useDirectorOrb'
import { parseDocx } from '../parseDocx'
import { subscribeTask } from '../ws'
import ProjectBookShell from './ProjectBookShell.vue'
import HistoryPanel from './HistoryPanel.vue'

const route = useRoute()
const router = useRouter()
const pid = route.params.id
const { project: p, load } = useProject(pid, 'short')

const story = ref('')
const loading = ref(false)
const segments = ref([])
const selected = ref([])
const keyword = ref('')
const viewMode = ref('card') // 'card' | 'list'
const expanded = ref([])
const trimMap = ref({})
const lastSelectedIndex = ref(-1)
const splitLogs = ref([])
const splitElapsed = ref(0)
const logBody = ref(null)
const logCollapsed = ref(false)
let elapsedTimer = null

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true'

// ---- 策划页草稿自动保存（localStorage 兜底）----
// 策划页内容仅在 doImport 时落库（createSegment + putShots），导入前 story 文本仅存内存。
// 为避免误关页面丢失原始剧本：防抖写 localStorage + 挂载时提示恢复（双保险）。
// CLOSE-02：草稿写入失败显式提示，不静默。
const DRAFT_KEY = 'manju_planning_draft_' + pid
const draftAvailable = ref(false)
const pendingDraft = ref(null)
const draftSavedAt = ref(0)
let draftTimer = null
// 模型分场输出草稿（P2）：doSplit 成功后保存，下次进入可恢复
const splitDraft = ref(null)
const splitHist = ref(null)
// ---- 策划页「自动锁定保存」：切换页面/刷新后自动还原（解决结果被清空）----
// 核心 UI 状态按项目隔离持久化到 localStorage；doSplit / 注入胶囊 / 选场 / 搜索等任一变化
// 都会实时落盘，组件重新挂载时优先自动恢复，无需手动点「恢复分场」。
const planningPersist = usePersistedState('wn_planning_state_' + pid, {
  segments: [], selected: [], keyword: '', expanded: [], trimMap: {}, lastSplitVersion: 0,
})
function snapshotPlanning() {
  planningPersist.segments = JSON.parse(JSON.stringify(segments.value || []))
  planningPersist.selected = JSON.parse(JSON.stringify(selected.value || []))
  planningPersist.keyword = keyword.value || ''
  planningPersist.expanded = JSON.parse(JSON.stringify(expanded.value || []))
  planningPersist.trimMap = JSON.parse(JSON.stringify(trimMap.value || {}))
  planningPersist.lastSplitVersion = lastSplitVersion.value || 0
}
function restorePlanningState() {
  const p = planningPersist
  if (Array.isArray(p.segments) && p.segments.length) {
    segments.value = JSON.parse(JSON.stringify(p.segments))
    selected.value = (Array.isArray(p.selected) && p.selected.length)
      ? JSON.parse(JSON.stringify(p.selected))
      : segments.value.map((s) => s._id)
    keyword.value = p.keyword || ''
    expanded.value = Array.isArray(p.expanded) ? JSON.parse(JSON.stringify(p.expanded)) : []
    trimMap.value = (p.trimMap && typeof p.trimMap === 'object') ? JSON.parse(JSON.stringify(p.trimMap)) : {}
    lastSplitVersion.value = p.lastSplitVersion || 0
    return true
  }
  return false
}
function clearPlanningPersist() {
  planningPersist.segments = []
  planningPersist.selected = []
  planningPersist.keyword = ''
  planningPersist.expanded = []
  planningPersist.trimMap = {}
  planningPersist.lastSplitVersion = 0
}
// 任一核心状态变化即落盘（深度监听）—— 移到 lastSplitVersion 定义之后，避免 TDZ
// 历史生成面板：覆盖使用某次分场结果
function onUseSplitHist(record) {
  const segs = (record.payload?.segments || []).map((s, i) => ({
    ...s,
    _id: 'tmp_' + i,
    origIndex: i + 1,
    duration: s.duration || 10,
    shots: (s.shots || []).map((sh, j) => ({ ...sh, no: j + 1, duration: sh.duration || 4 })),
  }))
  segments.value = segs
  selected.value = segs.map((s) => s._id)
  keyword.value = ''
  expanded.value = []
  trimMap.value = {}
  toast(`已覆盖使用历史分场（${segs.length} 个场次）`)
}
function restoreSplitDraft() {
  const d = splitDraft.value
  if (!d || !d.data) return
  segments.value = (d.data.segments || []).map((s, i) => ({
    ...s,
    _id: 'tmp_' + i,
    origIndex: i + 1,
    duration: s.duration || 10,
    shots: (s.shots || []).map((sh, j) => ({ ...sh, no: j + 1, duration: sh.duration || 4 })),
  }))
  selected.value = segments.value.map((s) => s._id)
  keyword.value = ''
  expanded.value = []
  trimMap.value = {}
  splitDraft.value = null
  toast(`已恢复 ${draftAge(d.ts)} 的分场草稿（${segments.value.length} 个场次）`)
}
function discardSplitDraft() {
  if (splitDraft.value) clearDraftByKey(draftKey.split(pid))
  splitDraft.value = null
  clearPlanningPersist() // 同步清自动锁定状态，避免下次进入又自动恢复
}
function persistDraft() {
  if (USE_MOCK) return
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify({ story: story.value, ts: Date.now() }))
    draftSavedAt.value = Date.now()
  } catch (e) {
    toast('草稿保存失败：' + (e.message || '未知错误'))
  }
}
function scheduleDraft() {
  if (draftTimer) clearTimeout(draftTimer)
  draftTimer = setTimeout(persistDraft, 1200)
}
function clearDraft() {
  try { localStorage.removeItem(DRAFT_KEY) } catch { /* ignore */ }
}
function checkDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY)
    if (!raw) return
    const d = JSON.parse(raw)
    if (d && typeof d.story === 'string' && d.story.trim() && d.story !== story.value) {
      pendingDraft.value = d
      draftAvailable.value = true
    }
  } catch { /* ignore */ }
}
function restoreDraft() {
  if (pendingDraft.value) {
    story.value = pendingDraft.value.story
    draftSavedAt.value = Date.now()
    draftAvailable.value = false
    pendingDraft.value = null
    toast('已恢复上次未导入的草稿')
  }
}
function discardDraft() {
  clearDraft()
  draftAvailable.value = false
  pendingDraft.value = null
  toast('已丢弃草稿')
}
watch(story, () => { if (!USE_MOCK) scheduleDraft() }, { flush: 'post' })

// ---- AI 分场模型选择（本地 Ollama / 在线 OpenAI 兼容）----
// 使用全局统一在线模型配置（Settings.vue → modelSettings.planning）
const globalSettings = usePersistedState('wn_settings', {})
function getPlanningModelConfig() {
  const ms = globalSettings.modelSettings?.planning
  if (!ms) return { provider: 'local', model: '', apiBase: '', apiKey: '' }
  const online = ms.online || {}
  return {
    provider: online.provider || ms.provider || 'local',
    model: online.model || '',
    apiBase: online.baseUrl || '',
    apiKey: online.apiKey || '',
  }
}

const localModels = ref([])
const loadingModels = ref(false)

async function refreshLocalModels() {
  loadingModels.value = true
  try {
    localModels.value = await getLocalModels()
  } catch (e) {
    localModels.value = []
  } finally {
    loadingModels.value = false
  }
}

function buildSplitPayload() {
  const cfg = getPlanningModelConfig()
  // §5.2：项目剧本存在时发空 story，由后端读取项目内已扩写 detailed_story（_build_project_story_text 兜底）
  const payload = { story: p1Story.has ? '' : story.value.trim() }
  if (cfg.model) {
    payload.model_config = {
      provider: cfg.provider,
      model: cfg.model,
      apiBase: cfg.apiBase,
      apiKey: cfg.apiKey,
    }
  }
  // 增强②：把 P1 已锁定角色（身份卡）摘要作为 LLM 上下文，让拆分 AI 知道真实角色名，
  // 提升 characters/refs 抽取准确度。不破坏现有 {story, model_config} 契约；
  // 角色为空时不发送该字段，后端优雅降级（不影响已验证行为）。
  const cast = (p.value?.characters || [])
    .map((c) => ({ name: c.name, desc: (c.description || '').slice(0, 60) }))
    .filter((c) => c.name)
  if (cast.length) payload.cast_summary = cast
  return payload
}

// ===== §4.1 剧本引用锁死 + 版本提示（只读引用 P1 已保存剧本）=====
const p1Story = reactive({ version: 1, has: false, snippet: '' })
const lastSplitVersion = ref(0)
// 任一核心状态变化即落盘（深度监听）—— 必须在 lastSplitVersion 定义之后注册，
// 否则 setup 同步执行到此处访问 lastSplitVersion 会触发 TDZ ReferenceError，
// 导致整个 ProjectPlanning 组件 setup 失败、主区空白。
watch([segments, selected, keyword, expanded, trimMap, lastSplitVersion], snapshotPlanning, { deep: true })
const storyStale = computed(() => p1Story.has && lastSplitVersion.value > 0 && p1Story.version > lastSplitVersion.value)
async function loadP1Story() {
  try {
    const r = await getStoryVersion(pid)
    p1Story.version = r.story_version || 1
    p1Story.has = !!r.has_story
    p1Story.snippet = r.story_snippet || ''
  } catch (e) { /* P1 未保存剧本时不阻断策划页 */ }
}

// ===== §4.2 完整意图（camera/action/style/spatial/dialogue）渲染辅助 =====
function _parseJson(v) {
  if (!v) return null
  if (typeof v !== 'string') return v
  try { return JSON.parse(v) } catch { return null }
}
function shotIntent(sh) {
  if (!sh) return { action: '', camera: '', style: '', spatial: '', dialogue: '' }
  const cam = []
  if (sh.camera_movement && sh.camera_movement !== 'static') cam.push('运镜:' + sh.camera_movement)
  if (sh.shot_type) cam.push('景别:' + sh.shot_type)
  if (sh.camera_angle) cam.push('机位:' + sh.camera_angle)
  if (sh.focal_length) cam.push('焦段:' + sh.focal_length)
  const style = _parseJson(sh.style_json)
  const sty = []
  if (style) {
    if (style.lighting) sty.push('光:' + style.lighting)
    if (style.mood) sty.push('调:' + style.mood)
  }
  const spatial = _parseJson(sh.spatial_json)
  const spa = []
  if (spatial) {
    if (spatial.composition) spa.push('构:' + spatial.composition)
    if (spatial.subjects && spatial.subjects.length) spa.push('主:' + spatial.subjects.join('/'))
  }
  return {
    action: sh.action_text || '',
    camera: cam.join(' · '),
    style: sty.join(' · '),
    spatial: spa.join(' · '),
    dialogue: sh.dialogue || '',
  }
}

// ===== §4.4 资产胶囊替换（四层匹配 → 写回 @[名] 胶囊）=====
const matching = ref(false)
// 匹配成功后立即持久化（重写同一份分场草稿 + 追加历史），下次打开可查阅匹配结果、避免重复拆分
function persistMatchResult() {
  const payload = { segments: segments.value, meta: { matched: true, used_story_version: p1Story.version } }
  const saved = saveDraft(draftKey.split(pid), payload)
  if (saved) logStep('🗂 匹配结果已自动保存（下次进入本页可恢复）')
  const h = pushHistory(genKey.split(pid), {
    kind: 'text',
    title: '资产胶囊匹配',
    preview: (segments.value.length || 0) + ' 个场次 · 已写入资产胶囊',
    payload: { segments: segments.value, meta: { matched: true } },
  })
  if (h && splitHist.value) splitHist.value.refresh()
}
async function matchAndReplaceCapsules() {
  if (!segments.value.length) { toast('请先拆解分场'); return }
  const shots = []
  for (const s of segments.value) {
    for (const sh of (s.shots || [])) {
      // 匹配对象应是「画面描述 description」而非短标签 caption（"镜头N"），否则胶囊永远不会注入提示词
      const text = (sh.rawText || sh.description || '').trim()
      // 匹配成功后 shot.refs 会变成资产对象数组；重新匹配时需把它们归一到实体名字符串，
      // 否则后端 match_entity 会把 dict 当实体名处理而报错（重复匹配/恢复草稿后再匹配路径）
      const refs = (sh.refs || [])
        .map((r) => (typeof r === 'string' ? r : (r && (r.name || r.asset_name || r.entity)) || ''))
        .filter(Boolean)
      if (text) shots.push({ shot_id: s._id + '#' + (sh.no ?? ''), text, refs, scene: s.title || '' })
    }
  }
  if (!shots.length) { toast('没有可匹配的分镜文本'); return }
  matching.value = true
  try {
    const res = await matchAssets(pid, { shots })
    const byId = {}
    for (const r of (res.shots || [])) byId[r.shot_id] = r
    for (const s of segments.value) {
      for (const sh of (s.shots || [])) {
        const key = s._id + '#' + (sh.no ?? '')
        const r = byId[key]
        if (!r) continue
        // 保留初版原文，供左右对比（仅首次匹配时快照，重复匹配不覆盖原始稿）
        if (sh.rawText == null) sh.rawText = sh.description || ''
        // 胶囊文本回写到 description（P3 分镜提示词即此字段），导入后即显示「文字+@[资产名] 胶囊」
        sh.description = r.replaced || sh.description
        // 命中实体重建为 shot.refs 资产对象（含 asset_id/name/asset_type），驱动 P3 引用注入
        const seen = new Set()
        sh.refs = (r.matches || [])
          .filter((m) => m.action === 'bind' && m.asset_id)
          .filter((m) => { if (seen.has(m.asset_id)) return false; seen.add(m.asset_id); return true })
          .map((m) => ({ asset_id: m.asset_id, name: m.asset_name || m.entity, asset_type: m.asset_type || 'role' }))
      }
    }
    const sum = res.summary || {}
    toast('已匹配 ' + (sum.bound || 0) + ' 个实体' +
      ((sum.unmatched || 0) ? ('，' + sum.unmatched + ' 个未匹配（保留原文，建议补建或手动 @ 引用）') : '') +
      '，胶囊已写入分镜提示词（导入后即为文字+资产胶囊组合）')
    persistMatchResult()
  } catch (e) {
    toast('匹配失败：' + e.message)
  } finally {
    matching.value = false
  }
}

// 把 description 中的 @[资产名] 切分为文本/胶囊片段，供「左侧初版 / 右侧匹配后」对比视图渲染
function capsuleParts(text) {
  const parts = []
  const t = text || ''
  const re = /@\[([^\]]+)\]/g
  let last = 0
  let m
  while ((m = re.exec(t))) {
    if (m.index > last) parts.push({ type: 'text', text: t.slice(last, m.index) })
    parts.push({ type: 'chip', name: m[1] })
    last = m.index + m[0].length
  }
  if (last < t.length) parts.push({ type: 'text', text: t.slice(last) })
  return parts
}

onMounted(() => {
  load()
  refreshLocalModels()
  checkDraft()
  // §4.1 读取 P1 保存的剧本版本（只读引用）
  loadP1Story()
  // 自动锁定恢复：优先从持久化状态还原（切换页面/刷新不丢）
  if (restorePlanningState()) {
    splitDraft.value = null // 已自动恢复，关闭旧「恢复分场」横幅
    return
  }
  // 兜底：兼容旧草稿系统（自动锁定上线前的历史数据）
  const d = loadDraft(draftKey.split(pid))
  splitDraft.value = d && d.data && Array.isArray(d.data.segments) && d.data.segments.length ? d : null
  // 跨会话还原：上次拆解基于的剧本版本
  const used = d && d.data && d.data.meta && d.data.meta.used_story_version
  if (used) lastSplitVersion.value = used
})

const canSplit = computed(() => {
  // §5.2 跨阶段接线：项目内已扩写详细剧本为权威来源。
  // 项目剧本存在 → 必走项目剧本（buildSplitPayload 发空 story，后端读 detailed_story）；
  // 兼容既有「上传/粘贴文本」路径（无创性：不破坏已验证行为）。
  const localOk = (story.value || '').trim().length >= 20
  return p1Story.has || localOk
})
// §5.2：未做 P1 剧本扩写时给出引导提示（不静默，也不强制阻断既有上传/粘贴路径）
const splitHint = computed(() =>
  p1Story.has ? '' : '⚠ 建议先在 P1 完成剧本扩写（也可用上方上传/粘贴文本拆解）')
const selectedFiltered = computed(() => filteredSegments.value.filter((s) => selected.value.includes(s._id)))
const canImport = computed(() => selectedFiltered.value.length > 0)
// 已注入资产胶囊（含 asset_id 的 refs）的分镜数量，用于切换右列标题「拆解结果/匹配胶囊后」
const matchedShotCount = computed(() =>
  segments.value.reduce((a, s) => a + (s.shots || []).filter((sh) => (sh.refs || []).some((r) => r && r.asset_id)).length, 0)
)

const filteredSegments = computed(() => {
  if (!keyword.value.trim()) return segments.value
  const k = keyword.value.trim().toLowerCase()
  return segments.value.filter((s) => {
    const hay = [
      s.title,
      s.summary,
      s.scene_description,
      ...(s.characters || []),
    ].join(' ').toLowerCase()
    const shotsText = (s.shots || []).map((sh) => [sh.caption, sh.description].join(' ')).join(' ').toLowerCase()
    return hay.includes(k) || shotsText.includes(k)
  })
})

const logStep = async (msg) => {
  splitLogs.value.push({ time: new Date().toLocaleTimeString(), msg })
  await nextTick()
  if (logBody.value) logBody.value.scrollTop = logBody.value.scrollHeight
}
const clearProgress = () => {
  if (elapsedTimer) { clearInterval(elapsedTimer); elapsedTimer = null }
}

// 分场/推理可中断：用 AbortController 持有在途请求，停止按钮调用 abort()
// 提取可中断：持有在途请求，停止按钮调用 abort()
// gpuTimer 改模块级单例：避免用户多次点「开始」造成 setInterval 累积（曾经出现过 15 个并发的风暴）
let _gpuTimerSplit = null
function _clearGpuTimerSplit() { if (_gpuTimerSplit) { clearInterval(_gpuTimerSplit); _gpuTimerSplit = null } }
const splitController = ref(null)
const stopSplit = () => {
  if (splitController.value) splitController.value.abort()
}
const startProgress = () => {
  splitLogs.value = []
  splitElapsed.value = 0
  logCollapsed.value = false
  logStep('开始 AI 自动分场…')
  elapsedTimer = setInterval(() => splitElapsed.value++, 1000)
}
const toggleLog = () => { logCollapsed.value = !logCollapsed.value }
const clearLogs = () => {
  splitLogs.value = []
  splitElapsed.value = 0
}

const doSplit = async () => {
  if (!canSplit.value) { toast('故事文本太短，请至少输入 20 字'); return }
  // 防重入：上次分场还在跑就拒绝（防止用户多次点「开始」启动多个并发闭包 = 历史上 15 个 setInterval 风暴的根因）
  if (loading.value) {
    toast('分场进行中，请先点「⏹ 停止」后再启动')
    return
  }
  loading.value = true
  startProgress()
  splitController.value = new AbortController()
  pushGeneration('text', '分场拆解', 'running')
  _clearGpuTimerSplit() // 任何残留旧 timer 启动前先清，防爆
  // §4.2 实时进度：订阅后端真实 WS 进度（channel task:split-{pid}），替换前端假日志
  const unsubSplitWs = subscribeTask('split-' + pid, (event, data) => {
    if (event === 'step') {
      const name = data.step_name || ''
      const pct = data.progress != null ? Math.round(Number(data.progress) * 100) : null
      logStep('▶ ' + name + (pct != null ? '（' + pct + '%）' : '') + (data.model ? ' · 模型 ' + data.model : ''))
    } else if (event === 'log') {
      const msg = data.log || data.message || ''
      if (msg) logStep('· ' + msg)
    } else if (event === 'completed') {
      logStep('✅ 后端推理收尾完成')
    } else if (event === 'failed') {
      logStep('❌ 后端推理失败：' + (data.log || data.reason || data.error_message || ''))
    }
  })
  // 推理期间轮询 Ollama 运行分布，打印 GPU/CPU 占比，避免误以为在 CPU 跑
  let lastGpuLine = ''
  _gpuTimerSplit = setInterval(async () => {
    try {
      const st = await getOllamaStatus()
      const ms = (st.models || [])
      if (ms.length) {
        const line = '🖥️ Ollama 运行分布：' + ms.map((m) => `${m.name} → GPU ${m.gpu_pct}% / CPU ${m.cpu_pct}%（显存 ${m.size_vram_gb}/${m.size_gb}GB）`).join('；')
        if (line !== lastGpuLine) { lastGpuLine = line; logStep(line) }
      }
    } catch (e) { /* 轮询失败忽略 */ }
  }, 5000)
  const t0 = Date.now()
  try {
    const res = await splitStory(pid, buildSplitPayload(), { signal: splitController.value.signal })
    const duration = Date.now() - t0
    const source = res.source || 'regex'
    const meta = res.meta || {}
    const model = meta.model || 'qwen2.5:7b'
    if (source === 'llm') {
      const cfg = getPlanningModelConfig()
      const isOnline = (meta.provider || cfg.provider) !== 'local'
      logStep(`✅ ${isOnline ? '在线' : '本地'}模型完成分场，耗时 ${duration}ms，共 ${res.count || 0} 个场次`)
      logStep(`🤖 推理模型：${model}（模型耗时 ${meta.duration_ms ?? duration}ms）`)
      if (isOnline) logStep(`🌐 API：${cfg.apiBase}`)
      if (meta.raw_preview) {
        const prev = String(meta.raw_preview)
        logStep('📝 模型原始输出预览：' + (prev.length > 240 ? prev.slice(0, 240) + '…' : prev))
      }
    } else {
      logStep(`⚠️ 当前未调用本地模型，已回退正则分场。共 ${res.count || 0} 个场次。`)
      logStep('原因：' + (meta.error || 'Ollama 服务未运行，或目标模型未加载。'))
      logStep('解决：启动 Ollama 并执行 ollama pull <模型名> && ollama run <模型名>')
    }
    segments.value = (res.segments || []).map((s, i) => ({
      ...s,
      _id: 'tmp_' + i,
      origIndex: i + 1,
      duration: s.duration || 10,
      shots: (s.shots || []).map((sh, j) => ({ ...sh, no: j + 1, duration: sh.duration || 4 })),
    }))
    selected.value = segments.value.map((s) => s._id)
    keyword.value = ''
    expanded.value = []
    trimMap.value = {}
    // §4.1 记录本次拆解锁定的 P1 剧本版本
    lastSplitVersion.value = p1Story.version
    toast(`已拆分为 ${segments.value.length} 个场次`)
    // 模型分场成功后立即写草稿（防误关/导航丢失，可一键恢复）
    const saved = saveDraft(draftKey.split(pid), { segments: segments.value, meta: { model, source, used_story_version: p1Story.version } })
    if (saved) logStep('🗂 分场草稿已自动保存（下次进入本页可恢复）')
    // 记录到左侧历史生成面板
    const h = pushHistory(genKey.split(pid), {
      kind: 'text',
      title: '分场拆解 · ' + model,
      preview: (segments.value.length || 0) + ' 个场次 · ' +
        (segments.value.reduce((a, s) => a + (s.shots?.length || 0), 0)) + ' 个分镜',
      payload: { segments: segments.value, meta: { model, source } },
    })
    if (h && splitHist.value) splitHist.value.refresh()
    pushGeneration('text', '分场拆解', 'done')
  } catch (e) {
    if (e && e.name === 'AbortError') {
      logStep('⏹ 已手动停止分场（在途请求已中断）')
      pushGeneration('text', '分场拆解', 'failed', '已手动停止')
    } else {
      logStep('❌ 分场失败：' + (e.message || '未知错误'))
      toast('分场失败：' + (e.message || '未知错误'))
      pushGeneration('text', '分场拆解', 'failed', e.message)
    }
  } finally {
    _clearGpuTimerSplit() // 模块级单例：清理此轮推理的 timer 引用
    try { unsubSplitWs() } catch { /* noop */ }
    clearProgress()
    loading.value = false
  }
}

const toggleSelect = (id, event, index) => {
  if (event?.shiftKey && lastSelectedIndex.value >= 0) {
    const start = Math.min(lastSelectedIndex.value, index)
    const end = Math.max(lastSelectedIndex.value, index)
    const rangeIds = filteredSegments.value.slice(start, end + 1).map((s) => s._id)
    selected.value = [...new Set([...selected.value, ...rangeIds])]
  } else {
    const i = selected.value.indexOf(id)
    if (i >= 0) selected.value.splice(i, 1)
    else selected.value.push(id)
    lastSelectedIndex.value = index
  }
}

const selectAll = () => {
  selected.value = [...new Set([...selected.value, ...filteredSegments.value.map((s) => s._id)])]
}
const selectNone = () => {
  selected.value = selected.value.filter((id) => !filteredSegments.value.some((s) => s._id === id))
}
const invertSelect = () => {
  const ids = filteredSegments.value.map((s) => s._id)
  const others = selected.value.filter((id) => !ids.includes(id))
  const picked = ids.filter((id) => !selected.value.includes(id))
  selected.value = [...others, ...picked]
}
const clearKeyword = () => { keyword.value = '' }

const isExpanded = (id) => expanded.value.includes(id)
const toggleExpand = (id) => {
  const i = expanded.value.indexOf(id)
  if (i >= 0) expanded.value.splice(i, 1)
  else expanded.value.push(id)
}
const maxShots = (s) => trimMap.value[s._id] ?? (s.shots?.length || 0)
const setTrim = (id, v) => { trimMap.value[id] = v }
const visibleShots = (s) => (s.shots || []).slice(0, maxShots(s))

// 空间站位预规划蓝图（设计逻辑「空间站位预规划」）：在分镜卡片展示多人场景角色相对站位。
// 优先取导演流水线落库的 stage_blueprint（精准：含角色名/朝向/视线）；否则按角色引用数量
// 推导左/中/右布局（与后端 script_parser._layout_positions 同构），保证多人分镜必有站位提示。
function _parseBP(bp) {
  if (!bp) return null
  if (typeof bp === 'string') { try { return JSON.parse(bp) } catch { return null } }
  return bp
}
function _deriveLayout(n) {
  if (n === 2) return [{ position: 'left' }, { position: 'right' }]
  if (n === 3) return [{ position: 'left' }, { position: 'center' }, { position: 'right' }]
  const out = []
  for (let i = 0; i < n; i++) {
    if (i === 0) out.push({ position: 'far_left' })
    else if (i === n - 1) out.push({ position: 'far_right' })
    else out.push({ position: 'center_' + i })
  }
  return out
}
function stagePositions(sh) {
  const bp = _parseBP(sh && sh.stage_blueprint)
  if (bp && Array.isArray(bp.positions) && bp.positions.length) {
    return bp.positions.map((p) => ({ role: p.role, position: p.position, facing: p.facing }))
  }
  const refs = (sh && sh.refs) || []
  if (refs.length >= 2) {
    return _deriveLayout(refs.length).map((p, i) => ({ role: refs[i], position: p.position }))
  }
  return []
}
function posLabel(pos) {
  const m = { left: '左', right: '右', center: '中', far_left: '最左', far_right: '最右' }
  if (m[pos]) return m[pos]
  if (typeof pos === 'string' && pos.indexOf('center_') === 0) return '中'
  return pos || ''
}

// 防御性兜底：split-story 返回的分镜时长之和可能不等于片段时长（BR-003 会拦截导入），
// 导入前按片段时长重新均摊，保证 PUT /shots 不被 BR-003 拦截。
const redistributeDurations = (segDuration, shots) => {
  if (!shots || shots.length === 0) return shots
  const n = shots.length
  const base = Math.floor(segDuration / n)
  let rem = segDuration - base * n
  return shots.map((sh, i) => ({ ...sh, duration: base + (i < rem ? 1 : 0) }))
}

const doImport = async () => {
  if (!canImport.value) { toast('请至少选择一个场次'); return }
  const toImport = segments.value.filter((s) => selected.value.includes(s._id))
  try {
    for (const s of toImport) {
      const segDur = s.duration || 10
      const seg = await createSegment(pid, { title: s.title || '片段', duration: segDur, scene_description: s.scene_description || s.summary || '' })
      const shotsRaw = visibleShots(s)
      if (shotsRaw.length) {
        const shots = redistributeDurations(segDur, shotsRaw.map((sh) => ({
          // caption 来自 description 前 20 字（与 useProject.js applyActiveSegment 同构）
          caption: sh.caption || ((sh.description || '').split('\n')[0].slice(0, 20) || '分镜'),
          description: sh.description || sh.summary || '',
          // ★ 修复：键名 prompt→image_prompt，对齐后端 PUT /shots SQL (s.get('image_prompt'))
          // 此前写 prompt 字段后端不读，导致 P3 永远取不到 prompt。
          // 后端 splitStory 不返回 image_prompt（字段只在生成时填），用 description 兜底
          // 让 P3 至少能渲染出 caption 卡片
          image_prompt: sh.image_prompt || sh.description || '',
          duration: sh.duration || 4,
          shot_type: sh.shot_type || 'medium',
          camera_angle: sh.camera_angle || 'eye_level',
          camera_movement: sh.camera_movement || 'static',
          focal_length: sh.focal_length || '35mm',
          // ★ 修复：补全 P3 落库需要的 voiceover/dialogue/setting/negative_prompt/action
          // 后端 _normalize_llm_segments 实际返回：dialogue / action_text（不是 voiceover / action）
          // 同时兼容 action_desc / audio_desc 字段（ai_local 旧版返回）
          voiceover: sh.voiceover || '',
          dialogue: sh.dialogue || '',
          action: sh.action || sh.action_text || sh.action_desc || '',
          setting: sh.setting || '',
          negative_prompt: sh.negative_prompt || '',
          refs: sh.refs || [],
        })))
        await putShots(pid, seg.segment_id || seg.id, shots)
      }
    }
    clearDraft()
    toast(`已导入 ${toImport.length} 个片段，进入分镜编排`)
    router.push('/projects/' + pid + '/editor')
  } catch (e) {
    toast('导入失败：' + (e.message || '未知错误'))
  }
}

const goEditor = () => router.push('/projects/' + pid + '/editor')

// ---- 拖入 / 选择文件导入剧本 ----
const fileInput = ref(null)
const dragOver = ref(false)
const pickFile = () => fileInput.value?.click()
const onFileInput = (e) => {
  if (p1Story.has) return // §5.2：项目剧本存在时禁止重新选文件，P2 直接读项目 detailed_story
  const f = e.target.files && e.target.files[0]
  if (f) readScriptFile(f)
  e.target.value = '' // 允许重复选择同一文件
}
const onDropFile = (e) => {
  dragOver.value = false
  if (p1Story.has) return // §5.2：项目剧本存在时禁止重选文件
  const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]
  if (f) readScriptFile(f)
}
const readScriptFile = async (file) => {
  const name = (file.name || '').toLowerCase()
  try {
    // .docx 剧本：OOXML(ZIP) 结构，纯前端解压提取正文文本（不依赖后端/第三方库）
    if (name.endsWith('.docx')) {
      const buf = await file.arrayBuffer()
      const text = await parseDocx(buf)
      if (!text.trim()) throw new Error('未从 .docx 中解析出任何文本')
      story.value = text.trim()
      toast(`已导入剧本：${file.name}（${text.length} 字）`)
      return
    }
    const reader = new FileReader()
    reader.onload = () => {
      let text = String(reader.result || '')
      // .srt 剧本：剔除序号行与时间轴行，仅保留对话/动作文本
      if (name.endsWith('.srt')) {
        text = text.split(/\r?\n/)
          .filter((l) => !/^\d+$/.test(l.trim()) && !/-->/.test(l))
          .join('\n')
      }
      story.value = text.trim()
      toast(`已导入剧本：${file.name}（${text.length} 字）`)
    }
    reader.onerror = () => toast('文件读取失败，请重试')
    reader.readAsText(file, 'utf-8')
  } catch (e) {
    // CLOSE-02：解析/读取失败显式提示，不静默吞掉
    toast('剧本导入失败：' + (e.message || '未知错误'))
  }
}

// 快捷键：Ctrl+A 全选当前筛选、Esc 清空搜索
let keyHandler = null
onMounted(() => {
  keyHandler = (e) => {
    if (e.key === 'a' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault()
      selectAll()
    }
    if (e.key === 'Escape' && keyword.value) {
      clearKeyword()
    }
  }
  window.addEventListener('keydown', keyHandler)
})
onBeforeUnmount(() => {
  if (keyHandler) window.removeEventListener('keydown', keyHandler)
  clearProgress()
  snapshotPlanning() // 离开页面前主动锁定保存一次（防 watch 未 flush）
})
</script>

<template>
  <ProjectBookShell v-if="p" :step="2">
    <!-- 左侧：历史生成记录（页面级，固定在内容区左侧，默认折叠，点击展开可选择覆盖使用） -->
    <HistoryPanel
      ref="splitHist"
      :storage-key="genKey.split(pid)"
      title="分场历史"
      kind-filter="text"
      :floating="true"
      @use="onUseSplitHist"
    />

    <div v-if="draftAvailable" class="draft-banner">
      <span class="draft-tip">💡 检测到上次未导入的剧本草稿，是否恢复？</span>
      <div class="draft-actions">
        <el-button size="small" type="primary" @click="restoreDraft">恢复草稿</el-button>
        <el-button size="small" text @click="discardDraft">丢弃</el-button>
      </div>
    </div>

    <div v-if="splitDraft" class="draft-banner" style="border-color:#67c23a;background:rgba(103,194,58,.08)">
      <span class="draft-tip">🗂 检测到 {{ draftAge(splitDraft.ts) }} 的模型分场草稿（{{ (splitDraft.data.segments||[]).length }} 个场次）</span>
      <div class="draft-actions">
        <el-button size="small" type="success" @click="restoreSplitDraft">恢复分场</el-button>
        <el-button size="small" text @click="discardSplitDraft">丢弃</el-button>
      </div>
    </div>

    <div class="plan-head">
      <div class="ftitle">
        <div class="ti">{{ p.title }}</div>
        <div class="tsub">项目策划与分场拆解</div>
      </div>
      <div class="actions">
        <el-button size="small" @click="goEditor">跳过，直接编辑分镜</el-button>
        <el-button size="small" type="primary" :disabled="!canImport" @click="doImport">
          导入选中 {{ selectedFiltered.length }} 场
        </el-button>
      </div>
    </div>

    <ProjectModelBar stage="planning" style="margin:6px 16px 10px" />

    <!-- §4.1 剧本引用（锁死 + 版本提示）：只读引用 P1 已保存剧本 -->
    <div v-if="p1Story.has" class="story-ref" :class="{ stale: storyStale }">
      <span class="sr-label">📌 引用 P1 剧本</span>
      <span class="sr-ver">版本 v{{ p1Story.version }}</span>
      <span class="sr-lock">只读引用</span>
      <span v-if="storyStale" class="sr-warn">⚠️ 剧本已变更（v{{ lastSplitVersion }}→v{{ p1Story.version }}），已有分镜基于旧版，建议重新拆解</span>
      <span v-else class="sr-ok">与当前拆解版本一致</span>
    </div>
    <div v-else class="story-ref empty">
      <span class="sr-label">📌 引用 P1 剧本</span>
      <span class="sr-lock">尚未从 P1 保存剧本</span>
    </div>

    <div class="plan-body">
      <!-- 左列：引用 P1 剧本时展示「初版场次」供对比；否则展示原始故事输入（拖入/粘贴） -->
      <div v-if="p1Story.has" class="raw-col" :class="{ 'has-match': matchedShotCount > 0 }">
        <h3 class="p5-title">
          <span>📄 初版场次</span>
          <span class="col-tag-raw">原始稿 · 不含胶囊</span>
        </h3>
        <div v-if="!segments.length" class="empty-tip">点击右侧「AI 自动分场」后，初版场次将显示在这里</div>
        <div v-else class="raw-list">
          <div v-for="s in filteredSegments" :key="s._id" class="raw-card">
            <div class="raw-title">
              <span>场次 {{ s.origIndex }} · {{ s.title }}</span>
              <span class="muted">{{ (s.shots || []).length }} 分镜</span>
            </div>
            <div v-for="(sh, idx) in (s.shots || [])" :key="idx" class="raw-shot">
              <span class="raw-no">{{ idx + 1 }}</span>
              <span class="raw-text">{{ sh.rawText || sh.description || '' }}</span>
            </div>
          </div>
        </div>
      </div>
      <div
        v-else
        class="story-col"
        :class="{ 'drag-over': dragOver }"
        @dragover.prevent="dragOver = true"
        @dragenter.prevent="dragOver = true"
        @dragleave.prevent="dragOver = false"
        @drop.prevent="onDropFile"
      >
        <h3 class="p5-title">📖 原始故事</h3>
        <el-input
          v-model="story"
          type="textarea"
          :rows="16"
          placeholder="在这里粘贴完整故事文本，或从本地拖入剧本文件，AI 将自动识别角色、场景并拆分为场次…"
        />
        <div class="story-tools">
          <el-button size="small" text @click="pickFile">📎 选择剧本文件</el-button>
          <span class="muted">支持拖入&nbsp;.txt&nbsp;/&nbsp;.md&nbsp;/&nbsp;.srt&nbsp;/&nbsp;.docx</span>
        </div>
        <div class="story-foot">
          <span class="muted">已输入 {{ story.length }} 字<span v-if="draftSavedAt"> · 草稿已自动保存</span></span>
        </div>
        <input ref="fileInput" type="file" accept=".txt,.md,.srt,.text,.docx" hidden @change="onFileInput" />
        <div v-if="dragOver" class="drop-mask">松开鼠标，导入剧本文本</div>
      </div>

      <div class="result-col" :class="{ 'has-match': matchedShotCount > 0 }">
        <div class="result-head">
          <h3 class="p5-title">
            <span v-if="matchedShotCount > 0">🧩 注入资产胶囊后</span>
            <span v-else>🎬 拆解结果</span>
            <span class="col-tag-result">已注入 · @资产名胶囊</span>
            <el-tag v-if="matchedShotCount > 0" size="small" type="success" effect="plain" style="margin-left:6px">{{ matchedShotCount }} 镜已绑定</el-tag>
          </h3>
          <div class="result-actions">
            <button class="btn-premium" :disabled="!canSplit || loading" @click="doSplit">
              {{ loading ? '拆解中…' : '✨ AI 自动分场' }}
            </button>
            <el-button v-if="segments.length" :loading="matching" @click="matchAndReplaceCapsules">🧩 匹配资产胶囊</el-button>
            <span v-if="splitHint" class="split-hint">{{ splitHint }}</span>
          </div>
          <div v-if="segments.length" class="result-stats muted">
            共 {{ segments.length }} 场 · 已选 {{ selected.length }} 场
            <span v-if="keyword.trim()">· 筛选后 {{ filteredSegments.length }} 场</span>
          </div>
        </div>

        <div v-if="!segments.length" class="empty-tip">点击「AI 自动分场」后，场次列表将显示在这里</div>
        <div v-else class="result-stack">
          <div class="toolbar">
            <el-input
              v-model="keyword"
              size="small"
              placeholder="搜索场次、摘要、角色、分镜…"
              clearable
              style="width: 220px;"
            />
            <div class="batch-btns">
              <el-button size="small" text @click="selectAll">全选</el-button>
              <el-button size="small" text @click="selectNone">全不选</el-button>
              <el-button size="small" text @click="invertSelect">反选</el-button>
            </div>
            <div class="view-toggle">
              <el-button size="small" :type="viewMode === 'card' ? 'primary' : ''" text @click="viewMode = 'card'">卡片</el-button>
              <el-button size="small" :type="viewMode === 'list' ? 'primary' : ''" text @click="viewMode = 'list'">列表</el-button>
            </div>
          </div>

          <div class="seg-list" :class="{ list: viewMode === 'list' }">
            <div
              v-for="(s, index) in filteredSegments"
              :key="s._id"
              class="seg-card"
              :class="{ on: selected.includes(s._id), expanded: isExpanded(s._id) }"
            >
              <div class="seg-check" @click.stop>
                <el-checkbox
                  :model-value="selected.includes(s._id)"
                  @change="toggleSelect(s._id, null, index)"
                />
              </div>

              <div class="seg-main" @click="toggleSelect(s._id, $event, index)">
                <div class="seg-title-line">
                  <span class="seg-title">场次 {{ s.origIndex }} · {{ s.title }}</span>
                  <span class="seg-dur">{{ s.duration }}秒 · {{ visibleShots(s).length }}/{{ s.shots?.length || 0 }} 分镜</span>
                </div>
                <div class="seg-summary">{{ s.summary || s.scene_description || '暂无概要' }}</div>
                <div v-if="s.characters?.length" class="seg-chars">
                  <el-tag v-for="c in s.characters" :key="c" size="small" effect="plain">{{ c }}</el-tag>
                </div>
              </div>

              <div class="seg-actions" @click.stop>
                <el-button
                  size="small"
                  text
                  @click="toggleExpand(s._id)"
                >{{ isExpanded(s._id) ? '收起分镜' : '展开分镜' }}</el-button>
              </div>

              <div v-if="isExpanded(s._id)" class="seg-shots" @click.stop>
                <div class="trim-row">
                  <span class="muted">保留前</span>
                  <el-input-number
                    :model-value="maxShots(s)"
                    :min="1"
                    :max="s.shots?.length || 1"
                    size="small"
                    controls-position="right"
                    style="width: 90px;"
                    @change="(v) => setTrim(s._id, v)"
                  />
                  <span class="muted">个分镜</span>
                </div>
                <div class="shot-items">
                  <div v-for="(sh, idx) in visibleShots(s)" :key="idx" class="shot-item">
                    <span class="shot-no">{{ idx + 1 }}</span>
                    <span class="shot-caption">{{ sh.caption || '分镜' + (idx + 1) }}</span>
                    <span class="shot-type">{{ sh.shot_type || 'medium' }}</span>
                    <span class="shot-dur">{{ sh.duration }}秒</span>
                    <div v-if="sh.description" class="shot-desc">
                      <template v-for="(p, pi) in capsuleParts(sh.description)" :key="pi">
                        <span v-if="p.type === 'chip'" class="cmp-chip">@{{ p.name }}</span>
                        <span v-else>{{ p.text }}</span>
                      </template>
                    </div>
                    <div v-if="shotIntent(sh).action || shotIntent(sh).camera || shotIntent(sh).style || shotIntent(sh).spatial || shotIntent(sh).dialogue" class="shot-intent">
                      <span v-if="shotIntent(sh).action" class="si-row"><b>动作</b>{{ shotIntent(sh).action }}</span>
                      <span v-if="shotIntent(sh).camera" class="si-row"><b>运镜</b>{{ shotIntent(sh).camera }}</span>
                      <span v-if="shotIntent(sh).style" class="si-row"><b>风格</b>{{ shotIntent(sh).style }}</span>
                      <span v-if="shotIntent(sh).spatial" class="si-row"><b>空间</b>{{ shotIntent(sh).spatial }}</span>
                      <span v-if="shotIntent(sh).dialogue" class="si-row"><b>台词</b>{{ shotIntent(sh).dialogue }}</span>
                    </div>
                    <div v-if="stagePositions(sh).length" class="shot-stage" title="空间站位预规划（多人场景相对位置）">
                      <span v-for="(p, i) in stagePositions(sh)" :key="i" class="stage-chip" :class="'pos-' + p.position">
                        {{ p.role || ('角色' + (i + 1)) }}<i class="stage-pos">{{ posLabel(p.position) }}</i>
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div v-if="splitLogs.length" class="split-log" :class="{ collapsed: logCollapsed }">
      <div class="log-head" @click="toggleLog">
        <span>🧠 推理进度 <span v-if="logCollapsed" class="muted">（{{ splitLogs.length }} 条）</span></span>
        <div class="log-actions">
          <el-button size="small" text @click.stop="toggleLog">{{ logCollapsed ? '展开' : '最小化' }}</el-button>
          <el-button size="small" text @click.stop="clearLogs">清空</el-button>
          <el-button v-if="!logCollapsed && loading" size="small" type="danger" plain @click.stop="stopSplit">⏹ 停止</el-button>
          <span v-if="!logCollapsed && loading" class="muted">已运行 {{ splitElapsed }} 秒</span>
        </div>
      </div>
      <div v-show="!logCollapsed" ref="logBody" class="log-body">
        <div v-for="(log, i) in splitLogs" :key="i" class="log-line">
          <span class="log-time">[{{ log.time }}]</span>
          <span class="log-msg">{{ log.msg }}</span>
        </div>
      </div>
    </div>

    
  </ProjectBookShell>
  <div v-else class="planning"><div class="loading">加载中…</div></div>
</template>

<style scoped>
.planning { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--bg-2); }
.plan-head {
  flex: 0 0 auto;
  display: flex; align-items: center; gap: 14px;
  padding: 6px 18px; background: var(--bg-2); border-bottom: 1px solid var(--line);
}
.ftitle { display: flex; flex-direction: column; flex: 1; }
.ti { font-size: 16px; font-weight: 800; color: var(--txt); }
.tsub { font-size: 12px; color: var(--sub); }
.actions { display: flex; gap: 10px; }
.plan-body { flex: 1; display: grid; grid-template-columns: 1fr 1fr; min-height: 0; overflow: hidden; }
.story-col, .result-col, .raw-col { padding: 16px; overflow-y: auto; border-right: 1px solid var(--line); min-height: 0; }
.story-col { position: relative; }
.story-col.drag-over { border-color: var(--pur); background: rgba(138, 92, 255, 0.06); }
.result-col, .raw-col { border-right: 0; display: flex; flex-direction: column; }
.raw-col { border-right: 1px solid var(--line); }
/* ★ 修复：左右两栏对比强化
   - 左列始终灰底+虚线边+📄 标识"原始稿"
   - 右列始终蓝边+🧩 标识"已注入胶囊"（即使未匹配也要区分） */
.raw-col { background: rgba(120, 120, 140, 0.04); border-right: 1px dashed rgba(120, 120, 140, 0.3) !important; }
.raw-col .raw-card { background: rgba(120, 120, 140, 0.04); border-style: dashed; }
.result-col { background: rgba(64, 158, 255, 0.025); }
.result-col.has-match { background: rgba(64, 158, 255, 0.05); box-shadow: inset 0 0 0 1px rgba(64, 158, 255, 0.15); }
.result-col.has-match .seg-card { border-color: rgba(64, 158, 255, 0.4); }
/* 抽掉的箭头标：左列标题后缀"原始稿 / 不含胶囊"，右列标题后缀"已注入" */
.col-tag-raw { display: inline-block; font-size: 10px; padding: 1px 6px; margin-left: 6px; background: rgba(120,120,140,.18); color: var(--sub); border-radius: 8px; vertical-align: middle; font-weight: 600; }
.col-tag-result { display: inline-block; font-size: 10px; padding: 1px 6px; margin-left: 6px; background: rgba(64,158,255,.18); color: #409eff; border-radius: 8px; vertical-align: middle; font-weight: 600; }
.raw-list { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
.raw-card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 12px; }
.raw-title { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-weight: 700; color: var(--txt); font-size: 13px; margin-bottom: 4px; }
.raw-shot { display: flex; gap: 8px; padding: 6px 0; border-top: 1px dashed var(--line); font-size: 12px; line-height: 1.6; color: var(--txt); }
.raw-shot:first-of-type { border-top: 0; }
.raw-no { flex: 0 0 auto; width: 18px; height: 18px; display: flex; align-items: center; justify-content: center; border-radius: 50%; background: var(--pur); color: #fff; font-size: 11px; font-weight: 700; }
.raw-text { flex: 1; min-width: 0; white-space: pre-wrap; word-break: break-word; }
.shot-desc { flex-basis: 100%; font-size: 12px; color: var(--txt); line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
.cmp-chip { display: inline-flex; align-items: center; height: 18px; padding: 0 8px; margin: 0 3px; background: rgba(64, 158, 255, 0.08); border: 1px solid rgba(64, 158, 255, 0.35); border-radius: 10px; color: #409eff; font-size: 11px; font-weight: 600; vertical-align: middle; }
.story-tools { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
.drop-mask {
  position: absolute; inset: 0; z-index: 5;
  display: flex; align-items: center; justify-content: center;
  background: rgba(138, 92, 255, 0.12); color: var(--pur);
  font-size: 15px; font-weight: 700; border: 2px dashed var(--pur); border-radius: 12px;
  pointer-events: none;
}
h3 { font-size: 13px; color: var(--sub); text-transform: uppercase; letter-spacing: 1px; margin: 0; }
.result-head { display: flex; align-items: baseline; gap: 12px; margin-bottom: 12px; }
.result-stats { font-size: 12px; }
.story-foot { display: flex; justify-content: space-between; align-items: center; margin-top: 12px; }
.split-actions { display: flex; align-items: center; gap: 8px; }
.muted { color: var(--sub); font-size: 12px; }
.empty-tip { color: var(--sub); font-size: 13px; padding: 40px 0; text-align: center; border: 1px dashed var(--line); border-radius: 12px; }
.result-stack { flex: 1; display: flex; flex-direction: column; min-height: 0; }
.toolbar {
  flex: 0 0 auto;
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px;
  padding-bottom: 12px; margin-bottom: 12px;
  border-bottom: 1px solid var(--line);
}
.batch-btns { display: flex; gap: 4px; }
.view-toggle { margin-left: auto; display: flex; gap: 4px; }
.seg-list { display: flex; flex-direction: column; gap: 10px; overflow-y: auto; padding-right: 4px; }
.seg-list.list .seg-card { flex-wrap: wrap; align-items: flex-start; padding: 10px 12px; }
.seg-list.list .seg-main { flex: 1 1 0; display: flex; align-items: center; gap: 12px; min-width: 0; }
.seg-list.list .seg-title-line { flex: 0 0 180px; flex-direction: column; align-items: flex-start; gap: 2px; }
.seg-list.list .seg-summary { flex: 1; margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.seg-list.list .seg-chars { display: none; }
.seg-list.list .seg-actions { padding-top: 0; }
.seg-list.list .seg-shots { width: 100%; margin-top: 10px; }
.seg-card {
  display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-start;
  background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 12px;
  cursor: pointer; transition: .15s;
}
.seg-card:hover { border-color: var(--pur); }
.seg-card.on { border-color: var(--pur); background: rgba(138, 92, 255, 0.08); }
.seg-card.expanded { border-color: var(--pur); }
.seg-check { padding-top: 2px; flex: 0 0 auto; }
.seg-main { flex: 1 1 0; min-width: 0; }
.seg-title-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.seg-title { font-weight: 700; color: var(--txt); font-size: 14px; }
.seg-dur { font-size: 12px; color: var(--sub); background: var(--bg-2); padding: 2px 8px; border-radius: 20px; }
.seg-summary { font-size: 12px; color: var(--txt); line-height: 1.5; margin: 6px 0; }
.seg-chars { display: flex; gap: 6px; flex-wrap: wrap; }
.seg-actions { flex: 0 0 auto; display: flex; align-items: flex-start; }
.seg-shots {
  width: 100%; margin-top: 6px; padding-top: 10px;
  border-top: 1px dashed var(--line);
}
.trim-row { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.shot-items { display: flex; flex-direction: column; gap: 6px; }
.shot-item {
  display: flex; align-items: center; flex-wrap: wrap; gap: 10px;
  background: var(--bg-2); border-radius: 8px; padding: 8px 10px; font-size: 12px;
}
.shot-no { width: 20px; height: 20px; display: flex; align-items: center; justify-content: center; border-radius: 50%; background: var(--pur); color: #fff; font-size: 11px; font-weight: 700; }
.shot-caption { flex: 1; min-width: 0; color: var(--txt); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.shot-type { color: var(--sub); text-transform: lowercase; }
.shot-dur { color: var(--sub); background: var(--card); padding: 2px 8px; border-radius: 20px; }
.shot-stage { flex-basis: 100%; display: flex; flex-wrap: wrap; gap: 4px; margin-top: 2px; padding-top: 5px; border-top: 1px dashed var(--line); }
.stage-chip { font-size: 10px; background: var(--card-2); border: 1px solid var(--line); border-radius: 6px; padding: 1px 6px; color: var(--sub); display: inline-flex; align-items: center; gap: 3px; }
.stage-chip .stage-pos { color: var(--pur); font-style: normal; font-weight: 700; }
.loading { padding: 40px; text-align: center; color: var(--sub); }

.draft-banner {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  background: rgba(138, 92, 255, .12); border: 1px solid rgba(138, 92, 255, .4);
  color: var(--txt); border-radius: 10px; padding: 10px 14px; margin: 0 16px 14px; font-size: 13px;
}
.draft-tip { color: var(--pur); }
.draft-actions { display: flex; gap: 8px; flex: 0 0 auto; }

/* 推理进度日志面板（底部实时打印 AI 分场过程） */
.split-log {
  margin: 12px 16px 16px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--bg-2);
  overflow: hidden;
}
.log-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 12px;
  font-size: 13px; font-weight: 700; color: var(--txt);
  background: var(--card);
  border-bottom: 1px solid var(--line);
  cursor: pointer;
}
.split-log.collapsed .log-head { border-bottom: 0; }
.log-actions { display: flex; align-items: center; gap: 6px; }
.log-body {
  max-height: 220px; overflow-y: auto;
  padding: 8px 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px; line-height: 1.7;
}
.log-line { display: flex; gap: 8px; color: var(--txt); }
.log-time { color: var(--sub); flex: 0 0 auto; }
.log-msg { color: var(--txt); word-break: break-word; white-space: pre-wrap; }
/* h3 应用 .p5-title 是为了统一全站 P5 斜切+涂鸦；将字号封顶为节标题尺寸（避开顶部面包屑） */
h3.p5-title { font-size: 20px; line-height: 1.2; letter-spacing: var(--ls-display); }

/* ===== §4.1 剧本引用（锁死 + 版本提示）===== */
.story-ref { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 0 16px 14px; padding: 9px 14px; border-radius: 10px; background: var(--bg-2); border: 1px solid var(--line); font-size: 12.5px; }
.story-ref.empty { opacity: .8; }
.story-ref.stale { border-color: #ffb020; background: rgba(255,176,32,.1); }
.sr-label { font-weight: 700; color: var(--txt); }
.sr-ver { padding: 2px 8px; border-radius: 20px; background: rgba(138,92,255,.15); color: #b79bff; font-weight: 600; }
.sr-lock { font-size: 11px; color: var(--sub); border: 1px dashed var(--line); padding: 1px 7px; border-radius: 6px; }
.sr-ok { color: #4ade80; font-size: 11.5px; }
.sr-warn { color: #ffb020; font-size: 11.5px; font-weight: 600; }
.split-hint { color: #ff5a7a; font-size: 12px; font-weight: 600; margin-left: 8px; }

/* ===== §4.2 完整意图（camera/action/style/spatial）===== */
.shot-intent { flex-basis: 100%; display: flex; flex-wrap: wrap; gap: 5px 10px; margin-top: 4px; padding-top: 6px; border-top: 1px dashed var(--line); }
.si-row { font-size: 11px; color: var(--sub); background: var(--card); border: 1px solid var(--line); border-radius: 6px; padding: 2px 7px; }
.si-row b { color: var(--pur); font-weight: 700; margin-right: 3px; }

/* ===== §4.4 匹配胶囊按钮对齐 ===== */
.result-head { display: flex; align-items: center; gap: 12px; }
</style>
