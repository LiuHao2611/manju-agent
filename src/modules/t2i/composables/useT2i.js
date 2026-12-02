import { ref, reactive, computed, watch, onMounted, onBeforeUnmount, onActivated, onDeactivated } from 'vue'
import { ElMessage } from 'element-plus'
import { usePersistedState } from '../../../composables/usePersist.js'
import { useServiceStatus } from '../../../composables/useServiceStatus.js'
import { pushHistory, genKey } from '../../../composables/useGenHistory.js'
import { pushGeneration } from '../../../composables/useDirectorOrb.js'
import { useWorkflowImport } from '../../shared/composables/useWorkflowImport.js'
import { useConfirm } from '../../../composables/useConfirm.js'
import { useTemplateDirty, markTemplateClean } from '../../shared/composables/templateDirtyStore.js'
import { consumePendingPromptT2i } from '../../shared/promptToT2iIntent.js'
import { t2iGenerate, t2iTask, t2iActiveTask, t2iCancel, t2iHistory, t2iTrash, t2iDelete, t2iBatchDelete, t2iRestore, t2iComic, difyConfig, updateSettings, difyStart, difyStop, t2iOnlineProviders, t2iOnlineModels, t2iOnlineGenerate, t2iOnlineRegenerateHistory, t2iTemplatesList, t2iTemplateDetail, t2iTemplatesDelete } from '../../../api.js'

let __t2iInstance = null

