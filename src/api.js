// ============================================================
// API 层：统一调用本地 FastAPI 后端 /api/v1
// 所有接口返回 {code, data, message, timestamp} 信封；本层自动解包。
// 当后端不可用时降级到 mock（页面各自处理）。
// ============================================================

const BASE = '/api/v1'

// 机器人端点唯一真源（手机 192.168.0.50:8081）
import { BRIDGE_BASE } from './qqEndpoint.js'

class ApiError extends Error {
  constructor(code, message) {
    super(message)
    this.code = code
    this.name = 'ApiError'
  }
}

function _withTimeout(opts, ms = 30000) {
  if (!opts) return opts
  // 允许调用方通过 opts.timeout 覆盖默认超时
  const targetMs = opts.timeout || ms
  if (!opts.signal && typeof AbortSignal !== 'undefined' && AbortSignal.timeout) {
    opts.signal = AbortSignal.timeout(targetMs)
  }
  delete opts.timeout
  return opts
}

/** 网络层异常 → 用户能看懂的话。原始 WinError/ECONNREFUSED 不该出现在界面上。 */
function _netHint(e) {
  const raw = String(e?.message || e)
  if (/ECONNREFUSED|10061|Failed to fetch|NetworkError|FiddlerService/i.test(raw)) {
    return '连不上后端服务（127.0.0.1:7788）。它可能没启动，启动后刷新这一页即可。'
  }
  if (/aborted|timeout|TimeoutError/i.test(raw)) {
    return '后端 30 秒没有响应。它可能正在忙或已停止，稍后再试。'
  }
  return '请求没发出去：' + raw.slice(0, 120)
}

async function _fetchJson(path, opts) {
  _withTimeout(opts, 30000)
  let r
  try {
    r = await fetch(BASE + path, opts)
  } catch (e) {
    // 网络断了（后端未启动/端口被占）与「接口返回业务错误」是两件事，必须分开说
    throw new ApiError('BACKEND_UNREACHABLE', _netHint(e))
  }
  const ct = r.headers.get('content-type') || ''
  let body = null
  if (ct.indexOf('application/json') >= 0) {
    try { body = await r.json() } catch { body = null }
  } else if (!r.ok) {
    const text = await r.text().catch(() => '')
    throw new ApiError('HTTP_' + r.status, text || r.statusText)
  }
  if (!r.ok) {
    const msg = body?.message || body?.detail || r.statusText
    throw new ApiError(body?.code || ('HTTP_' + r.status), msg)
  }
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) {
      throw new ApiError(body.code, body.message || '未知错误')
    }
    return body.data
  }
  return body
}

// 取纯文本响应（Markdown 产物等）：不走 {code,data} JSON 信封解包
async function _fetchText(path, opts) {
  _withTimeout(opts, 30000)
  let r
  try {
    r = await fetch(BASE + path, opts)
  } catch (e) {
    throw new ApiError('BACKEND_UNREACHABLE', _netHint(e))
  }
  if (!r.ok) {
    const t = await r.text().catch(() => '')
    throw new ApiError('HTTP_' + r.status, t || r.statusText)
  }
  return r.text()
}

export function apiV1(path, opts = {}) {
  return _fetchJson(path, opts)
}

