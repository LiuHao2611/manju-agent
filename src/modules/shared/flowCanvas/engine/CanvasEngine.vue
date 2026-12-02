<!--
  自研画布引擎（updream TransformWrapper 架构的 Vue 等价实现）
  ------------------------------------------------------------
  依据 index-Dp0S05dk.js / CanvasPage-Cp4a7yVv.js：
    · 引擎实例 state = { scale, positionX, positionY }
    · wrapperComponent/contentComponent 双层结构，content 应用
      translate(positionX,positionY) scale(scale) 变换
    · wheel/pinch/doubleClick/panning 可配置开关
    · zoomIn/zoomOut/zoomTo 命令 API（useImperativeHandle 等价 → defineExpose）
    · 画布级交互：滚轮缩放（指针为中心）、空白拖拽平移/框选、
      右键菜单事件透传
    · 模式：panMode 为「基线模式」，Space 按住临时反向切换（官方 FcBottomBar
      快捷键语义同源）。工作流画布为只读视图，故 panMode 默认 true（拖动模式，
      左键拖空白平移画布），按住 Space 临时框选；底栏另有模式切换胶囊。
    · 空白单击无论当前模式都派发 pane-click（用于取消节点高亮，见 F11）
  ------------------------------------------------------------
  节点渲染由 slot 提供（父组件把节点组件 absolute 定位在 content 层），
  本组件只负责视口变换与画布级交互，不感知节点内部。
-->
<template>
  <div
    ref="wrapperEl"
    class="ce-wrapper"
    :class="{ 'ce-pan': panNow() }"
    @wheel="onWheel"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="onPointerUp"
    @pointercancel="onPointerUp"
    @contextmenu="onContextMenu"
  >
    <div ref="contentEl" class="ce-content" :style="contentStyle">
      <slot />
    </div>

    <!-- 框选矩形（select 模式拖拽空白） -->
    <div
      v-if="box && box.w > 2 && box.h > 2"
      class="ce-box"
      :style="{ left: box.x + 'px', top: box.y + 'px', width: box.w + 'px', height: box.h + 'px' }"
    />

    <!-- 拖线预览（从节点端口拉出） -->
    <svg
      v-if="wire"
      class="ce-wire"
      :style="{ left: 0, top: 0, width: '100%', height: '100%' }"
    >
      <line
        :x1="wire.x1" :y1="wire.y1"
        :x2="wire.x2" :y2="wire.y2"
        stroke="var(--ce-accent, #8ab4ff)" stroke-width="1.5"
        stroke-dasharray="5 4"
      />
    </svg>
  </div>
</template>

<script setup>
import { computed, reactive, ref, onMounted, onUnmounted, watch } from 'vue'
import { DEFAULT_SETUP } from './createSetup'
import {
  clamp, calculateBounds, transformStyles, zoomAt,
  screenToContent, contentToScreen, localPoint,
} from './bounds'

const props = defineProps({
  setup: { type: Object, default: () => DEFAULT_SETUP },
  panMode: { type: Boolean, default: false },
  nodes: { type: Array, default: () => [] },
  // 初始视口
  initialViewport: { type: Object, default: () => null },
})

const emit = defineEmits([
  'viewport-change',   // (state)
  'selection-box',     // (rect: {x,y,w,h} content 坐标, nodes 命中数组)
  'selection-end',
  'context-menu',      // (evt)
  'pane-click',
])

const wrapperEl = ref(null)
const contentEl = ref(null)

const state = reactive({ scale: 1, positionX: 0, positionY: 0 })
const box = ref(null)          // 框选矩形（视口坐标）
const wire = ref(null)         // 拖线预览

// ---------- 交互状态机 ----------
let drag = null // { mode:'pan'|'box'|'node'|'wire', startX, startY, lastX, lastY, targetId, moved }
let rafId = null

// ---------- 模式（官方 FcBottomBar 语义：Space 是模式切换快捷键） ----------
// panMode = 基线模式；Space 按住 → 临时切到另一种模式，松开还原。
// 只读工作流画布 panMode=true（拖动模式），故默认左键拖空白即平移画布。
const spaceHeld = ref(false)
const panNow = () => (props.panMode ? !spaceHeld.value : spaceHeld.value)

function isTypingTarget(t) {
  return t instanceof Element && !!t.closest('input, textarea, [contenteditable="true"]')
}
function onKeyDown(e) {
  if (e.code !== 'Space' || isTypingTarget(e.target)) return
  spaceHeld.value = true
  e.preventDefault() // 阻止空格滚动页面
}
function onKeyUp(e) {
  if (e.code === 'Space') spaceHeld.value = false
}

