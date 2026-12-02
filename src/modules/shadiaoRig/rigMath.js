// 沙雕动画 · 骨骼引擎 V2 · rigMath.js
// 对标 Spine Runtimes（2026 新版 BonePose）的 2×2 仿射矩阵骨骼数学，纯函数实现，前后端同构
// 世界变换 = 2×2 矩阵 [a b; c d] + 平移 (tx,ty)；本地→世界 = parentMatrix × localMatrix

const DEG_RAD = Math.PI / 180

// 本地姿势 → 本地矩阵（Spine BonePose.updateWorldTransform 等价）
export function localMatrix(rotation, scaleX, scaleY, shearX, shearY) {
  const rx = (rotation + shearX) * DEG_RAD
  const ry = (rotation + 90 + shearY) * DEG_RAD
  return {
    a: Math.cos(rx) * scaleX,
    b: Math.cos(ry) * scaleY,
    c: Math.sin(rx) * scaleX,
    d: Math.sin(ry) * scaleY,
  }
}

// Inherit 继承模式（Spine BoneData.Inherit）
export const INHERIT = {
  NORMAL: 'normal', // 全继承（默认）
  ONLY_TRANSLATION: 'onlyTranslation', // 只继承位移
  NO_ROTATION_OR_REFLECTION: 'noRotationOrReflection',
  NO_SCALE: 'noScale',
  NO_SCALE_OR_REFLECTION: 'noScaleOrReflection',
}

// 计算骨骼世界变换（Spine BonePose.updateWorldTransform 等价移植）
// bone: { x,y,rotation,scaleX,scaleY,shearX,shearY,inherit, parent }
// skeleton: { x,y,scaleX,scaleY }
// 结果写入 bone.w = { a,b,c,d,tx,ty }
export function updateWorldTransform(bone, skeleton) {
  const { x, y, rotation, scaleX, scaleY, shearX, shearY } = bone
  const inherit = bone.inherit || INHERIT.NORMAL
  const parent = bone.parent

  if (!parent) {
    // Root bone：直接应用骨架级缩放/位移
    const sx = skeleton.scaleX, sy = skeleton.scaleY
    const rx = (rotation + shearX) * DEG_RAD
    const ry = (rotation + 90 + shearY) * DEG_RAD
    bone.w = {
      a: Math.cos(rx) * scaleX * sx,
      b: Math.cos(ry) * scaleY * sx,
      c: Math.sin(rx) * scaleX * sy,
      d: Math.sin(ry) * scaleY * sy,
      tx: x * sx + skeleton.x,
      ty: y * sy + skeleton.y,
    }
    return
  }

  const pw = parent.w
  const pa = pw.a, pb = pw.b, pc = pw.c, pd = pw.d
  const tx = pa * x + pb * y + pw.tx
  const ty = pc * x + pd * y + pw.ty

  switch (inherit) {
    case INHERIT.ONLY_TRANSLATION: {
      const sx = skeleton.scaleX, sy = skeleton.scaleY
      const rx = (rotation + shearX) * DEG_RAD
      const ry = (rotation + 90 + shearY) * DEG_RAD
      bone.w = {
        a: Math.cos(rx) * scaleX * sx,
        b: Math.cos(ry) * scaleY * sx,
        c: Math.sin(rx) * scaleX * sy,
        d: Math.sin(ry) * scaleY * sy,
        tx, ty,
      }
      break
    }
    case INHERIT.NO_ROTATION_OR_REFLECTION: {
      const sx = skeleton.scaleX, sy = skeleton.scaleY, sxi = 1 / sx, syi = 1 / sy
      let pax = pa * sxi, pcx = pc * syi
      let s = pax * pax + pcx * pcx
      let r = 0
      if (s > 1e-8) {
        s = Math.abs(pa * pd * syi - pb * sxi * pc) / s
        pb = pcx * s
        pd = pax * s
        r = rotation - Math.atan2(pcx, pax) / DEG_RAD
      } else {
        pax = 0
        pcx = 0
        r = rotation - 90 + Math.atan2(pd, pb) / DEG_RAD
      }
      const rx = (r + shearX) * DEG_RAD
      const ry = (r + shearY + 90) * DEG_RAD
      const la = Math.cos(rx) * scaleX
      const lb = Math.cos(ry) * scaleY
      const lc = Math.sin(rx) * scaleX
      const ld = Math.sin(ry) * scaleY
      bone.w = {
        a: (pax * la - pb * lc) * sx,
        b: (pax * lb - pb * ld) * sx,
        c: (pcx * la + pd * lc) * sy,
        d: (pcx * lb + pd * ld) * sy,
        tx, ty,
      }
      break
    }
    case INHERIT.NO_SCALE:
    case INHERIT.NO_SCALE_OR_REFLECTION: {
      const sx = skeleton.scaleX, sy = skeleton.scaleY, sxi = 1 / sx, syi = 1 / sy
      const r = rotation * DEG_RAD, cos = Math.cos(r), sin = Math.sin(r)
      let za = (pa * cos + pb * sin) * sxi
      let zc = (pc * cos + pd * sin) * syi
      const s = 1 / Math.sqrt(za * za + zc * zc)
      za *= s
      zc *= s
      let zb = -zc, zd = za
      if (inherit === INHERIT.NO_SCALE && (pa * pd - pb * pc < 0) !== (sx < 0 !== sy < 0)) {
        zb = -zb
        zd = -zd
      }
      const rx = shearX * DEG_RAD
      const ry = (90 + shearY) * DEG_RAD
      const la = Math.cos(rx) * scaleX
      const lb = Math.cos(ry) * scaleY
      const lc = Math.sin(rx) * scaleX
      const ld = Math.sin(ry) * scaleY
      bone.w = {
        a: (za * la + zb * lc) * sx,
        b: (za * lb + zb * ld) * sx,
        c: (zc * la + zd * lc) * sy,
        d: (zc * lb + zd * ld) * sy,
        tx, ty,
      }
      break
    }
    case INHERIT.NORMAL:
    default: {
      const la = localMatrix(rotation, scaleX, scaleY, shearX, shearY)
      bone.w = {
        a: pa * la.a + pb * la.c,
        b: pa * la.b + pb * la.d,
        c: pc * la.a + pd * la.c,
        d: pc * la.b + pd * la.d,
        tx, ty,
      }
    }
  }
}