export const get = (path, opts = {}) => apiV1(path, { method: 'GET', ...opts })
export const post = (path, body, opts = {}) => apiV1(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), ...opts })
export const put = (path, body) => apiV1(path, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const patch = (path, body) => apiV1(path, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
export const del = (path) => apiV1(path, { method: 'DELETE' })

// ---- 用户 / 积分 ----
export const fetchProfile = () => get('/user/profile')
export const estimatePoints = (params) => {
  const q = new URLSearchParams(params).toString()
  return get('/user/points?' + q)
}
export const preAuthPoints = (amount, operationType, idempotencyKey) =>
  post('/points/pre-auth', { amount, operation_type: operationType, idempotency_key: idempotencyKey })

// ---- 项目 ----
export const listProjects = (params) => {
  const q = params ? '?' + new URLSearchParams(params).toString() : ''
  return get('/projects' + q).then((r) => {
    const items = r.items || r.projects || []
    items.pagination = r.pagination
    return items
  })
}
export const getProject = (id) => get('/projects/' + id).then((r) => r.project)
// #281：项目全链路流程图数据（P1-P5 一站式：项目/小说/扩写/片段/视频/合成/成片）
export const getProjectPipeline = (id) => get('/projects/' + id + '/pipeline')
export const createProject = (body) => post('/projects', body).then((r) => r.project)
export const updateProject = (id, body) => patch('/projects/' + id, body).then((r) => r.project)
export const deleteProject = (id) => del('/projects/' + id)
export const duplicateProject = (id) => post('/projects/' + id + '/duplicate')
export const restoreProject = (id) => post('/projects/' + id + '/restore')

// ---- 片段 / 分镜 ----
// 后端信封 data 字段为 items（与 /projects、/memoirs 一致），此前误读 r.segments 导致永远返回 []
export const listSegments = (pid) => get('/projects/' + pid + '/segments').then((r) => r.items || r.segments || [])
export const createSegment = (pid, body) => post('/projects/' + pid + '/segments', body).then((r) => r.segment)
// model_config 可选：{ provider:'local'|'openai-compatible', model, apiBase, apiKey }
export const splitStory = (pid, body, opts = {}) =>
  apiV1('/projects/' + pid + '/split-story', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    timeout: 1800000,
    ...opts,
  })
export const getLocalModels = () => get('/models/local').then((r) => r.models || [])

// ---- P4 M1 新模型零代码接入 ----
export const scanModels = () => get('/models/scan').then((r) => r.models || [])
export const discoverModel = (name) => get('/models/' + encodeURIComponent(name) + '/discover')
export const registerModel = (body) => post('/models/register', body)
export const listModels = (status) =>
  get('/models' + (status ? ('?status=' + status) : '')).then((r) => r.models || [])
export const getOllamaStatus = () => get('/ollama/status').then((r) => r || { ok: false, models: [] })
export const getSegment = (pid, sid) => get('/projects/' + pid + '/segments/' + sid).then((r) => ({ segment: r.segment, shots: r.shots || [] }))
export const updateSegment = (pid, sid, body) => patch('/projects/' + pid + '/segments/' + sid, body).then((r) => r.segment)
export const putShots = (pid, sid, shots) => put('/projects/' + pid + '/segments/' + sid + '/shots', { shots }).then((r) => r.shots || [])
export const putAssetRefs = (pid, sid, refs) => put('/projects/' + pid + '/segments/' + sid + '/asset-refs', { asset_refs: refs }).then((r) => r.asset_refs || [])
// F1：删除资产/阶段后，级联清理所有片段（含未在内存加载的）中的悬空 @引用。
// 以 asset_id（可选 stage_id）为键「全局」清理 segment_asset_refs 与 shots.asset_refs。
export const pruneAssetRefs = (projectId, { assetId, stageId } = {}) =>
  post('/projects/' + projectId + '/prune-refs', { asset_id: assetId, stage_id: stageId || null })
export const deleteSegment = (pid, sid) => del('/projects/' + pid + '/segments/' + sid)
// 分镜生视频 / 重生成：ComfyUI 多帧渲染耗时远超默认 30s，必须放宽超时，
// 否则出现「signal timed out」假失败（前端已取消但后端仍在跑）。30 分钟上限。
export const generateSegment = (pid, sid, preAuthId, params) =>
  post('/projects/' + pid + '/segments/' + sid + '/generate', { pre_auth_id: preAuthId, params }, { timeout: 1800000 })
export const regenerateSegment = (pid, sid, preAuthId, params) =>
  post('/projects/' + pid + '/segments/' + sid + '/regenerate', { pre_auth_id: preAuthId, params }, { timeout: 1800000 })
// 片段导出（视频文件合成）放宽至 10 分钟
export const exportSegment = (pid, sid, fmt) => post('/projects/' + pid + '/segments/' + sid + '/export', { format: fmt }, { timeout: 600000 })
// Phase 5 合成全集：把项目下所有已生成成功的片段拼接为一个完整视频（长任务，30 分钟）
export const synthesizeProject = (pid, preAuthId, options = {}) =>
  post('/synthesize', { project_id: pid, pre_auth_id: preAuthId, options }, { timeout: 1800000 })

// ---- Director Agent Core 一站式生成（N01→N09 全链路编排）----
// POST 启动后台编排，返回 { run_id, status:'running', trace_id }；进度经 WS 频道 director:<pid> 推送
export const directorRun = (pid, body = {}) =>
  post('/projects/' + pid + '/director-run', body)
// GET 列出项目下的运行记录（内存态）
export const directorRuns = (pid) =>
  get('/projects/' + pid + '/director-run')
// GET 查询单次运行的进度/结果
export const directorRunStatus = (pid, runId) =>
  get('/projects/' + pid + '/director-run/' + runId)

// ---- Phase 4 生产视图（KB §5.6 模块五 AI视频生成 / §18 WebSocket / §06 Webhook）----
// 生产视图：片段列表 + 各自最新生成任务（分发与实时监看的数据源）
export const getProduction = (pid) =>
  get('/projects/' + pid + '/production').then((r) => r || { project: {}, segments: [] })
// 推理引擎健康与队列概览（供生产页展示引擎状态）
export const inferenceHealth = () =>
  get('/inference/health').then((r) => r || { comfyui: {}, ollama: {}, queue_depth: 0, ws_connections: 0, mode: 'unknown', async_callback: '' })

// ---- 资产 ----
export const listAssets = (type) => {
  const q = type ? '?type=' + encodeURIComponent(type) : ''
  return get('/assets' + q).then((r) => {
    const items = r.items || r.assets || []
    items.pagination = r.pagination
    return items
  })
}
export const createAsset = (body) => post('/assets', body).then((r) => r.asset)
export const updateAsset = (id, body) => patch('/assets/' + id, body).then((r) => r.asset)
export const deleteAsset = (id) => del('/assets/' + id)

// ---- Phase 1 一键从剧本提取 + 批量创建本集资产 ----
export const extractAssetsFromStory = (pid, story, modelConfig, opts = {}) =>
  post('/projects/' + pid + '/extract-assets', { story, model_config: modelConfig }, { timeout: 300000, ...opts }).then((r) => r || { roles: [], scenes: [], props: [], meta: {} })
export const batchCreateProjectAssets = (pid, assets) =>
  post('/projects/' + pid + '/assets/batch', { assets }).then((r) => r || { created: [], skipped: [], count: 0 })
// ---- Phase 1 逐一资产提取 + 追问（2026-09-17 晚新增）----
export const extractOneAsset = (pid, body) =>
  post('/projects/' + pid + '/extract-assets/one', body, { timeout: 300000 }).then((r) => r || { asset: null, meta: {} })

// ---- 提取草稿持久化（2026-09-17 深夜：刷新恢复，防已生成未创建的卡丢失）----
export const getExtractDraft = (pid) =>
  get('/projects/' + pid + '/extract-draft').then((r) => r || { has_draft: false, queue: null })
export const saveExtractDraft = (pid, queue) =>
  post('/projects/' + pid + '/extract-draft', { queue }).then((r) => r || { saved: false })
export const clearExtractDraft = (pid) =>
  del('/projects/' + pid + '/extract-draft').then((r) => r || { cleared: false })

// 清空本集资产：仅解绑移入全集档案库（is_global 0→1），不删除任何行 / 参考图 / 身份卡
export const archiveClearProjectAssets = (pid) =>
  post('/projects/' + pid + '/assets/archive-clear', {}).then((r) => r || { moved: 0, assets: [] })

// ---- Phase 1 真实文件上传（全局资产 / 本集资产）----
// uploadGlobalAsset: POST /assets/upload → 全局资产（is_global=1），跨项目复用
// uploadProjectAsset: POST /projects/{id}/assets → 本集资产（is_global=0，绑定 project_id）
export const uploadGlobalAsset = (file, opts = {}) => {
  const fd = new FormData()
  fd.append('file', file)
  fd.append('name', (opts.name || (file && file.name) || '素材').toString().replace(/\.[^.]+$/, ''))
  fd.append('type', opts.type || 'scene')
  if (opts.roleType) fd.append('role_type', opts.roleType)
  if (opts.description) fd.append('description', opts.description)
  if (opts.tags) fd.append('tags', Array.isArray(opts.tags) ? JSON.stringify(opts.tags) : opts.tags)
  return _fetchJson('/assets/upload', { method: 'POST', body: fd }).then((r) => r || {})
}
export const uploadProjectAsset = (pid, file, opts = {}) => {
  const fd = new FormData()
  fd.append('file', file)
  fd.append('name', (opts.name || (file && file.name) || '素材').toString().replace(/\.[^.]+$/, ''))
  fd.append('type', opts.type || 'scene')
  if (opts.roleType) fd.append('role_type', opts.roleType)
  if (opts.description) fd.append('description', opts.description)
  if (opts.tags) fd.append('tags', Array.isArray(opts.tags) ? JSON.stringify(opts.tags) : opts.tags)
  return _fetchJson('/projects/' + pid + '/assets', { method: 'POST', body: fd }).then((r) => r || {})
}
// 本集(项目)资产列表（is_global=0 AND project_id=?）
export const listProjectAssets = (pid, params = {}) => {
  const q = new URLSearchParams(params).toString()
  return get('/projects/' + pid + '/assets' + (q ? '?' + q : '')).then((r) => r.items || [])
}

// ---- 任务 ----
export const listTasks = (params) => {
  const q = params ? '?' + new URLSearchParams(params).toString() : ''
  return get('/tasks' + q).then((r) => {
    const items = r.items || r.tasks || []
    items.pagination = r.pagination
    return items
  })
}
export const getTask = (id) => get('/tasks/' + id).then((r) => r.task)
// STR-01：任务 + 生成日志（实时轮询用，无 WebSocket）
export const getTaskLogs = (id) => get('/tasks/' + id).then((r) => ({ task: r.task, logs: r.logs || [] }))
export const cancelTask = (id) => post('/tasks/' + id + '/cancel')
export const retryTask = (id) => post('/tasks/' + id + '/retry')
export const pauseTask = (id) => post('/tasks/' + id + '/pause')
export const resumeTask = (id) => post('/tasks/' + id + '/resume')
// P4 M2 批量调度：队列视图 + 优先级调整
export const getTaskQueue = () => get('/tasks/queue').then((r) => r || { tasks: [], gpu_max_concurrent: 1 })
export const updateTaskPriority = (id, priority) => post('/tasks/' + id + '/priority', { priority }).then((r) => r || {})
// P4 M3 健壮性：手动清理 ComfyUI 显存（优雅 free memory，不杀进程）
export const clearComfyCache = () => post('/resource/clear-comfy-cache').then((r) => r || {})
// 推理监控重构：统一任务列表（generation_tasks ∪ image_tasks）+ KPI 统计
export const taskMonitorUnified = (params) => {
  const q = params ? '?' + new URLSearchParams(params).toString() : ''
  return get('/tasks/unified' + q).then((r) => r || { items: [], pagination: {} })
}
export const taskStats = () => get('/tasks/stats').then((r) => r || {})
// 生图计划批量下发：计划进度聚合 / 入队 / 暂停 / 恢复
export const t2iBatchStatus = (id) => get('/t2i/batch/' + encodeURIComponent(id)).then((r) => r || {})
export const t2iBatchGenerate = (body) => post('/t2i/batch-generate', body).then((r) => r || {})
export const t2iBatchPause = (id) => post('/t2i/batch/' + encodeURIComponent(id) + '/pause').then((r) => r || {})
export const t2iBatchResume = (id) => post('/t2i/batch/' + encodeURIComponent(id) + '/resume').then((r) => r || {})
// 模板参数预检（check-params 红线在批量场景的落地：硬编码参数必须提前告知用户）
export const t2iCheckParams = (body) => post('/t2i/check-params', body).then((r) => r || { issues: [] })

// ---- 通知（KB notifications，本地用 messages 表） ----
export const listNotifications = (params) => {
  const q = params ? '?' + new URLSearchParams(params).toString() : ''
  return get('/notifications' + q).then((r) => {
    const items = r.items || []
    items.pagination = r.pagination
    return items
  })
}
export const markAllNotificationsRead = () => post('/notifications/read-all')
export const markNotificationRead = (id) => post('/notifications/' + id + '/read')

// ---- 设置 / 首页 ----
export const getSettings = () => get('/settings').then((r) => r.settings || {})
export const updateSettings = (body) => patch('/settings', body).then((r) => r.settings || {})
export const testModelConnection = (body) => post('/models/test', body)
export const getDashboard = () => get('/home/dashboard').then((r) => r.dashboard || {})

export const getResourceCalls = (range = '7d') =>
  get('/home/resource-calls?range=' + range).then((r) => r || { series: [], total: 0 })

// ---- 健康检查 ----
export const healthCheck = () => get('/health')

// ---- M2 资源注册表（能力维度声明 / 模型无关）----
export const getResourceCatalog = () => get('/resource/catalog')

// ---- 回忆录导演板（AGENT_SPEC_15 真实后端） ----
export const STORYBOARD_COST = 800 // spec §5 storyboard_credits
export const getOrCreateMemoir = (projectId) => get('/projects/' + projectId + '/memoir').then((r) => ({ memoir: r.memoir, chapters: r.chapters || [] }))
export const getMemoir = (memoirId) => get('/memoirs/' + memoirId).then((r) => ({ memoir: r.memoir, chapters: r.chapters || [] }))
export const patchMemoir = (memoirId, body) => patch('/memoirs/' + memoirId, body).then((r) => r.memoir)
export const addTimelineEvent = (memoirId, age, description) =>
  post('/memoirs/' + memoirId + '/timeline-events', { age, description }).then((r) => r.timeline_events || [])
export const deleteTimelineEvent = (memoirId, index) =>
  del('/memoirs/' + memoirId + '/timeline-events/' + index).then((r) => r.timeline_events || [])
export const uploadReferencePhoto = (memoirId, file) => {
  const fd = new FormData()
  fd.append('file', file)
  return _fetchJson('/memoirs/' + memoirId + '/reference-photos', { method: 'POST', body: fd })
    .then((r) => ({ photo: r.photo, reference_photos: r.reference_photos || [] }))
}
export const listChapters = (memoirId) => get('/memoirs/' + memoirId + '/chapters').then((r) => r.chapters || [])
export const createChapter = (memoirId, title) =>
  post('/memoirs/' + memoirId + '/chapters', { title }).then((r) => r.chapter)
export const getChapter = (memoirId, chapterId) => get('/memoirs/' + memoirId + '/chapters/' + chapterId).then((r) => r.chapter)
export const patchChapter = (memoirId, chapterId, body) =>
  patch('/memoirs/' + memoirId + '/chapters/' + chapterId, body).then((r) => r.chapter)
export const planMemoir = (memoirId) => post('/memoirs/' + memoirId + '/planning').then((r) => ({ chapters: r.chapters || [], status: r.status }))
export const generateStoryboard = (memoirId, chapterId, preAuthId) =>
  post('/memoirs/' + memoirId + '/chapters/' + chapterId + '/storyboard', { pre_auth_id: preAuthId })
export const generateChapterVideo = (memoirId, chapterId, preAuthId) =>
  post('/memoirs/' + memoirId + '/chapters/' + chapterId + '/video', { pre_auth_id: preAuthId })
export const getChapterTask = (memoirId, chapterId) => get('/memoirs/' + memoirId + '/chapters/' + chapterId + '/task').then((r) => r.task)
export const preCheck = (memoirId) => get('/memoirs/' + memoirId + '/pre-check')
export const exportPackage = (memoirId) => post('/memoirs/' + memoirId + '/export-package')

// ---- 设备算力探测与能力分级（多设备兼容：诚实告知显存与视频生成可行性）----
// GET /device/capabilities → 完整探测（GPU 名称 / 总显存 / 图像·视频生成可行性分级）
export const deviceCapabilities = () =>
  get('/device/capabilities').then((r) => r || {})
// GET /video/readiness → 视频生成前置闸门（前端在 generateSegment 前读此接口，
// 不可行时诚实提示，避免用户等待 30 分钟后才 OOM 假失败）
export const videoReadiness = () =>
  get('/video/readiness').then((r) => r || { feasible: true, reason: '', device: {} })

// ---- §09 MEM-03 事实锚点（用户对 AI 的硬约束） ----
export const listAnchors = (memoirId) => get('/memoirs/' + memoirId + '/anchors').then((r) => r.anchors || [])
export const createAnchor = (memoirId, body) =>
  post('/memoirs/' + memoirId + '/anchors', body).then((r) => r.anchor)
export const patchAnchor = (memoirId, anchorId, body) =>
  patch('/memoirs/' + memoirId + '/anchors/' + anchorId, body).then((r) => r.anchor)
export const deleteAnchor = (memoirId, anchorId) => del('/memoirs/' + memoirId + '/anchors/' + anchorId)

// ---- §09 MEM-13 章节拖拽重排 ----
export const reorderChapters = (memoirId, chapterIds) =>
  post('/memoirs/' + memoirId + '/chapters/reorder', { chapter_ids: chapterIds }).then((r) => r.chapters || [])

// ---- §09 MEM-09 声音旁白 TTS ----
export const createNarration = (memoirId, chapterId, body) =>
  post('/memoirs/' + memoirId + '/chapters/' + chapterId + '/narrations', body).then((r) => r.narration)
export const listNarrations = (memoirId, chapterId) =>
  get('/memoirs/' + memoirId + '/chapters/' + chapterId + '/narrations').then((r) => r.narrations || [])

// ---- §09 API-06 反馈 ----
export const submitFeedback = (body) => post('/feedback', body).then((r) => r.feedback)
export const listFeedback = (params = {}) => {
  const q = new URLSearchParams(params).toString()
  return get('/feedback' + (q ? '?' + q : '')).then((r) => ({ items: r.items || [], pagination: r.pagination }))
}

// ---- §09 API-04 模板 ----
export const listTemplates = (params = {}) => {
  const q = new URLSearchParams(params).toString()
  return get('/templates' + (q ? '?' + q : '')).then((r) => ({ items: r.items || [], pagination: r.pagination }))
}
export const getTemplate = (id) => get('/templates/' + id).then((r) => r.template)
export const patchTemplate = (id, body) => patch('/templates/' + id, body).then((r) => r.template)
export const deleteTemplate = (id) => del('/templates/' + id)
export const applyTemplate = (id, body) => post('/templates/' + id + '/apply', body).then((r) => r)

// ---- §09 API-03 全局资产库导入 ----
export const importScene = (assetId, projectId) =>
  post('/asset-hub/scenes/' + assetId + '/import', { project_id: projectId }).then((r) => r.asset)
export const importProp = (assetId, projectId) =>
  post('/asset-hub/props/' + assetId + '/import', { project_id: projectId }).then((r) => r.asset)
// P1 M4 复用阶段：角色卡跨项目深拷贝导入（POST /projects/{pid}/assets/import）
// 深拷贝含 512 维向量 + 身份卡 + 参考图集；同名幂等。
export const importRole = (assetId, projectId) =>
  post('/projects/' + projectId + '/assets/import', { asset_id: assetId }).then((r) => r.asset)
// 列出可导入的历史角色卡（其他项目 / 全局库中的 role 资产）
export const listImportableRoles = (projectId) =>
  get('/projects/' + projectId + '/assets/importable-roles').then((r) => r.items || [])
// P1 M3/M5 权重前置诚实探测：四杠杆所需权重就绪状态
export const getConsistencyReadiness = () =>
  get('/consistency/readiness').then((r) => r || { weights: {}, all_ready: false, missing: [] })

// ---- Phase 1 角色多阶段 + 多姿势（KB §02 character_stages / character_poses）----
export const uploadImage = (file) => {
  const fd = new FormData()
  fd.append('file', file)
  return _fetchJson('/upload-image', { method: 'POST', body: fd }).then((r) => r || {})
}
export const listStagesWithPoses = (assetId) =>
  get('/assets/' + assetId + '/stages-with-poses').then((r) => r.items || [])
export const addStage = (assetId, body) =>
  post('/assets/' + assetId + '/stages', body).then((r) => r.stage)
export const delStage = (assetId, stageId) =>
  del('/assets/' + assetId + '/stages/' + stageId)
export const addPose = (stageId, body) =>
  post('/asset-stages/' + stageId + '/poses', body).then((r) => r.pose)
export const delPose = (stageId, poseId) =>
  del('/asset-stages/' + stageId + '/poses/' + poseId)

// ---- 真人资产 512 维身份特征向量（手册 §5.1 / §5.3，Layer 3 资产调用接口）----
export const getAssetFaceVectors = (assetId) =>
  get('/assets/' + assetId + '/face-vectors').then((r) => r.vectors || {})
export const getStageFaceVector = (assetId, stageId) =>
  get('/assets/' + assetId + '/stages/' + stageId + '/face-vector').then((r) => r)
export const extractStageFaceVector = (assetId, stageId) =>
  post('/assets/' + assetId + '/stages/' + stageId + '/face-vector/extract').then((r) => r)
// 角色卡 AI 生成（导演agent优化草稿 #1）：经意图翻译引擎产出首张定妆照，确定性 seed 不随机
export const generateCharacterCard = (assetId, body = {}) =>
  post('/assets/' + assetId + '/generate-card', body).then((r) => r || {})

// ---- P1 M1 角色身份系统（身份卡）----
export const getIdentityCard = (assetId) =>
  get('/assets/' + assetId + '/identity-card').then((r) => r || {})
export const patchIdentityCard = (assetId, body = {}) =>
  patch('/assets/' + assetId + '/identity-card', body).then((r) => r || {})

// ---- P1 角色音色（2026-09-18）：上传/清除参考音频（持久化到 outputs/，/file 回放）----
export const uploadAssetVoice = (assetId, file) => {
  const fd = new FormData()
  fd.append('file', file)
  return _fetchJson('/assets/' + assetId + '/voice', { method: 'POST', body: fd }).then((r) => r || {})
}
export const clearAssetVoice = (assetId) =>
  del('/assets/' + assetId + '/voice').then((r) => r || {})

// ---- P1 M2 Lock 锁定阶段（标准肖像 + 参考图集）----
// generate：一键生成标准肖像 + 4 张参考图（光线一致），每张提取 512 维向量；
// 依赖（ComfyUI / IP-Adapter / insightface）缺失时后端诚实抛错；
// body {force:true} 可越过身份卡前置闸门（失败开放）。响应含 prompts（每张实际提示词）。
export const generateReferenceSet = (assetId, body = {}) =>
  post('/assets/' + assetId + '/reference-set/generate', body, { timeout: 1200000 }).then((r) => r || {})
export const getReferenceSet = (assetId) =>
  get('/assets/' + assetId + '/reference-set').then((r) => r || { items: [], prompt_preview: {} })
export const regenerateReference = (assetId, refKind, body = {}) =>
  post('/assets/' + assetId + '/reference-set/' + refKind + '/regenerate', body, { timeout: 300000 }).then((r) => r || {})

// §3.3 参考图生成工作流（可自定义/可切换/兼容 T2I·I2I·checkpoint·unet·LoRA）
// 列出可选来源（内置 + 已导入模板），读取当前选择与分析(render_plan)，预览任意工作流，保存选择
export const listReferenceWorkflows = () =>
  get('/reference/workflows').then((r) => r || { options: [], current: {} })
export const getReferenceWorkflow = () =>
  get('/reference/workflow').then((r) => r || { selection: {}, analysis: {} })
export const previewReferenceWorkflow = (workflow) =>
  post('/reference/workflow/preview', { workflow }).then((r) => r || { ok: false })
export const saveReferenceWorkflow = (setting) =>
  // PATCH /settings 请求体是 key/value 字典（后端自动 json.dumps 存库）：
  // 必须直接以 'reference.workflow' 为键传对象；旧写法 {key,value} 会被当成两个
  // 无关设置项写入，导致选择永远不生效
  patch('/settings', { 'reference.workflow': setting }).then((r) => r || {})

// ---- §3.1 / §4.1 剧本提交 + 版本（P1 面板 / P2 锁版本引用）----
// commitStory：保存 story_text + story_version+1，返回 {story_version, old_version}
export const commitStory = (projectId, story) =>
  post('/projects/' + projectId + '/story/commit', { story }).then((r) => r || {})
// getStoryVersion：读取 {story_version, has_story, story_snippet}（P2 只读引用 + 过期提示）
export const getStoryVersion = (projectId) =>
  get('/projects/' + projectId + '/story/version').then((r) => r || { story_version: 1, has_story: false, story_snippet: '' })
// expandStory：P1 剧本扩写长任务（同步阻塞 + WS task:expand-{pid} 推步骤级进度）。
// 后端解析原文→生成设定总表→生成分场描述→导演校验，落库 detailed_story（P2 引用）。
// 返回 {task_id, trace_id, detailed_story, meta}；timeout 600s（与平台视频生成看门狗上限对齐）。
export const expandStory = (projectId, body = {}, opts = {}) =>
  post('/projects/' + projectId + '/story/expand', body, { timeout: 600000, ...opts }).then((r) => r || {})
// getDetailedStory：读取项目里 P1 扩写产物（设定总表 + 分场描述），供前端右侧展示。
// 无扩写产物时返回 {has_detailed:false}；有则 {has_detailed:true, detailed_story, summary, updated_at}
export const getDetailedStory = (projectId) =>
  get('/projects/' + projectId + '/story/detailed').then((r) => r || { has_detailed: false })
// ---- §4.4 P1 扩写剧本「九域分析」（2026-09-17 新增）----
// analyzeNineDomains：触发九域分析（分析扩写产出的详细剧本，落库后 GET 可读）。
// 返回 {domains, meta}；模型不可用/未产出结果时后端显式报错（不静默）。
export const analyzeNineDomains = (projectId, body = {}, opts = {}) =>
  post('/projects/' + projectId + '/story/nine-domains', body, { timeout: 300000, ...opts }).then((r) => r || {})
// getNineDomains：读取项目已生成的九域分析结果；未生成返回 {has_result:false}
export const getNineDomains = (projectId) =>
  get('/projects/' + projectId + '/story/nine-domains').then((r) => r || { has_result: false })

// ---- §3.3 一键生成资产参考图队列（智能并行 ≤5，持久化刷新不丢）----
// generateReferenceSetBatch：{asset_ids?, parallelism?, force?} → {queued, count, resource, skipped_incomplete}
// 省略 asset_ids 时后端自动挑「无参考图且未入队」的角色资产；
// 身份卡未填的角色会被闸门拦下并返回 skipped_incomplete（force=true 显式放行）
// regen_existing=true 只放行「已有参考图」重新生成（身份卡闸门照旧），用于胶囊多选「重新生成（覆盖）」
export const generateReferenceSetBatch = (projectId, { asset_ids, parallelism, force, regen_existing, engine, img_cfg } = {}) =>
  post('/projects/' + projectId + '/assets/reference-set/generate-batch', { asset_ids: asset_ids || null, parallelism: parallelism || null, force: !!force, regen_existing: !!regen_existing, engine: engine || 'local', img_cfg: img_cfg || null })
    .then((r) => r || { queued: [], count: 0, resource: {}, skipped_incomplete: [] })
// 资产参考图链式完成度（2026-09-18 胶囊多选「已生成完整参考图」判定）：→ {items:[{asset_id,count,chain_count,complete}]}
export const getAssetsReferenceStatus = (projectId) =>
  get('/projects/' + projectId + '/assets/reference-status').then((r) => r || { items: [] })
export const getReferenceQueue = (projectId) =>
  get('/projects/' + projectId + '/assets/reference-set/queue').then((r) => r || { tasks: [], count: 0 })
// 手动清除单条终态任务记录（failed/cancelled/succeeded/review；进行中后端诚实拒绝）
export const clearReferenceTask = (projectId, taskId) =>
  del('/projects/' + projectId + '/assets/reference-set/queue/' + taskId).then((r) => r || {})
// §3.4 导演逐张校验回写：verdict ∈ pass/ignore/retry/fail
export const reviewReferenceSet = (assetId, { verdict, issues }) =>
  post('/assets/' + assetId + '/reference-set/review', { verdict, issues: issues || [] }).then((r) => r || {})
// §3.3 资源探测：返回 {comfy_available, running_tasks, recommended_parallelism}
export const resourceEstimate = () =>
  get('/resource/estimate').then((r) => r || { recommended_parallelism: 1, comfy_available: false, running_tasks: 0 })


// ---- §4.3 / §4.4 资产匹配引擎 + 胶囊替换 ----
// matchAssets：{shots:[{shot_id,text,refs?,scene?,entities?,context?}], alias_map?}
//   → {shots:[{shot_id, original, replaced, matches, unmatched}], summary}
export const matchAssets = (projectId, { shots, alias_map } = {}) =>
  post('/projects/' + projectId + '/match-assets', { shots: shots || [], alias_map: alias_map || {} })
    .then((r) => r || { shots: [], summary: { total: 0, bound: 0, unmatched: 0 } })

// ---- §5.2 导演监督：删除被分镜引用的资产前引用检查（轻量只读）----
// assetRefCheck：返回 {referenced, count, shots:[{shot_id, segment_id}]}
//   warn=true 时后端命中即推 director.review 悬浮球（删除意图标记）
export const assetRefCheck = (assetId, warn = false) =>
  get('/assets/' + assetId + '/ref-check' + (warn ? '?warn=1' : '')).then((r) => r || { referenced: false, count: 0, shots: [] })

// M3 悬浮球前端化 · 导演决策点 + 角色卡增强管线（手册 §4.2）
// ① 决策点：列出项目待确认/已确认清单；提交用户答案回传悬浮球决策卡
export const listDecisions = (projectId, status) =>
  get('/projects/' + projectId + '/decisions' + (status ? ('?status=' + status) : ''))
    .then((r) => r || { decisions: [], count: 0 })
export const resolveDecision = (projectId, decisionId, answer) =>
  post('/projects/' + projectId + '/decisions/' + decisionId + '/resolve', { answer }).then((r) => r || {})
// ② 从剧本生成角色（六步确定性管线 v2）：projectId 作用域，触发 translator/insight 推送
export const generateCharacterCardV2 = (projectId, assetId, body = {}) =>
  post('/projects/' + projectId + '/assets/' + assetId + '/generate-card-v2', body).then((r) => r || {})

// ---- §09 API-05 通知删除 ----
export const deleteNotification = (id) => del('/notifications/' + id)

// ---- AI：润色 / 文生图 / 图生图（本地 Ollama / ComfyUI） ----
export const aiPolish = (content, style = 'cinematic') =>
  post('/ai/polish', { content, style }).then((r) => r || {})
export const t2iGenerate = (body) => post('/t2i/generate', body).then((r) => r || {})
export const t2iTask = (taskId) => get('/t2i/tasks/' + taskId).then((r) => r.task)
// 页面刷新后恢复进度条：返回当前 running 的文生图任务（含 progress_detail / progress_msg / result）
export const t2iActiveTask = (source = 'local') => get('/t2i/active-task?source=' + encodeURIComponent(source)).then((r) => (r && r.task) || null)
export const t2iCancel = (taskId) => post('/t2i/tasks/' + taskId + '/cancel').then((r) => r || {})
// 停止文生图任务：标记取消 + interrupt ComfyUI + free_memory 卸载模型（释放显存/内存，防后台无限占用资源）
export const t2iStop = (taskId) => post('/t2i/tasks/' + taskId + '/stop').then((r) => r || {})
// 历史筛选（2026-09-21）：search=关键词(prompt/negative LIKE)；templateId=按工作流模板；
// order='asc' 最早优先，默认最新优先。均为尾部可选参数，不影响既有位置调用。
export const t2iHistory = (page = 1, size = 60, status = '', source = '', type = '', typePrefix = '', countOnly = false, search = '', templateId = '', order = '') => {
  const q = new URLSearchParams({ page: String(page), size: String(size) })
  if (status) q.set('status', status)
  if (source) q.set('source', source)
  if (type) q.set('type', type)
  if (typePrefix) q.set('type_prefix', typePrefix)
  if (countOnly) q.set('count_only', '1')
  if (search) q.set('search', search)
  if (templateId) q.set('template_id', templateId)
  if (order) q.set('order', order)
  return get('/t2i/tasks?' + q.toString()).then((r) => r || { items: [], pagination: {} })
}
// 回收站：软删除记录列表
export const t2iTrash = (page = 1, size = 60, source = '', type = '', typePrefix = '', countOnly = false, search = '', templateId = '', order = '') => {
  const q = new URLSearchParams({ page: String(page), size: String(size), deleted: '1' })
  if (source) q.set('source', source)
  if (type) q.set('type', type)
  if (typePrefix) q.set('type_prefix', typePrefix)
  if (countOnly) q.set('count_only', '1')
  if (search) q.set('search', search)
  if (templateId) q.set('template_id', templateId)
  if (order) q.set('order', order)
  return get('/t2i/tasks?' + q.toString()).then((r) => r || { items: [], pagination: {} })
}
// 图生图源图持久化：把编辑时的源图落盘并写入任务 params/result 的 source_url，
// 使历史记录也能做「原图对比」。失败静默（不影响主流程）。
export const t2iEditSource = (taskId, file) => {
  const fd = new FormData()
  fd.append('image', file)
  return fetch('/api/v1/t2i/edit-source/' + encodeURIComponent(taskId), {
    method: 'POST',
    body: fd,
  }).then((r) => r.json()).then((j) => (j && j.code === 0 ? j.data : null)).catch(() => null)
}
// 软删除（进回收站）/ 彻底删除
export const t2iDelete = (taskId, permanent = false) =>
  del('/t2i/tasks/' + taskId + (permanent ? '?permanent=1' : '')).then((r) => r || {})
export const t2iBatchDelete = (taskIds) =>
  post('/t2i/tasks/batch-delete', { task_ids: taskIds }).then((r) => r || {})
export const t2iRestore = (taskId) =>
  post('/t2i/tasks/' + taskId + '/restore').then((r) => r || {})
export const t2iExport = (taskId) =>
  '/api/v1/t2i/tasks/' + taskId + '/export'
// 文生图模板库：兼容设置中的模板配置 + 页面导入自定义工作流（多风格 / 最优出图）
export const t2iTemplatesList = () => get('/t2i/templates').then((r) => r || { templates: [] })
export const t2iTemplatesCreate = (body) => post('/t2i/templates', body).then((r) => r || {})
export const t2iTemplatesUpdate = (body) => put('/t2i/templates', body).then((r) => r || {})
export const t2iTemplatesDelete = (id) => del('/t2i/templates?id=' + encodeURIComponent(id)).then((r) => r || {})
export const t2iTemplateDetail = (id) => get('/t2i/templates/' + encodeURIComponent(id)).then((r) => r || {})
// 一键生成 4 格漫画（复用导演 Agent 生图约束：N03 全局风格参考 + §5.2 角色一致性）；
// 单次请求完整生成全部 4 格，长任务放宽超时至 10 分钟。
export const t2iComic = (body) =>
  post('/t2i/comic', body, { timeout: 600000 }).then((r) => r || {})
export const servicesStatus = (opts = {}) => get('/services/status', opts).then((r) => r || {})
export const difyConfig = () => get('/services/dify-config').then((r) => r || {})
export const difyStart = () => post('/services/dify/start').then((r) => r || {})
export const difyStop = () => post('/services/dify/stop').then((r) => r || {})
export const i2iGenerate = (body) => post('/i2i/generate', body).then((r) => r || {})
export const aiReverse = (imageUrl) => post('/ai/reverse', { image_url: imageUrl }).then((r) => r || {})
export const creativeGenerate = (body) => post('/creative/generate', body).then((r) => r || {})
// 创意工坊·灵感触发：在线 DeepSeek「灵感企划官」把词条组合/主题转成三类灵感卡
// （画面 visual / 剧情 story / 情绪 mood）。模型为推理型（含 reasoning_content），
// 单次响应可达数十秒，超时放宽到 4 分钟，避免「前端已取消、后端还在跑」的假失败。
export const creativeInspire = (body) =>
  post('/creative/inspire', body, { timeout: 240000 }).then((r) => r || {})
// 创意工坊·AI 润色：把点选的词条组合润色成完整英文提示词段落（同走在线 DeepSeek，
// 温度 0.6 更保守）。比灵感快，超时 2 分钟足够。
export const creativePolish = (body) =>
  post('/creative/polish', body, { timeout: 120000 }).then((r) => r || {})

// ---- QQ 机器人服务（手机 192.168.0.50，OpenRC）一键启停 ----
// 后端（server/routers.py）走 ssh + rc-service 操作手机上的 OpenRC 服务；
// 单次操作含 ssh 握手 + 服务启停（QQ 登录页最慢，要等 QQ 冷启动），超时给 200s。
export const qqBridgeServiceStatus = () =>
  get('/qq-bridge/service/status').then((r) => r || { running: false })
// service: all（默认，全部）/ bridge / agent / snowluma / proto / logview / qqlogin
export const qqBridgeService = (action, service = 'all') =>
  post('/qq-bridge/service', { action, service }, { timeout: 200000 }).then((r) => r || {})

// 实时日志（手机侧日志文件，走 ssh tail），供前端实时打印
export const qqBridgeLogs = (source = 'bridge', tail = 200) =>
  get(`/qq-bridge/logs?source=${encodeURIComponent(source)}&tail=${encodeURIComponent(tail)}`).then((r) => r || {})

// 单个服务的最新日志（服务卡小图标按钮 → 弹窗 2s 轮询）
// service ∈ bridge / agent / snowluma / proto / logview / qqlogin（也接受 OpenRC 服务名）
export const qqBridgeServiceLog = (service, tail = 300) =>
  get(`/qq-bridge/service/log?service=${encodeURIComponent(service)}&tail=${encodeURIComponent(tail)}`, {
    timeout: 20000,
  }).then((r) => r || {})

// ---- QQ 任务中心（2026-09-08）----
// 注意：队列 API 挂在**手机上的官方机器人 8081**（不是主项目 7788）——队列是 bridge
// 自己持有的持久有界队列，主项目根本不知道「还没提交到平台」的那些排队任务。
// 因此这里直连 BRIDGE_BASE，与 QQBridgePanel.vue 读配置的 BRIDGE 同源。
const QB = BRIDGE_BASE
async function qqReq(path, opts = {}) {
  const { timeout, ...fetchOpts } = opts
  // 显式超时（平台参数表：HTTP 30s）。bridge 偶发阻塞（NapCat 重启/事件循环卡住）时，
  // 无超时的 fetch 永远 pending → 页面「一直加载中」（2026-09-21 用户实测反馈）。
  if (!fetchOpts.signal && typeof AbortSignal !== 'undefined' && AbortSignal.timeout) {
    fetchOpts.signal = AbortSignal.timeout(timeout || 30000)
  }
  const r = await fetch(QB + path, {
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    ...fetchOpts,
  })
  if (!r.ok) {
    // bridge 的失败响应都带 {ok:false, error:"具体原因"}。只抛 "HTTP 400" 会把
    // 「定时时间必须晚于当前时间」这类可操作提示吞掉，用户无从下手（2026-09-13 验收发现）。
    let msg = 'HTTP ' + r.status
    try {
      const body = await r.json()
      if (body && body.error) msg = String(body.error)
    } catch (_) { /* 非 JSON 响应 → 保持 HTTP 状态码 */ }
    throw new Error(msg)
  }
  return r.json()
}
export const qqQueueGet = () => qqReq('/api/qq/queue')
export const qqQueueRecent = (limit = 20, userId) =>
  qqReq(`/api/qq/queue/recent?limit=${limit}${userId ? '&user_id=' + userId : ''}`)
export const qqQueueSubmit = (body) =>
  qqReq('/api/qq/queue/submit', { method: 'POST', body: JSON.stringify(body) })
export const qqQueueCancel = (target) =>
  qqReq('/api/qq/queue/cancel', { method: 'POST', body: JSON.stringify({ target }) })
export const qqQueuePromote = (target) =>
  qqReq('/api/qq/queue/promote', { method: 'POST', body: JSON.stringify({ target }) })
export const qqQueueClear = () =>
  qqReq('/api/qq/queue/clear', { method: 'POST', body: JSON.stringify({}) })
export const qqQueueBatch = (jsonText, channel, name = '') =>
  qqReq('/api/qq/queue/batch', {
    method: 'POST',
    body: JSON.stringify({ json_text: jsonText, channel, name }),
  })

// ---- QQ 任务中心：批次计划管理 + 计划草稿（2026-09-12）----
export const qqBatchList = () => qqReq('/api/qq/queue/batches')
export const qqBatchDetail = (id) => qqReq('/api/qq/queue/batch/' + encodeURIComponent(id))
export const qqBatchCancel = (id) =>
  qqReq('/api/qq/queue/batch/' + encodeURIComponent(id) + '/cancel', { method: 'POST', body: '{}' })
export const qqBatchResume = (id) =>
  qqReq('/api/qq/queue/batch/' + encodeURIComponent(id) + '/resume', { method: 'POST', body: '{}' })
export const qqBatchRetryFailed = (id) =>
  qqReq('/api/qq/queue/batch/' + encodeURIComponent(id) + '/retry-failed', { method: 'POST', body: '{}' })
export const qqQueueRetry = (target) =>
  qqReq('/api/qq/queue/retry', { method: 'POST', body: JSON.stringify({ target }) })
export const qqPlanList = () => qqReq('/api/qq/plans')
export const qqPlanSave = (name, channel, jsonText) =>
  qqReq('/api/qq/plans', { method: 'POST', body: JSON.stringify({ name, channel, json_text: jsonText }) })
export const qqPlanGet = (id) => qqReq('/api/qq/plans/' + encodeURIComponent(id))
export const qqPlanDelete = (id) =>
  qqReq('/api/qq/plans/' + encodeURIComponent(id), { method: 'DELETE' })
export const qqPlanRun = (id) =>
  qqReq('/api/qq/plans/' + encodeURIComponent(id) + '/run', { method: 'POST', body: '{}' })
// 计划定时执行（2026-09-13）：enabled=false 即取消定时；schedule_at 传秒级时间戳
// templateId 为可选：显式传入（含空串=恢复默认）时一并改写执行模板
export const qqPlanSchedule = (id, { scheduleAt = 0, repeat = 'none', enabled = true, templateId } = {}) => {
  const body = { schedule_at: scheduleAt, repeat, enabled }
  if (templateId !== undefined) body.template_id = templateId
  return qqReq('/api/qq/plans/' + encodeURIComponent(id) + '/schedule',
    { method: 'POST', body: JSON.stringify(body) })
}

// ---- 在线图像生成（国内主流平台统一入口） ----
export const t2iOnlineProviders = () => get('/t2i/online/providers').then((r) => r || { providers: [] })
export const t2iOnlineModels = (body) => post('/t2i/online/models', body).then((r) => r || { models: [] })
export const t2iOnlineGenerate = (body) => post('/t2i/online/generate', body, { timeout: 180000 }).then((r) => r || {})
export const t2iOnlineTask = (taskId) => get('/t2i/online/tasks/' + taskId).then((r) => r || {})
// 在文件管理器中打开本地图片（后端白名单限 server/outputs）
export const t2iOpenLocal = (name) => get('/t2i/open-local?name=' + encodeURIComponent(name)).then((r) => r || {})
// 批量重新生成所有"在线平台且成功"的历史任务（后端后台运行，结果落本地）
export const t2iOnlineRegenerateHistory = () => post('/t2i/online/regenerate-history', {}).then((r) => r || {})

// ---- 在线视频生成 ----
export const videoOnlineModels = (body) => post('/video/online/models', body).then((r) => r || { models: [] })
export const videoOnlineModelsAggregate = (body) => post('/video/online/models/aggregate', body).then((r) => r || { models: [] })

// ---- 业务模块 / 服务管理器（服务管理器前端）----
export const getServices = () => get('/system/services').then((r) => r.services || [])
export const controlService = (name, action) => post('/system/service/control', { name, action }).then((r) => r || {})
export const listModules = () => get('/modules').then((r) => r || { modules: [] })
export const snapshotModule = (key, note) => post('/modules/snapshot', { key, note }).then((r) => r || {})
export const rollbackModule = (key, version) => post('/modules/rollback', { key, version }).then((r) => r || {})
export const setModuleEnabled = (key, enabled) => post('/modules/enable', { key, enabled }).then((r) => r || {})

// 服务与版本管理器 ·「提交记录」页签：读取仓库 Git 提交历史（只读）
// params 支持 { limit, since, until }；无参时返回全部（后端 limit<=0 即全部）
export const getGitLog = (params = {}) => {
  const qs = new URLSearchParams()
  if (params.limit) qs.set('limit', String(params.limit))
  if (params.since) qs.set('since', params.since)
  if (params.until) qs.set('until', params.until)
  const q = qs.toString()
  return get(`/system/git-log${q ? '?' + q : ''}`).then((r) => r || {})
}

// ---- 日志查看 / 搜索 / 封装（排查用） ----
// dir: '' | 'app' = 主项目日志；'qq' = qq_bridge 机器人日志（logs/ 子目录 + 根目录脚本日志）
export const logList = (dir = '') => {
  const qs = dir ? '?dir=' + encodeURIComponent(dir) : ''
  return get('/logs' + qs).then((r) => r || { logs: [] })
}
export const logContent = (name, opts = {}) => {
  const q = new URLSearchParams()
  if (opts.dir) q.set('dir', String(opts.dir))
  if (opts.tail !== undefined && opts.tail !== null && opts.tail !== '') q.set('tail', String(opts.tail))
  if (opts.grep) q.set('grep', opts.grep)
  if (opts.max_lines) q.set('max_lines', String(opts.max_lines))
  const qs = q.toString()
  return get('/logs/' + encodeURIComponent(name) + (qs ? '?' + qs : '')).then((r) => r || {})
}
export async function logPack(names = [], dir = '') {
  const parts = []
  if (names && names.length) parts.push('names=' + encodeURIComponent(names.join(',')))
  if (dir) parts.push('dir=' + encodeURIComponent(dir))
  const q = parts.length ? '?' + parts.join('&') : ''
  const r = await fetch(BASE + '/logs/pack' + q, { method: 'GET' })
  if (!r.ok) throw new Error('打包失败: HTTP ' + r.status)
  const blob = await r.blob()
  if (blob.size === 0) throw new Error('打包失败：下载内容为空，请检查后端服务是否正常')
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'ai_logs_' + Date.now() + '.zip'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ============================================================
// 旧版兼容：保留原始低层 api()、pollStatus()、工具函数
// ============================================================
export async function api(path, opts) {
  const r = await fetch(path, opts)
  if (!r.ok) {
    let e
    try { e = await r.json() } catch { e = { error: r.statusText } }
    throw new Error(e.error || 'HTTP ' + r.status)
  }
  const ct = r.headers.get('content-type') || ''
  return ct.indexOf('application/json') >= 0 ? r.json() : r.text()
}

export function pollStatus(tid, onProgress, timeoutMs) {
  timeoutMs = timeoutMs || 1800000
  const start = Date.now()
  return new Promise((resolve, reject) => {
    const tick = async () => {
      try {
        const s = await api('/api/status?task_id=' + tid)
        if (onProgress) onProgress(s)
        if (s.done) return resolve(s)
        if (s.error) return reject(new Error(s.error))
        if (Date.now() - start > timeoutMs) return reject(new Error('轮询超时'))
        setTimeout(tick, 2500)
      } catch (e) {
        reject(e)
      }
    }
    tick()
  })
}

export function fmtTime(t) {
  if (!t) return ''
  const d = new Date(t)
  const p = (n) => (n < 10 ? '0' + n : '' + n)
  return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes())
}

export function hashHue(s) {
  let h = 0
  for (let i = 0; i < (s || '').length; i++) h = (h * 31 + s.charCodeAt(i)) % 360
  return h
}

// 项目封面缩略图预设（新建项目时可手动选择，未选择时按 id 哈希回退）
export const COVER_PRESETS = [
  { name: '紫韵', bg: 'linear-gradient(135deg, #6d28d9 0%, #be185d 100%)' },
  { name: '深海', bg: 'linear-gradient(135deg, #0f4c81 0%, #06b6d4 100%)' },
  { name: '墨绿', bg: 'linear-gradient(135deg, #064e3b 0%, #10b981 100%)' },
  { name: '暖橙', bg: 'linear-gradient(135deg, #9a3412 0%, #f59e0b 100%)' },
  { name: '玫红', bg: 'linear-gradient(135deg, #9f1239 0%, #ec4899 100%)' },
  { name: '靛青', bg: 'linear-gradient(135deg, #1e3a8a 0%, #6366f1 100%)' },
]

export function coverStyle(id, presetIndex) {
  const idx = presetIndex ?? Number(localStorage.getItem('wn_thumb_' + id))
  if (Number.isFinite(idx) && idx >= 0 && idx < COVER_PRESETS.length) {
    return { background: COVER_PRESETS[idx].bg }
  }
  const h = hashHue(id)
  return {
    background:
      'linear-gradient(135deg, hsl(' + h + ',55%,32%), hsl(' + ((h + 60) % 360) + ',55%,22%))',
  }
}

export const STATUS_TXT = {
  planning: '规划中',
  rendering: '生成中',
  done: '已完成',
  error: '失败',
  draft: '草稿',
}

// ---- DirectorOrb v2（悬浮球化身）接口 ----
// 全部挂在 /api/v1/orb 下，受 module_flags.director_orb_v2 灰度开关保护（默认关闭）。
// 任一接口返回 ApiError(code:'ORB_DISABLED') 时，前端回退到旧版悬浮球。
export const orbApi = {
  assetReadiness: (pid) => get('/orb/projects/' + pid + '/asset-readiness'),
  scriptAnalysis: (pid) => get('/orb/projects/' + pid + '/script-analysis'),
  intentPreview: (shotId) => get('/orb/shots/' + shotId + '/intent-preview'),
  runSummary: (pid) => get('/orb/projects/' + pid + '/run-summary'),
  synthesizeReport: (pid) => get('/orb/projects/' + pid + '/synthesize-report'),
  batchAction: (pid, body) => post('/orb/projects/' + pid + '/batch-action', body),
}

// ---- LoRA 训练模块（手册 §8 / 设计思路 §8）----
export const loraPresets = () => get('/lora/presets')
export const createLoraTrain = (body) => post('/lora/train', body).then((r) => r.task)
export const listLoraTrain = (params) => {
  const q = params ? '?' + new URLSearchParams(params).toString() : ''
  return get('/lora/train' + q).then((r) => r)
}
export const getLoraTrain = (id) => get('/lora/train/' + id).then((r) => r)
export const cancelLoraTrain = (id) => post('/lora/train/' + id + '/cancel').then((r) => r)
export const loraCaption = (body) => post('/lora/caption', body).then((r) => r)
export const listLoraModels = (params) => {
  const q = params ? '?' + new URLSearchParams(params).toString() : ''
  return get('/lora/models' + q).then((r) => r)
}
export const registerLoraModel = (id) => post('/lora/models/' + id + '/register').then((r) => r)
export const enableLoraModel = (id) => post('/lora/models/' + id + '/enable').then((r) => r)
export const disableLoraModel = (id) => post('/lora/models/' + id + '/disable').then((r) => r)
export const deleteLoraModel = (id) => del('/lora/models/' + id).then((r) => r)
export const validateLoraModel = (id) => post('/lora/models/' + id + '/validate').then((r) => r)

// ---- LoRA 数据集上传（multipart）----
export async function uploadLoraDataset(files, loraType) {
  const form = new FormData()
  for (const f of files) form.append('files', f)
  form.append('lora_type', loraType || 'style')
  const r = await fetch(BASE + '/lora/dataset/upload', {
    method: 'POST',
    body: form,
  })
  const ct = r.headers.get('content-type') || ''
  let body = null
  if (ct.indexOf('application/json') >= 0) body = await r.json()
  else if (!r.ok) throw new ApiError('HTTP_' + r.status, (await r.text().catch(() => '')) || r.statusText)
  if (!r.ok) {
    const msg = body?.message || body?.detail || r.statusText
    throw new ApiError(body?.code || ('HTTP_' + r.status), msg)
  }
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) throw new ApiError(body.code, body.message || '未知错误')
    return body.data
  }
  return body
}

