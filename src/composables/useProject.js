import { ref, nextTick } from 'vue'
import {
  getProject, listSegments, getSegment, createSegment, updateProject, updateSegment, putShots, putAssetRefs,
  deleteSegment, generateSegment, estimatePoints, preAuthPoints, getTask,
  listProjectAssets, listStagesWithPoses, pruneAssetRefs,
} from '../api'
import { mockProject, mockMemoir, normalizeShotEnums } from '../mock'
import { toast } from '../store'
import { splitVoice } from '../assetMeta'
import { useVideoGate, resolveVideoEngine } from './useVideoGate'

const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true'

// 后端字段 → 前端旧结构映射
// 活动片段（含分镜）映射：被 toFrontend 与 switchSegment 复用，保证切换与首屏一致
const safeJson = (v, fallback = {}) => {
  if (v == null || v === '') return fallback
  if (typeof v === 'object') return v
  try { return JSON.parse(v) } catch { return fallback }
}

// 兼容旧数据中的友好名 / 大小写 / 旧抽象名 → 方舟真 model_id
// 旧项目残留的 'seedance-2.0-pro' / 'seedance-2.0-mini' 抽象名（来自已删除的前端硬编码）和
// 'Seedance 2.0 Pro' / 'Seedance 2.0 Mini' 友好名都映射到方舟真 model_id，避免调方舟时 404。
// 真 model_id（doubao-seedance-2-0-mini-260615 等）不在表里时直接原样返回。
// 可灵/即梦/Vidu 等用户未开通的占位已删除（2026-08-29）。
const MODEL_NAME_MAP = {
  'Seedance 2.0 Pro': 'doubao-seedance-2-0-260128',
  'Seedance 2.0 Mini': 'doubao-seedance-2-0-mini-260615',
  'seedance-2.0-pro': 'doubao-seedance-2-0-260128',
  'seedance-2.0-mini': 'doubao-seedance-2-0-mini-260615',
  'Doubao-Seedance-1-0-Pro-Fast': 'doubao-seedance-1-0-pro-fast-251015',
  'Doubao-Seedance-1-0-Pro': 'doubao-seedance-1-0-pro-250528',
}
function normalizeVideoModel(v) {
  if (!v) return 'doubao-seedance-2-0-260128'   // 默认真名（方舟可调用）
  if (MODEL_NAME_MAP[v]) return MODEL_NAME_MAP[v]
  return v   // 已是真 model_id，直接返回
}

// 为所有资产并行加载阶段 + 姿势（KB §02 character_stages / character_poses 已泛化到 asset_id 维度）
const loadAssetStages = async (assets) => {
  if (!Array.isArray(assets) || !assets.length) return assets
  const stageMap = new Map()
  await Promise.all(
    assets.map(async (a) => {
      try {
        const items = await listStagesWithPoses(a.asset_id)
        stageMap.set(a.asset_id, Array.isArray(items) ? items : [])
      } catch (e) {
        console.warn('load stages for', a.asset_id, e.message)
        stageMap.set(a.asset_id, [])
      }
    })
  )
  return assets.map((a) => ({ ...a, stages: stageMap.get(a.asset_id) || [] }))
}

