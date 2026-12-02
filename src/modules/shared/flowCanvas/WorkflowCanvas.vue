<!--
  自由画布同构工作流画布（2026-09-25 移植）
  ------------------------------------------------------------
  · 引擎：自研 CanvasEngine（ freedoms 画布 V5 同构镜像，移植自 _deleted/src/modules/freeCanvas/engine ）
  · 控件/元素/像素值逐项对齐自由画布（FcBottomBar / FcMinimap / NodeCard）：
      工具按钮 28×28 br9999 bg#171717、100% 49×28 fs12、tabs-pill 64×36 rgba(255,255,255,.1)、
      节点工具条 h26 br16 fs12 fw500、右键菜单项 pad8/br12/fs14/lh20、点阵网格背景
  · 只读定位：本组件只做「视图操作 + 参数绑定事件转发」，绝不改动 workflow JSON 与生图逻辑。
  · 默认模式 = 拖动模式（F10）：左键拖空白平移画布；按住 Space 临时框选，
    或点底栏「选中模式」胶囊常驻框选。官方 FcBottomBar 默认选中模式，但本画布
    是只读查看器，平移才是最常用的手势，故反转默认值（模式胶囊与 Space 快捷键
    仍与官方一致）。
-->
<template>
  <div class="wfc">
    <CanvasEngine
      ref="engineRef"
      :setup="setup"
      :pan-mode="panMode"
      @viewport-change="onViewport"
      @context-menu="onCtx"
      @pane-click="onPane"
    >
      <div class="wfc-content" :style="{ width: bounds.w + 'px', height: bounds.h + 'px' }">
        <!-- 连线层（自由画布 ConnectionLayer 等价：内容坐标系内绘制贝塞尔） -->
        <svg class="wfc-edges" :style="{ width: bounds.w + 'px', height: bounds.h + 'px' }">
          <path
            v-for="p in edgePaths"
            :key="p.key"
            :d="p.d"
            class="wfc-edge"
            :class="{ hot: p.hot }"
          />
        </svg>

        <div
          v-for="n in nodes"
          :key="n.id"
          class="wfc-node"
          :style="{ left: (n.position?.x || 0) + 'px', top: (n.position?.y || 0) + 'px' }"
        >
          <WorkflowNode
            :data="n.data"
            :x="n.position?.x || 0"
            :y="n.position?.y || 0"
            :selected="selected === n.id"
            @node-click="emit('node-click', n.id)"
            @focus-node="focusNode(n)"
            @context-menu="(e) => emit('context-menu', e, n.id)"
          />
        </div>
      </div>
    </CanvasEngine>

    <!-- 自由画布底栏控件：模式胶囊 + 缩放 + 视图操作 -->
    <div class="wfc-dock">
      <div class="wfc-tabs">
        <!-- 模式切换（官方 FcBottomBar：选中模式 / 拖动模式 (Space)） -->
        <button
          type="button"
          class="wfc-mode-btn"
          :class="{ active: panMode }"
          :title="'拖动模式（拖动画布平移）· 按住 Space 临时框选'"
          @click="panMode = true"
        >
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M18 11V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2" />
            <path d="M14 10V4a2 2 0 0 0-2-2a2 2 0 0 0-2 2v2" />
            <path d="M10 10.5V6a2 2 0 0 0-2-2a2 2 0 0 0-2 2v8" />
            <path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-6-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15" />
          </svg>
        </button>
        <button
          type="button"
          class="wfc-mode-btn"
          :class="{ active: !panMode }"
          title="选中模式（拖出选框）· 松开 Space 回到拖动模式"
          @click="panMode = false"
        >
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M4.04 4.69a.495.495 0 0 1 .65-.65l16 6.5a.5.5 0 0 1-.06.95l-6.12 1.58a2 2 0 0 0-1.44 1.43l-1.58 6.13a.5.5 0 0 1-.95.06z" />
          </svg>
        </button>
        <span class="wfc-dock-div" />
        <button type="button" class="wfc-dock-btn" title="缩小" @click="engineRef?.zoomOut()">−</button>
        <button type="button" class="wfc-zoom-btn" :title="'当前缩放 ' + zoomPercent + '%，点击重置为 100%'" @click="resetZoom">
          {{ zoomPercent }}%
        </button>
        <button type="button" class="wfc-dock-btn" title="放大" @click="engineRef?.zoomIn()">＋</button>
        <span class="wfc-dock-div" />
        <button type="button" class="wfc-dock-btn" title="适配全部节点" @click="fitAll">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M4 9V5a1 1 0 011-1h4M15 4h4a1 1 0 011 1v4M20 15v4a1 1 0 01-1 1h-4M9 20H5a1 1 0 01-1-1v-4" />
          </svg>
        </button>
        <button type="button" class="wfc-dock-btn" :disabled="!selected" title="定位到选中节点" @click="focusSelected">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="10" r="3" /><path d="M12 2a8 8 0 00-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 00-8-8z" />
          </svg>
        </button>
      </div>
    </div>

    <!-- 自由画布小地图（右下角，点按跳转视口） -->
    <div v-if="nodes.length" class="wfc-mini">
      <svg :viewBox="`0 0 ${mini.w} ${mini.h}`" @click="miniClick">
        <rect
          v-for="m in miniRects"
          :key="m.key"
          :x="m.x" :y="m.y" :width="m.w" :height="m.h"
          :fill="m.color" rx="2"
        />
        <rect :x="mini.view.x" :y="mini.view.y" :width="mini.view.w" :height="mini.view.h" fill="none" stroke="var(--fc-txt, #fff)" stroke-opacity=".55" stroke-width="1" />
      </svg>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, provide, watch, nextTick, onMounted } from 'vue'