// ============================================================
// P3 编排层可插拔：Skills 技能库 / 自定义模板 / 长期记忆
// ============================================================

// ---- P3 M1 Skills 技能库 ----
export const listSkills = () => get('/skills').then((r) => r.skills || [])
export const createSkill = (body) => post('/skills', body).then((r) => r.skill_id)
export const getSkill = (id) => get('/skills/' + id).then((r) => r.skill)
export const updateSkill = (id, body) => put('/skills/' + id, body)
export const deleteSkill = (id) => del('/skills/' + id)
// 拖拽执行：填 user_input + context → 后端真调 P0 translator.translate
export const runSkill = (id, body) => post('/skills/' + id + '/run', body).then((r) => r.workflow)

// ---- P3 M2 用户自定义模板（ComfyUI workflow → 语义模板 → 注册进 P0 映射）----
export const importTemplate = (taskType, comfyJson) =>
  post('/templates/import', { task_type: taskType, comfy_json: comfyJson }).then((r) => r)
export const listUserTemplates = () => get('/user-templates').then((r) => r.templates || [])
export const testUserTemplate = (id) => post('/templates/' + id + '/test').then((r) => r)

// ---- 阶段三（T3）个人平台差异化 ----
// T3.1 A/B 试跑工作台（独立低优先级队列 + 对比页）
export const enqueueAbTest = (segmentId, configs, projectId) =>
  post('/ab-test/enqueue', { segment_id: segmentId, configs, project_id: projectId }).then((r) => r || {})
