import { ref, reactive, computed, watch, nextTick, onMounted, onBeforeUnmount, onActivated, onDeactivated } from 'vue'
import { ElMessage } from 'element-plus'
import { usePersistedState } from '../../../composables/usePersist.js'
import { useServiceStatus } from '../../../composables/useServiceStatus.js'
import { pushGeneration } from '../../../composables/useDirectorOrb.js'
import { t2iHistory, t2iDelete, t2iRestore, t2iTrash, t2iBatchDelete, t2iOnlineProviders, t2iOnlineModels, t2iTemplatesList, t2iTemplateDetail, t2iTemplatesDelete, t2iEditSource } from '../../../api.js'
import { useConfirm } from '../../../composables/useConfirm.js'
import { subscribeTask } from '../../../ws.js'
import { useTemplateDirty, markTemplateClean } from '../../shared/composables/templateDirtyStore.js'
import { useWorkflowImport } from '../../shared/composables/useWorkflowImport.js'
// 模式定义抽到 constants，供本 composable 与「文生图拖拽投放层」共用（单一数据源）
import { I2I_MODES } from '../constants/i2iModes.js'

let __i2iInstance = null

export function useI2i() {
  if (__i2iInstance) return __i2iInstance

  // ============================================================
  // 模式定义（社区高频 ComfyUI 图片编辑工作流）
  // ============================================================
  const modes = I2I_MODES
  const genModes = ['img2img', 'inpaint', 'outpaint', 'style', 'controlnet']
  const modePersist = usePersistedState('wn_i2i_mode', { mode: 'img2img' })
  const mode = computed({ get: () => modePersist.mode, set: v => modePersist.mode = v })
  const modeTip = computed(() => modes.find(m => m.key === mode.value)?.tip || '')

  function setMode(k) {
    mode.value = k
    const def = { img2img: 0.65, inpaint: 0.75, outpaint: 0.8, style: 0.6, controlnet: 0.6 }
    if (k in def) strength.value = def[k]
    if (k === 'inpaint') nextTick(() => { clearMask() })
  }

  // 持久化参数（与历史遗留 wn_editor_state 兼容，沿用原 key）
  const persist = usePersistedState('wn_editor_state', {
    prompt: '', negative: '', strength: 0.65, steps: 20, cfg: 7.0,
    sampler: 'euler', scheduler: 'normal', seedRandom: true, seed: -1, count: 1,
    scale: 4, denoise: 0.15, feathering: 24, left: 128, top: 128, right: 128, bottom: 128,
    controlType: 'canny', controlWeight: 1.0, ipWeight: 0.8, faceMethod: 'GFPGAN',
  })
  const prompt = computed({ get: () => persist.prompt, set: v => persist.prompt = v })
  const negative = computed({ get: () => persist.negative, set: v => persist.negative = v })
  const strength = computed({ get: () => persist.strength, set: v => persist.strength = v })
  const steps = computed({ get: () => persist.steps, set: v => persist.steps = v })
  const cfg = computed({ get: () => persist.cfg, set: v => persist.cfg = v })
  const sampler = computed({ get: () => persist.sampler, set: v => persist.sampler = v })
  const scheduler = computed({ get: () => persist.scheduler, set: v => persist.scheduler = v })
  const seedRandom = computed({ get: () => persist.seedRandom, set: v => persist.seedRandom = v })
  const seed = computed({ get: () => persist.seed, set: v => persist.seed = v })
  const count = computed({ get: () => persist.count, set: v => persist.count = v })
  const scale = computed({ get: () => persist.scale, set: v => persist.scale = v })
  const denoise = computed({ get: () => persist.denoise, set: v => persist.denoise = v })
  const feathering = computed({ get: () => persist.feathering, set: v => persist.feathering = v })
  const left = computed({ get: () => persist.left, set: v => persist.left = v })
  const top = computed({ get: () => persist.top, set: v => persist.top = v })
  const right = computed({ get: () => persist.right, set: v => persist.right = v })
  const bottom = computed({ get: () => persist.bottom, set: v => persist.bottom = v })
  const controlType = computed({ get: () => persist.controlType, set: v => persist.controlType = v })
  const controlWeight = computed({ get: () => persist.controlWeight, set: v => persist.controlWeight = v })
  const ipWeight = computed({ get: () => persist.ipWeight, set: v => persist.ipWeight = v })
  const faceMethod = computed({ get: () => persist.faceMethod, set: v => persist.faceMethod = v })

  // 编辑任务超时（秒）：默认 30 分钟（1800s），前台“超时(分钟)”控件动态调整；上限 5 小时
  const editTimeoutPersist = usePersistedState('wn_i2i_edit_timeout', { seconds: 1800 })
  const editTimeout = computed({
    get: () => Math.max(30, Math.min(18000, Number(editTimeoutPersist.seconds) || 1800)),
    set: (v) => { editTimeoutPersist.seconds = Math.max(30, Math.min(18000, Number(v) || 1800)) },
  })
  const editTimeoutMinutes = computed({
    get: () => Math.round(editTimeout.value / 60),
    set: (v) => { editTimeout.value = Math.round(Number(v) * 60) },
  })

  const samplers = ['euler', 'euler_ancestral', 'dpmpp_2m', 'dpmpp_2m_sde', 'dpmpp_sde', 'ddim', 'uni_pc']
  const schedulers = ['normal', 'karras', 'exponential', 'simple', 'ddim_uniform']

  // ============================================================
  // 源图 / 风格图（URL/File 状态在 composable，canvas DOM 在组件）
  // ============================================================
  const sourceFile = ref(null)
  const sourceUrl = ref('')
  // 从文生图/在线生图批量拖拽投放：当前源图之外的待处理图片队列
  const sourceQueue = ref([])
  const styleFile = ref(null)
  const styleUrl = ref('')
  const brushSize = ref(48)
  const eraser = ref(false)
  const maskPainted = ref(false)
  const drawing = ref(false)

  // ============================================================
  // 生成 / 反推 / 轮询 / 进度
  // ============================================================
  const generating = ref(false)
  const cancelling = ref(false)
  const results = ref([])
  const compareBefore = ref('')
  const compareAfter = ref('')
  const slider = ref(50)
  const afterClip = computed(() => ({ clipPath: `inset(0 ${100 - slider.value}% 0 0)` }))
  const progressMsg = ref('')
  const progressPercent = ref(0)
  const elapsedMs = ref(0)
  const taskId = ref('')
  let pollTimer = null
  let unsubTask = null
  // 最近一次任务终态：用于生成结束后在进度条上保留状态提示（succeeded 4s 后自动清，failed/cancelled 持续显示）
  const lastTaskStatus = ref(null)  // null | 'succeeded' | 'failed' | 'cancelled'
  let lastStatusTimer = null

  const estCredits = computed(() => {
    if (mode.value === 'upscale') return Math.ceil(scale.value / 2)
    if (mode.value === 'facefix') return 2
    return 2 * (Number(count.value) || 1)
  })

  // 提交编辑（multipart FormData 由组件拼装：需含 sourceFile / mask / 各模式参数）
  async function postEdit(fd) {
    const r = await fetch('/api/v1/t2i/edit', { method: 'POST', body: fd })
    const j = await r.json()
    if (j.code !== 0) throw new Error(j.message || '编辑失败')
    return j.data
  }

  // 组件调用：拼好 FormData 后提交，返回 data（含 task_id 或同步 url）
  async function submitEdit(fd) {
    if (generating.value) return
    // 同 t2i：模板 dirty 阻断（前端 detail.workflow 有未保存的 {{param}} 占位符，
    // 提交只发 template_id 会让后端按 DB 字面量出图，前台参数完全失效）。
    const dirtyStore = useTemplateDirty()
    if (dirtyStore.dirty.value) {
      const tplLabel = dirtyStore.templateName.value || dirtyStore.templateId.value || '当前模板'
      const ok = await useConfirm().open({
        title: '模板有未保存的绑定修改',
        message: `「${tplLabel}」里有未保存的「绑定到前台表单」改动。\n\n` +
                 `如果直接编辑，后端读到的还是 DB 里的旧字面值，绑定不会生效。\n\n` +
                 `请先到模板管理弹窗点「💾 保存」，再回来编辑。`,
        confirmText: '知道了',
        cancelText: '放弃改动',
      })
      if (!ok) markTemplateClean()
      return
    }
    generating.value = true
    cancelling.value = false
    progressMsg.value = '正在提交编辑任务…'
    progressPercent.value = 0
    elapsedMs.value = 0
    taskId.value = ''
    if (lastStatusTimer) { clearTimeout(lastStatusTimer); lastStatusTimer = null }
    lastTaskStatus.value = null
    try {
      const data = await postEdit(fd)
      if (data.task_id) {
        taskId.value = data.task_id
        // 把源图持久化到后端，使历史记录也能做「原图对比」（失败静默，不影响主流程）
        if (sourceFile.value && data.task_id) {
          try { await t2iEditSource(data.task_id, sourceFile.value) } catch (e) { /* 静默 */ }
        }
        progressMsg.value = '任务已提交，正在排队…'
        startPolling()
      } else {
        if (data.url) {
          results.value.unshift({ url: data.url, mode: data.mode, ts: Date.now(), local_path: data.local_path, source_url: sourceUrl.value })
          compareBefore.value = sourceUrl.value
          compareAfter.value = data.url
        }
        ElMessage.success('编辑完成')
        generating.value = false
        pushGeneration('image', '图生图', 'done')
      }
    } catch (e) {
      useConfirm().alertError({ title: '编辑失败', message: e.message || String(e) })
      generating.value = false
    }
  }

  function startPolling() {
    stopPolling()
    pollTimer = setInterval(async () => {
      try {
        const r = await fetch('/api/v1/t2i/tasks/' + taskId.value)
        const j = await r.json()
        if (j.code !== 0) return
        const t = (j.data && j.data.task) || j.data || {}
        progressPercent.value = Math.min(99, t.progress || 0)
        progressMsg.value = t.progress_msg || '处理中…'
        if (t.status === 'succeeded' || t.status === 'completed') {
          stopPolling()
          lastTaskStatus.value = 'succeeded'
          if (lastStatusTimer) clearTimeout(lastStatusTimer)
          lastStatusTimer = setTimeout(() => { lastTaskStatus.value = null; lastStatusTimer = null }, 4000)
          const imgs = (t.result && t.result.images) || (t.result && t.result.url ? [{ url: t.result.url }] : [])
          for (const img of imgs) {
            results.value.unshift({ url: img.url, mode: t.params?.mode || mode.value, ts: t.finished_at || Date.now(), local_path: img.local_path || img.local_path, source_url: sourceUrl.value })
          }
          if (imgs.length && imgs[0].url) {
            compareBefore.value = sourceUrl.value
            compareAfter.value = imgs[0].url
          }
          ElMessage.success(`编辑完成（${imgs.length} 张）`)
          generating.value = false
          loadHistory()
          pushGeneration('image', '图生图', 'done')
        } else if (t.status === 'failed') {
          stopPolling()
          lastTaskStatus.value = 'failed'
          // 生图报错改用「必须点确定」的弹窗（ComfyUI node_errors 很长，toast 看不清）
          useConfirm().alertError({
            title: '编辑失败',
            message: (t.result && t.result.note) || t.error_message
              || ('生成失败（任务状态：' + (t.status || 'unknown') + '）'),
          })
          generating.value = false
        } else if (t.status === 'cancelled') {
          stopPolling()
          lastTaskStatus.value = 'cancelled'
          progressMsg.value = '已取消'
          generating.value = false
        }
      } catch { /* polling error, ignore */ }
    }, 1500)
    // WebSocket 订阅（实时进度）
    if (taskId.value) {
      unsubTask = subscribeTask(taskId.value, (t) => {
        const tt = (t && t.task) || t || {}
        progressPercent.value = Math.min(99, tt.progress || 0)
        progressMsg.value = tt.progress_msg || '处理中…'
      })
    }
  }

  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
    if (unsubTask) { try { unsubTask() } catch {}; unsubTask = null }
  }

  async function stopGenerate() {
    if (!taskId.value || !generating.value) return
    cancelling.value = true
    try {
      await fetch('/api/v1/t2i/tasks/' + taskId.value + '/stop', { method: 'POST' })
      stopPolling()
      ElMessage.info('已取消生成')
      generating.value = false
    } catch (e) {
      ElMessage.error('取消失败：' + (e.message || e))
    }
  }

  // ---- 提示词反推（two-stage 在线）----
  const reverseResult = ref(null)            // 最近一次完整结果（draft/final/结构化/rid）
  const reverseLoading = ref(false)
  const reverseLanguage = usePersistedState('wn_i2i_rev_lang', { v: 'zh' })
  const reverseDetail = usePersistedState('wn_i2i_rev_detail', { v: 'standard' })
  const reverseStylePreset = usePersistedState('wn_i2i_rev_style', { v: 'general' })
  const reverseHistory = ref([])             // 反推历史记录列表
  // 两阶段模型覆盖（持久化；空 = 用设置页默认在线模型）。不准降级/不准本地。
  const reverseVisionModel = usePersistedState('wn_i2i_rev_vision_model', { v: '' })
  const reverseTextModel = usePersistedState('wn_i2i_rev_text_model', { v: '' })
  // 可选在线模型列表（来自 /creative/models，与创作工作台同源）
  const reverseModelOptions = ref([])
  const reverseVisionOptions = ref([])
  const reverseTextOptions = ref([])
  // 反推「最近使用」按阶段（类型）分别记忆，避免视觉/文本混在同一列表里
  const reverseVisionRecentStore = usePersistedState('wn_i2i_rev_vision_recent', { list: [] })
  const reverseTextRecentStore = usePersistedState('wn_i2i_rev_text_recent', { list: [] })
  const reverseModelLoading = ref(false)
  const reverseModelNote = ref('')
  async function loadReverseModels() {
    reverseModelLoading.value = true
    reverseModelNote.value = ''
    try {
      // 对口端点：/t2i/reverse/models 返回 {vision_models, text_models, all_models,
      // vision_default, text_default, note}，与反推两阶段一一对应。
      const r = await fetch('/api/v1/t2i/reverse/models')
      const j = await r.json()
      if (j.code === 0 && j.data) {
        const d = j.data
        reverseVisionOptions.value = d.vision_models || []
        reverseTextOptions.value = d.text_models || []
        reverseModelOptions.value = d.all_models || []
        reverseModelNote.value = d.note || ''
        // 智能默认（仅首次未显式选择时）：
        //  阶段1 优先用后端给的 vision_default（视觉列表首项，真实能看图的模型），
        //  避免默认回落到纯文本/绘图模型导致「看图」必然失败；
        //  阶段2 优先用 text_default（文本 LLM 账号的模型，如 deepseek）。
        if (!reverseVisionModel.v) {
          reverseVisionModel.v = (d.vision_default || reverseVisionOptions.value[0] || '').trim()
        }
        if (!reverseTextModel.v) {
          reverseTextModel.v = (d.text_default || reverseTextOptions.value[0] || '').trim()
        }
      }
    } catch (e) { /* 列表拉取失败不阻断反推 */ }
    finally { reverseModelLoading.value = false }
  }
  // 最近使用：只保留仍存在于当前可选列表中的模型（模型列表变更后过期的自动隐藏）
  const reverseVisionRecent = computed(() =>
    (reverseVisionRecentStore.list || []).filter((m) => reverseVisionOptions.value.includes(m)))
  const reverseTextRecent = computed(() =>
    (reverseTextRecentStore.list || []).filter((m) => reverseTextOptions.value.includes(m)))
  function recordReverseRecent() {
    const v = (reverseVisionModel.v || '').trim()
    const t = (reverseTextModel.v || '').trim()
    if (v) { const l = (reverseVisionRecentStore.list || []).filter((x) => x !== v); l.unshift(v); reverseVisionRecentStore.list = l.slice(0, 5) }
    if (t) { const l = (reverseTextRecentStore.list || []).filter((x) => x !== t); l.unshift(t); reverseTextRecentStore.list = l.slice(0, 5) }
  }

  // 运行窗口（思考流）状态：驱动底部流式面板
  const reverseRun = ref({ running: false, stages: [], result: null, error: null })
  function _reverseStage(stage) {
    let s = reverseRun.value.stages.find(x => x.stage === stage)
    if (!s) { s = { stage, kind: '', model: '', status: 'running', text: '', reasoning: '', usage: {}, draft: null, final: null }; reverseRun.value.stages.push(s) }
    return s
  }
  function _handleReverseEvent(ev) {
    switch (ev.type) {
      case 'stage_start': {
        const s = _reverseStage(ev.stage); s.kind = ev.kind; s.model = ev.model; s.status = 'running'; s.text = ''; s.reasoning = ''
        break
      }
      case 'delta': { _reverseStage(ev.stage).text += ev.content; break }
      case 'reasoning': { _reverseStage(ev.stage).reasoning += ev.content; break }
      case 'stage_done': {
        const s = _reverseStage(ev.stage); s.status = 'done'; s.model = ev.model || s.model
        s.usage = ev.usage || {}; if (ev.draft) s.draft = ev.draft; if (ev.final) s.final = ev.final
        break
      }
      case 'result': {
        reverseRun.value.result = ev
        const f = ev.final || {}
        prompt.value = f.final_prompt || ev.draft?.prompt || ''
        negative.value = f.final_negative || ev.draft?.negative_prompt || negative.value
        reverseResult.value = { final_prompt: prompt.value, final_negative: negative.value, ...ev }
        break
      }
      case 'done': {
        reverseRun.value.running = false
        loadReverseHistory()
        recordReverseRecent()
        if (!reverseRun.value.error) ElMessage.success('反推完成（阶段1 视觉初稿 → 阶段2 文本润色）')
        break
      }
      case 'error': {
        reverseRun.value.error = ev.message || '反推失败'
        reverseRun.value.running = false
        _reverseStage(ev.stage || 1).status = 'failed'
        break
      }
    }
  }

  async function reversePrompt(file) {
    if (!file) { ElMessage.warning('请先上传参考图'); return }
    reverseLoading.value = true
    reverseRun.value = { running: true, stages: [], result: null, error: null }
    try {
      const fd = new FormData()
      fd.append('image', file)
      fd.append('language', reverseLanguage.v)
      fd.append('detail', reverseDetail.v)
      fd.append('style_preset', reverseStylePreset.v)
      fd.append('vision_model', reverseVisionModel.v || '')
      fd.append('text_model', reverseTextModel.v || '')
      const resp = await fetch('/api/v1/t2i/reverse', { method: 'POST', body: fd })
      if (!resp.ok) {
        let msg = '反推失败（HTTP ' + resp.status + '）'
        try { const t = await resp.text(); if (t) msg += '：' + t.slice(0, 200) } catch (e) {}
        throw new Error(msg)
      }
      const reader = resp.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buf = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        let idx
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          const raw = buf.slice(0, idx); buf = buf.slice(idx + 2)
          const line = raw.trim()
          if (line.startsWith('data:')) {
            const payload = line.slice(5).trim()
            if (!payload) continue
            try { _handleReverseEvent(JSON.parse(payload)) } catch (e) { /* 跳过坏帧 */ }
          }
        }
      }
      if (reverseRun.value.error && !reverseRun.value.result) {
        // result 事件可能因为阶段2 失败回退而仍产生 -> 仅 error 为真时弹窗
        throw new Error(reverseRun.value.error)
      }
    } catch (e) {
      reverseRun.value.error = e.message || String(e)
      reverseRun.value.running = false
      useConfirm().alertError({ title: '反推失败', message: reverseRun.value.error || '未知错误' })
    } finally {
      reverseLoading.value = false
    }
  }

  async function loadReverseHistory() {
    try {
      const r = await fetch('/api/v1/t2i/reverse/history?limit=50')
      const j = await r.json()
      if (j.code === 0) reverseHistory.value = j.data.items || []
    } catch (e) { /* 历史加载失败不阻塞主流程 */ }
  }

  async function deleteReverseRecord(rid) {
    try {
      const r = await fetch('/api/v1/t2i/reverse/history/' + rid, { method: 'DELETE' })
      const j = await r.json()
      if (j.code === 0) {
        reverseHistory.value = reverseHistory.value.filter(x => x.rid !== rid)
        if (reverseResult.value && reverseResult.value.rid === rid) reverseResult.value = null
        ElMessage.success('已删除反推记录')
      }
    } catch (e) { useConfirm().alertError({ title: '删除失败', message: e.message || String(e) }) }
  }

  // ============================================================
  // 生成方式（本地 ComfyUI / 在线平台）+ 在线图生图（阶段2 骨架）
  // ============================================================
  const methodPersist = usePersistedState('wn_i2i_gen_method', { method: 'local' })
  const genMethod = computed({ get: () => methodPersist.method, set: v => methodPersist.method = v })
  function setGenMethod(k) { genMethod.value = k }

  const onlineProviders = ref([])
  const onlineImgModels = ref([])
  const onlineModelsLoading = ref(false)
  const onlineModelsNote = ref('')
  const onlineElapsed = ref(0)
  const onlineModelUsed = ref('')
  const onlineGenerating = ref(false)
  const toggleOnlineOpts = ref(false)
  const onlineRatios = ['1:1', '16:9', '9:16', '4:3', '3:4', '3:2', '2:3', '21:9']
  const onlineSizes = [
    { label: '1K', w: 1024, h: 1024 },
    { label: '2K', w: 2048, h: 2048 },
    { label: '720p', w: 1280, h: 720 },
    { label: '1080p', w: 1920, h: 1080 },
    { label: '1440p', w: 2560, h: 1440 },
  ]
  const onlinePresets = ['2K', '3K', '4K']
  const onlineRecentStore = usePersistedState('wn_i2i_online_recent', { list: [] })
  const onlineState = usePersistedState('wn_i2i_online_state', {
    provider: '', model: '', prompt: '', negative: '', ratio: '1:1',
    sizePreset: '', width: 1024, height: 1024, count: 1, seed: -1, watermark: false,
  })
  const onlineModelGroups = computed(() => {
    const recent = (onlineRecentStore.list || []).filter((m) => onlineImgModels.value.includes(m))
    const rest = onlineImgModels.value.filter((m) => !(onlineRecentStore.list || []).includes(m))
    return { recent, rest }
  })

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

  // 在线图生图：调 /t2i/online/edit（后端 stub：真实引擎接入中，诚实返回 note，不假装出图）
  async function generateOnlineEdit() {
    if (!onlineState.provider) { ElMessage.warning('请先选择在线平台'); return }
    if (!onlineState.model) { ElMessage.warning('请先选择模型'); return }
    if (!sourceFile.value) { ElMessage.warning('请先上传源图'); return }
    if (!onlineState.prompt.trim()) { ElMessage.warning('请先输入提示词'); return }
    if (onlineGenerating.value) return
    onlineGenerating.value = true
    onlineElapsed.value = 0
    onlineModelUsed.value = ''
    const t0 = Date.now()
    try {
      const fd = new FormData()
      fd.append('image', sourceFile.value)
      fd.append('prompt', onlineState.prompt)
      fd.append('negative', onlineState.negative || '')
      fd.append('provider', onlineState.provider)
      fd.append('model', onlineState.model)
      fd.append('width', String(onlineState.width))
      fd.append('height', String(onlineState.height))
      fd.append('count', String(onlineState.count))
      fd.append('seed', String(onlineState.seed))
      fd.append('strength', String(strength.value))
      if (onlineState.sizePreset) fd.append('size_preset', onlineState.sizePreset)
      if (onlineState.watermark) fd.append('watermark', '1')
      const r = await fetch('/api/v1/t2i/online/edit', { method: 'POST', body: fd })
      const j = await r.json()
      onlineElapsed.value = Date.now() - t0
      if (j.code !== 0) throw new Error(j.message || '在线图生图失败')
      const data = j.data || {}
      if (data.note) {
        ElMessage.info('在线图生图：' + data.note)
        pushGeneration('image', '在线图生图', 'skipped')
      } else {
        const images = data.images || []
        for (const img of images) {
          results.value.unshift({ url: img.url, mode: 'online', ts: Date.now(), local_path: img.local_path || img.url })
        }
        onlineModelUsed.value = data.model || onlineState.model
        recordRecentOnlineModel(onlineState.model)
        ElMessage.success(`在线图生图 ${images.length} 张`)
        loadHistory()
        pushGeneration('image', '在线图生图', 'done')
      }
    } catch (e) {
      useConfirm().alertError({ title: '在线图生图失败', message: e.message || String(e) })
      pushGeneration('image', '在线图生图', 'failed', e.message || '')
    } finally {
      onlineGenerating.value = false
    }
  }

  // ============================================================
  // 历史 + 回收站 + 复用 + 标记（后端复用 /t2i/tasks，编辑任务 source 默认 local）
  // ============================================================
  // 默认 'current'：打开图生图先看「本次结果」；历史/回收站切到对应 tab 时按需懒加载
  const historyTab = ref('current')
  const loadingHistory = ref(false)
  const historyPage = ref(1)
  const historyTotal = ref(0)
  const historyHasNext = ref(false)
  const historyHasPrev = ref(false)
  const historyItems = ref([])
  const trashItems = ref([])
  const trashPage = ref(1)
  const trashTotal = ref(0)
  const trashHasNext = ref(false)
  const trashHasPrev = ref(false)
  // 每批加载条数：配合「加载更多」无限累加，做到有多少结果就展示多少（无上限截断）
  const HISTORY_BATCH = 40
  const batchMode = ref(false)
  const selectedIds = ref([])

  // —— 历史筛选：关键词搜索 + 工作流模板 + 排序（服务端筛选，与「加载更多」分页兼容）——
  // 状态上提至 composable，防抖/加载逻辑在此处理；展示由共享组件 HistoryFilterBar 负责。
  const histSearchInput = ref('')
  const histSearch = ref('')
  const histTemplateId = ref('')
  const histSort = ref('newest')
  let histSearchTimer = null
  const histFilterActive = computed(() => !!(histSearch.value || histTemplateId.value || histSort.value !== 'newest'))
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
    if (v !== histSearch.value) { histSearch.value = v; loadHistory(1) }
  }
  function clearHistSearch() {
    clearTimeout(histSearchTimer)
    histSearchInput.value = ''
    if (histSearch.value) { histSearch.value = ''; loadHistory(1) }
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

  function itemModel(h) {
    if (!h) return ''
    return h.params?.checkpoint || h.params?.template?.name || h.result?.model || ''
  }
  function itemPlatform(h) {
    if (!h) return '本地 ComfyUI'
    return h.source === 'online' ? '在线平台' : '本地 ComfyUI'
  }

  // i2i 页：本地 ComfyUI → 'local'、在线平台 → 'online'，结合 type_prefix='i2i' 查询
  function currentSource() {
    return genMethod.value === 'online' ? 'online' : 'local'
  }
  // 只取历史/回收站的数量（不进 tab 也预填角标，零图片数据带宽）。
  // 后端 count_only=1 跳过 items 拉取与 JSON 解析，仅 SELECT COUNT(*)，
  // 避免 onMounted 拉 40 张图只为显示一个数字。
  async function _loadCounts() {
    try {
      const type = 'i2i_' + mode.value
      const src = currentSource()
      const [hr, tr] = await Promise.all([
        t2iHistory(1, 1, '', src, type, '', true),
        t2iTrash(1, 1, src, type, '', true),
      ])
      historyTotal.value = (hr && hr.pagination && Number(hr.pagination.total)) || 0
      trashTotal.value = (tr && tr.pagination && Number(tr.pagination.total)) || 0
    } catch (e) {
      // 角标预取失败静默（下次切 tab 会重取完整数据，角标也会被一并刷新）
    }
  }
  // 把后端 type（i2i_<mode>）转成中文模式名，供历史卡片标签展示
  function modeLabelOf(it) {
    const t = it.type || ''
    const m = t.startsWith('i2i_') ? t.slice(4) : (it.params?.mode || '')
    const found = (I2I_MODES || []).find((x) => x.key === m)
    return found ? found.label : (m || '')
  }

  async function loadHistory(page = 1, append = false) {
    loadingHistory.value = true
    try {
      // 后端按精确 type='i2i_<mode>' 过滤当前子页签（如扩图=outpaint / 高清放大=upscale），
      // 不再用前缀 'i2i' 拉全量（否则扩图页签会混入高清放大等结果）
      const r = await t2iHistory(page, HISTORY_BATCH, '', currentSource(), 'i2i_' + mode.value, '', false, histSearch.value, histTemplateId.value, histSort.value === 'oldest' ? 'asc' : '')
      // 保留 queued/running/processing/retrying 状态任务（尚未出图，images 为空），
      // 让用户能看到"正在排队/生成中"的任务并可直接取消（与 t2i 侧一致）
      const items = (r.items || []).filter((it) => {
        const s = it.status || ''
        if (['queued', 'running', 'processing', 'retrying'].includes(s)) return true
        return (it.images || []).length || it.result?.url
      })
      historyItems.value = append ? historyItems.value.concat(items) : items
      const pg = r.pagination || {}
      historyPage.value = Number(pg.page) || page
      historyTotal.value = Number(pg.total) || items.length
      historyHasNext.value = !!pg.has_next
    } catch (e) {
      if (!append) historyItems.value = []
      ElMessage.error('加载历史失败：' + (e.message || e))
    } finally {
      loadingHistory.value = false
    }
  }

  // ---- 活跃任务（队列可见性，与 t2i 侧一致）----
  const I2I_ACTIVE = new Set(['queued', 'running', 'processing', 'retrying'])
  const I2I_STATUS_LABELS = { queued: '排队中', running: '生成中', processing: '生成中', retrying: '重试中' }
  const i2iActiveCount = computed(() => historyItems.value.filter(h => I2I_ACTIVE.has(h.status || '')).length)
  function isI2iActive(h) { return I2I_ACTIVE.has((h || {}).status || '') }
  function i2iStatusLabel(s) { return I2I_STATUS_LABELS[s] || s || '未知' }
  async function cancelI2iTask(h) {
    try {
      await t2iCancel(h.task_id)
      ElMessage.success('已取消：' + (h.task_id || '').slice(0, 8))
      loadHistory(historyPage.value)
    } catch (e) {
      ElMessage.error('取消失败：' + (e.message || e))
    }
  }

  async function loadTrash(page = 1, append = false) {
    loadingHistory.value = true
    try {
      const r = await t2iTrash(page, HISTORY_BATCH, currentSource(), 'i2i_' + mode.value, '')
      const items = (r.items || [])
      trashItems.value = append ? trashItems.value.concat(items) : items
      const pg = r.pagination || {}
      trashPage.value = Number(pg.page) || page
      trashTotal.value = Number(pg.total) || 0
      trashHasNext.value = !!pg.has_next
    } catch (e) {
      if (!append) trashItems.value = []
      ElMessage.error('加载回收站失败：' + (e.message || e))
    } finally {
      loadingHistory.value = false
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
    // 'current'：results 已在内存，无需加载
  }
  // 切生成方式（本地 ↔ 在线）时刷新历史/回收站
  watch(genMethod, () => {
    _loadCounts()  // 角标随 source/type 变化刷新
    if (historyTab.value === 'history') loadHistory(1)
    else if (historyTab.value === 'trash') loadTrash(1)
  })
  // 切图生图模式（扩图/高清放大/局部重绘…）时刷新历史/回收站（按当前 mode 过滤）
  watch(mode, () => {
    _loadCounts()  // 角标随 mode 变化刷新
    if (historyTab.value === 'history') loadHistory(1)
    else if (historyTab.value === 'trash') loadTrash(1)
  })

  function useHistoryPrompt(item) {
    if (!item) return
    const p = item.params || {}
    if (item.prompt) prompt.value = item.prompt
    if (item.negative || p.negative) negative.value = item.negative || p.negative || ''
    if (p.strength) strength.value = p.strength
    if (p.steps) steps.value = p.steps
    if (p.cfg) cfg.value = p.cfg
    if (p.sampler) sampler.value = p.sampler
    if (p.scheduler) scheduler.value = p.scheduler
    if (p.mode && modes.find(m => m.key === p.mode)) mode.value = p.mode
    ElMessage.success('已载入历史参数，可重新编辑')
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
    else openPreview(h)
  }

  function useAsSource(item) {
    let url = ''
    if (item.url) url = item.url
    else if (item.images && item.images.length) url = item.images[0].url
    else if (item.result && item.result.url) url = item.result.url
    if (!url) { ElMessage.warning('无法获取图片'); return }
    fetch(url).then(r => r.blob()).then(b => {
      const f = new File([b], 'history.png', { type: 'image/png' })
      sourceFile.value = f; sourceUrl.value = URL.createObjectURL(f)
      compareBefore.value = sourceUrl.value
      ElMessage.success('已载入为源图')
    }).catch(() => ElMessage.error('载入失败'))
  }

  function setSourceQueue(items) {
    sourceQueue.value = (items || []).filter(it => it && it.url)
    if (sourceQueue.value.length) ElMessage.info(`已载入 ${sourceQueue.value.length} 张图为后续待处理`)
  }

  function shiftSourceQueue() {
    const next = sourceQueue.value.shift()
    if (next) useAsSource(next)
  }

  function clearMask() {
    // 由组件实现（需访问 canvas DOM）；composable 仅重置状态
    maskPainted.value = false
  }

  // ============================================================
  // 预览增强（与 t2i 预览弹窗接口对齐，支持 local_path 复制/打开）
  // ============================================================
  const previewVisible = ref(false)
  const previewItem = ref(null)
  const previewMeta = ref(null)
  const previewIndex = ref(0)
  const previewSource = ref(null)   // 原图 URL（用于「原图对比」；当前结果取 source_url，历史取 params.source_url）
  const previewFullItem = ref(null) // 完整原始项（含 prompt/negative/params/source_url），供弹窗展示
  const previewImages = computed(() => {
    if (previewMeta.value) {
      const h = previewMeta.value
      if (h.images && h.images.length) return h.images.map(img => ({ url: img.url, local_path: img.local_path, seed: img.seed, width: img.width, height: img.height, size_bytes: img.size_bytes, mtime: img.mtime }))
      if (h.url) return [{ url: h.url, local_path: h.local_path, size_bytes: h.size_bytes, mtime: h.mtime }]
      if (h.result && h.result.url) return [{ url: h.result.url, local_path: h.result.local_path, size_bytes: h.result.size_bytes, mtime: h.result.mtime }]
    }
    if (previewItem.value) return [{ url: previewItem.value.url, local_path: previewItem.value.local_path, size_bytes: previewItem.value.size_bytes, mtime: previewItem.value.mtime }]
    return []
  })
  const previewFullPrompt = computed(() => {
    if (previewMeta.value) return previewMeta.value.prompt || ''
    return prompt.value
  })
  const previewGenInfo = computed(() => {
    if (previewMeta.value) {
      const h = previewMeta.value
      return { params: h.params || {}, result: h.result || {} }
    }
    return { params: { mode: mode.value, strength: strength.value, steps: steps.value, cfg: cfg.value, sampler: sampler.value, scheduler: scheduler.value }, result: {} }
  })

  function openPreview(item, meta) {
    if (meta) {
      previewMeta.value = meta
      previewIndex.value = 0
      previewItem.value = previewImages.value[0] || item
    } else {
      previewMeta.value = null
      // 形态归一化：当前结果是 {url, mode, ts, local_path}，历史/回收站是
      // {images:[{url, local_path, seed, width, height}], ...}。
      // 旧代码直接把 item 赋值给 previewItem，导致点历史时 previewItem.url 是
      // undefined → 弹窗大图 src 无效，浏览器只渲染 alt="预览" + 破损图标，
      // 而 @error 不会触发（src 无效不产生 load/error 事件），
      // imgLoadLog 兜底 SVG 也不会换上。修法是统一取首张图片对象。
      const firstImg = (item.images && item.images[0]) || item
      previewItem.value = firstImg
    }
    // 完整原始项：供弹窗读取 prompt / negative / params / source_url
    previewFullItem.value = meta || item || null
    // 解析原图 URL（用于「原图对比」）：
    // 历史项从 params/result.source_url 取；本次结果（无 task_id/params/result）回退到当前会话源图。
    // 历史无 source_url 时不能 fallback 到 sourceUrl.value（否则会用错图对比）。
    const it = meta || item
    const isHistoryItem = !!(it && (it.task_id || it.params || it.result))
    previewSource.value = (it && (
      it.source_url ||
      (it.params && it.params.source_url) ||
      (it.result && it.result.source_url)
    )) || (isHistoryItem ? null : sourceUrl.value) || null
    previewVisible.value = true
  }

  function previewPrev() { if (previewIndex.value > 0) previewIndex.value-- }
  function previewNext() { if (previewIndex.value < previewImages.value.length - 1) previewIndex.value++ }

  function onPreviewKey(e) {
    if (!previewVisible.value) return
    if (e.key === 'ArrowLeft') previewPrev()
    else if (e.key === 'ArrowRight') previewNext()
  }

  async function copyPrompt(text) {
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      ElMessage.success('提示词已复制到剪贴板')
    } catch {
      ElMessage.error('复制失败，请手动复制')
    }
  }

  function download(item) {
    let url = ''
    if (item.url) url = item.url
    else if (item.images && item.images.length) url = item.images[0].url
    if (!url) return
    const a = document.createElement('a'); a.href = url; a.download = 'edit.png'; a.click()
    ElMessage.success('已开始下载')
  }

  function formatMs(ms) { return ms ? (ms / 1000).toFixed(1) + 's' : '' }

  function imgLoadLog(item, ok, ev) {
    if (!ok && ev && ev.target && !ev.target.dataset.i2iFallback) {
      ev.target.dataset.i2iFallback = '1'
      ev.target.src = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='240' height='240'%3E%3Crect width='240' height='240' fill='%232a2e38'/%3E%3Cg fill='none' stroke='%237a8194' stroke-width='6'%3E%3Crect x='72' y='84' width='96' height='74' rx='8'/%3E%3Ccircle cx='96' cy='108' r='9'/%3E%3Cpath d='M80 156 L112 126 L134 144 L152 126 L164 156'/%3E%3C/g%3E%3Ctext x='120' y='198' fill='%237a8194' font-size='15' text-anchor='middle' font-family='sans-serif'%3E图片加载失败%3C/text%3E%3C/svg%3E"
    }
  }

  // ============================================================
  // 服务状态
  // ============================================================
  const { services, ollamaReady } = useServiceStatus()
  const comfyuiReady = computed(() => !!services.value?.comfyui?.ready)

  // ============================================================
  // 生命周期
  // ============================================================
  // ---- 本地 ComfyUI 工作流模板（导入的自定义工作流：按名称排序 + 最近使用记忆）----
  const i2iTemplateState = usePersistedState('wn_i2i_template', { id: '' })
  const i2iTemplateId = computed({
    get: () => i2iTemplateState.id,
    set: (v) => { i2iTemplateState.id = v || '' },
  })
  const i2iTemplateRecentStore = usePersistedState('wn_i2i_template_recent', { list: [] })
  const i2iTemplates = ref([])
  const i2iTemplatesLoading = ref(false)
  // 全局自研确认弹窗（替代浏览器原生 confirm，AGENTS.md UI 铁律）
  const { open: confirmDialog } = useConfirm()

  async function loadI2iTemplates() {
    i2iTemplatesLoading.value = true
    try {
      const r = await t2iTemplatesList()
      const all = (r && r.templates) || []
      // i2i 页面只显示「含 LoadImage 节点」的工作流（源图注入点）
      // 后端 _normalize_t2i_template 自动判定并写入 scene / has_load_image；
      // 老数据无 scene 时用 has_load_image 兜底。
      const i2iOnly = all.filter((t) => t.mode === 'custom' && (t.scene === 'i2i' || t.has_load_image))
      // 按模板名称排序（中文 Locale）
      i2iOnly.sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), 'zh'))
      i2iTemplates.value = i2iOnly
    } catch (e) {
      i2iTemplates.value = []
    } finally {
      i2iTemplatesLoading.value = false
    }
  }
  function recordRecentI2iTemplate(id) {
    if (!id) return
    const list = (i2iTemplateRecentStore.list || []).filter((x) => x !== id)
    list.unshift(id)
    i2iTemplateRecentStore.list = list.slice(0, 5)
  }
  const i2iTemplateGroups = computed(() => {
    const all = i2iTemplates.value
    const recent = (i2iTemplateRecentStore.list || [])
      .map((id) => all.find((t) => t.id === id))
      .filter(Boolean)
    return { recent, all }
  })

  // ---- 模板管理（预览弹窗 + 删除）：后端 GET /t2i/templates/{id} 与 DELETE /t2i/templates ----
  // 模板管理弹窗 UI 已抽到共享组件 TemplateManagerModal（src/modules/shared/components），此处只暴露状态/方法。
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

  async function deleteI2iTemplate(tpl) {
    if (!tpl || !tpl.id) return
    const ok = await confirmDialog({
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
      // 同步：清掉当前选中（若就是这个）+ 从最近使用里移除
      if (i2iTemplateId.value === tpl.id) i2iTemplateId.value = ''
      const recent = (i2iTemplateRecentStore.list || []).filter((x) => x !== tpl.id)
      i2iTemplateRecentStore.list = recent
      await loadI2iTemplates()
    } catch (e) {
      ElMessage.error('删除失败：' + (e.message || e))
    }
  }

  // ---- 导入自定义图生图工作流（与文生图共用 shared/composables/useWorkflowImport.js）----
  // 模板库与文生图同一份（后端 settings.t2iTemplates，mode=custom），导入一次两边都能选到。
  const i2iWfImport = useWorkflowImport({
    scene: 'i2i',
    onImported: loadI2iTemplates,
    onSelect: (id) => { i2iTemplateId.value = id },
  })

  onMounted(() => {
    window.addEventListener('keydown', onPreviewKey)
    // 进页面只取数量预填角标（避免拉 40 张图只为显示一个数字），图片列表等用户点 tab 时再拉
    _loadCounts()
    loadI2iTemplates()
    // 预拉在线平台列表（切到在线模式时即可直接选模型）
    ;(async () => {
      try {
        const r = await t2iOnlineProviders()
        onlineProviders.value = (r && r.providers) || []
        if (onlineProviders.value.length) {
          if (!onlineState.provider) onlineState.provider = onlineProviders.value[0].key
          if (!onlineImgModels.value.length) loadOnlineModels()
        }
      } catch (e) { /* 平台列表拉取失败忽略，用户可手动刷新 */ }
    })()
  })

  // 切换在线平台 → 清空已选模型并自动拉取该平台模型列表
  watch(() => onlineState.provider, (p, old) => {
    if (p && p !== old) {
      onlineState.model = ''
      loadOnlineModels()
    }
  })

  onBeforeUnmount(() => {
    window.removeEventListener('keydown', onPreviewKey)
    stopPolling()
  })

  onActivated(() => {
    if (taskId.value && generating.value) startPolling()
  })

  onDeactivated(() => {
    stopPolling()
  })

  __i2iInstance = {
    // 模式
    modes, genModes, mode, modeTip, setMode,
    // 参数
    prompt, negative, strength, steps, cfg, sampler, scheduler, seedRandom, seed, count,
    scale, denoise, feathering, left, top, right, bottom, controlType, controlWeight, ipWeight, faceMethod,
    samplers, schedulers,
    // 源图/蒙版
    sourceFile, sourceUrl, sourceQueue, styleFile, styleUrl, brushSize, eraser, maskPainted, drawing, clearMask,
    // 生成/进度
    generating, cancelling, results, compareBefore, compareAfter, slider, afterClip,
    progressMsg, progressPercent, elapsedMs, taskId, estCredits, lastTaskStatus,
    submitEdit, startPolling, stopPolling, stopGenerate, reversePrompt, editTimeout, editTimeoutMinutes,
    // 提示词反推（two-stage 在线）
    reverseResult, reverseLoading, reverseLanguage, reverseDetail, reverseStylePreset,
    reverseVisionModel, reverseTextModel, reverseModelOptions, reverseVisionOptions,
    reverseTextOptions, reverseVisionRecent, reverseTextRecent, reverseModelLoading,
    reverseModelNote, loadReverseModels, reverseRun,
    reverseHistory, loadReverseHistory, deleteReverseRecord,
    // 生成方式 + 在线图生图（阶段2）
    genMethod, setGenMethod,
    // 本地 ComfyUI 模板（导入的自定义工作流）
    i2iTemplates, i2iTemplateId, i2iTemplateGroups, loadI2iTemplates, recordRecentI2iTemplate,
    i2iTemplatesLoading, i2iWfImport,
    // 模板管理（预览 + 删除）
    templateManagerVisible, openTemplateManager: () => { templateManagerVisible.value = true; loadI2iTemplates() },
    previewTemplateVisible, previewTemplateLoading, previewTemplate,
    loadTemplateDetail, deleteI2iTemplate,
    onlineProviders, onlineImgModels, onlineModelsLoading, onlineModelsNote,
    onlineElapsed, onlineModelUsed, onlineGenerating, toggleOnlineOpts,
    onlineRatios, onlineSizes, onlinePresets, onlineState, onlineModelGroups,
    loadOnlineModels, recordRecentOnlineModel, onlineApplyRatio, applyOnlinePreset, applyOnlineSize, generateOnlineEdit,
    // 历史/回收站
    historyTab, loadingHistory, historyPage, historyTotal, historyHasNext, historyHasPrev,
    historyItems, trashItems, trashPage, trashTotal, trashHasNext, trashHasPrev,
    batchMode, selectedIds, itemModel, itemPlatform,
    // 历史筛选（关键词/工作流模板/排序）
    histSearchInput, histTemplateId, histSort, histFilterActive,
    onHistSearchInput, applyHistSearchNow, clearHistSearch, pickHistTemplate, toggleHistSort, resetHistFilters,
    loadHistory, loadTrash, loadMoreHistory, loadMoreTrash, modeLabelOf, onHistoryTab, useHistoryPrompt, deleteHistoryItem, batchDelete, restoreItem,
    toggleSelect, onHistoryCardClick, useAsSource, setSourceQueue, shiftSourceQueue,
    // 活跃任务（队列可见性）
    i2iActiveCount, isI2iActive, i2iStatusLabel, cancelI2iTask,
    // 预览
    previewVisible, previewImages, previewIndex, previewItem, previewMeta, previewSource, previewFullItem,
    previewFullPrompt, previewGenInfo, openPreview, previewPrev, previewNext,
    onPreviewKey, copyPrompt, download, formatMs, imgLoadLog,
    // 服务
    services, ollamaReady, comfyuiReady,
  }

  return __i2iInstance
}