import CanvasEngine from './engine/CanvasEngine.vue'
import { DEFAULT_SETUP } from './engine/createSetup'
import WorkflowNode from '../components/WorkflowNode.vue'

const props = defineProps({
  nodes: { type: Array, default: () => [] },
  edges: { type: Array, default: () => [] },
  selected: { type: String, default: null },
})
const emit = defineEmits(['node-click', 'pane-click', 'context-menu'])

const setup = { ...DEFAULT_SETUP, padding: 40 }
const engineRef = ref(null)
const zoomPercent = ref(100)
// 拖动模式（默认）：左键拖空白 = 平移画布。按住 Space 临时框选（引擎实现）。
const panMode = ref(true)

// 把引擎命令 API 注入给节点卡（自由画布 NodeCard 同款 inject('fcEngine') 契约），
// 节点卡的「◎ 定位」据此调用 centerOn —— 仅视口操作，不触碰数据。
provide('wfEngine', {
  centerOn: (cx, cy, scale) => engineRef.value?.centerOn(cx, cy, scale),
  getState: () => engineRef.value?.getState?.() || { scale: 1, positionX: 0, positionY: 0 },
})

function onViewport(s) { if (s) zoomPercent.value = Math.round((s.scale ?? 1) * 100) }

// ---------- 布局包围盒（连线层 + 小地图共用） ----------
const NODE_W = 244
const NODE_H = 118
const bounds = computed(() => {
  let maxX = 0, maxY = 0
  for (const n of props.nodes) {
    maxX = Math.max(maxX, (n.position?.x || 0) + NODE_W)
    maxY = Math.max(maxY, (n.position?.y || 0) + NODE_H)
  }
  return { w: Math.max(maxX + 60, 400), h: Math.max(maxY + 60, 320) }
})

// ---------- 连线（内容坐标 → 三次贝塞尔） ----------
const edgePaths = computed(() => {
  const map = {}
  for (const n of props.nodes) map[n.id] = n
  return props.edges.map((e, i) => {
    const s = map[e.source]
    const t = map[e.target]
    if (!s || !t) return null
    const x1 = (s.position?.x || 0) + NODE_W
    const y1 = (s.position?.y || 0) + NODE_H / 2
    const x2 = t.position?.x || 0
    const y2 = (t.position?.y || 0) + NODE_H / 2
    const dx = Math.max(40, Math.abs(x2 - x1) * 0.45)
    return {
      key: `${e.source}->${e.target}#${i}`,
      d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
      hot: props.selected === e.source || props.selected === e.target,
    }
  }).filter(Boolean)
})

// ---------- 小地图 ----------
const miniScale = computed(() => {
  const b = bounds.value
  return { k: 150 / Math.max(b.w, b.h), w: b.w, h: b.h }
})
const mini = computed(() => {
  const b = bounds.value
  const k = miniScale.value.k
  const st = engineRef.value?.getState?.() || { scale: 1, positionX: 0, positionY: 0 }
  const vw = 150 / Math.max(k, 0.0001)
  const vh = (vw * b.h) / b.w
  return {
    w: b.w * k,
    h: b.h * k,
    view: { x: (-st.positionX / st.scale) * k, y: (-st.positionY / st.scale) * k, w: vw * k, h: vh * k },
  }
})
const miniRects = computed(() => props.nodes.map((n, i) => {
  const k = miniScale.value.k
  return {
    key: n.id,
    x: (n.position?.x || 0) * k,
    y: (n.position?.y || 0) * k,
    w: Math.max(2, NODE_W * k),
    h: Math.max(2, NODE_H * k),
    color: ['#3fa2ff', '#00a1d6', '#22d3ee', '#8b7cff', '#f59e0b'][i % 5],
  }
}))
function miniClick(evt) {
  const svg = evt.currentTarget
  const r = svg.getBoundingClientRect()
  const k = miniScale.value.k
  const cx = ((evt.clientX - r.left) / r.width) * mini.value.w / k
  const cy = ((evt.clientY - r.top) / r.height) * mini.value.h / k
  engineRef.value?.centerOn(cx, cy)
}