export const listAbTestRuns = (params = {}) => {
  const q = new URLSearchParams()
  if (params.segment_id) q.set('segment_id', params.segment_id)
  if (params.project_id) q.set('project_id', params.project_id)
  const qs = q.toString()
  return get('/ab-test/runs' + (qs ? '?' + qs : '')).then((r) => r.runs || [])
}
// T3.2 模板实测验证徽章 + 能力指纹升级检测（probe 为真实最小生成，放宽超时）
export const runTemplateProbe = (templateId) =>
  post('/templates/' + templateId + '/probe', {}, { timeout: 240000 }).then((r) => r || {})
export const getTemplateProbe = (templateId) =>
  get('/templates/' + templateId + '/probe').then((r) => r.probe || null)
export const checkCapabilityUpgrade = () =>
  post('/capability/upgrade-check').then((r) => r || {})
// T3.3 资产血缘 + stale 重生成（一键重生成须用户确认）
export const markAssetStale = (assetId, reason) =>
  post('/assets/' + assetId + '/mark-stale', { reason }).then((r) => r || {})
export const listStaleSegments = (projectId) =>
  get('/segments/stale' + (projectId ? '?project_id=' + encodeURIComponent(projectId) : '')).then((r) => r.segments || [])
export const regenerateStaleSegment = (segmentId, confirmed) =>
  post('/segments/' + segmentId + '/regenerate-stale', { confirmed }).then((r) => r || {})
