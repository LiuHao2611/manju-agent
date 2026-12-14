// ============================================================================
// 分镜 v2 API 封装 + 枚举 + 连续性预检（SPEC-DEV-003 T1）
// ----------------------------------------------------------------------------
// 与 script 模块同构：独立封装，不写进共享 api.js（该文件常被其他改动占用）。
// 预检放在前端算：它依赖「相邻镜对比」这种视图层上下文，放后端每次都要重传全表。
// ============================================================================
import { get, post, patch } from '../../api.js'

export const fetchShots = (sceneId) => get(`/script/scenes/${sceneId}/shots`)
export const fetchShotStats = (sceneId) => get(`/script/scenes/${sceneId}/shots/stats`)
export const createShot = (sceneId, fields) => post(`/script/scenes/${sceneId}/shots`, fields)
export const batchShots = (sceneId, count, template) =>
  post(`/script/scenes/${sceneId}/shots/batch`, { count, template })
export const reorderShots = (sceneId, orderedIds) =>
  post(`/script/scenes/${sceneId}/shots/reorder`, { ordered_ids: orderedIds })
export const patchShot = (shotId, fields) => patch(`/script/shots/${shotId}`, fields)
export const dropShot = (shotId, reason = '') => post(`/script/shots/${shotId}/drop`, { reason })

// ---- 枚举：必须与后端 _SHOT_SIZE_SET / _CAMERA_MOVE_SET 完全一致 ----
export const SHOT_SIZES = [
  { value: 'extreme_wide', label: '大远景', short: '大远' },
  { value: 'wide', label: '远景', short: '远' },
  { value: 'medium', label: '中景', short: '中' },
  { value: 'medium_close', label: '中近景', short: '中近' },
  { value: 'close', label: '近景', short: '近' },
  { value: 'extreme_close', label: '特写', short: '特' },
  { value: 'ots', label: '过肩', short: '过肩' },
  { value: 'pov', label: '主观', short: '主观' },
]

export const CAMERA_MOVES = [
  { value: 'fixed', label: '固定' },
  { value: 'pan', label: '摇' },
  { value: 'tilt', label: '俯仰' },
  { value: 'dolly', label: '推拉' },
  { value: 'track', label: '跟' },
  { value: 'handheld', label: '手持' },
  { value: 'crane', label: '升降' },
  { value: 'zoom', label: '变焦' },
]

export const QC_STATES = [
  { value: 'pending', label: '待检' },
  { value: 'pass', label: '通过' },
  { value: 'warn', label: '存疑' },
  { value: 'fail', label: '未过' },
]

export const SHOT_STATUS = [
  { value: 'draft', label: '草稿', tone: 'draft' },
  { value: 'ready', label: '可生成', tone: 'ready' },
  { value: 'generating', label: '生成中', tone: 'run' },
  { value: 'done', label: '已完成', tone: 'ready' },
]

export const sizeLabel = (v) => SHOT_SIZES.find((s) => s.value === v)?.label || '未定'
export const moveLabel = (v) => CAMERA_MOVES.find((s) => s.value === v)?.label || '未定'

export function humanizeShotError(err) {
  const code = err?.code
  if (code === 20051) return '这一集已锁定，分镜不能改。先回剧本解锁。'
  if (code === 40424) return '这一场不存在，可能已被删除。'
  if (code === 40427) return '这一镜不存在，可能已被删除。'
  if (code === 10001) return '填的内容不合法，检查一下景别与运镜。'
  return err?.message || '操作没有成功，请重试。'
}

// ---------------------------------------------------------------------------
// 连续性预检：返回 [{level, code, text, shotIndexes}]
//   level: 'warn' 需要处理 | 'info' 建议关注
// 规则来自 docs/design/03_分镜与导演控制模块.md §4.4。只做能在镜头表内判定的三条：
//   ① 同景别连击 ≥3  ② 同运镜连击 ≥3  ③ 角色突然消失（前后都在，中间没有）
// 「正反打空间关系」需要场景布局数据（02 模块），这里不臆测。
// ---------------------------------------------------------------------------
export function precheckShots(shots) {
  const out = []
  if (!shots || shots.length < 2) return out

  const runs = (key, label) => {
    let start = 0
    for (let i = 1; i <= shots.length; i++) {
      const same = i < shots.length && shots[i][key] && shots[i][key] === shots[start][key]
      if (!same) {
        const len = i - start
        if (len >= 3 && shots[start][key]) {
          out.push({
            level: 'warn',
            code: key === 'shot_size' ? 'size-run' : 'move-run',
            text: `第 ${shots[start].index}-${shots[i - 1].index} 镜连续 ${len} 个${label}「${key === 'shot_size' ? sizeLabel(shots[start][key]) : moveLabel(shots[start][key])}」`,
            shotIndexes: shots.slice(start, i).map((s) => s.index),
          })
        }
        start = i
      }
    }
  }
  runs('shot_size', '同景别')
  runs('camera_move', '同运镜')

  // 角色消失：某角色在第 1 镜和第 3 镜都有，第 2 镜没有
  if (shots.length >= 3) {
    for (let i = 1; i < shots.length - 1; i++) {
      const prev = new Set((shots[i - 1].characters || []).map((c) => c.character_id))
      const next = new Set((shots[i + 1].characters || []).map((c) => c.character_id))
      const cur = new Set((shots[i].characters || []).map((c) => c.character_id))
      prev.forEach((cid) => {
        if (next.has(cid) && !cur.has(cid)) {
          const name =
            (shots[i - 1].characters || []).find((c) => c.character_id === cid)?.character_name || '角色'
          out.push({
            level: 'info',
            code: 'char-gone',
            text: `第 ${shots[i].index} 镜「${name}」突然不在场，前后两镜都在`,
            shotIndexes: [shots[i].index],
          })
        }
      })
    }
  }

  // 缺参考图：可生成但参考不足
  shots.forEach((s) => {
    if ((s.status === 'ready' || s.status === 'generating') && (s.ref_count || 0) < 2) {
      out.push({
        level: 'info',
        code: 'ref-missing',
        text: `第 ${s.index} 镜标记为可生成，但参考图只有 ${s.ref_count || 0} 张`,
        shotIndexes: [s.index],
      })
    }
  })

  return out
}
