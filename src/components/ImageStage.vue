<script setup>
/**
 * 可复用图片舞台：滚轮缩放、拖拽平移、双击切换、旋转/翻转、键盘快捷键。
 *
 * 设计参考（2026 主流图片查看器通用交互）：
 *   - react-viewer / vue3-viewer：滚轮以鼠标为中心缩放、drag pan、工具栏、键盘导航
 *   - 系统图片查看器：双击 1:1 ↔ 适应、Space 暂停/播放、R 旋转
 *
 * 本组件只负责单张图片的显示与变换；上一张/下一张/关闭由父组件通过键盘或按钮控制，
 * 以便贴合现有 previewPrev/previewNext 与 el-dialog 的关闭逻辑。
 */
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  src: { type: String, required: true },
  alt: { type: String, default: '预览' },
  hasPrev: { type: Boolean, default: false },
  hasNext: { type: Boolean, default: false },
  minScale: { type: Number, default: 0.1 },
  maxScale: { type: Number, default: 6 },
  wheelStep: { type: Number, default: 0.12 }, // 每次滚轮缩放 12%
})
const emit = defineEmits(['prev', 'next', 'close'])

const stageRef = ref(null)
const imgRef = ref(null)
const loading = ref(true)
const error = ref(false)

// 变换状态
const scale = ref(1)
const rotate = ref(0)   // 0 | 90 | 180 | 270
const flipX = ref(1)    // 1 或 -1
const flipY = ref(1)
const tx = ref(0)
const ty = ref(0)

const dragging = ref(false)
let lastX = 0, lastY = 0

const transformStyle = computed(() => {
  return {
    transform: `translate(${tx.value}px, ${ty.value}px) scale(${scale.value}) rotate(${rotate.value}deg) scaleX(${flipX.value}) scaleY(${flipY.value})`,
    transition: dragging.value ? 'none' : 'transform .22s cubic-bezier(.2,.8,.2,1)',
    cursor: dragging.value ? 'grabbing' : (scale.value > 1 ? 'grab' : 'zoom-in'),
  }
})

const percent = computed(() => Math.round(scale.value * 100))
const canReset = computed(() => scale.value !== 1 || tx.value !== 0 || ty.value !== 0 || rotate.value !== 0 || flipX.value !== 1 || flipY.value !== 1)

function clamp(v, min, max) { return Math.max(min, Math.min(max, v)) }

function reset() {
  scale.value = 1; rotate.value = 0; flipX.value = 1; flipY.value = 1; tx.value = 0; ty.value = 0
}

function zoomTo(newScale, anchorX, anchorY) {
  const stage = stageRef.value
  if (!stage) return
  const rect = stage.getBoundingClientRect()
  const cx = rect.width / 2
  const cy = rect.height / 2
  // 默认以舞台中心为锚点（按钮触发）
  const px = anchorX == null ? cx : anchorX - rect.left
  const py = anchorY == null ? cy : anchorY - rect.top
  const old = scale.value
  newScale = clamp(newScale, props.minScale, props.maxScale)
  if (newScale === old) return
  // 保持锚点对应的图片坐标不变：
  // imgP = (p - center - translate) / old
  // newTranslate = p - center - imgP * newScale
  tx.value = px - cx - (px - cx - tx.value) * newScale / old
  ty.value = py - cy - (py - cy - ty.value) * newScale / old
  scale.value = newScale
}

function zoomIn() { zoomTo(scale.value * 1.25) }
function zoomOut() { zoomTo(scale.value / 1.25) }

// 适应（完整显示在舞台内）
function fit() {
  reset()
  const stage = stageRef.value
  const img = imgRef.value
  if (!stage || !img || !img.naturalWidth) return
  const rect = stage.getBoundingClientRect()
  const s = Math.min(rect.width / img.naturalWidth, rect.height / img.naturalHeight, 1) * 0.92
  scale.value = s
}

// 1:1 实际像素
function actualSize() {
  reset()
  scale.value = 1
}

// 双击：适应 ↔ 1:1 切换
function onDblClick(e) {
  if (scale.value === 1 && tx.value === 0 && ty.value === 0) fit()
  else actualSize()
}

function rotateLeft() { rotate.value = (rotate.value - 90 + 360) % 360 }
function rotateRight() { rotate.value = (rotate.value + 90) % 360 }
function toggleFlipX() { flipX.value *= -1 }
function toggleFlipY() { flipY.value *= -1 }

function onWheel(e) {
  e.preventDefault()
  const delta = e.deltaY > 0 ? -props.wheelStep : props.wheelStep
  zoomTo(scale.value * (1 + delta), e.clientX, e.clientY)
}

function onPointerDown(e) {
  if (e.button !== 0) return
  dragging.value = true
  lastX = e.clientX
  lastY = e.clientY
  stageRef.value?.setPointerCapture(e.pointerId)
}

function onPointerMove(e) {
  if (!dragging.value) return
  const dx = e.clientX - lastX
  const dy = e.clientY - lastY
  tx.value += dx
  ty.value += dy
  lastX = e.clientX
  lastY = e.clientY
}

function onPointerUp(e) {
  dragging.value = false
  stageRef.value?.releasePointerCapture(e.pointerId)
}