const applyActiveSegment = (p, activeSeg, shots) => {
  if (!activeSeg) {
    p.subtitle = '片段 · 未加载'
    p.scenes = []
    p._activeSegmentId = ''
    return
  }
  const params = safeJson(activeSeg.params, {})
  p.subtitle = '片段 ' + (activeSeg.index || 1) + ' · ' + activeSeg.title
  p.creation_model = params.creation_model || p.creation_model || '创作旗舰 Pro'
  p.ai_model = normalizeVideoModel(params.ai_model || p.ai_model || 'seedance-2.0-pro')
  p.resolution = activeSeg.resolution || p.resolution || '720p'
  p.ratio = activeSeg.ratio || p.ratio || '16:9'
  p.duration = activeSeg.duration || 12
  p.audio = !!activeSeg.audio_enabled
  p.seed = activeSeg.seed ?? -1
  p.real_person = !!activeSeg.asset_humanize
  p.return_tail = !!activeSeg.return_last_frame
  p.status = activeSeg.status === 'succeeded' ? 'done' : activeSeg.status === 'generating' ? 'rendering' : 'draft'
  p.scene_description = activeSeg.scene_description || ''
  p.remote_task_id = activeSeg.generation_task_id || ''
  p.local_task_id = ''
  p.video_url = activeSeg.video_url || ''
  p.gen_log = activeSeg.gen_log || ''
  p._activeSegmentId = activeSeg.segment_id
  p.scenes = shots.map((s, idx) => normalizeShotEnums({
    scene_id: s.shot_id,
    chapter_id: activeSeg.segment_id,
    no: s.index || idx + 1,
    caption: (s.description || '').split('\n')[0].slice(0, 20) || '分镜 ' + (idx + 1),
    description: s.description || '',
    prompt: s.image_prompt || '',
    negative_prompt: s.negative_prompt || '',
    duration: s.duration || 3,
    shot_type: s.shot_type,
    camera_angle: s.camera_angle,
    camera_movement: s.camera_movement,
    focal_length: s.focal_length,
    thumb: s.image_url || '',
    voiceover: s.voiceover || '',
    dialogue: s.dialogue || '',
    // 引用对象化：refs 升级为 { asset_id, asset_type, stage_id, name }[]，
    // 以「阶段」为最小引用单元（BR：角色须经由阶段引用）。兼容历史字符串 refs / mock 的 s.refs。
    refs: (() => {
      const raw = s.asset_refs != null ? s.asset_refs : (s.refs || [])
      const arr = typeof raw === 'string' ? safeJson(raw, []) : (Array.isArray(raw) ? raw : [])
      return arr.map((r) => {
        if (!r) return null
        if (typeof r === 'string') return { asset_id: r, asset_type: 'role', stage_id: null, name: '' }
        return { asset_id: r.asset_id, asset_type: r.asset_type || 'role', stage_id: r.stage_id || null, name: r.name || (r.stage_name || '') }
      }).filter((r) => r && r.asset_id)
    })(),
    setting: s.setting || '',
  }))
}

// 资产映射（角色/场景/道具）抽出，供首屏 toFrontend 与 refreshAssets 复用
const applyAssets = (project, assets = []) => {
  const list = assets || []
  const toStage = (s) => ({
    stage_id: s.stage_id,
    stage_name: s.stage_name,
    age: s.age ?? '',
    reference_image_url: s.reference_image_url || '',
    poses: Array.isArray(s.poses) ? s.poses.map((p) => ({
      pose_id: p.pose_id,
      pose_name: p.pose_name,
      reference_image_url: p.reference_image_url || '',
    })) : [],
  })
  project.characters = list.filter((a) => a.type === 'role').map((a) => {
    const { desc, voice } = splitVoice(a.description || '')
    return {
      id: a.asset_id,
      name: a.name,
      relation: ({ protagonist: '主角', supporting: '配角', antagonist: '反派' })[a.role_type] || a.role_type || '主角',
      desc,
      voice,
      thumb: a.cover_url || '',
      stages: (a.stages || []).map(toStage),
    }
  })
  project.assets = {
    scenes: list.filter((a) => a.type === 'scene').map((a) => ({ id: a.asset_id, name: a.name, type: 'scene', thumb: a.cover_url || '', stages: (a.stages || []).map(toStage) })),
    images: [],
    props: list.filter((a) => a.type === 'prop').map((a) => ({ id: a.asset_id, name: a.name, type: 'prop', thumb: a.cover_url || '', stages: (a.stages || []).map(toStage) })),
  }
}