// 世界矩阵 → 本地姿势（Spine updateLocalTransform 等价；用于 FK 拖拽后回写 / 约束）
// 返回 {x,y,rotation,scaleX,scaleY,shearX,shearY}
export function updateLocalTransform(bone, skeleton) {
  const sx = skeleton.scaleX, sy = skeleton.scaleY
  if (!bone.parent) {
    const sxi = 1 / sx, syi = 1 / sy
    const w = bone.w
    const rot = set4(w.a * sxi, w.b * sxi, w.c * syi, w.d * syi)
    bone.x = (w.tx - skeleton.x) * sxi
    bone.y = (w.ty - skeleton.y) * syi
    bone.rotation = rot.rotation
    bone.scaleX = rot.scaleX
    bone.scaleY = rot.scaleY
    bone.shearX = rot.shearX
    bone.shearY = rot.shearY
    return
  }
  const pw = bone.parent.w
  const pad = pw.a * pw.d - pw.b * pw.c
  const pid = 1 / (pad || 1e-9)
  const ia = pw.d * pid, ib = pw.b * pid, ic = pw.c * pid, id = pw.a * pid
  const dx = bone.w.tx - pw.tx, dy = bone.w.ty - pw.ty
  bone.x = dx * ia - dy * ib
  bone.y = dy * id - dx * ic
  const w = bone.w
  const ra = ia * w.a - ib * w.c
  const rb = ia * w.b - ib * w.d
  const rc = id * w.c - ic * w.a
  const rd = id * w.d - ic * w.b
  const rot = set4(ra, rb, rc, rd)
  bone.rotation = rot.rotation
  bone.scaleX = rot.scaleX
  bone.scaleY = rot.scaleY
  bone.shearX = rot.shearX
  bone.shearY = rot.shearY
}

// 2×2 矩阵 → (rotation, scaleX, scaleY, shearX, shearY)（Spine set4 等价）
export function set4(ra, rb, rc, rd) {
  const x = ra * ra + rc * rc
  const y = rb * rb + rd * rd
  let shearX = 0, scaleX = 0, scaleY = 0, shearY = 0
  if (x > 1e-8) {
    shearX = Math.atan2(rc, ra) / DEG_RAD
    scaleX = Math.sqrt(x)
  } else {
    shearX = 0
    scaleX = 0
  }
  scaleY = Math.sqrt(y)
  if (y > 1e-8) {
    shearY = Math.atan2(rd, rb) / DEG_RAD
    if (ra * rd - rb * rc < 0) {
      scaleY = -scaleY
      shearY += 90
    } else {
      shearY -= 90
    }
    if (shearY > 180) shearY -= 360
    else if (shearY <= -180) shearY += 360
  } else {
    shearY = 0
  }
  return { rotation: shearX, scaleX, scaleY, shearX, shearY }
}

