// ============================================================
// 画布视口数学（updream 引擎 calculateBounds / transform 等价）
//   state = { scale, positionX, positionY }
//   transform = translate(positionX,positionY) scale(scale)，origin 0 0
// ============================================================

export function clamp(v, min, max) {
  return Math.max(min, Math.min(max, v))
}

/** 内容边界（未缩放坐标系） */
export function contentBounds(nodes) {
  if (!nodes || !nodes.length) return null
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
  for (const n of nodes) {
    const w = n.width || 200
    const h = n.height || 120
    minX = Math.min(minX, n.x || 0)
    minY = Math.min(minY, n.y || 0)
    maxX = Math.max(maxX, (n.x || 0) + w)
    maxY = Math.max(maxY, (n.y || 0) + h)
  }
  if (!Number.isFinite(minX)) return null
  return { minX, minY, maxX, maxY, width: maxX - minX, height: maxY - minY }
}

/** 计算 fitView 视口（updream calculateBounds 等价） */
export function calculateBounds(wrapperW, wrapperH, bounds, setup) {
  if (!bounds || !wrapperW || !wrapperH) return null
  const pad = setup.padding || 24
  const innerW = Math.max(1, wrapperW - pad * 2)
  const innerH = Math.max(1, wrapperH - pad * 2)
  const scale = clamp(
    Math.min(innerW / Math.max(1, bounds.width), innerH / Math.max(1, bounds.height)),
    setup.minScale || 0.2,
    setup.maxScale || 2.5,
  )
  const cx = bounds.minX + bounds.width / 2
  const cy = bounds.minY + bounds.height / 2
  let positionX = wrapperW / 2 - cx * scale
  let positionY = wrapperH / 2 - cy * scale
  if (setup.centerZoomedOut && scale < 1) {
    // 内容小于视口：居中
    positionX = (wrapperW - bounds.width * scale) / 2 - bounds.minX * scale
    positionY = (wrapperH - bounds.height * scale) / 2 - bounds.minY * scale
  }
  return { scale, positionX, positionY }
}

/** 视口 transform 样式
 *  translate 在渲染出口取整对齐像素网格：positionX/positionY 落在半像素时
 *  文字会被半像素采样（抗锯齿错位）导致发糊。实测 scale=1 下 translate
 *  小数 vs 整数的拉普拉斯方差 3541 vs 10336，肉眼可见一糊一锐。
 *  只取整渲染值，state 本身保持原始精度（screenToContent/zoomAt 不受影响）。 */
export function transformStyles(state) {
  const x = Math.round(state.positionX)
  const y = Math.round(state.positionY)
  return {
    transform: `translate(${x}px, ${y}px) scale(${state.scale})`,
    transformOrigin: '0 0',
  }
}

/** 以指针为中心缩放：scale 变化后修正 position，保持指针下的内容点不动 */
export function zoomAt(state, nextScale, cx, cy) {
  const s = state.scale
  if (Math.abs(s - nextScale) < 1e-6) return state
  const k = nextScale / s
  return {
    scale: nextScale,
    positionX: cx - (cx - state.positionX) * k,
    positionY: cy - (cy - state.positionY) * k,
  }
}

/** 屏幕坐标 → 内容坐标（逆变换） */
export function screenToContent(state, sx, sy) {
  return {
    x: (sx - state.positionX) / state.scale,
    y: (sy - state.positionY) / state.scale,
  }
}

/** 内容坐标 → 屏幕坐标 */
export function contentToScreen(state, cx, cy) {
  return {
    x: cx * state.scale + state.positionX,
    y: cy * state.scale + state.positionY,
  }
}

/** 事件坐标 → 相对容器的本地坐标 */
export function localPoint(el, evt) {
  const rect = el.getBoundingClientRect()
  return {
    x: evt.clientX - rect.left,
    y: evt.clientY - rect.top,
  }
}