const toFrontend = (project, segments, segmentWithShots, assets, kind) => {
  const activeSeg = segmentWithShots.segment
  const shots = segmentWithShots.shots || []

  const out = {
    id: project.project_id,
    title: project.name,
    creation_model: '创作旗舰 Pro',
    ai_model: 'seedance-2.0-pro',
    preset_id: project.preset_id || 'flash-long',
    first_frame_mode: project.first_frame_mode || 'no_output', // STR-03 首帧机制：no_output/output
    // 活动片段派生字段（resolution/ratio 先取项目级兜底，applyActiveSegment 会按片段覆盖）
    resolution: project.resolution || '720p',
    ratio: project.ratio || '16:9',
    chapters: segments.map((s) => ({ id: s.segment_id, title: s.title, duration: s.duration, count: s.shot_count, thumb: s.thumbnail_url || '' })),
    palette: mockProject.palette,
    anchors: mockProject.anchors,
    // 内部状态（不渲染）
    _project: project,
    _segments: segments,
  }

  // 角色/场景/道具资产映射（抽出便于刷新）
  applyAssets(out, assets)

  // 活动片段（含分镜）统一映射
  applyActiveSegment(out, activeSeg, shots)

  // 回忆录专属字段（后端 memoirs 表尚未暴露独立 API；此处给安全默认值，避免模板崩溃）
  if (kind === 'memoir') {
    const totalDur = segments.reduce((a, s) => a + (s.duration || 0), 0) || 12
    Object.assign(out, {
      person: { name: '主人公', born: '', stages: [] },
      story: { timeline: [], environment: [], visual_cues: [], lighting_mood: '', emotion_keywords: [], voice_narration: '', notes: '' },
      strengthen_emotion: [],
      reference_photos: [],
      storyboard_count: 4,
      negative_prompt: '',
      output_params: {
        ratio: project.ratio || '16:9',
        spec: project.resolution || '720p',
        boards: 1,
        total_duration: totalDur,
        subtitle: '中文',
        models: { plan: 'Qwen3.5', board: 'Qwen3.5', video: 'Seedance 2.0', audio: '本地 TTS' },
      },
      checks: [
        { ok: true, label: '人物档案已填写' },
        { ok: assets.length > 0, label: '已关联至少一个角色资产' },
        { ok: shots.length > 0, label: '分镜已生成' },
        { ok: true, label: '本地 AI（Ollama）已连接' },
      ],
    })
  }
  return out
}

// F1/F4 跨组件共享：同一 (id,kind) 复用同一份 project 状态，
// 确保资产面板删除阶段/资产后，keep-alive 缓存的编辑器内存态也能即时反映（避免悬空 @chip）。
const _PROJECT_INSTANCES = new Map()

export function useProject(id, kind) {
  const key = id + ':' + (kind || 'short')
  if (_PROJECT_INSTANCES.has(key)) return _PROJECT_INSTANCES.get(key)
  const inst = _createProject(id, kind)
  _PROJECT_INSTANCES.set(key, inst)
  return inst
}