// T3.4 模板/prompt/参数版本快照 + 回滚
export const snapshotTemplate = (templateId, body = {}) =>
  post('/templates/' + templateId + '/snapshot', body).then((r) => r || {})
export const listTemplateSnapshots = (templateId) =>
  get('/templates/' + templateId + '/snapshots').then((r) => r.snapshots || [])
export const rollbackTemplate = (templateId, snapshotId) =>
  post('/templates/' + templateId + '/rollback', { snapshot_id: snapshotId }).then((r) => r || {})

// ---- P3 M3 长期记忆 / 资产沉淀（跨项目复用）----
export const rememberProject = (pid) => post('/projects/' + pid + '/remember').then((r) => r.remembered)
export const recommendMemory = () => get('/memory/recommend').then((r) => r.items || [])
export const importMemory = (pid, memoryIds) =>
  post('/projects/' + pid + '/import-memory', { memory_ids: memoryIds }).then((r) => r)


// ---- 创意工坊·灵感卡下游（任务 1/2/3/4/5/6/7） ----
// 看图触发（图像 → 三类灵感卡，temperature 0.8）
export const creativeInspireImage = (body) =>
  fetch(BASE + '/creative/inspire_image', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).then(_jsonResp)

export const creativeInspireImageUpload = (file) => {
  const fd = new FormData()
  fd.append('image', file)
  return fetch(BASE + '/creative/inspire_image', { method: 'POST', body: fd }).then(_jsonResp)
}