// 键盘：缩放/旋转/翻转；切换与关闭仍由父组件弹窗统一监听（避免重复绑定）
function onKey(e) {
  // 只有焦点在舞台内或舞台是弹窗内唯一交互区时响应；
  // 但如果用户在 textarea/input 里打字，不应触发缩放。
  const tag = (e.target && e.target.tagName) || ''
  if (/^(INPUT|TEXTAREA|SELECT)$/.test(tag)) return
  switch (e.key) {
    case '+': case '=': zoomIn(); break
    case '-': case '_': zoomOut(); break
    case '0': fit(); break
    case '1': actualSize(); break
    case 'r': case 'R': rotateRight(); break
    case 'l': case 'L': rotateLeft(); break
    case 'f': case 'F': toggleFlipX(); break
    case 'v': case 'V': toggleFlipY(); break
    // 方向键与 ESC 交给父组件统一处理，保持弹窗行为一致
    default: return
  }
  e.preventDefault()
}

watch(() => props.src, () => {
  loading.value = true
  error.value = false
  reset()
})

onMounted(() => {
  window.addEventListener('keydown', onKey)
})
onUnmounted(() => {
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <div
    ref="stageRef"
    class="image-stage"
    @wheel.prevent="onWheel"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="onPointerUp"
    @pointerleave="dragging = false"
    @dblclick="onDblClick"
  >
    <div class="is-loader" v-if="loading">加载中…</div>
    <div class="is-error" v-if="error">图片加载失败</div>
    <!-- decoding="async"（2026-09-26 卡顿修复）：预览加载的是**原图**（实测单张可达
         5.2MB）。不指定时浏览器倾向在主线程同步解码 → 点开预览的主线程被占满，
         实测点击到弹窗就绪约 935ms、期间界面完全没反应。改为 async 后解码移到
         后台线程，主线程只负责布局，交互不再被吞。功能与显示完全不变。 -->
    <img
      ref="imgRef"
      :src="src"
      :alt="alt"
      class="is-img"
      :style="transformStyle"
      decoding="async"
      draggable="false"
      @load="loading = false; error = false; fit()"
      @error="loading = false; error = true"
    />

    <!-- 缩放比例 -->
    <div class="is-badge">{{ percent }}% · {{ rotate }}°</div>

    <!-- 工具栏 -->
    <div class="is-toolbar" @dblclick.stop @pointerdown.stop>
      <button title="上一张 (←)" :disabled="!hasPrev" @click="$emit('prev')">❮</button>
      <button title="缩小 (-)" @click="zoomOut">−</button>
      <button title="1:1 实际像素 (1)" @click="actualSize">1:1</button>
      <button title="适应窗口 (0)" @click="fit">适应</button>
      <button title="放大 (+)" @click="zoomIn">+</button>
      <button title="左旋 (L)" @click="rotateLeft">↺</button>
      <button title="右旋 (R)" @click="rotateRight">↻</button>
      <button title="水平翻转 (F)" :class="{ on: flipX < 0 }" @click="toggleFlipX">⇄</button>
      <button title="垂直翻转 (V)" :class="{ on: flipY < 0 }" @click="toggleFlipY">⇅</button>
      <button title="重置 (Ctrl+1)" :disabled="!canReset" @click="reset">⟲</button>
      <button title="下一张 (→)" :disabled="!hasNext" @click="$emit('next')">❯</button>
    </div>
  </div>
</template>

<style scoped>
.image-stage {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  user-select: none;
  touch-action: none; /* 由组件自己处理 pointer/gesture */
}
.is-img {
  position: absolute;
  max-width: none;
  max-height: none;
  object-fit: contain;
  border-radius: 10px;
  box-shadow: 0 8px 40px rgba(0, 0, 0, .5);
  transform-origin: center center;
  will-change: transform;
  -webkit-user-drag: none;
}
.is-loader, .is-error {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--sub);
  font-size: 13px;
  pointer-events: none;
}
.is-error { color: #f56c6c; }

.is-badge {
  position: absolute;
  right: 14px;
  top: 14px;
  background: rgba(0, 0, 0, .55);
  color: #fff;
  padding: 4px 10px;
  border-radius: 20px;
  font-size: 11px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  backdrop-filter: blur(4px);
  pointer-events: none;
  z-index: 3;
}

.is-toolbar {
  position: absolute;
  left: 50%;
  bottom: 14px;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background: rgba(0, 0, 0, .55);
  border: 1px solid rgba(255, 255, 255, .12);
  border-radius: 12px;
  backdrop-filter: blur(8px);
  z-index: 4;
  opacity: 0;
  transition: opacity .2s;
}
.image-stage:hover .is-toolbar,
.image-stage:focus-within .is-toolbar { opacity: 1; }

.is-toolbar button {
  width: 30px;
  height: 30px;
  border: 1px solid rgba(255, 255, 255, .12);
  background: rgba(255, 255, 255, .08);
  color: #fff;
  border-radius: 8px;
  font-size: 15px;
  line-height: 1;
  cursor: pointer;
  transition: .15s;
  display: flex;
  align-items: center;
  justify-content: center;
}
.is-toolbar button:hover:not(:disabled) {
  background: var(--pur);
  border-color: var(--pur);
}
.is-toolbar button:disabled {
  opacity: .3;
  cursor: not-allowed;
}
.is-toolbar button.on {
  background: rgba(79, 107, 255, .35);
  border-color: var(--pur);
}
</style>