export function useT2i() {
  if (__t2iInstance) return __t2iInstance

  // ---- 模型（本地仅 ComfyUI Realistic_Vision 可用，云端模型标注未接入）----
  const models = [
    { id: 'realistic_vision', label: '秋叶 ComfyUI · Realistic_Vision（本地 · 可用）', local: true },
    { id: 'sd35', label: 'Stable Diffusion 3.5（云端 · 本机未接入）', local: false },
    { id: 'gpt_image_2', label: 'GPT Image 2（云端 · 本机未接入）', local: false },
  ]
  const resolutions = ['512', '768', '1024', '1280', '1536']
  const ratios = ['16:9', '9:16', '1:1', '4:3', '21:9', '3:4']
  const styles = ['写实', '动漫', '电影感', '水彩']
  const orchestrators = [
    { id: 'ollama', label: 'Ollama（本地大模型润色）' },
    { id: 'dify', label: 'Dify（编排大脑）' },
    { id: 'none', label: '无（使用原文提示词）' },
  ]

  const state = usePersistedState('wn_t2i_state', {
    prompt: '',
    negative: '',
    model: 'realistic_vision',
    resolution: '1024',
    ratio: '16:9',
    style: '电影感',
    steps: 20,
    count: 4,
    seed: -1,
    enhance: true,
    orchestrator: 'ollama',
    templateId: '',
    resAspectRatio: '9:16 (Portrait Widescreen)',
    resMegapixels: 1.5,
    resMultiple: 32,
  })

  // ---- 服务绑定状态（Docker/Dify · Ollama · ComfyUI · 模型，生命周期安全）----
  const { services, loading: loadingServices, difyReady, ollamaReady, refresh: refreshServices } = useServiceStatus({ interval: 10000 })

  // ---- Dify / Docker 启停（真实调用后端 docker compose，切页可中断）----
  const difyBusy = ref(false)
  let difyLoopCancel = null
  async function startDify() {
    if (!services.value?.docker?.reachable) {
      ElMessage.warning('请先在任务栏启动 Docker Desktop（鲸鱼变绿）后再试')
      return
    }
    if (difyBusy.value) return
    difyBusy.value = true
    let cancelled = false
    difyLoopCancel = () => { cancelled = true }
    try {
      const r = await difyStart()
      if (r && r.ok) {
        ElMessage.success('已触发 Dify 启动，正在等待容器就绪…')
        for (let i = 0; i < 30 && !cancelled; i++) {
          await new Promise((res) => setTimeout(res, 3000))
          if (cancelled) break
          await refreshServices()
          if (services.value?.dify?.reachable) break
        }
      } else {
        ElMessage.error('启动失败：' + (r?.stderr || r?.error || '未知错误'))
      }
    } catch (e) {
      ElMessage.error('启动出错：' + (e.message || e))
    } finally {
      difyBusy.value = false
      difyLoopCancel = null
      if (!cancelled) refreshServices()
    }
  }
  async function stopDify() {
    if (difyBusy.value) return
    difyBusy.value = true
    try {
      const r = await difyStop()
      if (r && r.ok) {
        ElMessage.success('已停止 Dify 容器')
      } else {
        ElMessage.error('停止失败：' + (r?.stderr || r?.error || '未知错误'))
      }
    } catch (e) {
      ElMessage.error('停止出错：' + (e.message || e))
    } finally {
      difyBusy.value = false
      refreshServices()
    }
  }
  onDeactivated(() => {
    if (difyLoopCancel) {
      difyLoopCancel()
      difyLoopCancel = null
    }
  })

  // ---- Dify 高级配置 ----
  const showDify = ref(false)
  const difyForm = reactive({ dify_base_url: 'http://127.0.0.1', dify_api_key: '', dify_app_id: '' })
  async function loadDifyConfig() {
    try {
      const c = await difyConfig()
      difyForm.dify_base_url = c.dify_base_url || 'http://127.0.0.1'
    } catch (e) { /* ignore */ }
  }
  async function saveDify() {
    try {
      await updateSettings({
        dify_base_url: difyForm.dify_base_url,
        dify_api_key: difyForm.dify_api_key,
        dify_app_id: difyForm.dify_app_id,
      })
      ElMessage.success('已保存 Dify 编排配置')
      await refreshServices()
    } catch (e) {
      ElMessage.error('保存失败：' + (e.message || e))
    }
  }

  // ---- 生成流程 ----
  const generating = ref(false)
  const task = ref(null)
  const results = ref([])
  const progressMsg = ref('')
  let pollTimer = null
  let pageActive = true
  let currentTaskId = null

  // ---- 历史记录 / 回收站（持久化，分页 + 软删除/恢复）----
  const historyTab = ref('current')   // current | history | trash
  const histories = ref([])
  const loadingHistory = ref(false)
  const historyPage = ref(1)
  const historyTotal = ref(0)
  const historyHasNext = ref(false)
  const historyHasPrev = ref(false)
  const trashItems = ref([])
  const trashPage = ref(1)
  const trashTotal = ref(0)
  const trashHasNext = ref(false)
  const trashHasPrev = ref(false)
  // 每批加载条数：配合「加载更多」无限累加，做到有多少结果就展示多少（无上限截断）
  const HISTORY_BATCH = 40
  const batchMode = ref(false)
  const selectedIds = ref([])

  // ---- 历史筛选（2026-09-21）：关键词 / 工作流模板 / 排序 ----
  // 服务端筛选（SQL LIKE + json_extract），与「加载更多」分页天然兼容：
  // total/has_next 都是过滤后的真实值，不会出现前端过滤导致的计数错位。
  const histSearchInput = ref('')   // 搜索框即时值（输入绑定）
  const histSearch = ref('')        // 防抖后真正生效的关键词
  const histTemplateId = ref('')    // '' = 全部模板
  const histSort = ref('newest')    // newest | oldest
  let histSearchTimer = null
  const histFilterActive = computed(() => !!(histSearch.value || histTemplateId.value || histSort.value !== 'newest'))
  // 关键词 350ms 防抖：停止输入才请求，连续输入不打接口（Enter 可立即触发）
  function onHistSearchInput() {
    clearTimeout(histSearchTimer)
    histSearchTimer = setTimeout(() => {
      const v = histSearchInput.value.trim()
      if (v === histSearch.value) return
      histSearch.value = v
      loadHistory(1)
    }, 350)
  }
  function applyHistSearchNow() {
    clearTimeout(histSearchTimer)
    const v = histSearchInput.value.trim()
    if (v !== histSearch.value) {
      histSearch.value = v
      loadHistory(1)
    }
  }
  function clearHistSearch() {
    clearTimeout(histSearchTimer)
    histSearchInput.value = ''
    if (histSearch.value) {
      histSearch.value = ''
      loadHistory(1)
    }
  }
  function pickHistTemplate(id) {
    // 注意：HistoryFilterBar 的 pickTpl 会先 emit update:templateId（v-model 已同步设置 histTemplateId），
    // 再 emit pick-template。若此处加 `if (histTemplateId.value === id) return` 守卫，首击会因值已相等而提前返回、
    // 导致 loadHistory 不触发（模板筛选失效）。故移除守卫，允许每次点击都重新加载。
    histTemplateId.value = id
    loadHistory(1)
  }
  function toggleHistSort() {
    histSort.value = histSort.value === 'newest' ? 'oldest' : 'newest'
    loadHistory(1)
  }
  function resetHistFilters() {
    clearTimeout(histSearchTimer)
    histSearchInput.value = ''
    histSearch.value = ''
    histTemplateId.value = ''
    histSort.value = 'newest'
    loadHistory(1)
  }

  function itemPlatform(h) {
    if (!h) return '本地 ComfyUI'
    return h.source === 'online' ? '在线平台' : '本地 ComfyUI'
  }
  function itemModel(h) {
    if (!h) return ''
    return h.result?.orchestrator_used || h.params?.orchestrator || ''
  }

  // 历史/回收站按当前页签的 type 精确查询（取代此前前端 params.kind 兜底过滤）：
  // - 文生图本地  → t2i_local
  // - 文生图在线  → t2i_online
  // 漫画创作走独立组件（T2iComicPanel）按 type=comic 查询，不在此处。
  function currentType() {
    return mode.value === 'online' ? 't2i_online' : 't2i_local'
  }

  // 只取历史/回收站的数量（不进 tab 也预填角标，零图片数据带宽）。
  // 后端 count_only=1 跳过 items 拉取与 JSON 解析，仅 SELECT COUNT(*)，
  // 避免 onMounted 拉 40 张图只为显示一个数字。
  async function _loadCounts() {
    try {
      const type = currentType()
      const [hr, tr] = await Promise.all([
        t2iHistory(1, 1, '', '', type, '', true),
        t2iTrash(1, 1, '', type, '', true),
      ])
      historyTotal.value = (hr && hr.pagination && Number(hr.pagination.total)) || 0
      trashTotal.value = (tr && tr.pagination && Number(tr.pagination.total)) || 0
    } catch (e) {
      // 角标预取失败静默（下次切 tab 会重取完整数据，角标也会被一并刷新）
    }
  }

  async function loadHistory(page = 1, append = false) {
    loadingHistory.value = true
    try {
      // 后端按 type 过滤，只返回当前页签场景的任务（不再靠前端 params.kind 兜底）；
      // 叠加历史筛选：关键词 / 工作流模板 / 排序（过滤条件下 total 为真实命中数）
      const r = await t2iHistory(page, HISTORY_BATCH, '', '', currentType(), '', false,
        histSearch.value, histTemplateId.value, histSort.value === 'oldest' ? 'asc' : '')
      // 保留 queued/running/processing/retrying 状态任务（尚未出图，images 为空），
      // 让用户能看到"正在排队/生成中"的任务并可直接取消，避免任务"隐形"卡住。
      // 仅 succeeded/failed 且无图的任务才过滤（数据异常的兜底）。
      const items = (r.items || []).filter((it) => {
        const s = it.status || ''
        if (['queued', 'running', 'processing', 'retrying'].includes(s)) return true
        return (it.images || []).length || it.result?.url
      })
      histories.value = append ? histories.value.concat(items) : items
      const pg = r.pagination || {}
      historyPage.value = Number(pg.page) || page
      historyTotal.value = Number(pg.total) || items.length
      historyHasNext.value = !!pg.has_next
    } catch (e) {
      if (!append) histories.value = []
      ElMessage.error('加载历史失败：' + (e.message || e))
    } finally {
      loadingHistory.value = false
    }
  }
  async function loadTrash(page = 1, append = false) {
    loadingHistory.value = true
    try {
      const r = await t2iTrash(page, HISTORY_BATCH, '', currentType())
      const items = (r.items || [])
      trashItems.value = append ? trashItems.value.concat(items) : items
      const pg = r.pagination || {}
      trashPage.value = Number(pg.page) || page
      trashTotal.value = Number(pg.total) || items.length
      trashHasNext.value = !!pg.has_next
    } catch (e) {
      if (!append) trashItems.value = []
      ElMessage.error('加载回收站失败：' + (e.message || e))
    } finally {
      loadingHistory.value = false
    }
  }
  // 「加载更多」：累加下一页，做到有多少结果就展示多少（无最大条数截断）
  // ---- 活跃任务（队列可见性）----
  const ACTIVE_STATUSES = new Set(['queued', 'running', 'processing', 'retrying'])
  const STATUS_LABELS = { queued: '排队中', running: '生成中', processing: '生成中', retrying: '重试中' }
  const activeQueueCount = computed(() => histories.value.filter(h => ACTIVE_STATUSES.has(h.status || '')).length)
  function isTaskActive(h) { return ACTIVE_STATUSES.has(h || '' ? (h.status || '') : false) }
  function statusLabel(s) { return STATUS_LABELS[s] || s || '未知' }
  async function cancelHistoryTask(h) {
    try {
      await t2iCancel(h.task_id)
      ElMessage.success('已取消：' + (h.task_id || '').slice(0, 8))
      loadHistory(historyPage.value)
    } catch (e) {
      ElMessage.error('取消失败：' + (e.message || e))
    }
  }

  function loadMoreHistory() {
    if (historyHasNext.value && !loadingHistory.value) loadHistory(historyPage.value + 1, true)
  }
  function loadMoreTrash() {
    if (trashHasNext.value && !loadingHistory.value) loadTrash(trashPage.value + 1, true)
  }
  function onHistoryTab(tab) {
    historyTab.value = tab
    batchMode.value = false
    selectedIds.value = []
    if (tab === 'history') loadHistory()
    else if (tab === 'trash') loadTrash()
  }
  function useHistoryPrompt(item) {
    if (!item) return
    const p = item.params || {}
    // 完整回填：正面 + 负面 + 分辨率/比例 + 步数 + 种子 + 风格 + 润色 + 编排 + 模板。
    // 以前只回填正面提示词与少数参数，导致「复用参数」后负面提示词丢失、尺寸跳回默认。
    // 注意：model 不回填 —— result.model 是 checkpoint/模板名，与 state.model（本地模型 id）不同源。
    if (item.prompt) state.prompt = item.prompt
    if (item.negative_prompt) state.negative = item.negative_prompt
    if (p.style) state.style = p.style
    if (p.steps) state.steps = p.steps
    if (p.count) state.count = p.count
    if (p.seed != null) state.seed = p.seed
    if (p.enhance != null) state.enhance = !!p.enhance
    if (p.orchestrator) state.orchestrator = p.orchestrator
    if (p.resolution) state.resolution = String(p.resolution)
    if (p.ratio) state.ratio = p.ratio
    if (p.template && p.template.id) state.templateId = p.template.id
    ElMessage.success('已载入历史参数（含负面提示词与尺寸），可重新生成')
  }
  async function deleteHistoryItem(item) {
    try {
      await t2iDelete(item.task_id, false)
      ElMessage.success('已移入回收站')
      selectedIds.value = selectedIds.value.filter(id => id !== item.task_id)
      loadHistory(historyPage.value)
    } catch (e) {
      ElMessage.error('删除失败：' + (e.message || e))
    }
  }
  async function batchDelete() {
    if (!selectedIds.value.length) return
    try {
      await t2iBatchDelete(selectedIds.value)
      ElMessage.success(`已批量移入回收站 ${selectedIds.value.length} 条`)
      selectedIds.value = []
      if (historyTab.value === 'trash') loadTrash(trashPage.value)
      else loadHistory(historyPage.value)
    } catch (e) {
      ElMessage.error('批量删除失败：' + (e.message || e))
    }
  }
  async function restoreItem(item) {
    try {
      await t2iRestore(item.task_id)
      ElMessage.success('已恢复')
      loadTrash(trashPage.value)
    } catch (e) {
      ElMessage.error('恢复失败：' + (e.message || e))
    }
  }
  function toggleSelect(id) {
    const idx = selectedIds.value.indexOf(id)
    if (idx >= 0) selectedIds.value.splice(idx, 1)
    else selectedIds.value.push(id)
  }
  function onHistoryCardClick(h) {
    if (batchMode.value) toggleSelect(h.task_id)
    else openPreview(h.images, 0, h)
  }

  // ---- 左侧历史生成面板（覆盖使用）----
  const t2iHist = ref(null)
  function onUseT2iHist(record) {
    if (record && record.payload && Array.isArray(record.payload.images)) {
      results.value = record.payload.images
      if (record.payload.prompt) state.prompt = record.payload.prompt
      ElMessage.success('已覆盖使用历史生成图像')
    }
  }

  const totalCount = computed(() => task.value?.params?.count || state.count)
  // 已生成的张数（results.length）；不再误把 task.progress（0-100 百分比）当张数，
  // 否则 doneCount/totalCount 会算出 >100% 的整体进度，UI 显示「42/4 张 · 1050%」之类诡异值。
  const doneCount = computed(() => results.value.length)
  const statusText = computed(() => {
    const s = task.value?.status
    if (s === 'succeeded') return '生成完成'
    if (s === 'failed') return '生成失败'
    if (s === 'cancelled') return '已取消'
    if (s === 'running') return '模型推理中…'
    if (s === 'queued') return '排队中…'
    return generating.value ? '提交中…' : ''
  })

  // ---- 生图实时进度（阶段/节点/模型/显存/耗时，数据源=task.progress_detail）----
  const STAGE_ORDER = ['resource', 'prompt', 'model', 'generating', 'done']
  const STAGE_LABELS = {
    resource: '资源检查', prompt: '提示词编排', model: '模型加载',
    generating: '图像生成', done: '完成',
  }
  const stageNow = ref(null)
  const stage = computed(() => (stageNow.value && stageNow.value.stage) || '')
  const stageIndex = computed(() => {
    const i = STAGE_ORDER.indexOf(stage.value)
    return i < 0 ? 0 : i
  })
  const stageName = computed(() => {
    const s = stageNow.value || {}
    return s.label || STAGE_LABELS[s.stage] || '准备中'
  })
  const stagePercent = computed(() => {
    const s = stageNow.value || {}
    if (s.stage !== 'generating') return null
    return typeof s.percent === 'number' ? Math.min(100, Math.round(s.percent)) : null
  })
  const stageElapsedText = computed(() => {
    const s = stageNow.value || {}
    return s.elapsed ? formatMs(s.elapsed * 1000) : ''
  })
  const stageNode = computed(() => (stageNow.value && stageNow.value.node) || '')
  const stageModelText = computed(() => {
    const s = stageNow.value || {}
    if (!s.model) return ''
    return [s.model, s.sampler, s.scheduler].filter(Boolean).join(' · ')
  })
  const stageImageIndex = computed(() => {
    const s = stageNow.value || {}
    return s.image_index ? `第 ${s.image_index}/${s.image_total || '-'} 张` : ''
  })
  const stageVramText = computed(() => {
    const s = stageNow.value || {}
    if (s.vram_before == null && s.vram_after == null) return ''
    if (s.vram_before != null && s.vram_after != null) return `${s.vram_before} → ${s.vram_after}`
    return s.vram_after != null ? String(s.vram_after) : String(s.vram_before)
  })
  const wfNodeTotal = computed(() => {
    const s = stageNow.value || {}
    return s.node_total || (s.nodes ? s.nodes.length : 0)
  })
  const wfDoneCount = computed(() => {
    const s = stageNow.value || {}
    return s.done_count != null ? s.done_count : (s.node_index != null ? s.node_index : 0)
  })
  const wfStops = computed(() => {
    const s = stageNow.value || {}
    const nodes = s.nodes || []
    if (!nodes.length) return []
    const cur = s.node_index != null ? s.node_index : -1
    return nodes.map((label, i) => ({
      label,
      state: i < cur ? 'done' : (i === cur ? 'active' : 'pending'),
    }))
  })
  const overallPercent = computed(() => {
    const s = stageNow.value || {}
    // 1. 完成态 → 100%
    if (s.stage === 'done' || task.value?.status === 'succeeded') return 100
    // 2. 节点级实时进度（generating 时 stage.percent 来自 worker on_tick，是真正的节点百分比）→ 优先用
    //    此前放最后，导致 doneCount/totalCount 分支先算出「百分比/张数*100%」的 >100% 诡异值。
    if (s.stage === 'generating' && typeof s.percent === 'number') return Math.min(99, Math.round(s.percent))
    // 3. 张数进度（results.length / 总数）—— 仅在没有阶段进度时用
    if (totalCount.value > 0) return Math.round((doneCount.value / totalCount.value) * 100)
    // 4. 阶段粗略进度（按 stageIndex 估算）
    return Math.min(99, Math.round((stageIndex.value / (STAGE_ORDER.length - 1)) * 100))
  })

  function finishPoll() {
    generating.value = false
    currentTaskId = null
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  }

  // 页面刷新后恢复用——后端 image_tasks 还有 running 的本地文生图任务时，
  // 把 task/generating/stageNow/currentTaskId 全部还原，并启动轮询持续推进。
  // 没活跃任务则什么都不做（进度条 v-if 自动隐藏）。
  // 注意：useT2i 是模块单例（__t2iInstance），每次刷新页面组件 setup 重新执行 → 重新初始化 → 自动重跑一次。
  async function resumeActiveTask() {
    try {
      const t = await t2iActiveTask('local')
      if (!t || !t.task_id || t.status !== 'running') return
      task.value = t
      if (t.progress_detail) stageNow.value = t.progress_detail
      progressMsg.value = t.progress_msg || '模型推理中（ComfyUI 出图）…'
      generating.value = true
      currentTaskId = t.task_id
      startPoll(t.task_id)
    } catch (e) {
      // 静默：后端接口未就绪/网络断 → 不影响页面正常使用（用户也可正常提交新任务）
    }
  }

  async function generate() {
    if (!state.prompt.trim()) {
      ElMessage.warning('请先输入提示词')
      return
    }
    if (generating.value) return
    // 模板有未保存的绑定改动（如点了 🔗 把 width 绑到「宽」但忘了点保存）→ 阻断生成。
    // 提交体只发 template_id，后端从 DB 读模板详情，detail.workflow 里的 {{width}}
    // 没落到 DB，前台参数完全不生效。强制让用户先保存或放弃修改（2026-09-02 任务
    // acc31b39 真实复现：绑了 {{width}} 提交后仍出图 1280x720）。
    const dirtyStore = useTemplateDirty()
    if (dirtyStore.dirty.value) {
      const tplLabel = dirtyStore.templateName.value || dirtyStore.templateId.value || '当前模板'
      const ok = await useConfirm().open({
        title: '模板有未保存的绑定修改',
        message: `「${tplLabel}」里有未保存的「绑定到前台表单」改动。\n\n` +
                 `如果直接生成，后端读到的还是 DB 里的旧字面值（例如 width=1280），` +
                 `你刚刚设的 1024 不会生效。\n\n` +
                 `请先点「💾 保存」把绑定写入模板，再来生成。\n\n` +
                 `点「打开管理」回到模板管理弹窗点保存；点「放弃改动」则清空脏状态` +
                 `（注意：脏状态被清后这次生成会按 DB 字面量出图）。`,
        confirmText: '打开管理',
        cancelText: '放弃改动',
      })
      if (ok) {
        templateManagerVisible.value = true  // 直接打开模板管理弹窗
      } else {
        // 用户选择放弃改动 → 清脏状态（TemplateManagerModal 关掉或重新加载后会重置）
        markTemplateClean()
      }
      return
    }
    // 选择 Dify 但未就绪 → 直接拦截，不自动回退
    if (state.orchestrator === 'dify' && !difyReady.value) {
      let reason = 'Dify 未就绪'
      if (!services.value?.dify?.reachable) reason = 'Dify 未启动'
      else if (!services.value?.dify?.configured) reason = 'Dify 未配置 API Key'
      else if (!services.value?.dify?.key_valid) reason = 'Dify API Key 无效'
      ElMessage.error(`${reason}，无法使用 Dify 编排。请先配置有效的 API Key，或切换到其他编排方`)
      return
    }
    // Ollama 模型未加载 → 提示但允许继续（走词典兜底）
    if (state.orchestrator === 'ollama' && !ollamaReady.value) {
      ElMessage.warning('Ollama 模型未加载，本次将使用内置词典做基础中英翻译')
    }
    generating.value = true
    task.value = null
    stageNow.value = null
    results.value = []
    progressMsg.value = '正在提交文生图任务…'
    try {
      const r = await t2iGenerate({
        prompt: state.prompt,
        negative: state.negative,
        resolution: state.resolution,
        ratio: state.ratio,
        style: state.style,
        steps: state.steps,
        count: state.count,
        seed: state.seed,
        enhance: state.enhance,
        orchestrator: state.orchestrator,
        template_id: state.templateId || undefined,
        res_selector: tplHasRS.value
          ? {
              aspect_ratio: state.resAspectRatio,
              megapixels: state.resMegapixels,
              multiple: state.resMultiple,
            }
          : undefined,
      })
      if (state.templateId) recordRecentT2iTemplate(state.templateId)
      const tid = r.task_id
      currentTaskId = tid
      startPoll(tid)
    } catch (e) {
      generating.value = false
      useConfirm().alertError({ title: '提交失败', message: e.message || String(e) })
    }
  }

  const cancelling = ref(false)

  async function cancelGenerate() {
    if (!currentTaskId || cancelling.value) return
    cancelling.value = true
    try {
      await t2iCancel(currentTaskId)
      ElMessage.success('已取消生成')
      finishPoll()
      progressMsg.value = '已取消'
      if (task.value) task.value = { ...task.value, status: 'cancelled' }
    } catch (e) {
      ElMessage.error('取消失败：' + (e.message || e))
    } finally {
      cancelling.value = false
    }
  }

  function startPoll(tid) {
    if (pollTimer) clearInterval(pollTimer)
    pushGeneration('image', '文生图', 'running')
    pollTimer = setInterval(async () => {
      if (!pageActive) return
      try {
        const t = await t2iTask(tid)
        task.value = t
        if (t.progress_detail) stageNow.value = t.progress_detail
        if (t.status === 'succeeded') {
          finishPoll()
          results.value = (t.result && t.result.images) || []
          console.log('[Txt2Img] task succeeded, results=', JSON.parse(JSON.stringify(results.value)), 'task=', JSON.parse(JSON.stringify(t)))
          progressMsg.value = (t.result && t.result.note) || '生成完成'
          ElMessage.success(`已生成 ${results.value.length} 张图`)
          loadHistory()  // 刷新历史画廊
          // 记录到左侧历史生成面板（覆盖使用）
          const h = pushHistory(genKey.t2i('global'), {
            kind: 'image',
            title: (state.prompt || '文生图').slice(0, 20),
            preview: (results.value[0] && results.value[0].url) || '',
            payload: { images: results.value, prompt: state.prompt },
          })
          if (h && t2iHist.value) t2iHist.value.refresh()
          pushGeneration('image', '文生图', 'done')
        } else if (t.status === 'failed') {
          finishPoll()
          console.error('[Txt2Img] task failed', JSON.parse(JSON.stringify(t)))
          progressMsg.value = '失败：' + (t.error_message || '未知错误')
          // 生图报错改用「必须点确定」的弹窗：ComfyUI 400 的 node_errors 很长，
          // toast 一闪而过用户看不清也复制不了（见 useConfirm.alertError）。
          useConfirm().alertError({ title: '生成失败', message: t.error_message || '未知错误' })
          pushGeneration('image', '文生图', 'failed', t.error_message || '未知错误')
        } else if (t.status === 'cancelled') {
          finishPoll()
          progressMsg.value = '已取消'
          // 保留已生成的部分图片
          if (t.result && t.result.images) results.value = t.result.images
          ElMessage.info('生成已取消')
        } else if (t.status === 'running') {
          progressMsg.value = '模型推理中（ComfyUI 出图）…'
        } else {
          progressMsg.value = '排队中…'
        }
      } catch (e) { /* 轮询瞬断忽略 */ }
    }, 2500)
  }

  onActivated(() => {
    pageActive = true
    // 切回时若还有进行中的任务，恢复轮询
    if (generating.value && task.value?.task_id && !pollTimer) {
      startPoll(task.value.task_id)
    }
  })
  onDeactivated(() => {
    pageActive = false
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  })
  onBeforeUnmount(() => {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  })

  // ---- 预览 / 下载 ----
  const previewVisible = ref(false)
  const previewImages = ref([])
  const previewIndex = ref(0)
  const previewMeta = ref(null)
  function openPreview(itemOrItems, startIndex = 0, meta = null) {
    const list = Array.isArray(itemOrItems) ? itemOrItems : [itemOrItems]
    previewImages.value = list
    previewIndex.value = Math.max(0, Math.min(startIndex, list.length - 1))
    previewMeta.value = meta || null
    previewVisible.value = true
  }
  const previewItem = computed(() => {
    const list = previewImages.value
    return list.length ? list[previewIndex.value] : null
  })
  // 原图 URL（用于「原图对比」）：当前项 / meta / meta.result 上的 source_url。
  // 纯文生图通常无原图，故该值为 null，按钮自动隐藏；若某来源带原图则自动可用。
  const previewSource = computed(() => {
    const it = previewItem.value
    if (it && it.source_url) return it.source_url
    const m = previewMeta.value
    if (m && m.source_url) return m.source_url
    if (m && m.result && m.result.source_url) return m.result.source_url
    return null
  })

  // ---- 漫画创作模式（占满文生图区域，复用导演 Agent 生图约束）----
  const mode = ref('t2i')  // 't2i' | 'online' | 'comic'
  const comicStyles = ['日漫', '美漫', '港漫', '写实漫画', '水彩绘本']
  // 切换顶部页签时，若正停在历史/回收站，按新模式重新加载，保证三页签历史独立
  watch(mode, () => {
    if (historyTab.value === 'history') loadHistory(historyPage.value)
    else if (historyTab.value === 'trash') loadTrash(trashPage.value)
  })

  const previewPanel = computed(() => {
    // 漫画模式下，把当前预览图索引对应到 comicPanels 的元数据
    if (mode.value !== 'comic') return null
    return comicPanels.value[previewIndex.value] || null
  })
  const previewGenInfo = computed(() => {
    // 优先使用 openPreview 传入的元数据，否则按当前模式回退到 task / comic result
    if (previewMeta.value) return previewMeta.value
    if (mode.value === 'comic') {
      return { params: comicMeta.value?.params || {}, result: comicMeta.value || {}, panels: comicPanels.value }
    }
    return {
      params: task.value?.params || task.value?.result?.params || {},
      result: task.value?.result || {},
      prompt_used: task.value?.result?.prompt_used,
    }
  })
  // ---- 预览「全部图片」胶片条：把已加载历史每个任务的图片拍平，支持跨任务前后跳转 ----
  const previewRail = computed(() => {
    const out = []
    for (const h of (histories.value || [])) {
      const imgs = h.images || []
      imgs.forEach((img, i) => { if (img && img.url) out.push({ url: img.url, task: h, imgIdx: i }) })
    }
    return out
  })
  const previewRailIndex = computed(() => previewRail.value.findIndex((e) => e.url === (previewItem.value?.url || '')))
  function gotoRail(i) {
    const e = previewRail.value[i]
    if (e) openPreview(e.task.images, e.imgIdx, e.task)
  }
  // 前 / 后：优先按「全部图片」跨任务跳转（方向键与按钮行为一致），
  // 无可跳转列表（如本次结果未进历史）时回退为任务内切图。
  function previewPrev() {
    const list = previewRail.value
    if (list.length > 1) {
      const cur = previewRailIndex.value < 0 ? 0 : previewRailIndex.value
      if (cur > 0) gotoRail(cur - 1)
      return
    }
    if (previewIndex.value > 0) previewIndex.value--
  }

  // ---- 预览弹窗「完整生成信息」：正/负原文 + 实际生效参数 + 文件元信息 ----
  // 历史卡片点击 → previewMeta = /t2i/tasks 列表 item（含 negative_prompt / progress_detail 摘要）
  // 本次结果点击 → task = /t2i/tasks/{id} 详情（含 negative_prompt / result / progress_detail）
  function _gcd(a, b) { return b ? _gcd(b, a % b) : a }
  function ratioLabel(w, h) {
    if (!w || !h) return '-'
    const d = _gcd(w, h) || 1
    let a = w / d, b = h / d
    const COMMON = [[16, 9], [9, 16], [1, 1], [4, 3], [3, 4], [21, 9], [3, 2], [2, 3]]
    for (const [cw, ch] of COMMON) {
      if (Math.abs(a / b - cw / ch) < 0.01) return `${cw}:${ch}`
    }
    // 超大公约数为 1 的怪尺寸（如 853×480）→ 归一到常见比例表达
    for (const [cw, ch] of COMMON) {
      if (Math.abs(w / h - cw / ch) < 0.01) return `${cw}:${ch}`
    }
    return `${Math.round(a)}:${Math.round(b)}`
  }
  function formatBytes(n) {
    const v = Number(n)
    if (!v || v <= 0) return '-'
    if (v < 1024) return v + ' B'
    if (v < 1024 * 1024) return (v / 1024).toFixed(1) + ' KB'
    return (v / 1024 / 1024).toFixed(2) + ' MB'
  }
  function formatTs(ts) {
    const v = Number(ts)
    if (!v) return '-'
    // created_at / mtime 为秒级时间戳；个别来源可能是毫秒级（> 1e12）
    const d = new Date(v > 1e12 ? v : v * 1000)
    if (isNaN(d.getTime())) return '-'
    const p = (x) => String(x).padStart(2, '0')
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
  }

  const previewSummary = computed(() => {
    const src = previewMeta.value || task.value || null
    const params = (src && src.params) || {}
    const result = (src && src.result) || {}
    const img = previewItem.value || {}
    const tpl = params.template || result.template || null
    const detail = (src && src.progress_detail) || (mode.value !== 'comic' ? stageNow.value : null) || {}
    const w = img.width || result.width || params.width || 0
    const h = img.height || result.height || params.height || 0
    // 耗时：优先生成函数回传的 elapsed_ms，否则用 finished_at - started_at/created_at 兜底
    let elapsed = result.elapsed_ms
    if (!elapsed && src && src.finished_at) {
      const from = Number(src.started_at || src.created_at || 0)
      if (from) elapsed = (Number(src.finished_at) - from) * 1000
    }
    return {
      prompt: (src && src.prompt) || '',
      negative: (src && src.negative_prompt) || '',
      prompt_used: result.prompt_used || '',
      negative_used: result.negative_used || '',
      model: result.model || (tpl && (tpl.name || tpl.checkpoint)) || detail.model || '-',
      checkpoint: (tpl && tpl.checkpoint) || '',
      ratio: ratioLabel(w, h),
      width: w, height: h,
      steps: result.steps != null ? result.steps : (params.steps != null ? params.steps : '-'),
      cfg: result.cfg != null ? result.cfg : (params.cfg != null ? params.cfg : '-'),
      sampler: result.sampler || detail.sampler || (tpl && tpl.sampler) || '-',
      scheduler: result.scheduler || detail.scheduler || (tpl && tpl.scheduler) || '-',
      seed: img.seed != null ? img.seed : (params.seed != null ? params.seed : '-'),
      style: params.style || '-',
      count: params.count || (result.images ? result.images.length : ''),
      orchestrator: result.orchestrator_used || params.orchestrator || '-',
      enhance: params.enhance,
      template: tpl ? (tpl.name || tpl.id || '') : '',
      elapsed_ms: elapsed || 0,
      node_total: detail.node_total || (detail.nodes ? detail.nodes.length : 0) || 0,
      node_done: detail.done_count != null ? detail.done_count : (detail.node_index != null ? detail.node_index : 0),
      created_at: (src && src.created_at) || 0,
      finished_at: (src && src.finished_at) || 0,
      local_path: img.local_path || '',
      size_bytes: img.size_bytes || 0,
      mtime: img.mtime || 0,
      task_id: (src && src.task_id) || '',
    }
  })

  function copyPreviewInfo() {
    const s = previewSummary.value
    const lines = [
      '【正面提示词】', s.prompt || '-', '',
      '【负面提示词】', s.negative || '-', '',
      '【实际生成提示词（SD 英文）】', s.prompt_used || '-', '',
      '【实际生成负面提示词】', s.negative_used || '-', '',
      '【生成参数】',
      `模型：${s.model}`,
      `比例：${s.ratio}（${s.width}×${s.height}）`,
      `步数：${s.steps}　CFG：${s.cfg}`,
      `采样器：${s.sampler}　调度器：${s.scheduler}`,
      `种子：${s.seed}　张数：${s.count || '-'}`,
      `风格：${s.style}　润色：${s.enhance === true ? '开' : (s.enhance === false ? '关' : '-')}（${s.orchestrator}）`,
      s.template ? `模板：${s.template}` : '',
      s.node_total ? `节点：${s.node_done}/${s.node_total}` : '',
      `耗时：${formatMs(s.elapsed_ms)}`,
      `生成时间：${formatTs(s.created_at)}`,
      `文件大小：${formatBytes(s.size_bytes)}`,
      `文件日期：${formatTs(s.mtime)}`,
      s.local_path ? `本地路径：${s.local_path}` : '',
      s.task_id ? `任务 ID：${s.task_id}` : '',
    ].filter((x) => x !== '')
    navigator.clipboard.writeText(lines.join('\n')).then(() => {
      ElMessage.success('已复制完整生成信息')
    }).catch(() => {
      ElMessage.error('复制失败，请手动选择复制')
    })
  }
  function previewNext() {
    const list = previewRail.value
    if (list.length > 1) {
      const cur = previewRailIndex.value < 0 ? -1 : previewRailIndex.value
      if (cur >= 0 && cur < list.length - 1) gotoRail(cur + 1)
      return
    }
    if (previewIndex.value < previewImages.value.length - 1) previewIndex.value++
  }
  function onPreviewKey(e) {
    if (!previewVisible.value) return
    if (e.key === 'ArrowLeft') previewPrev()
    else if (e.key === 'ArrowRight') previewNext()
    else if (e.key === 'Escape') previewVisible.value = false
  }
  onMounted(() => window.addEventListener('keydown', onPreviewKey))
  onBeforeUnmount(() => window.removeEventListener('keydown', onPreviewKey))
  // 图片加载失败占位图（中性深灰底，暗/浅色主题均可辨认）
  const IMG_FALLBACK = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='240' height='240'%3E%3Crect width='240' height='240' fill='%232a2e38'/%3E%3Cg fill='none' stroke='%237a8194' stroke-width='6'%3E%3Crect x='72' y='84' width='96' height='74' rx='8'/%3E%3Ccircle cx='96' cy='108' r='9'/%3E%3Cpath d='M80 156 L112 126 L134 144 L152 126 L164 156'/%3E%3C/g%3E%3Ctext x='120' y='198' fill='%237a8194' font-size='15' text-anchor='middle' font-family='sans-serif'%3E图片加载失败%3C/text%3E%3C/svg%3E"
  function imgLoadLog(item, ok, ev) {
    const info = { url: item?.url, seed: item?.seed, width: item?.width, height: item?.height, ok, err: ev?.target?.src }
    console.log('[Txt2Img] image ' + (ok ? 'loaded' : 'FAILED'), info)
    // 加载失败：一次性替换为占位图，避免破图并提示用户（dataset 标记防无限循环）
    if (!ok && ev && ev.target && !ev.target.dataset.t2iFallback) {
      ev.target.dataset.t2iFallback = '1'
      ev.target.src = IMG_FALLBACK
    }
  }
  function download(item) {
    const a = document.createElement('a')
    a.href = item.url
    a.download = (item.url.split('name=')[1] || 'image.png')
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
  }
  function formatMs(ms) {
    if (!ms && ms !== 0) return '-'
    if (ms < 1000) return ms + ' ms'
    if (ms < 60000) return (ms / 1000).toFixed(1) + ' s'
    const m = Math.floor(ms / 60000)
    const s = ((ms % 60000) / 1000).toFixed(1)
    return m + ' m ' + s + ' s'
  }

  const comic = reactive({
    story: '',
    style: '日漫',
    panels: 4,
    resolution: '1024',
    ratio: '3:4',
    steps: 28,
    seed: 42,
    charRefs: [],
  })
  const comicGenerating = ref(false)
  const comicResults = ref([])
  const comicPanels = ref([])
  const comicMeta = ref(null)
  const comicStyleRef = ref('')
  const comicProgress = reactive({ done: 0, total: 0 })
  const comicNote = ref('')

  // ---- 漫画生成历史（服务端分页，避免结果丢失）----
  const comicHistoryTab = ref('current')   // current | history
  const comicHistories = ref([])
  const loadingComicHistory = ref(false)
  const comicHistPage = ref(1)
  const comicHistSize = ref(8)
  const comicHistTotal = ref(0)

  async function loadComicHistory() {
    loadingComicHistory.value = true
    try {
      // 后端按 type='comic' 精确过滤（漫画创作独立历史），分页计数准确
      const r = await t2iHistory(comicHistPage.value, comicHistSize.value, '', 'comic', 'comic')
      // 兜底过滤：防止存量数据 type 标记不准时混入其它类型
      const items = (r.items || []).filter((it) => {
        const p = it.params || {}
        return (it.type === 'comic') || p.kind === 'comic' || (it.result && Array.isArray(it.result.panels))
      })
      comicHistories.value = items
      comicHistTotal.value = r.pagination?.total || items.length
    } catch (e) {
      comicHistories.value = []
      comicHistTotal.value = 0
    } finally {
      loadingComicHistory.value = false
    }
  }
  function onComicHistPageChange(p) {
    comicHistPage.value = p
    loadComicHistory()
  }
  function useComicHistory(item) {
    if (item && item.result) {
      comicResults.value = item.result.images || []
      comicPanels.value = item.result.panels || []
      comicMeta.value = {
        params: item.params || item.result.params || {},
        elapsed_ms: item.result.elapsed_ms,
        orchestrator_used: item.result.orchestrator_used,
        model: item.result.model,
        note: item.result.note,
      }
      comicStyleRef.value = item.result.style_ref || ''
      comicNote.value = '已载入历史漫画：' + (item.prompt || '').slice(0, 30)
      comicHistoryTab.value = 'current'
      ElMessage.success('已载入历史漫画')
    }
  }

  function onRefFiles(e) {
    const files = Array.from(e.target.files || [])
    files.forEach((f) => {
      const reader = new FileReader()
      reader.onload = () => {
        if (typeof reader.result === 'string') comic.charRefs.push(reader.result)
      }
      reader.readAsDataURL(f)
    })
    e.target.value = ''
  }

  async function generateComic() {
    if (!comic.story.trim()) {
      ElMessage.warning('请先输入故事')
      return
    }
    if (comicGenerating.value) return
    comicGenerating.value = true
    comicResults.value = []
    comicPanels.value = []
    comicStyleRef.value = ''
    comicProgress.done = 0
    comicProgress.total = parseInt(comic.panels) || 4
    comicNote.value = '正在生成漫画（ComfyUI 出图，约 1-3 分钟）…'
    pushGeneration('image', '漫画创作', 'running')
    try {
      const r = await t2iComic({
        story: comic.story,
        style: comic.style,
        panels: parseInt(comic.panels) || 4,
        resolution: comic.resolution,
        ratio: comic.ratio,
        steps: comic.steps,
        seed: parseInt(comic.seed) || 42,
        cfg: 8.5,
        enhance: true,
        orchestrator: 'ollama',
        character_refs: comic.charRefs,
      })
      comicResults.value = r.images || []
      comicPanels.value = r.panels || []
      comicMeta.value = {
        params: r.params || {},
        elapsed_ms: r.elapsed_ms,
        orchestrator_used: r.orchestrator_used,
        model: r.model,
        note: r.note,
      }
      comicStyleRef.value = r.style_ref || ''
      comicNote.value = r.note || '生成完成'
      comicProgress.done = comicResults.value.length
      comicProgress.total = comicResults.value.length || comicProgress.total
      ElMessage.success(`已生成 ${comicResults.value.length} 格漫画`)
      // 刷新服务端漫画历史（如果当前在历史标签）
      if (comicHistoryTab.value === 'history') loadComicHistory()
      // 同步进文生图历史（覆盖使用）
      const h = pushHistory(genKey.t2i('global'), {
        kind: 'image',
        title: (comic.story || '漫画').slice(0, 20),
        preview: (comicResults.value[0] && comicResults.value[0].url) || '',
        payload: { images: comicResults.value, prompt: comic.story },
      })
      if (h && t2iHist.value) t2iHist.value.refresh()
      pushGeneration('image', '漫画创作', 'done')
    } catch (e) {
      comicNote.value = '生成失败：' + (e.message || e)
      useConfirm().alertError({ title: '漫画生成失败', message: e.message || String(e) })
      pushGeneration('image', '漫画创作', 'failed', e.message || '')
    } finally {
      comicGenerating.value = false
    }
  }

  // ---- 在线生图模式（复用右侧结果画廊，走 /t2i/online/* 同步接口）----
  const onlineProviders = ref([])
  const onlineImgModels = ref([])
  const onlineModelsLoading = ref(false)
  const onlineModelsNote = ref('')
  const onlineElapsed = ref(0)
  const onlineModelUsed = ref('')
  const onlineGenerating = ref(false)
  const toggleOnlineOpts = ref(false)  // false=展开，true=折叠
  const onlineRatios = ['1:1', '16:9', '9:16', '4:3', '3:4', '3:2', '2:3', '21:9']
  const onlineSizes = [
    { label: '1K', w: 1024, h: 1024 },
    { label: '2K', w: 2048, h: 2048 },
    { label: '720p', w: 1280, h: 720 },
    { label: '1080p', w: 1920, h: 1080 },
    { label: '1440p', w: 2560, h: 1440 },
  ]
  const onlinePresets = ['2K', '3K', '4K']
  const onlineRecentStore = usePersistedState('wn_t2i_online_recent', { list: [] })
  const onlineState = reactive({
    provider: '',
    model: '',
    prompt: '',
    negative: '',
    ratio: '1:1',
    width: 1024,
    height: 1024,
    sizePreset: '2K',
    watermark: false,
    count: 1,
    seed: -1,
  })
  const onlineModelGroups = computed(() => {
    const recent = (onlineRecentStore.list || []).filter((m) => onlineImgModels.value.includes(m))
    const rest = onlineImgModels.value.filter((m) => !(onlineRecentStore.list || []).includes(m))
    return { recent, rest }
  })

  // ---- 外部（创意工坊「送文生图」）提示词预填 ----
  // 桥接说明见 src/modules/shared/promptToT2iIntent.js：创意工坊只登记意图 + 跳路由，
  // 由文生图页面在本组件上下文内消费，避免跨组件实例化单例触发生命周期越权。
  // 本地（state）与在线（onlineState）两套提示词都填，用户在哪个页签都能直接生成。
  function applyPrefill(p) {
    if (!p) return false
    const prompt = (p.prompt || '').trim()
    const negative = (p.negative || '').trim()
    if (!prompt && !negative) return false
    if (prompt) { state.prompt = prompt; onlineState.prompt = prompt }
    if (negative) { state.negative = negative; onlineState.negative = negative }
    // 送到本地文生图：默认停留在「文生图」页签（在线页签参数保留，切换过去也能用）
    try { mode.value = 't2i' } catch (e) { /* noop */ }
    return true
  }

  /** 消费一次桥接意图（页面 onMounted / onActivated 调用；无意图返回 false） */
  function consumeT2iPrefill() {
    return applyPrefill(consumePendingPromptT2i())
  }

  async function loadOnlineModels(force = false) {
    if (!onlineState.provider) return
    if (!force && onlineImgModels.value.length) return
    onlineModelsLoading.value = true
    try {
      const r = await t2iOnlineModels({ provider: onlineState.provider })
      onlineImgModels.value = (r.models || []).map((m) => (typeof m === 'string' ? m : (m.id || m.name || m.model || ''))).filter(Boolean)
      onlineModelsNote.value = r.note || ''
    } catch (e) {
      onlineImgModels.value = []
      onlineModelsNote.value = '模型列表获取失败：' + (e.message || e)
    } finally {
      onlineModelsLoading.value = false
    }
  }

  function recordRecentOnlineModel(m) {
    if (!m) return
    const list = (onlineRecentStore.list || []).filter((x) => x !== m)
    list.unshift(m)
    onlineRecentStore.list = list.slice(0, 5)
  }

  function onlineApplyRatio(r) {
    onlineState.ratio = r
    const pair = (r || '1:1').split(':').map((x) => parseInt(x, 10))
    if (pair.length === 2 && pair[0] && pair[1]) {
      const base = 1024
      const scale = base / Math.min(pair[0], pair[1])
      onlineState.width = Math.round(pair[0] * scale)
      onlineState.height = Math.round(pair[1] * scale)
    }
  }

  function applyOnlinePreset(p) {
    onlineState.sizePreset = p
    const map = { '2K': 2048, '3K': 3072, '4K': 4096 }
    const v = map[p] || 2048
    onlineState.width = v
    onlineState.height = v
  }

  function applyOnlineSize() {
    const s = onlineSizes.find((x) => x.w === onlineState.width)
    if (s) onlineState.height = s.h
  }

  function formatOnlineElapsed(ms) {
    return formatMs(ms)
  }

  async function generateOnline() {
    if (!onlineState.provider) {
      ElMessage.warning('请先选择在线平台')
      return
    }
    if (!onlineState.model) {
      ElMessage.warning('请先选择模型')
      return
    }
    if (!onlineState.prompt.trim()) {
      ElMessage.warning('请先输入提示词')
      return
    }
    if (onlineGenerating.value) return
    onlineGenerating.value = true
    onlineElapsed.value = 0
    onlineModelUsed.value = ''
    results.value = []
    try {
      const r = await t2iOnlineGenerate({
        provider: onlineState.provider,
        model: onlineState.model,
        prompt: onlineState.prompt,
        negative: onlineState.negative,
        width: onlineState.width,
        height: onlineState.height,
        count: onlineState.count,
        seed: onlineState.seed,
        sizePreset: onlineState.sizePreset,
        watermark: onlineState.watermark,
      })
      const images = (r && r.images) || []
      results.value = images
      onlineElapsed.value = (r && r.elapsed_ms) || 0
      onlineModelUsed.value = (r && r.model) || onlineState.model
      recordRecentOnlineModel(onlineState.model)
      ElMessage.success(`在线生成 ${images.length} 张图`)
      const h = pushHistory(genKey.t2i('global'), {
        kind: 'image',
        title: (onlineState.prompt || '在线生成').slice(0, 20),
        preview: (images[0] && images[0].url) || '',
        payload: { images, prompt: onlineState.prompt },
      })
      if (h && t2iHist.value) t2iHist.value.refresh()
      pushGeneration('image', '在线生成', 'done')
    } catch (e) {
      const msg = (e && e.message && e.message !== 'ok') ? e.message : '请检查在线模型 API Key 配置或稍后重试'
      useConfirm().alertError({ title: '在线生成失败', message: msg })
      pushGeneration('image', '在线生成', 'failed', msg)
    } finally {
      onlineGenerating.value = false
    }
  }

  // 批量重新生成所有“在线平台且成功”的历史任务（用其 prompt+params 重新调在线生成，结果落本地）
  async function regenerateOnlineHistory() {
    try {
      const r = await t2iOnlineRegenerateHistory()
      ElMessage.success((r && r.message) || '已提交在线历史重新生成，完成后刷新历史即可看到新图（自动落本地）')
      // 后台跑完后刷新历史画廊，展示新生成（带 local_path）的任务
      setTimeout(() => { if (historyTab.value === 'history') loadHistory(historyPage.value) }, 8000)
    } catch (e) {
      useConfirm().alertError({ title: '提交失败', message: e.message || String(e) })
    }
  }

  // 切换在线平台 → 清空已选模型并自动拉取该平台模型列表
  watch(() => onlineState.provider, (p, old) => {
    if (p && p !== old) {
      onlineState.model = ''
      loadOnlineModels()
    }
  })

  // ---- 模板库（已导入的自定义 ComfyUI 工作流模板，供生成时选用）----
  const templates = ref([])
  const templatesLoading = ref(false)
  async function loadTemplates() {
    try {
      const r = await t2iTemplatesList()
      const all = (r && r.templates) || []
    // t2i 页面只显示「不含 LoadImage 节点」的工作流（文生图专用）。
    // 后端 _normalize_t2i_template 自动判定并写入 scene / has_load_image；
    // 老数据无 scene 时按 has_load_image==false 兜底（向后兼容）。
    const t2iOnly = all.filter((t) => t.mode === 'custom' && (t.scene === 't2i' || !t.has_load_image))
      templates.value = t2iOnly
    } catch (e) {
      templates.value = []
    }
  }

  // ---- 模板管理（预览弹窗 + 删除）：复用 /t2i/templates 详情与删除接口 ----
  // 与图生图对齐：下拉最近使用分组 + 管理弹窗（预览/删除）。
  const templateRecentStore = usePersistedState('wn_t2i_template_recent', { list: [] })
  const templateGroups = computed(() => {
    const all = templates.value
    const recent = (templateRecentStore.list || [])
      .map((id) => all.find((t) => t.id === id))
      .filter(Boolean)
    return { recent, all }
  })
  // 当前选中模板是否含 ResolutionSelector 节点：是则文生图页尺寸控件切换为
  // 比例(COMBO 全名) + 百万像素 + 对齐倍数（由 ComfyUI 自行算 width/height），
  // 而不是标准「长边 × 比例」。优先用后端标记；旧模板无该字段时本地扫描 workflow。
  function _workflowHasRS(tpl) {
    if (!tpl) return false
    if (tpl.has_resolution_selector) return true
    const wf = tpl.workflow
    if (!wf) return false
    let nodes = []
    try {
      const parsed = typeof wf === 'string' ? JSON.parse(wf) : wf
      if (Array.isArray(parsed.nodes)) nodes = parsed.nodes
      else if (parsed && typeof parsed === 'object') nodes = Object.values(parsed)
    } catch (e) {
      return false
    }
    return nodes.some((n) => n && (n.type === 'ResolutionSelector' || n.class_type === 'ResolutionSelector'))
  }
  const tplHasRS = computed(() => {
    if (!state.templateId) return false
    const t = templates.value.find((x) => x.id === state.templateId)
    return _workflowHasRS(t)
  })
  function recordRecentT2iTemplate(id) {
    if (!id) return
    const list = (templateRecentStore.list || []).filter((x) => x !== id)
    list.unshift(id)
    templateRecentStore.list = list.slice(0, 5)
  }
  const { open: confirmTemplate } = useConfirm()
  const templateManagerVisible = ref(false)
  const previewTemplateVisible = ref(false)
  const previewTemplateLoading = ref(false)
  const previewTemplate = ref(null)  // {id, name, scene, node_summary, workflow, ...}
  async function loadTemplateDetail(id) {
    if (!id) return
    previewTemplateLoading.value = true
    previewTemplate.value = null
    try {
      const r = await t2iTemplateDetail(id)
      const tpl = (r && r.template) || null
      if (!tpl) { ElMessage.error('模板不存在或已删除'); return }
      previewTemplate.value = tpl
      previewTemplateVisible.value = true
    } catch (e) {
      ElMessage.error('加载模板详情失败：' + (e.message || e))
    } finally {
      previewTemplateLoading.value = false
    }
  }
  async function deleteT2iTemplate(tpl) {
    if (!tpl || !tpl.id) return
    const ok = await confirmTemplate({
      title: '删除模板',
      message: `确定要删除模板「${tpl.name}」吗？此操作不可撤销，文生图与图生图页面都将不再显示该模板。`,
      confirmText: '删除',
      cancelText: '取消',
      danger: true,
    })
    if (!ok) return
    try {
      await t2iTemplatesDelete(tpl.id)
      ElMessage.success('已删除')
      if (state.templateId === tpl.id) state.templateId = ''
      const recent = (templateRecentStore.list || []).filter((x) => x !== tpl.id)
      templateRecentStore.list = recent
      await loadTemplates()
    } catch (e) {
      ElMessage.error('删除失败：' + (e.message || e))
    }
  }
  function openTemplateManager() {
    templateManagerVisible.value = true
    loadTemplates()
  }

  // ---- 导入自定义 ComfyUI 工作流模板（与图生图共用 shared/composables/useWorkflowImport.js）----
  const wfImport = useWorkflowImport({
    scene: 't2i',
    onImported: loadTemplates,
    onSelect: (id) => { state.templateId = id },
  })

  // 初始加载（服务状态由 useServiceStatus 自动在 activated 时拉取）
  loadDifyConfig()
  // 进页面只取数量预填角标（避免拉 40 张图只为显示一个数字），图片列表等用户点 tab 时再拉
  _loadCounts()
  loadTemplates()
  // 刷新页面后恢复后台进行中的文生图任务进度条（fire-and-forget，不阻塞 setup）
  resumeActiveTask()
  // 初始加载在线平台列表（成功后自动拉取首个平台的模型）
  ;(async () => {
    try {
      const r = await t2iOnlineProviders()
      onlineProviders.value = (r && r.providers) || []
      if (!onlineState.provider && onlineProviders.value.length) {
        onlineState.provider = onlineProviders.value[0].key
        loadOnlineModels()
      }
    } catch (e) { /* 平台列表拉取失败忽略，用户可手动刷新 */ }
  })()

  // 切换 t2i/在线生图（不同 source 不通用）时刷新历史/回收站；
  // 不刷 'current'：本次结果是任务实时累积的，跟 mode 切无关，避免误清
  // 必须放在此处：mode/historyTab/loadHistory/loadTrash 都已定义完
  watch(mode, () => {
    _loadCounts()  // 角标随 type 变化刷新（即使停在 'current' tab 也要刷新）
    if (historyTab.value === 'history') loadHistory(1)
    else if (historyTab.value === 'trash') loadTrash(1)
  })

  __t2iInstance = {
    // 模型 / 常量
    models, resolutions, ratios, styles, orchestrators,
    // 状态
    state,
    // 服务
    services, loadingServices, difyReady, ollamaReady, refreshServices,
    difyBusy, startDify, stopDify,
    showDify, difyForm, saveDify,
    // 生成
    generating, task, results, progressMsg,
    totalCount, doneCount, statusText,
    generate, cancelGenerate, cancelling,
    // 历史 / 回收站
    historyTab, histories, loadingHistory, loadHistory, loadTrash, loadMoreHistory, loadMoreTrash, onHistoryTab,
    // 历史筛选（关键词/模板/排序）
    histSearchInput, histTemplateId, histSort, histFilterActive,
    onHistSearchInput, applyHistSearchNow, clearHistSearch, pickHistTemplate, toggleHistSort, resetHistFilters,
    useHistoryPrompt, deleteHistoryItem, batchDelete, restoreItem, toggleSelect,
    onHistoryCardClick, batchMode, selectedIds,
    historyPage, historyTotal, historyHasNext, historyHasPrev,
    trashItems, trashPage, trashTotal, trashHasNext, trashHasPrev,
    itemPlatform, itemModel,
    // 活跃任务（队列可见性）
    activeQueueCount, isTaskActive, statusLabel, cancelHistoryTask,
    t2iHist, onUseT2iHist,
    // 预览
    previewVisible, previewImages, previewIndex, previewItem, previewSource,
    previewPanel, previewGenInfo, previewPrev, previewNext,
    previewSummary, formatBytes, formatTs, copyPreviewInfo,
    openPreview, imgLoadLog, download, formatMs,
    // 预览「全部图片」胶片条（跨任务）
    previewRail, previewRailIndex, gotoRail,
    // 模式
    mode,
    // 外部「送文生图」提示词预填（创意工坊桥接）
    applyPrefill, consumeT2iPrefill,
    // 进度（阶段 / 节点 / 显存 / 实时面板）
    STAGE_ORDER, STAGE_LABELS, stageNow, stage, stageIndex,
    stageName, stagePercent, stageElapsedText, stageNode, stageModelText,
    stageImageIndex, stageVramText, wfNodeTotal, wfDoneCount, wfStops, overallPercent,
    // 在线生图
    onlineProviders, onlineImgModels, onlineModelsLoading, onlineModelsNote,
    onlineElapsed, onlineModelUsed, onlineGenerating, toggleOnlineOpts,
    onlineRatios, onlineSizes, onlinePresets, onlineState, onlineModelGroups,
    loadOnlineModels, recordRecentOnlineModel, onlineApplyRatio,
    applyOnlinePreset, applyOnlineSize, formatOnlineElapsed, generateOnline,
    regenerateOnlineHistory,
    currentResults: results,
    // 导入模板 / 模板库
    templates, templatesLoading, loadTemplates,
    templateGroups, recordRecentT2iTemplate, tplHasRS,
    templateManagerVisible, openTemplateManager,
    previewTemplateVisible, previewTemplate, previewTemplateLoading,
    loadTemplateDetail, deleteT2iTemplate,
    wfImport,
    importVisible: wfImport.importVisible,
    importSubmitting: wfImport.importSubmitting,
    wfDragOver: wfImport.wfDragOver,
    wfFileInput: wfImport.wfFileInput,
    wfFileName: wfImport.wfFileName,
    importForm: wfImport.importForm,
    clearWfFile: wfImport.clearWfFile,
    onWfFileSelect: wfImport.onWfFileSelect,
    onWfDrop: wfImport.onWfDrop,
    pickWfFile: wfImport.pickWfFile,
    submitImport: wfImport.submitImport,
    // 漫画
    comic, comicStyles, comicGenerating, generateComic,
    comicResults, comicPanels, comicMeta, comicStyleRef, comicProgress, comicNote,
    onRefFiles,
    comicHistoryTab, comicHistories, loadingComicHistory,
    comicHistPage, comicHistSize, comicHistTotal,
    loadComicHistory, onComicHistPageChange, useComicHistory,
  }

  return __t2iInstance
}