// 从图到故事 (§6.2)
export const creativeImg2Story = (body) =>
  fetch(BASE + '/creative/img2story', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).then(_jsonResp)

export const creativeImg2StoryUpload = (file) => {
  const fd = new FormData()
  fd.append('image', file)
  return fetch(BASE + '/creative/img2story', { method: 'POST', body: fd }).then(_jsonResp)
}

// 剧情卡 → creative_hooks（任务 1·下游）
export const creativeHookSave = (body) => post('/creative/hooks/save', body).then((r) => r || {})
export const creativeHookList = (project_id = '') =>
  get('/creative/hooks/list' + (project_id ? '?project_id=' + encodeURIComponent(project_id) : ''))
    .then((r) => r || { hooks: [] })

// 生成历史（2026-09-05）：每次在线 LLM 生成不论采纳与否都落库 creative_gen_history，
// 支持按 kind 过滤（inspire/inspire_image/img2story/polish）、分页、删除。
export const creativeGenHistory = (params = {}) => {
  const q = new URLSearchParams()
  if (params.kind) q.set('kind', params.kind)
  if (params.limit) q.set('limit', params.limit)
  if (params.offset) q.set('offset', params.offset)
  const s = q.toString()
  return get('/creative/gen_history' + (s ? '?' + s : '')).then((r) => r || { items: [], total: 0 })
}
export const creativeGenHistoryDelete = (genId) =>
  del('/creative/gen_history/' + genId).then((r) => r || {})