const setup = computed(() => props.setup || DEFAULT_SETUP)
const contentStyle = computed(() => transformStyles(state))

// ---------- 视口命令（官方 useImperativeHandle → defineExpose） ----------
function zoomIn() { zoomTo(state.scale * 1.2) }
function zoomOut() { zoomTo(state.scale / 1.2) }

function zoomTo(nextScale, cx, cy) {
  const s = clamp(nextScale, setup.value.minScale, setup.value.maxScale)
  let pos
  if (typeof cx === 'number' && typeof cy === 'number') {
    pos = zoomAt(state, s, cx, cy)
  } else {
    const el = wrapperEl.value
    const w = el?.clientWidth || 800
    const h = el?.clientHeight || 500
    pos = zoomAt(state, s, w / 2, h / 2)
  }
  Object.assign(state, pos)
  emit('viewport-change', { ...state })
}

function setViewport(v) {
  Object.assign(state, {
    scale: clamp(v?.scale ?? state.scale, setup.value.minScale, setup.value.maxScale),
    positionX: v?.positionX ?? state.positionX,
    positionY: v?.positionY ?? state.positionY,
  })
  emit('viewport-change', { ...state })
}

function fitView(padding) {
  const el = wrapperEl.value
  if (!el) return
  const b = calculateBounds(el.clientWidth, el.clientHeight, contentBounds(), {
    ...setup.value,
    padding: typeof padding === 'number' ? padding : setup.value.padding,
  })
  if (b) {
    Object.assign(state, b)
    emit('viewport-change', { ...state })
  }
}

// ---------- 视口尺寸（视图居中计算用） ----------
function getSize() {
  const el = wrapperEl.value
  const w = el?.clientWidth || 0
  const h = el?.clientHeight || 0
  return { w, h, centerX: w / 2, centerY: h / 2 }
}

// ---------- 定位到内容坐标（自由画布「◎ 定位」节点命令，纯视口操作） ----------
// cx/cy = 内容坐标；对中心点做居中，scale 缺省沿用当前缩放（传数字则改缩放）。
function centerOn(cx, cy, nextScale) {
  const el = wrapperEl.value
  if (!el) return
  const scale = nextScale == null
    ? state.scale
    : clamp(nextScale, setup.value.minScale, setup.value.maxScale)
  const vw = el.clientWidth || 800
  const vh = el.clientHeight || 500
  Object.assign(state, {
    scale,
    positionX: vw / 2 - cx * scale,
    positionY: vh / 2 - cy * scale,
  })
  emit('viewport-change', { ...state })
}

function contentBounds() {
  const el = contentEl.value
  if (!el) return null
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
  for (const child of el.children) {
    const r = child.getBoundingClientRect()
    const wr = el.getBoundingClientRect()
    // 子元素相对 content 的原点（注意 transform scale 影响 rect）
    const x = (r.left - wr.left) / state.scale
    const y = (r.top - wr.top) / state.scale
    const w = r.width / state.scale
    const h = r.height / state.scale
    minX = Math.min(minX, x)
    minY = Math.min(minY, y)
    maxX = Math.max(maxX, x + w)
    maxY = Math.max(maxY, y + h)
  }
  if (!Number.isFinite(minX)) return null
  return { minX, minY, maxX, maxY, width: maxX - minX, height: maxY - minY }
}

function screenToContentPoint(sx, sy) {
  return screenToContent(state, sx, sy)
}

// ---------- 滚轮缩放（以指针为中心；官方 wheel 逻辑） ----------
function onWheel(e) {
  if (setup.value.wheel?.disabled) return
  e.preventDefault()
  e.stopPropagation()
  const el = wrapperEl.value
  if (!el) return
  const p = localPoint(el, e)
  const factor = e.deltaY < 0 ? 1.1 : 1 / 1.1
  zoomTo(state.scale * factor, p.x, p.y)
}

// ---------- 指针交互 ----------
function onPointerDown(e) {
  // 只响应主键（左键）；右键留给 contextmenu
  if (e.button !== 0) return
  const el = wrapperEl.value
  if (!el) return
  const p = localPoint(el, e)

  // 节点交互豁免（本画布的节点卡自带点击/绑定按钮，需要拿到 click）：
  // setPointerCapture 会把后续 click 重定向到容器，导致节点内的点击全部失效。
  const t = e.target
  const insideNode = t instanceof Element && !!t.closest('.wf-node')
  // 节点内按下一律不接管：节点卡自带点击/绑定按钮，需要拿到 click；
  // 且 setPointerCapture 会把后续 click 重定向到容器，导致节点内点击全部失效。
  // （本视图节点不可拖拽，无需「从节点起手平移」，与移植前的等效行为一致）
  if (insideNode) return

  // 节点拖拽/连线由 NodeCard 内部处理并 stopPropagation；
  // 到达这里的都是画布空白处
  drag = { mode: panNow() ? 'pan' : 'box', startX: p.x, startY: p.y, lastX: p.x, lastY: p.y, moved: false }
  el.setPointerCapture?.(e.pointerId)
}

