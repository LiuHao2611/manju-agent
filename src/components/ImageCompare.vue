<script setup>
// 原图对比滑块（参考 ComfyUI rgthree Image Comparer 的 Slide 模式）：
// 两张图重叠在【同一个尺寸框】中，竖线左侧显示旧图（原图）、右侧显示新图，
// 竖线随鼠标（或手指）左右滑动。底部新图铺满，顶部旧图按竖线位置裁剪左侧。
//
// 2026-09-06 二次修复（原图/新图不同比例时对比失效）：
// 框的尺寸由新图（after，in-flow 撑起容器）决定；原图绝对定位 inset:0 +
// width/height:100% + object-fit:contain 铺满【同一个框】（等比居中、不变形，
// 比例不同的部分以透明 letterbox 呈现）。此前用 grid 让两张图各自 contain
// 居中，分辨率/比例不同时两张图渲染出不同大小的框，竖线分割错位，对比失去意义。
import { ref, computed } from 'vue'

const props = defineProps({
  beforeUrl: { type: String, default: '' }, // 原图（旧）
  afterUrl: { type: String, default: '' },   // 新图
  beforeLabel: { type: String, default: '原图' },
  afterLabel: { type: String, default: '新图' },
  maxHeight: { type: String, default: 'calc(82vh - 130px)' },
})

const pos = ref(50)            // 竖线位置（百分比）
const container = ref(null)
const dragging = ref(false)

function setFromEvent(e) {
  const el = container.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  if (!rect.width) return
  let p = ((e.clientX - rect.left) / rect.width) * 100
  p = Math.max(0, Math.min(100, p))
  pos.value = p
}

function onMove(e) {
  if (e.pointerType === 'mouse' && e.buttons === 0) {
    // 鼠标：随悬停滑动（Slide 模式）
    setFromEvent(e)
    return
  }
  if (dragging.value) setFromEvent(e)
}
function onDown(e) {
  dragging.value = true
  container.value?.setPointerCapture?.(e.pointerId)
  setFromEvent(e)
}
function onUp(e) {
  dragging.value = false
  container.value?.releasePointerCapture?.(e.pointerId)
}

// 顶部旧图按竖线裁剪：保留左侧 pos%，右侧裁掉
const beforeClip = computed(() => `inset(0 ${100 - pos.value}% 0 0)`)
</script>

<template>
  <div
    ref="container"
    class="cmp"
    :style="{ maxHeight }"
    @pointermove="onMove"
    @pointerdown="onDown"
    @pointerup="onUp"
    @pointercancel="onUp"
  >
    <!-- 基准层：新图（in-flow，撑起容器的尺寸 = 对比框） -->
    <img class="cmp-img cmp-after" :src="afterUrl" alt="新图" draggable="false" />
    <!-- 顶层：原图（绝对定位铺满同一个框，等比 contain，按竖线裁剪左侧） -->
    <img
      class="cmp-img cmp-before"
      :src="beforeUrl"
      alt="原图"
      :style="{ clipPath: beforeClip, WebkitClipPath: beforeClip }"
      draggable="false"
    />

    <!-- 竖线 + 手柄 -->
    <div class="cmp-divider" :style="{ left: pos + '%' }">
      <div class="cmp-handle">⇆</div>
    </div>

    <!-- 角标 -->
    <span class="cmp-tag left">{{ beforeLabel }}</span>
    <span class="cmp-tag right">{{ afterLabel }}</span>
  </div>
</template>

<style scoped>
/* 2026-09-06 二次修复：对比框尺寸由新图（in-flow）撑起，原图绝对定位铺满
   同一个框（object-fit: contain 等比居中）。两张图永远处于同一尺寸框内，
   竖线与 clip-path 都作用于同一个框，任意分辨率/比例组合下对比都有意义。 */
.cmp {
  position: relative;
  max-width: 100%;
  user-select: none;
  touch-action: none;
  cursor: ew-resize;
  overflow: hidden;
  border-radius: 10px;
  background:
    repeating-conic-gradient(rgba(255, 255, 255, .045) 0% 25%, transparent 0% 50%) 0 0 / 18px 18px,
    #0c0c12;
}
.cmp-img {
  display: block;
  pointer-events: none;
  -webkit-user-drag: none;
}
/* 新图：in-flow 元素，width:auto/height:auto + 双向 max 约束，
   在容器 max-width/max-height 内等比缩放，同时撑起容器尺寸 */
.cmp-after {
  max-width: 100%;
  max-height: calc(82vh - 130px);
  width: auto;
  height: auto;
  object-fit: contain;
}
/* 原图：绝对定位铺满基准框（= 新图显示尺寸），contain 等比居中不变形 */
.cmp-before {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
  z-index: 2;
}
.cmp-divider {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 2px;
  background: #fff;
  box-shadow: 0 0 0 1px rgba(0, 0, 0, .35), 0 0 8px rgba(0, 0, 0, .5);
  transform: translateX(-1px);
  pointer-events: none;
  z-index: 3;
}
.cmp-handle {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: #fff;
  color: #14141c;
  font-size: 15px;
  line-height: 30px;
  text-align: center;
  box-shadow: 0 2px 10px rgba(0, 0, 0, .5);
}
.cmp-tag {
  position: absolute;
  bottom: 10px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  color: #fff;
  background: rgba(0, 0, 0, .55);
  backdrop-filter: blur(4px);
  z-index: 4;
  pointer-events: none;
}
.cmp-tag.left { left: 10px; }
.cmp-tag.right { right: 10px; }
</style>
