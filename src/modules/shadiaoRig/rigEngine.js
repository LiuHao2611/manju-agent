// 沙雕动画 · 骨骼引擎 V2 · rigEngine.js
// 对标 Spine Runtimes（骨骼树/世界矩阵/slot 附件）与 DragonBonesJS（slot 挂骨+运行时换附件）
// 渲染：Canvas 2D，按 slot z 序绘制，部位图随骨骼世界矩阵变换；支持 FK 拖拽 / 两骨链 IK

import { updateWorldTransform, updateLocalTransform, solveTwoBoneIK, worldToLocal, shortestArc } from './rigMath'

// 由 def 构建骨架实例
// def.bones: [{name,parent,x,y,rotation,scaleX,scaleY,length,inherit}]
// def.slots: [{name,bone,src,pivotX,pivotY,x,y,rotation,scaleX,scaleY,z}]
export function buildSkeleton(def) {
  const bones = {}
  const roots = []
  for (const bd of def.bones) {
    const bone = {
      name: bd.name,
      parent: bd.parent ? null : null, // 稍后绑定
      x: bd.x || 0, y: bd.y || 0,
      rotation: bd.rotation || 0,
      scaleX: bd.scaleX == null ? 1 : bd.scaleX,
      scaleY: bd.scaleY == null ? 1 : bd.scaleY,
      shearX: bd.shearX || 0, shearY: bd.shearY || 0,
      length: bd.length || 0,
      inherit: bd.inherit || 'normal',
      base: { x: bd.x || 0, y: bd.y || 0, rotation: bd.rotation || 0, scaleX: bd.scaleX == null ? 1 : bd.scaleX, scaleY: bd.scaleY == null ? 1 : bd.scaleY },
      w: { a: 1, b: 0, c: 0, d: 1, tx: 0, ty: 0 },
    }
    bones[bone.name] = bone
  }
  for (const bd of def.bones) {
    const bone = bones[bd.name]
    bone.parent = bd.parent ? bones[bd.parent] : null
    if (!bone.parent) roots.push(bone)
  }
  // slots 挂骨
  const slots = []
  for (const sd of def.slots || []) {
    slots.push({
      name: sd.name,
      bone: bones[sd.bone],
      src: sd.src,
      pivotX: sd.pivotX == null ? 0.5 : sd.pivotX,
      pivotY: sd.pivotY == null ? 0.5 : sd.pivotY,
      x: sd.x || 0, y: sd.y || 0,
      rotation: sd.rotation || 0,
      scaleX: sd.scaleX == null ? 1 : sd.scaleX,
      scaleY: sd.scaleY == null ? 1 : sd.scaleY,
      z: sd.z || 0,
      alpha: sd.alpha == null ? 1 : sd.alpha,
    })
  }
  return { def, bones, roots, slots, skeleton: { x: 0, y: 0, scaleX: 1, scaleY: 1 } }
}

// 拓扑序更新全部骨骼世界矩阵（def.bones 已保证父在前）
export function updateWorld(skel, skeleton) {
  for (const bd of skel.def.bones) updateWorldTransform(skel.bones[bd.name], skeleton)
}

// 将骨骼本地姿势重置为绑定姿势
export function resetPose(skel) {
  for (const bd of skel.def.bones) {
    const b = skel.bones[bd.name]
    b.x = b.base.x; b.y = b.base.y; b.rotation = b.base.rotation
    b.scaleX = b.base.scaleX; b.scaleY = b.base.scaleY
  }
}

// 渲染：先按 z 排序 slots，再逐 slot 用世界矩阵变换绘制
// images: { src: HTMLImageElement }
export function render(ctx, skel, images) {
  const sorted = [...skel.slots].sort((a, b) => (a.z || 0) - (b.z || 0))
  for (const slot of sorted) {
    const img = images[slot.src]
    if (!img || !img.complete || img.naturalWidth === 0) continue
    const w = slot.bone.w
    const px = slot.pivotX * img.naturalWidth
    const py = slot.pivotY * img.naturalHeight
    ctx.save()
    // canvas transform(a,b,c,d,e,f)：x'=a*x+c*y+e, y'=b*x+d*y+f；对应我们的矩阵 x'=a*x+b*y+tx
    ctx.transform(w.a, w.c, w.b, w.d, w.tx, w.ty)
    ctx.translate(-px, -py)
    ctx.globalAlpha = slot.alpha == null ? 1 : slot.alpha
    ctx.drawImage(img, 0, 0)
    ctx.restore()
  }
}