// 世界坐标点 → 本地坐标点（逆矩阵变换；拾取/拖拽用）
export function worldToLocal(bone, px, py) {
  const w = bone.w
  const pad = w.a * w.d - w.b * w.c
  const pid = 1 / (pad || 1e-9)
  const ia = w.d * pid, ib = w.b * pid, ic = w.c * pid, id = w.a * pid
  const dx = px - w.tx, dy = py - w.ty
  return { x: dx * ia - dy * ib, y: dy * id - dx * ic }
}

// 两骨链 IK 解析解（Spine IKConstraint classic 等价）：给定上臂/下臂长度与目标点，解出两骨角度
// bone1/bone2: {rotation(deg), length}；target: 世界坐标；bendDir: 1 / -1；mix: 0..1
// 返回 { r1, r2 }（相对自身基线的旋转增量，度）
export function solveTwoBoneIK(bone1, bone2, targetWorld, bendDir = 1, mix = 1) {
  // 先把目标点转成 bone1 本地系（相对 bone1 的世界方位角）
  const p1 = { x: bone1.w.tx, y: bone1.w.ty }
  const dx = targetWorld.x - p1.x
  const dy = targetWorld.y - p1.y
  const targetAng = Math.atan2(dy, dx) / DEG_RAD
  const l1 = bone1.length || 0
  const l2 = bone2.length || 0
  const dist = Math.sqrt(dx * dx + dy * dy)
  let cos = (dist * dist - l1 * l1 - l2 * l2) / (2 * l1 * l2)
  if (cos < -1) cos = -1
  else if (cos > 1) cos = 1
  let r2 = Math.acos(cos) / DEG_RAD
  if (bendDir < 0) r2 = -r2
  let r1 = Math.atan2(dy, dx) / DEG_RAD - Math.atan2(l2 * Math.sin(r2 * DEG_RAD), l1 + l2 * Math.cos(r2 * DEG_RAD)) / DEG_RAD
  if (mix < 1) {
    r1 *= mix
    r2 *= mix
  }
  return { r1, r2 }
}

// 角度最短弧（差 wrap 到 [-180,180]）
export function shortestArc(a, b) {
  let d = ((b - a + 540) % 360) - 180
  if (d <= -180) d = 180
  return d
}

// 缓动函数（对标 Spine 曲线：linear/stepped/bezier 与常见缓动）
export function easeCurve(f, curve) {
  if (curve === 'stepped') return f < 1 ? 0 : 1
  if (Array.isArray(curve) && curve.length === 4) {
    // 立方贝塞尔（Spine 曲线控制点 [cx1, cy1, cx2, cy2]，y 为 0..1 时间映射）
    const [cx1, cy1, cx2, cy2] = curve
    // 用二分/牛顿求 x(t)=f 对应的 t，再取 y(t)
    let lo = 0, hi = 1, t = 0.5
    for (let i = 0; i < 12; i++) {
      const xt = bezierX(t, cx1, cx2)
      if (Math.abs(xt - f) < 1e-5) break
      if (xt < f) lo = t
      else hi = t
      t = (lo + hi) / 2
    }
    return bezierY(t, cy1, cy2)
  }
  switch (curve) {
    case 'easeIn': return f * f * f
    case 'easeOut': return 1 - Math.pow(1 - f, 3)
    case 'easeInOut': return f < 0.5 ? 4 * f * f * f : 1 - Math.pow(-2 * f + 2, 3) / 2
    case 'bounce': {
      const n1 = 7.5625, d1 = 2.75
      if (f < 1 / d1) return n1 * f * f
      if (f < 2 / d1) return n1 * (f -= 1.5 / d1) * f + 0.75
      if (f < 2.5 / d1) return n1 * (f -= 2.25 / d1) * f + 0.9375
      return n1 * (f -= 2.625 / d1) * f + 0.984375
    }
    case 'elastic': {
      if (f === 0 || f === 1) return f
      const p = 0.3
      return Math.pow(2, -10 * f) * Math.sin((f - p / 4) * (2 * Math.PI) / p) + 1
    }
    case 'linear':
    default: return f
  }
}
function bezierX(t, cx1, cx2) {
  const u = 1 - t
  return 3 * u * u * t * cx1 + 3 * u * t * t * cx2 + t * t * t
}
function bezierY(t, cy1, cy2) {
  const u = 1 - t
  return 3 * u * u * t * cy1 + 3 * u * t * t * cy2 + t * t * t
}

export default { updateWorldTransform, updateLocalTransform, solveTwoBoneIK, worldToLocal, easeCurve, shortestArc, INHERIT }
