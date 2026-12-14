// ============================================================================
// 剧本 v2 API 封装（SPEC-DEV-001 T4 的 14 个端点）
// ----------------------------------------------------------------------------
// 为什么不写进 src/api.js：那个文件是全站共享的单一真源，当前工作区已有他人
// 未提交改动；v2 模块自带封装可独立演进，避免互相干扰。
//
// 统一走 api.js 的 get/post/patch，它们已处理 `{code,data,message}` 信封解包，
// 因此这里拿到的是 data 本体（注意：tree/建集/建场/建台词都直接返回对象或数组，
// 没有 {episodes:[...]} 这层包装——以实测为准，见后端 13.2 节差异表）。
// ============================================================================
import { get, post, patch } from '../../api.js'

/** 季→集三级树（首次调用会自建第 1 季 + 第 1 集，故用 GET 也有写入，后端已提交） */
export const fetchTree = (pid) => get(`/projects/${pid}/script/tree`)

/** 集详情：集字段 + scenes[]（每场带 line_count，不含台词正文） */
export const fetchEpisode = (eid) => get(`/script/episodes/${eid}`)

/** 某场台词（含 character_name，后端 LEFT JOIN 一次带出） */
export const fetchLines = (sid) => get(`/script/scenes/${sid}/lines`)

/** 项目角色列表（含出场统计） */
export const fetchCharacters = (pid) => get(`/projects/${pid}/script/characters`)

/** 新建集：season_id 必填；count 默认 1 */
export const createEpisodes = (pid, seasonId, count = 1) =>
  post(`/projects/${pid}/script/episodes`, { season_id: seasonId, count })

/** 新建场：location 必填（后端 create_scene 的实现约束） */
export const createScene = (eid, fields) => post(`/script/episodes/${eid}/scenes`, fields)

/** 新建台词：text 必填；kind 默认 dialogue */
export const createLine = (sid, fields) => post(`/script/scenes/${sid}/lines`, fields)

/** 改台词：只传要改的字段，未传字段不动 */
export const patchLine = (lid, fields) => patch(`/script/lines/${lid}`, fields)

/** 改集：locked / title / one_line / hook_open / hook_mid / hook_end / status */
export const patchEpisode = (eid, fields) => patch(`/script/episodes/${eid}`, fields)

/** 改场 */
export const patchScene = (sid, fields) => patch(`/script/scenes/${sid}`, fields)

/** 软删除 */
export const dropLine = (lid, reason = '') => post(`/script/lines/${lid}/drop`, { reason })
export const dropScene = (sid, reason = '') => post(`/script/scenes/${sid}/drop`, { reason })
export const dropEpisode = (eid, reason = '') => post(`/script/episodes/${eid}/drop`, { reason })

/** 集排序（锁定集位置不可变，后端抛 SCRIPT_REORDER_LOCKED） */
export const reorderEpisodes = (seasonId, pid, orderedIds) =>
  post(`/script/seasons/${seasonId}/reorder-episodes`, { project_id: pid, ordered_ids: orderedIds })

// ---- 常量：与后端 _LINE_KIND_SET / _EP_STATUS_SET 对齐 ----
// 必须与后端 _LINE_KIND_SET 完全一致，否则新建/修改会被判 10001「非法台词类型」
export const LINE_KINDS = [
  { value: 'dialogue', label: '对白' },
  { value: 'narration', label: '旁白' },
  { value: 'voiceover', label: '画外' },
  { value: 'inner', label: '内心' },
]

export const EPISODE_STATUS = [
  { value: 'draft', label: '草稿' },
  { value: 'confirmed', label: '已确认' },
  { value: 'delivered', label: '已交付' },
]

/** 错误码 → 人话（沉浸感红线：不出现 error code、不出现「语料/提示词」等开发词） */
export function humanizeError(err) {
  const code = err?.code
  if (code === 20052) return '这是旧结构项目，已转为只读归档。续作请新建项目。'
  if (code === 20051) return '这一集已锁定，先解锁才能改。'
  if (code === 20054) return '锁定的集位置不能移动。'
  if (code === 40423) return '这一集不存在，可能已被删除。'
  if (code === 40424) return '这一场不存在，可能已被删除。'
  if (code === 40425) return '这句台词不存在，可能已被删除。'
  if (code === 40400) return '项目不存在。'
  if (code === 10001) return '这个操作的内容不合法，检查一下填的东西。'
  return err?.message || '操作没有成功，请重试。'
}

// ---- 人物小传（A2 / T8）----
export const fetchBios = (pid) => get(`/projects/${pid}/script/bios`)
export const saveBio = (cid, fields) => patch(`/script/bios/${cid}`, fields)

// ---- 人物关系图谱（A3 / T9）----
export const fetchRelations = (pid) => get(`/projects/${pid}/script/relations`)
export const createRelation = (pid, fields) => post(`/projects/${pid}/script/relations`, fields)
export const fetchCharacterScenes = (pid, cid) => get(`/projects/${pid}/script/characters/${cid}/scenes`)

// ---- 章节事件表（A5 / T9）----
export const fetchEvents = (pid) => get(`/projects/${pid}/script/events`)
export const createEvent = (pid, fields) => post(`/projects/${pid}/script/events`, fields)
export const patchEvent = (pid, eid, fields) => patch(`/projects/${pid}/script/events/${eid}`, fields)