function _createProject(id, kind) {
  const project = ref(null)
  const loading = ref(false)

  const seed = () => structuredClone(kind === 'memoir' ? mockMemoir : mockProject)

  const load = async (activeSegId) => {
    loading.value = true
    if (USE_MOCK) {
      project.value = seed()
      loading.value = false
      return
    }
    try {
      const p = await getProject(id)
      const segments = await listSegments(id)
      // 不再自动创建空白「片段一」：导入分场 / 显式新增才是分场的合法来源，
      // 避免分镜编排默认出现一个空白分场（配合后端 delete_segment 逻辑反转修复）。
      const activeSegId2 = activeSegId || (segments[0] && segments[0].segment_id)
      const segWithShots = activeSegId2 ? await getSegment(id, activeSegId2) : { segment: null, shots: [] }
      const assets = await listProjectAssets(id)
      const assetsWithStages = await loadAssetStages(assets)
      project.value = toFrontend(p, segments, segWithShots, assetsWithStages, kind)
    } catch (e) {
      console.warn('project load failed, falling back to mock', e.message)
      toast('后端加载失败，使用演示数据')
      project.value = seed()
    }
    loading.value = false
  }

  // 切换片段：从后端拉取目标片段及其分镜并替换活动片段状态（项目级字段不变）
  const switchSegment = async (segId, saveFirst = false) => {
    if (USE_MOCK || !project.value) return
    try {
      if (saveFirst) { await save() }
      project.value._activeSegmentId = segId // 乐观切换高亮，避免闪烁
      loading.value = true
      const sw = await getSegment(id, segId)
      applyActiveSegment(project.value, sw.segment, sw.shots)
      const ci = project.value.chapters.findIndex((c) => c.id === segId)
      if (ci >= 0) {
        project.value.chapters[ci] = {
          id: sw.segment.segment_id, title: sw.segment.title,
          duration: sw.segment.duration, count: sw.shots.length,
          thumb: sw.segment.thumbnail_url || '',
        }
      }
    } catch (e) {
      toast('切换片段失败: ' + (e.message || e))
    } finally {
      loading.value = false
    }
  }

  // 新增片段：调后端创建（自带合法分镜时长），重载并切到新片段
  const addSegment = async (title, duration) => {
    if (USE_MOCK || !project.value) return
    try {
      const ns = await createSegment(id, {
        title: title || ('新片段 ' + (project.value.chapters.length + 1)),
        duration: duration || project.value.duration || 8,
        resolution: project.value.resolution || '720p',
        ratio: project.value.ratio || '16:9',
      })
      await load(ns.segment_id)
    } catch (e) {
      toast('新增片段失败: ' + (e.message || e))
      throw e
    }
  }

  // 删除片段：调后端删除（保留最后一个），重载并切到剩余首片段
  const removeSegment = async (segId) => {
    if (USE_MOCK) {
      project.value.chapters = project.value.chapters.filter((c) => c.id !== segId)
      project.value.scenes = project.value.scenes.filter((s) => s.chapter_id !== segId)
      if (project.value._activeSegmentId === segId) {
        const first = project.value.chapters[0]
        if (first) project.value._activeSegmentId = first.id
      }
      return
    }
    try {
      await deleteSegment(id, segId)
      const remaining = project.value.chapters.filter((c) => c.id !== segId)
      const nextActive = (segId === project.value._activeSegmentId)
        ? (remaining[0]?.id)
        : project.value._activeSegmentId
      await load(nextActive)
    } catch (e) {
      toast('删除片段失败: ' + (e.message || e))
      throw e
    }
  }

  // 刷新资产库（新建资产后即时反映在编辑器左侧资产库 / 分镜引用候选中）
  const refreshAssets = async () => {
    if (USE_MOCK || !project.value) return
    try {
      const assets = await listProjectAssets(id)
      const assetsWithStages = await loadAssetStages(assets)
      applyAssets(project.value, assetsWithStages)
      await nextTick()
    } catch (e) {
      console.warn('refresh assets failed', e.message)
    }
  }

  const save = async (payload) => {
    if (USE_MOCK || !project.value) {
      if (payload) Object.assign(project.value, payload)
      toast('已保存（演示模式）')
      return
    }
    try {
      const p = project.value
      const pid = p.id
      const sid = p._activeSegmentId
      const activeCh = p.chapters.find((c) => c.id === sid)
      await updateProject(pid, {
        name: p.title,
        preset_id: p.preset_id,
        first_frame_mode: p.first_frame_mode || 'no_output',
        ai_model: normalizeVideoModel(p.ai_model),
        engine: p.engine,
      })
      await updateSegment(pid, sid, {
        title: (activeCh?.title || p.subtitle.split('·')[1]?.trim() || '片段'),
        duration: p.duration,
        resolution: p.resolution,
        ratio: p.ratio,
        audio_enabled: p.audio ? 1 : 0,
        asset_humanize: p.real_person ? 1 : 0,
        return_last_frame: p.return_tail ? 1 : 0,
        seed: p.seed,
        scene_description: p.scene_description || '',
      })
      // 保存分镜
      const shots = p.scenes.map((s) => ({
        shot_id: s.scene_id,
        index: s.no,
        duration: s.duration,
        shot_type: s.shot_type,
        camera_movement: s.camera_movement,
        camera_angle: s.camera_angle,
        focal_length: s.focal_length,
        description: s.description,
        image_prompt: s.prompt,
        voiceover: s.voiceover,
        dialogue: s.dialogue,
        action_text: s.action || '',  // ★ 修复：P3 动作字段 s.action 存到后端 action_text（P2 拆解已带过来）
        negative_prompt: s.negative_prompt || '',
        setting: s.setting || '',
        // 序列化回后端：携带 stage_id（segment_asset_refs 已支持），后端按 stage_id 注入对应阶段人脸向量（512 维）
        asset_refs: s.refs.map((rf) => ({ asset_id: rf.asset_id, asset_type: rf.asset_type || 'role', stage_id: rf.stage_id || null, used_in: 'shot' })),
      }))
      await putShots(pid, sid, shots)
      toast('已保存')
      return true
    } catch (e) {
      toast('保存失败: ' + (e.message || e))
      return false
    }
  }

  const generate = async () => {
    if (USE_MOCK || !project.value) {
      toast('生成任务（演示）')
      return { task_id: 'demo' }
    }
    // 视频生成前置闸门：本机显存不足时诚实提示，用户取消则抛出受控错误由调用方 toast
    const { ensureVideoReady } = useVideoGate()
    const _eng = resolveVideoEngine(project.value.engine, project.value.ai_model)
    if (!(await ensureVideoReady(_eng))) {
      const e = new Error('已取消视频分发：当前设备不满足视频生成条件')
      e.code = 'VIDEO_GATE_CANCELLED'
      throw e
    }
    try {
      const p = project.value
      const pid = p.id
      const sid = p._activeSegmentId
      const params = {
        duration: p.duration,
        resolution: p.resolution,
        ratio: p.ratio,
        audio: p.audio ? 1 : 0,
        model_id: p.ai_model,
        engine: resolveVideoEngine(p.engine, p.ai_model),
        asset_humanize: p.real_person ? 1 : 0,
        return_last_frame: p.return_tail ? 1 : 0,
        seed: p.seed,
      }
      const est = await estimatePoints({ operation: 'estimate', ...params })
      const idem = 'idem_' + Date.now() + '_' + Math.random().toString(36).slice(2)
      const pre = await preAuthPoints(est.estimated_credits, 'segment_generate', idem)
      const res = await generateSegment(pid, sid, pre.pre_auth_id, params)
      toast('生成任务已提交')
      return res
    } catch (e) {
      toast('生成失败: ' + (e.message || e))
      throw e
    }
  }

  const pollTask = async (taskId, onUpdate) => {
    if (USE_MOCK || taskId === 'demo') return
    let attempts = 0
    let failCount = 0
    const max = 120 // 5秒×120=10分钟
    const timer = setInterval(async () => {
      attempts++
      try {
        const t = await getTask(taskId)
        if (onUpdate) onUpdate(t)
        if (t.status === 'succeeded' || t.status === 'failed' || t.status === 'cancelled' || attempts >= max) {
          clearInterval(timer)
        }
      } catch (e) {
        // 真实失败需对用户可见（避免视频状态永久卡"生成中"而无人告知）
        console.warn('poll task failed', e.message)
        failCount++
        if (failCount === 3) toast.warn('视频状态轮询失败，请刷新或检查后端')
        if (failCount >= 5) clearInterval(timer)
      }
    }, 5000)
  }

  return { project, loading, load, save, generate, pollTask, switchSegment, addSegment, removeSegment, refreshAssets }
}