// 词条审核队列（任务 4）
export const creativeLexPending = (status = 'pending', source = '') =>
  get('/creative/lex/pending?status=' + encodeURIComponent(status) + '&source=' + encodeURIComponent(source))
    .then((r) => r || { items: [], count: 0 })
export const creativeLexPendingCount = () =>
  get('/creative/lex/pending_count').then((r) => (r && r.count) || 0)
export const creativeLexSubmit = (body) => post('/creative/lex/submit', body).then((r) => r || {})
export const creativeLexReview = (body) => post('/creative/lex/review', body).then((r) => r || {})
export const creativeLexRecall = (body) => post('/creative/lex/recall', body).then((r) => r || {})

// 我的词库（任务 7）
export const creativeLexPersonal = () =>
  get('/creative/lex/personal').then((r) => r || { items: [], count: 0 })
export const creativeLexPersonalSave = (body) =>
  post('/creative/lex/personal_save', body).then((r) => r || {})
export const creativeLexPersonalRemove = (body) =>
  post('/creative/lex/personal_remove', body).then((r) => r || {})

// 词条级收藏
export const creativeLexFavoriteToggle = (body) =>
  post('/creative/lex/favorite_toggle', body).then((r) => r || {})
export const creativeLexFavorites = () =>
  get('/creative/lex/favorites').then((r) => r || { items: [], count: 0 })

// 词条使用统计 / 加权（任务 5）
export const creativeWordStat = (body) => post('/creative/word_stat', body).then((r) => r || {})
export const creativeWordStats = (limit = 50) =>
  get('/creative/word_stats?limit=' + limit).then((r) => r || { items: [] })

// 导演 Agent 协同（任务 6）
export const creativeDirectorCheck = (body) => post('/creative/director_check', body).then((r) => r || {})
export const creativeDirectorEval = (body) => post('/creative/director_eval', body).then((r) => r || {})
export const creativeAdoptionsRecent = (limit = 20) =>
  get('/creative/adoptions/recent?limit=' + limit).then((r) => r || { items: [] })

// ===== 灵感创作 M2/M3：创作工作台（会话 / 画布 / 思考流）2026-09-09 =====
// 一次主题创作 = 一个会话（creative_sessions）；细粒度节点/思考流/成品四类表。
export const creativeSessionCreate = (body) =>
  post('/creative/session/create', body).then((r) => r || {})
export const creativeSessionList = (status = '', limit = 50) =>
  get('/creative/session/list?status=' + encodeURIComponent(status) + '&limit=' + limit).then((r) => r || { items: [] })
export const creativeSessionGet = (sid) =>
  get('/creative/session/' + sid).then((r) => r || {})
export const creativeSessionPatch = (sid, body) =>
  patch('/creative/session/' + sid, body).then((r) => r || {})
export const creativeSessionDelete = (sid) =>
  del('/creative/session/' + sid).then((r) => r || {})
export const creativeSessionExport = (sid) =>
  get('/creative/session/' + sid + '/export').then((r) => r || {})
export const creativeSessionStart = (sid, body) =>
  post('/creative/session/' + sid + '/start', body).then((r) => r || {})