// ---------- 视图操作 ----------
function fitAll() { engineRef.value?.fitView(0.15) }
// 「100%」沿用官方引擎语义：zoomTo 以视口中心为锚点回到 100%（不额外搬运视口，
// 与自由画布底栏「100%」按钮行为一致；内容超出时可拖动或点「适配」找回）。
function resetZoom() { engineRef.value?.zoomTo(1) }
function focusNode(n) {
  engineRef.value?.centerOn((n.position?.x || 0) + NODE_W / 2, (n.position?.y || 0) + NODE_H / 2, 1.2)
}
function focusSelected() {
  if (!props.selected) return
  const n = props.nodes.find((x) => x.id === props.selected)
  if (n) focusNode(n)
}
function onPane() { emit('pane-click') }
function onCtx(evt) { emit('context-menu', evt, null) }

watch(() => props.nodes.length, () => { nextTick(() => engineRef.value?.fitView(0.15)) })
onMounted(() => { nextTick(() => engineRef.value?.fitView(0.15)) })

// 对外暴露视图命令（右键菜单「适配视图 / 重置缩放 / 定位节点」调用）
defineExpose({ fitAll, resetZoom, focusSelected })
</script>

<style scoped>
/* 自由画布视觉令牌：颜色由父级 .tm-dialog 的 html.dark/light 变量注入，
   未注入时回退到原先硬编码深色，保证独立使用时不崩。 */
.wfc {
  position: absolute;
  inset: 0;
  overflow: hidden;
  background: var(--fc-bg, #0a0a0a);
  background-image: radial-gradient(var(--fc-grid-dot, #202124) 1px, transparent 1px);
  background-size: 22px 22px;
  color: var(--fc-txt, #fafafa);
}
.wfc-content { position: absolute; left: 0; top: 0; }
.wfc-edges { position: absolute; left: 0; top: 0; overflow: visible; pointer-events: none; }
.wfc-edge {
  fill: none;
  stroke: var(--fc-edge, #3f3f46);
  stroke-width: 1.5;
}
.wfc-edge.hot { stroke: var(--fc-edge-hot, #22d3ee); stroke-width: 2; }
.wfc-node { position: absolute; width: 244px; }

/* ---- 自由画布底栏（FcBottomBar 像素值） ---- */
.wfc-dock {
  position: absolute;
  left: 50%;
  bottom: 14px;
  transform: translateX(-50%);
  z-index: 6;
}
.wfc-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px;
  border-radius: 9999px;
  background: var(--fc-dock-bg, rgba(255, 255, 255, 0.1));
  backdrop-filter: blur(8px);
}
.wfc-dock-btn {
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 9999px;
  background: var(--fc-surface, #171717);
  color: var(--fc-txt, #fafafa);
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
}
.wfc-dock-btn:hover:not(:disabled) { background: var(--fc-hover, #2a2a2a); }
.wfc-dock-btn:disabled { opacity: 0.4; cursor: default; }
/* 模式切换胶囊（官方 FcBottomBar 同款：选中模式 / 拖动模式 (Space)） */
.wfc-mode-btn {
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 9999px;
  background: transparent;
  color: var(--fc-dim, #a1a1a1);
  cursor: pointer;
}
.wfc-mode-btn svg { width: 16px; height: 16px; display: block; }
.wfc-mode-btn:hover { background: var(--fc-hover, #2a2a2a); color: var(--fc-txt, #fafafa); }
.wfc-mode-btn.active { background: var(--fc-hover, #2a2a2a); color: var(--fc-txt, #fafafa); }
.wfc-zoom-btn {
  height: 28px;
  min-width: 49px;
  padding: 0 10px;
  border: 0;
  border-radius: 9999px;
  background: transparent;
  color: var(--fc-txt, #fafafa);
  font-size: 12px;
  cursor: pointer;
}
.wfc-zoom-btn:hover { background: var(--fc-panel, rgba(255, 255, 255, 0.12)); }
.wfc-dock-div { width: 1px; height: 16px; background: var(--fc-line, rgba(255, 255, 255, 0.18)); margin: 0 2px; }

/* ---- 自由画布小地图 ---- */
.wfc-mini {
  position: absolute;
  right: 14px;
  bottom: 14px;
  z-index: 6;
  width: 150px;
  height: 96px;
  padding: 4px;
  border: 1px solid var(--fc-line, rgba(255, 255, 255, 0.1));
  border-radius: 12px;
  background: var(--fc-surface, rgba(23, 23, 23, 0.75));
  backdrop-filter: blur(8px);
}
.wfc-mini svg { width: 100%; height: 100%; display: block; cursor: pointer; }
</style>