// 画骨骼可视化（调试/编辑）：骨线 + 关节圆 + 名称
export function drawBones(ctx, skel, opts = {}) {
  const { selected, showName = false, labels = {}, color = 'rgba(255,80,120,0.9)', selColor = '#ffd54f', jointR = 5, lineW = 3 } = opts
  for (const bd of skel.def.bones) {
    const b = skel.bones[bd.name]
    const w = b.w
    ctx.save()
    ctx.strokeStyle = selected === b.name ? selColor : color
    ctx.lineWidth = selected === b.name ? lineW + 1 : lineW
    ctx.beginPath()
    ctx.moveTo(w.tx, w.ty)
    if (b.parent) {
      ctx.lineTo(b.parent.w.tx, b.parent.w.ty)
    } else {
      // root 画个十字标记
      ctx.lineTo(w.tx + 14, w.ty)
    }
    ctx.stroke()
    // 关节圆
    ctx.fillStyle = selected === b.name ? selColor : 'rgba(255,255,255,0.85)'
    ctx.beginPath()
    ctx.arc(w.tx, w.ty, selected === b.name ? jointR + 2 : jointR, 0, Math.PI * 2)
    ctx.fill()
    ctx.strokeStyle = selected === b.name ? selColor : 'rgba(120,120,140,0.6)'
    ctx.lineWidth = 1
    ctx.stroke()
    if (showName) {
      ctx.fillStyle = 'rgba(255,255,255,0.9)'
      ctx.font = '10px sans-serif'
      ctx.fillText(labels[b.name] || b.name, w.tx + 6, w.ty - 6)
    }
    ctx.restore()
  }
}

// 拾取：命中关节圆或骨线段（屏幕坐标，y 与 canvas 一致）
export function pickBone(skel, px, py, radius = 12) {
  for (let i = skel.def.bones.length - 1; i >= 0; i--) {
    const b = skel.bones[skel.def.bones[i].name]
    const w = b.w
    const d = Math.hypot(px - w.tx, py - w.ty)
    if (d <= radius) return b
  }
  // 骨线段命中
  for (let i = skel.def.bones.length - 1; i >= 0; i--) {
    const b = skel.bones[skel.def.bones[i].name]
    if (!b.parent) continue
    const p = b.parent.w
    // 点到线段距离
    const dx = b.w.tx - p.tx, dy = b.w.ty - p.ty
    const len2 = dx * dx + dy * dy
    if (len2 < 1) continue
    let t = ((px - p.tx) * dx + (py - p.ty) * dy) / len2
    t = Math.max(0, Math.min(1, t))
    const cx = p.tx + t * dx, cy = p.ty + t * dy
    if (Math.hypot(px - cx, py - cy) <= radius * 0.7) return b
  }
  return null
}

// FK 拖拽：将骨骼朝鼠标方向旋转（本地系；子骨骼跟随即 FK 语义）
// 返回是否改动
export function fkDrag(skel, bone, px, py, apply = true) {
  const parent = bone.parent
  let baseAng
  if (parent) {
    // 目标角度 = 鼠标在父级本地系的方位角
    const lp = worldToLocal(parent, px, py)
    baseAng = Math.atan2(lp.y - bone.y, lp.x - bone.x) / (Math.PI / 180)
  } else {
    baseAng = Math.atan2(py - bone.w.ty, px - bone.w.tx) / (Math.PI / 180)
  }
  const target = baseAng
  const delta = target // 相对父系绝对角
  if (apply) bone.rotation = delta
  return delta
}

// 拖拽整骨（平移）：FK 平移语义（bone 及其子树整体位移）
export function fkMove(skel, bone, px, py, apply = true) {
  const parent = bone.parent || { w: { a: 1, b: 0, c: 0, d: 1, tx: skeletonOriginX(skel), ty: 0 } }
  const lp = worldToLocal(parent, px, py)
  if (apply) {
    bone.x = lp.x
    bone.y = lp.y
  }
  return { x: lp.x, y: lp.y }
}
function skeletonOriginX() { return 0 }

// 两骨链 IK：bone2 是 bone1 的子骨（如 上臂→下臂），target 为世界坐标
// 解算后旋转 bone1/bone2 的本地 rotation（使末端逼近目标）
export function ikDrag(skel, bone1, bone2, px, py, bendDir = 1, mix = 1) {
  const p1 = { x: bone1.w.tx, y: bone1.w.ty }
  const p2 = { x: bone2.w.tx, y: bone2.w.ty }
  const { r1, r2 } = solveTwoBoneIK(bone1, bone2, { x: px, y: py }, bendDir, mix)
  // 计算当前链方向（bone1 相对父系基线）
  const parent1 = bone1.parent
  const cur1 = parent1 ? Math.atan2(bone1.w.ty - parent1.w.ty, bone1.w.tx - parent1.w.tx) / (Math.PI / 180) - parent1Rotation(parent1) : 0
  // r1 是相对"指向目标"的增量；直接设置骨绝对角度 = 目标角 - 链弯曲补偿
  const targetAng = Math.atan2(py - p1.y, px - p1.x) / (Math.PI / 180)
  bone1.rotation = targetAng - Math.atan2(bone2.length * Math.sin(r2 * Math.PI / 180), bone1.length + bone2.length * Math.cos(r2 * Math.PI / 180)) / (Math.PI / 180)
  bone2.rotation = r2
  return { r1, r2 }
}
function parent1Rotation(p) {
  if (!p) return 0
  return Math.atan2(p.w.c, p.w.a) / (Math.PI / 180)
}

// 把骨骼角度规范化到 [0,360)（避免累计漂移）
export function normAngle(a) {
  let x = a % 360
  if (x < 0) x += 360
  return x
}

export default { buildSkeleton, updateWorld, resetPose, render, drawBones, pickBone, fkDrag, fkMove, ikDrag, normAngle }