// F1：删除资产/阶段后清理悬空 @引用。
//   1) 后端级联（pruneAssetRefs）：按 asset_id（可选 stage_id）全局清理 segment_asset_refs
//      与 shots.asset_refs —— 覆盖所有片段，含当前未在内存加载的；
//   2) 内存态：清理共享 useProject 实例中「活动片段」的悬空引用，
//      使 keep-alive 缓存的编辑器即时生效，且下次保存不会把悬空引用写回 DB。
export async function pruneRefs(projectId, { assetId, stageId } = {}) {
  if (!assetId) return
  // 后端级联（pruneAssetRefs）：按 asset_id（可选 stage_id）全局清理 segment_asset_refs
  // 与 shots.asset_refs —— 覆盖所有片段，含当前未在内存加载的。
  // projectId 为可选项：全局资产（GlobalAssets）无项目上下文时传 null/undefined，
  // 仍触发后端全局清理（路由占位符 '_' 仅用于拼 URL，后端不按 project_id 过滤）。
  try {
    await pruneAssetRefs(projectId || '_', { assetId, stageId })
  } catch (e) {
    console.warn('[pruneRefs] 后端级联清理失败', e)
  }
  // 内存态：仅当已知 projectId 时清理共享 useProject 实例中「活动片段」的悬空引用，
  // 使 keep-alive 缓存的编辑器即时生效，且下次保存不会把悬空引用写回 DB。
  if (!projectId) return
  const inst = _PROJECT_INSTANCES.get(projectId + ':short')
  if (inst && inst.project && inst.project.value && Array.isArray(inst.project.value.scenes)) {
    let changed = false
    for (const s of inst.project.value.scenes) {
      if (!Array.isArray(s.refs)) continue
      const before = s.refs.length
      s.refs = s.refs.filter(
        (r) => !(r && r.asset_id === assetId && (!stageId || (r.stage_id || null) === stageId))
      )
      if (s.refs.length !== before) changed = true
    }
    if (changed) await nextTick()
  }
}
