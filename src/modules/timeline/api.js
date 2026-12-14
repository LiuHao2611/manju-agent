// ============================================================================
// 后期时间线 v2 API（SPEC-DEV-006 T1）
// 时间线由后端从「镜的时长 + 台词」现算，前端只读，不落库。
// ============================================================================
import { get } from '../../api.js'

export const fetchTimeline = (episodeId) => get(`/script/episodes/${episodeId}/timeline`)
export const fetchExportCheck = (episodeId) => get(`/script/episodes/${episodeId}/export-check`)

/** 毫秒 → 时间码：00:01:12:08（时:分:秒:帧，25fps） */
export function timecode(ms, fps = 25) {
  const total = Math.max(0, Math.round(ms))
  const h = Math.floor(total / 3600000)
  const m = Math.floor((total % 3600000) / 60000)
  const s = Math.floor((total % 60000) / 1000)
  const f = Math.floor(((total % 1000) / 1000) * fps)
  const p2 = (n) => String(n).padStart(2, '0')
  return `${p2(h)}:${p2(m)}:${p2(s)}:${p2(f)}`
}

/** 秒级短码：92.4s / 1:32.4 */
export function shortDur(ms) {
  const s = ms / 1000
  if (s < 60) return s.toFixed(1) + 's'
  return Math.floor(s / 60) + ':' + String(Math.round(s % 60)).padStart(2, '0')
}

/** 标尺刻度：按总时长给出 6~8 个整齐的时间点 */
export function rulerTicks(totalMs) {
  const targets = [500, 1000, 2000, 5000, 10000, 15000, 30000, 60000, 120000, 300000]
  const want = 7
  const step = targets.find((t) => totalMs / t <= want) || 300000
  const ticks = []
  for (let t = 0; t <= totalMs; t += step) ticks.push({ ms: t, pct: (t / totalMs) * 100 })
  return { step, ticks }
}

export const TRACKS = [
  { key: 'v2', label: 'V2 贴图', kind: 'v', hint: '画中画与贴图，暂未接入' },
  { key: 'v1', label: 'V1 画面', kind: 'v', hint: '' },
  { key: 'a1', label: 'A1 对白', kind: 'a', hint: '' },
  { key: 'a2', label: 'A2 音乐', kind: 'a', hint: '配乐方案由 05 音频模块提供' },
  { key: 'a3', label: 'A3 音效', kind: 'a', hint: '音效与环境声' },
  { key: 's', label: 'S 字幕', kind: 's', hint: '' },
]
