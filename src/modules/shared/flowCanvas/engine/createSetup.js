// ============================================================
// 画布引擎配置（updream 自研引擎 setup 等价）
// 依据：index-Dp0S05dk.js ——
//   wheel:{disabled}, pinch:{disabled}, doubleClick:{disabled}, panning:{disabled,excluded}
//   MIN_SAFE_SCALE / MAX_SAFE_SCALE、centerZoomedOut、disablePadding
// ============================================================

export const DEFAULT_SETUP = {
  minScale: 0.2,
  maxScale: 2.5,
  // 缩小到比内容还小时是否居中（updream calculateBounds 的 centerZoomedOut）
  centerZoomedOut: true,
  // 视口与内容四周的留白（fitView 时）
  padding: 24,
  wheel: { disabled: false },
  pinch: { disabled: true },
  doubleClick: { disabled: true },
  panning: { disabled: false, excluded: [] },
}

export function createSetup(props = {}) {
  const s = { ...DEFAULT_SETUP, ...props }
  s.wheel = { ...DEFAULT_SETUP.wheel, ...(props.wheel || {}) }
  s.pinch = { ...DEFAULT_SETUP.pinch, ...(props.pinch || {}) }
  s.doubleClick = { ...DEFAULT_SETUP.doubleClick, ...(props.doubleClick || {}) }
  s.panning = { ...DEFAULT_SETUP.panning, ...(props.panning || {}) }
  return s
}