export const creativeSessionStop = (sid) =>
  post('/creative/session/' + sid + '/stop').then((r) => r || {})
// 多轮迭代润色：基于上一轮上下文追问（不重跑首轮）
export const creativeSessionRefine = (sid, body) =>
  post('/creative/session/' + sid + '/refine', body).then((r) => r || {})
// 成品文件实体（Phase 3：生成结果存为文件，对标自由画布 file_entity）
// 「📖 查看」侧边栏与 ⬇ 下载 MD 走 creativeSessionOutputMarkdown（fmt=md，纯文本）；
// 原始 JSON 由前端内存态 downloadJson 直接产出（后端 fmt=json 分支保留给外部脚本/回归用）。
export const creativeSessionOutputMarkdown = (sid, oid) =>
  _fetchText('/creative/session/' + sid + '/output/' + oid + '/file?fmt=md')
// 技能市场（Phase 4：技能加载）本会话激活；列表复用 M2 既有 creativeSkillsList
export const creativeSessionActivateSkill = (sid, body) =>
  post('/creative/session/' + sid + '/activate-skill', body).then((r) => r || {})
export const creativeSessionTagChange = (sid, body) =>
  post('/creative/session/' + sid + '/tag_change', body).then((r) => r || {})
export const creativeMissingSubmit = (body) =>
  post('/creative/session/missing/submit', body).then((r) => r || {})
export const creativeSessionSaveOutput = (sid, body) =>
  post('/creative/session/' + sid + '/output', body).then((r) => r || {})

// ===== 创意工坊·对话记忆与上下文工程（2026-09-10）=====
// 核心永久记忆（跨会话）
export const creativeMemoryCoreList = () =>
  get('/creative/memory/core').then((r) => r || { items: [] })
export const creativeMemoryCoreUpsert = (body) =>
  post('/creative/memory/core', body).then((r) => r || {})
export const creativeMemoryCoreDelete = (blockId) =>
  del('/creative/memory/core/' + blockId).then((r) => r || {})
// 会话笔记
export const creativeSessionNotes = (sid) =>
  get('/creative/session/' + sid + '/notes').then((r) => r || { items: [] })
export const creativeSessionNoteAdd = (sid, body) =>
  post('/creative/session/' + sid + '/notes', body).then((r) => r || {})
// 删除笔记：后端路由是 /creative/session/{session_id}/notes/{note_id}（须带 sid，
// 否则落到 /creative/session/notes/{noteId} 必 404）。2026-09-15 修正签名与路径。
export const creativeSessionNoteDelete = (sid, noteId) =>
  del('/creative/session/' + sid + '/notes/' + noteId).then((r) => r || {})
export const creativeSessionNoteUpdate = (sid, noteId, body) =>
  put('/creative/session/' + sid + '/notes/' + noteId, body).then((r) => r || {})
// 上下文仪表 + 手动压缩 + 历史召回
export const creativeSessionContext = (sid) =>
  get('/creative/session/' + sid + '/context').then((r) => r || { stats: {} })
export const creativeSessionSummarySet = (sid, body) =>
  post('/creative/session/' + sid + '/summary', body).then((r) => r || {})
export const creativeSessionCompact = (sid, body) =>
  post('/creative/session/' + sid + '/compact', body).then((r) => r || {})
export const creativeSessionRecall = (sid, q) =>
  get('/creative/session/' + sid + '/recall?q=' + encodeURIComponent(q)).then((r) => r || { items: [] })
// 会话库全文搜索（M5）
export const creativeSessionSearch = (q, limit = 30) =>
  get('/creative/sessions/search?q=' + encodeURIComponent(q) + '&limit=' + limit).then((r) => r || { items: [] })

// M4-1 灵感收藏 + 落入项目 / M4 我的配方 / M4-2 导演监督
export const creativeCollectionCreate = (body) =>
  post('/creative/collection', body).then((r) => r || {})
export const creativeCollectionList = (item_type = '', limit = 100) =>
  get('/creative/collection?item_type=' + encodeURIComponent(item_type) + '&limit=' + limit).then((r) => r || { items: [] })
export const creativeCollectionFall = (item_id, body) =>
  post('/creative/collection/' + item_id + '/fall', body).then((r) => r || {})
export const creativeCollectionDelete = (item_id) =>
  del('/creative/collection/' + item_id).then((r) => r || {})
export const creativeRecipeSave = (body) =>
  post('/creative/recipe', body).then((r) => r || {})
export const creativeRecipeList = (limit = 100) =>
  get('/creative/recipe?limit=' + limit).then((r) => r || { items: [] })
export const creativeRecipeDelete = (rid) =>
  del('/creative/recipe/' + rid).then((r) => r || {})
export const creativeDirectorReview = (sid) =>
  post('/creative/session/' + sid + '/director-review', {}).then((r) => r || {})

// 创作工作台·模型与角色（2026-09-09 新增）
export const creativeModels = () =>
  get('/creative/models').then((r) => r || { models: [] })
export const creativeTestChat = (body) =>
  post('/creative/test-chat', body).then((r) => r || {})
export const creativeAgentRole = () =>
  get('/creative/agent-role').then((r) => r || {})
export const creativeAgentRoleSave = (body) =>
  post('/creative/agent-role', body).then((r) => r || {})
export const creativeModelUsage = () =>
  get('/creative/usage').then((r) => r || { items: [] })

// 图生图·提示词反推两阶段可用模型（阶段1 视觉 / 阶段2 文本）
export const reverseModels = () =>
  get('/t2i/reverse/models').then((r) => r || { vision_models: [], text_models: [], all_models: [] })

// 创意工坊·角色系统（M1：角色卡重做 + 多角色库）
export const creativeRolesList = () => get('/creative/roles').then((r) => r || { items: [] })
export const creativeRoleCreate = (body) => post('/creative/roles', body).then((r) => r || {})
export const creativeRoleGet = (id) => get('/creative/roles/' + id).then((r) => r || {})
export const creativeRoleUpdate = (id, body) => put('/creative/roles/' + id, body).then((r) => r || {})
export const creativeRoleDelete = (id) => del('/creative/roles/' + id).then((r) => r || {})
export const creativeRolePreview = (id, body) =>
  post('/creative/roles/' + id + '/preview', body, { timeout: 240000 }).then((r) => r || {})

// 创意工坊·技能系统（M2：Skills 体系）
export const creativeSkillsList = () => get('/creative/skills').then((r) => r || { items: [] })
export const creativeSkillCreate = (body) => post('/creative/skills', body).then((r) => r || {})
export const creativeRoleSetSkills = (id, body) =>
  put('/creative/roles/' + id + '/skills', body).then((r) => r || {})

// 创意工坊·MCP 集成（M3：角色可挂外部工具协议）
export const creativeMcpList = () => get('/creative/mcp/servers').then((r) => r || { items: [] })
export const creativeMcpCreate = (body) => post('/creative/mcp/servers', body).then((r) => r || {})
export const creativeMcpDelete = (id) => del('/creative/mcp/servers/' + id).then((r) => r || {})
export const creativeMcpDiscover = (body) =>
  post('/creative/mcp/discover', body, { timeout: 60000 }).then((r) => r || {})
export const creativeRoleSetMcp = (id, body) =>
  put('/creative/roles/' + id + '/mcp', body).then((r) => r || {})

// 词库本地检索（M1-1，供工作台「划词查词」使用）
export const creativeDictSearch = (body) =>
  post('/creative/dictionary/search', body).then((r) => r || { items: [] })
export const creativeDictStats = () =>
  get('/creative/dictionary/stats').then((r) => r || {})

// 本地硬件占用实时快照（全局悬浮球 HardwareMonitor）
export const getHardwareStats = () => _fetchJson('/system/hardware')

async function _jsonResp(r) {
  const ct = r.headers.get('content-type') || ''
  let body = null
  try { body = ct.indexOf('application/json') >= 0 ? await r.json() : null } catch { body = null }
  if (!r.ok) throw new ApiError(body?.code || ('HTTP_' + r.status), body?.message || r.statusText)
  if (body && typeof body === 'object' && 'code' in body) {
    if (body.code !== 0) throw new ApiError(body.code, body.message || '未知错误')
    return body.data
  }
  return body
}

// ================= 沙雕动画 · V1.0 渲染（后端设计文档 §6 / §9） =================
// 前端数据在 localStorage，渲染在后端跑 ffmpeg：成片前先把当前草稿同步到后端再调渲染。
export const shadiaoRenderApi = {
  // 同步草稿到后端：同名存在则更新，否则创建；返回后端 storyboard 对象
  // 注意：get/post/put 已拼 BASE='/api/v1'，这里只传相对路径，禁止带 /api/v1 前缀（否则双前缀 404）
  async syncStoryboard(title, rows) {
    const list = await get('/shadiao/storyboards')
    const hit = (list?.items || []).find((s) => s.title === title)
    if (hit) {
      const upd = await put('/shadiao/storyboards/' + hit.storyboardId, { title, rows })
      return upd?.storyboard || hit
    }
    const created = await post('/shadiao/storyboards', { title, rows })
    return created?.storyboard
  },
  listCompositions: () => get('/shadiao/render/compositions'),
  createRender: (storyboardId, composition) => post('/shadiao/render', { storyboardId, composition }),
  getRender: (renderId) => get('/shadiao/render/' + renderId),
  cancelRender: (renderId) => post('/shadiao/render/' + renderId + '/cancel'),
}
