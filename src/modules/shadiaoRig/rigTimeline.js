// 沙雕动画 · 骨骼引擎 V2 · rigTimeline.js
// 对标 Spine Animation（关键帧 + 曲线补间 + 最短弧旋转）的关键帧插值引擎

import { shortestArc, easeCurve } from './rigMath'

// 单轨插值：frames = [{t, rotation?, dy?, dx?, scaleX?, scaleY?}]，取 time 时刻各属性值
// 返回 { rotation?, dy?, dx?, scaleX?, scaleY? }（缺省属性不返回）
export function sampleFrames(frames, time) {
  if (!frames || frames.length === 0) return {}
  if (frames.length === 1) {
    const f = frames[0]
    const out = {}
    if (f.rotation !== undefined) out.rotation = f.rotation
    if (f.dy !== undefined) out.dy = f.dy
    if (f.dx !== undefined) out.dx = f.dx
    if (f.scaleX !== undefined) out.scaleX = f.scaleX
    if (f.scaleY !== undefined) out.scaleY = f.scaleY
    return out
  }
  // 找前后帧（时间循环内：允许超过末尾时回绕）
  let a = frames[0], b = frames[1]
  for (let i = 0; i < frames.length - 1; i++) {
    if (time >= frames[i].t && time <= frames[i + 1].t) { a = frames[i]; b = frames[i + 1]; break }
    if (i === frames.length - 2 && time > frames[frames.length - 1].t) { a = frames[frames.length - 1]; b = frames[0]; break }
  }
  const span = b.t - a.t
  let f = span === 0 ? 1 : (time - a.t) / span
  const curve = b.curve === undefined ? (a.curve || 'linear') : b.curve
  const e = easeCurve(Math.max(0, Math.min(1, f)), curve)
  const out = {}
  for (const k of ['rotation', 'dy', 'dx', 'scaleX', 'scaleY']) {
    if (a[k] !== undefined || b[k] !== undefined) {
      const av = a[k] === undefined ? 0 : a[k]
      const bv = b[k] === undefined ? 0 : b[k]
      if (k === 'rotation') out[k] = av + shortestArc(av, bv) * e
      else out[k] = av + (bv - av) * e
    }
  }
  return out
}

// 把动作（静态 pose 或动态 tracks）在 time 时刻的姿态应用进骨骼
// skel: buildSkeleton 产物；action: { mode:'static', pose } | { mode:'dynamic', duration, tracks }
// 先 resetPose 再叠加（保证可循环、无累计）
export function applyAction(skel, action, time, resetFirst = true) {
  if (resetFirst) resetPose(skel)
  if (!action) return
  if (action.mode === 'static' && action.pose) {
    applyPose(skel, action.pose)
    return
  }
  if (action.mode === 'dynamic' && action.tracks) {
    const t = (time % (action.duration || 1)) 
    for (const name of Object.keys(action.tracks)) {
      const bone = skel.bones[name]
      if (!bone) continue
      const v = sampleFrames(action.tracks[name], t)
      applyFrame(bone, v)
    }
  }
}

// 静态姿势应用
export function applyPose(skel, pose) {
  for (const name of Object.keys(pose || {})) {
    const bone = skel.bones[name]
    if (!bone) continue
    applyFrame(bone, pose[name])
  }
}

function applyFrame(bone, v) {
  if (v.rotation !== undefined) bone.rotation = v.rotation
  if (v.dy !== undefined) bone.y = bone.base.y + v.dy
  if (v.dx !== undefined) bone.x = bone.base.x + v.dx
  if (v.scaleX !== undefined) bone.scaleX = v.scaleX
  if (v.scaleY !== undefined) bone.scaleY = v.scaleY
}

// 动作总时长（秒）
export function actionDuration(action) {
  if (!action) return 1
  if (action.mode === 'static') return 0
  return action.duration || 1
}

export default { sampleFrames, applyAction, applyPose, actionDuration }