function onPointerMove(e) {
  if (!drag) return
  const el = wrapperEl.value
  if (!el) return
  const p = localPoint(el, e)
  const dx = p.x - drag.startX
  const dy = p.y - drag.startY
  if (!drag.moved && Math.hypot(dx, dy) > 3) drag.moved = true

  if (drag.mode === 'pan') {
    state.positionX += p.x - drag.lastX
    state.positionY += p.y - drag.lastY
    emit('viewport-change', { ...state })
  } else if (drag.mode === 'box') {
    const x = Math.min(drag.startX, p.x)
    const y = Math.min(drag.startY, p.y)
    box.value = { x, y, w: Math.abs(dx), h: Math.abs(dy) }
    // 命中检测：框选矩形与节点矩形相交（节点坐标在 content 层，box 在视口坐标）
    const b = box.value
    const hit = props.nodes.filter((n) => {
      const r = contentToScreen(state, n.x || 0, n.y || 0)
      const nw = n.width || 200
      const nh = n.height || 120
      const nr = contentToScreen(state, (n.x || 0) + nw, (n.y || 0) + nh)
      return !(r.x > b.x + b.w || nr.x < b.x || r.y > b.y + b.h || nr.y < b.y)
    })
    emit('selection-box', { ...b, hit })
  }
  drag.lastX = p.x
  drag.lastY = p.y
}

function onPointerUp(e) {
  if (!drag) return
  const wasClick = !drag.moved
  const mode = drag.mode
  drag = null
  if (mode === 'box' && box.value) {
    if (box.value.w > 2 && box.value.h > 2) emit('selection-end')
    box.value = null
  }
  // 空白单击（无论当前是平移还是框选模式）都要派发 pane-click，
  // 否则「点节点高亮 → 点空白」无法取消高亮（F11）。
  if (wasClick) {
    emit('pane-click', e)
  }
}

// ---------- 右键（透传给父级 → ContextMenu） ----------
function onContextMenu(e) {
  e.preventDefault()
  emit('context-menu', e)
}

// ---------- 连线预览（由 NodeCard 的端口发起） ----------
function startWire(fromId, sx, sy) {
  wire.value = { x1: sx, y1: sy, x2: sx, y2: sy, fromId }
}
function moveWire(sx, sy) {
  if (wire.value) Object.assign(wire.value, { x2: sx, y2: sy })
}
function endWire() { wire.value = null }

// 节点内容坐标 → 视口坐标（NodeCard 端口用）
function nodeToScreen(cx, cy) { return contentToScreen(state, cx, cy) }

defineExpose({
  zoomIn, zoomOut, zoomTo, setViewport, fitView, centerOn, getSize,
  screenToContent: screenToContentPoint,
  contentToScreen: nodeToScreen,
  getState: () => ({ ...state }),
  startWire, moveWire, endWire,
})

watch(() => props.panMode, () => { box.value = null; drag = null })

onMounted(() => {
  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('keyup', onKeyUp)
  if (props.initialViewport) setViewport(props.initialViewport)
  else fitView()
})
onUnmounted(() => {
  window.removeEventListener('keydown', onKeyDown)
  window.removeEventListener('keyup', onKeyUp)
  if (rafId) cancelAnimationFrame(rafId)
})
</script>

<style scoped>
.ce-wrapper {
  position: absolute;
  inset: 0;
  overflow: hidden;
  touch-action: none;
  user-select: none;
  background: transparent;
}
.ce-wrapper.ce-pan { cursor: grab; }
.ce-wrapper.ce-pan:active { cursor: grabbing; }
.ce-content {
  position: absolute;
  left: 0;
  top: 0;
  width: 0;
  height: 0;
  will-change: transform;
}
.ce-box {
  position: absolute;
  border: 1px solid var(--ce-accent, #8ab4ff);
  background: color-mix(in srgb, var(--ce-accent, #8ab4ff) 10%, transparent);
  pointer-events: none;
  z-index: 20;
}
.ce-wire {
  position: absolute;
  pointer-events: none;
  z-index: 19;
}
</style>
