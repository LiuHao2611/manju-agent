<script setup>
// #281-4：项目流程图 —— 使用 Vue Flow（行业标准工作流图库）
// Vue Flow 是 ComfyUI / Coze / n8n 同款节点编辑器库，节点+端口+边+小地图+控件全部现成。
// 抛弃手写 div+CSS，改用专业库，符合用户要求"上上网看看成熟案例"。
defineOptions({ name: 'CanvasPhase' })
import { ref, reactive, computed, onMounted, nextTick, markRaw, h, provide, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  VueFlow,
  Position,
  useVueFlow,
} from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { MiniMap } from '@vue-flow/minimap'
import { Controls } from '@vue-flow/controls'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'
import '@vue-flow/minimap/dist/style.css'

import { getProjectPipeline } from '../api'
import ProjectBookShell from './ProjectBookShell.vue'
import PipelineNode from './PipelineNode.vue'
import PipelineEdge from './PipelineEdge.vue'

const route = useRoute()
const router = useRouter()
const pid = route.params.id

// 节点元数据
const NODE_META = {
  info:     { title: '项目信息',  subtitle: 'Project',   icon: '📌', color: '#a78bfa', accent: '#8b5cf6' },
  novel:    { title: '初版小说',  subtitle: 'Novel',     icon: '📖', color: '#60a5fa', accent: '#3b82f6' },
  script:   { title: '扩写剧本',  subtitle: 'Script',    icon: '📜', color: '#22d3ee', accent: '#06b6d4' },
  segments: { title: '片段拆解',  subtitle: 'Segments',  icon: '🎬', color: '#34d399', accent: '#10b981' },
  videos:   { title: '分镜视频',  subtitle: 'Shots',     icon: '🎥', color: '#fbbf24', accent: '#eab308' },
  synth:    { title: '合成全集',  subtitle: 'Synthesis', icon: '🎞️', color: '#fb923c', accent: '#f97316' },
  output:   { title: '完整成片',  subtitle: 'Final',     icon: '📦', color: '#fde047', accent: '#eab308' },
  'scenes-group':    { title: '分场景',     subtitle: 'Scenes Group',     icon: '🎬', color: '#22d3ee', accent: '#06b6d4' },
  'segments-group':  { title: '分镜',       subtitle: 'Segments Group',   icon: '🎞️', color: '#34d399', accent: '#10b981' },
  'videos-group':    { title: '分镜视频',   subtitle: 'Videos Group',     icon: '🎥', color: '#fbbf24', accent: '#eab308' },
}

const project = reactive({ name: '' })
const pipeline = ref(null)
const selectedNode = ref(null)
// 多选节点 id 列表（响应式 · 注入给 edge 用于高亮）
const selectedIds = ref([])
// 注入给 PipelineEdge.vue —— 用于边高亮（响应式），单选时返回单个 id，多选时返回数组
const selectedNodeId = computed(() => {
  if (selectedIds.value.length > 1) return selectedIds.value
  if (selectedIds.value.length === 1) return selectedIds.value[0]
  return null
})
provide('vfSelectedId', selectedNodeId)
const wrap = ref(null)

// 工具栏模式：'pan'（移动画布） | 'select'（框选 + 多选）
const toolMode = ref('pan')  // 默认 pan —— 用户最常用的
// 拦截 onSelectionChange 标志（Ctrl+点击时手动管 selection，避免被 Vue Flow click 覆盖）
let suppressNextSelChange = false

// pan-on-drag 值：
//   pan 模式 → true（左键平移）
//   select 模式 → [1,2]（中/右键平移，左键留给框选）
const panOnDragValue = computed(() => {
  if (locked.value) return false
  return toolMode.value === 'pan' ? true : [1, 2]
})

// 右键菜单状态
const ctxMenu = reactive({ visible: false, x: 0, y: 0, target: null, type: 'pane' /* pane|node */ })
function openCtxMenu(e, type, node = null) {
  ctxMenu.visible = true
  ctxMenu.x = e.clientX
  ctxMenu.y = e.clientY
  ctxMenu.type = type
  ctxMenu.target = node
  // 记录触发位置的 viewport 坐标（用于菜单定位 + close on outside）
  nextTick(() => {
    const menu = document.getElementById('ctx-menu')
    if (menu) {
      // 防止超出视口
      const rect = menu.getBoundingClientRect()
      if (ctxMenu.x + rect.width > window.innerWidth) ctxMenu.x = window.innerWidth - rect.width - 8
      if (ctxMenu.y + rect.height > window.innerHeight) ctxMenu.y = window.innerHeight - rect.height - 8
    }
  })
}
function closeCtxMenu() {
  ctxMenu.visible = false
  ctxMenu.target = null
}
function onPaneContextMenu(e) { e.preventDefault(); openCtxMenu(e, 'pane') }
function onNodeContextMenu({ event, node }) { event.preventDefault(); openCtxMenu(event, 'node', node) }
// 点击空白处关闭右键菜单
function onDocClick() { if (ctxMenu.visible) closeCtxMenu() }
function onDocKey(e) {
  if (e.key === 'Escape' && ctxMenu.visible) { closeCtxMenu(); return }
  // Ctrl+A 全选（仅当焦点不在 input/textarea/contenteditable 时）
  if ((e.ctrlKey || e.metaKey) && (e.key === 'a' || e.key === 'A')) {
    const t = e.target
    const tag = t?.tagName?.toLowerCase()
    if (tag !== 'input' && tag !== 'textarea' && !t?.isContentEditable) {
      e.preventDefault()
      setNodes(getNodes.value.map(n => ({ ...n, selected: true })))
      selectedIds.value = getNodes.value.map(n => n.id)
    }
  }
}
onMounted(() => {
  document.addEventListener('click', onDocClick)
  document.addEventListener('keydown', onDocKey)
})

const fmtTime = (ts) => {
  if (!ts) return '—'
  if (typeof ts === 'string' && ts.length > 10) return ts
  if (typeof ts === 'number') {
    const v = ts > 1e12 ? ts : ts * 1000
    const dt = new Date(v)
    if (isNaN(dt.getTime())) return String(ts)
    return dt.toLocaleString('zh-CN')
  }
  return String(ts)
}

function computeStatus(stage, p) {
  if (!p) return { key: 'loading', text: '加载中' }
  switch (stage) {
    case 'info': return { key: 'success', text: '已完成' }
    case 'novel': return { key: p.novel.has_text ? 'success' : 'empty', text: p.novel.has_text ? '已完成' : '待开始' }
    case 'script': return { key: p.script.has_detailed ? 'success' : 'empty', text: p.script.has_detailed ? '已完成' : '待开始' }
    case 'segments': return { key: p.segments.length > 0 ? 'success' : 'empty', text: p.segments.length > 0 ? '已完成' : '待开始' }
    case 'videos': {
      const rate = p.stats.completion_rate
      if (rate >= 100) return { key: 'success', text: '已完成' }
      if (rate > 0) return { key: 'partial', text: '进行中' }
      return { key: 'empty', text: '待开始' }
    }
    case 'scenes-group': {
      const c = (p.script?.detailed?.scenes || []).length
      return c > 0 ? { key: 'success', text: `${c} 个分场` } : { key: 'empty', text: '待拆解' }
    }
    case 'segments-group': {
      const total = p.segments.length
      const shotTotal = p.segments.reduce((sum, s) => sum + (s.shots_count || 0), 0)
      if (total === 0) return { key: 'empty', text: '待生成' }
      if (shotTotal === 0) return { key: 'empty', text: '待生成' }
      if (p.stats.completion_rate >= 100) return { key: 'success', text: `${shotTotal} 个分镜` }
      return { key: 'partial', text: `${shotTotal} 个分镜` }
    }
    case 'videos-group': {
      const v = p.segments.filter(s => s.video_url).length
      if (v === 0) return { key: 'empty', text: '待生成' }
      if (p.stats.completion_rate >= 100) return { key: 'success', text: `${v} 个片段视频` }
      return { key: 'partial', text: `${v}/${p.segments.length} 片段视频` }
    }
    case 'synth': {
      if (p.synthesis.status === 'succeeded') return { key: 'success', text: '已完成' }
      if (p.synthesis.status === 'failed') return { key: 'failed', text: '失败' }
      if (p.synthesis.status) return { key: 'partial', text: '进行中' }
      return { key: 'empty', text: '待开始' }
    }
    case 'output': return { key: p.synthesis.result_url ? 'success' : 'empty', text: p.synthesis.result_url ? '已完成' : '待开始' }
  }
  return { key: 'empty', text: '未知' }
}

// ===== 节点 + 边（主线 + 3 个 group 节点 + 8 分场 + 24 分镜 + 7 视频 sub-nodes）=====
const nodes = ref([])
const edges = ref([])

// 主线布局：8 节点 —— info → novel → script → scenes-group → segments-group → videos-group → synth → output
const MAIN_LAYOUT = [
  { id: 'info',           x: 60,    y: 100, w: 240 },
  { id: 'novel',          x: 380,   y: 100, w: 240 },
  { id: 'script',         x: 700,   y: 100, w: 240 },
  { id: 'scenes-group',   x: 1020,  y: 100, w: 240 },
  { id: 'segments-group', x: 1340,  y: 100, w: 240 },
  { id: 'videos-group',   x: 1660,  y: 100, w: 240 },
  { id: 'synth',          x: 1980,  y: 100, w: 240 },
  { id: 'output',         x: 2300,  y: 100, w: 240 },
]

// Sub-nodes 位置常量
const SUB = {
  scene: { y: 380, w: 180, h: 110, gap: 200, startX: 60 },     // 8 个分场横排
  shot:  { y: [600, 720, 840], w: 180, h: 100, gap: 200, startX: 60 }, // 24 个分镜 3 行 8 列
  video: { y: 1000, w: 150, h: 130, gap: 170, startX: 60 },    // 7 个视频横排
}

function buildAllNodes(p) {
  const list = []

  // 1. 主线节点（包含 3 个 group 节点）
  for (const m of MAIN_LAYOUT) {
    const status = computeStatus(m.id, p)
    const meta = NODE_META[m.id]
    list.push({
      id: m.id,
      type: 'pipeline',
      position: { x: m.x, y: m.y },
      data: { stage: m.id, meta, status, payload: getPayload(m.id, p) },
      sourcePosition: Position.Bottom,
      targetPosition: Position.Left,
      draggable: true,
      selectable: true,
      deletable: false,
    })
  }

  // 2. 8 个分场 sub-node
  const scenes = p?.script?.detailed?.scenes || []
  scenes.forEach((s, i) => {
    list.push({
      id: `scene-sub-${s.index}`,
      type: 'pipeline',
      position: { x: SUB.scene.startX + i * SUB.scene.gap, y: SUB.scene.y },
      data: { stage: 'scene-sub', meta: { ...NODE_META.scene, title: `场 ${s.index}`, subtitle: s.title || '未命名分场' }, status: { key: 'success', text: s.characters?.length ? `👥 ${s.characters.length}` : '✓' }, payload: { scene: s, idx: i } },
      sourcePosition: Position.Bottom,
      targetPosition: Position.Top,
      draggable: true,
      selectable: true,
      deletable: false,
    })
  })

  // 3. 24 个分镜 sub-node（8 场 × 3 镜，按列对齐分场）
  p.segments.forEach((s, segIdx) => {
    const shots = s.shots_count || 0
    for (let shotIdx = 0; shotIdx < shots; shotIdx++) {
      const col = segIdx  // 列对齐分场
      const row = shotIdx // 0/1/2
      list.push({
        id: `shot-sub-${s.segment_id}-${shotIdx + 1}`,
        type: 'pipeline',
        position: { x: SUB.shot.startX + col * SUB.shot.gap, y: SUB.shot.y[row] },
        data: {
          stage: 'shot-sub',
          meta: { ...NODE_META.segment, title: `场${s.index}·镜${shotIdx + 1}`, subtitle: `${shots}镜/场` },
          status: { key: s.video_url ? 'success' : 'empty', text: s.video_url ? '✓' : '○' },
          payload: { segment: s, shotIdx: shotIdx + 1, totalShots: shots, isLast: shotIdx === shots - 1 }
        },
        sourcePosition: Position.Bottom,
        targetPosition: Position.Top,
        draggable: true,
        selectable: true,
        deletable: false,
      })
    }
  })

  // 4. 7 个视频 sub-node
  const vids = p.segments.filter(s => s.video_url)
  vids.forEach((s, i) => {
    list.push({
      id: `video-sub-${s.segment_id}`,
      type: 'pipeline',
      position: { x: SUB.video.startX + i * SUB.video.gap, y: SUB.video.y },
      data: {
        stage: 'video-sub',
        meta: { ...NODE_META.video, title: `场 ${s.index}`, subtitle: `${s.shots_count || 0} 镜` },
        status: { key: 'success', text: '✓ 视频' },
        payload: { segment: s, idx: i }
      },
      sourcePosition: Position.Top,
      targetPosition: Position.Bottom,
      draggable: true,
      selectable: true,
      deletable: false,
    })
  })

  return list
}

function buildAllEdges(p) {
  const e = []
  // 主线串联 —— 7 条
  for (let i = 0; i < MAIN_LAYOUT.length - 1; i++) {
    const a = MAIN_LAYOUT[i], b = MAIN_LAYOUT[i + 1]
    e.push({
      id: `e-${a.id}-${b.id}`,
      source: a.id, target: b.id, type: 'gradient',
      data: { color: NODE_META[a.id].accent, color2: NODE_META[b.id].accent },
      animated: false,
    })
  }

  // scenes-group → 8 个分场 sub（8 条，向下展开）
  const scenes = p?.script?.detailed?.scenes || []
  scenes.forEach(s => {
    e.push({
      id: `e-scenes-group-scene-sub-${s.index}`,
      source: 'scenes-group', target: `scene-sub-${s.index}`, type: 'gradient',
      data: { color: NODE_META['scenes-group'].accent, color2: '#22d3ee' },
      animated: false,
    })
  })

  // 8 分场 → 24 分镜（1:3 关系，按列对齐 —— 24 条短线）
  p.segments.forEach((s, segIdx) => {
    const shots = s.shots_count || 0
    for (let shotIdx = 0; shotIdx < shots; shotIdx++) {
      e.push({
        id: `e-scene-sub-${s.index}-shot-sub-${s.segment_id}-${shotIdx + 1}`,
        source: `scene-sub-${s.index}`,
        target: `shot-sub-${s.segment_id}-${shotIdx + 1}`,
        type: 'gradient',
        data: { color: '#22d3ee', color2: '#34d399' },
        animated: false,
      })
    }
  })

  // 24 分镜 → 视频 sub：每个分镜都画线到对应 segment 的视频 sub（21 条 —— 7 有视频的 segment × 3 镜）
  p.segments.filter(s => s.video_url).forEach(s => {
    const shots = s.shots_count || 0
    for (let shotIdx = 1; shotIdx <= shots; shotIdx++) {
      e.push({
        id: `e-shot-sub-${s.segment_id}-${shotIdx}-video-sub-${s.segment_id}`,
        source: `shot-sub-${s.segment_id}-${shotIdx}`,
        target: `video-sub-${s.segment_id}`,
        type: 'gradient',
        data: { color: '#34d399', color2: '#fbbf24' },
        animated: false,
      })
    }
  })

  // 视频 sub → videos-group（7 条汇聚）
  p.segments.filter(s => s.video_url).forEach(s => {
    e.push({
      id: `e-video-sub-${s.segment_id}-videos-group`,
      source: `video-sub-${s.segment_id}`, target: 'videos-group', type: 'gradient',
      data: { color: '#fbbf24', color2: NODE_META['videos-group'].accent },
      animated: false,
    })
  })

  return e
}

function getPayload(stage, p) {
  if (!p) return {}
  switch (stage) {
    case 'info': return p.project
    case 'novel': return p.novel
    case 'script': return p.script
    case 'segments': return { segments: p.segments, stats: p.stats }
    case 'videos': return { segments: p.segments, stats: p.stats, vids: p.segments.filter(s => s.video_url) }
    case 'scenes-group':   return { scenes: p.script?.detailed?.scenes || [], setting: p.script?.detailed?.setting || {} }
    case 'segments-group': return { segments: p.segments, stats: p.stats, shotTotal: p.segments.reduce((sum, s) => sum + (s.shots_count || 0), 0), avgShotsPerSeg: p.segments.length ? Math.round(p.segments.reduce((sum, s) => sum + (s.shots_count || 0), 0) * 10 / p.segments.length) / 10 : 0 }
    case 'videos-group':   return { segments: p.segments, stats: p.stats, vids: p.segments.filter(s => s.video_url) }
    case 'synth': return p.synthesis
    case 'output': return p.synthesis
  }
  return {}
}

const nodeTypes = {
  pipeline: markRaw(PipelineNode),
}

const edgeTypes = { gradient: markRaw(PipelineEdge) }

// 点击节点 → 右侧属性面板 + 同步 selectedIds（让连线高亮）
// Ctrl/⌘+点击 → 切换多选（不替换）
function onNodeClick({ event, node }) {
  const isMulti = event?.ctrlKey || event?.metaKey
  if (isMulti) {
    // Ctrl+点击：手动管理多选（Vue Flow 默认 click 是替换选择）
    event?.preventDefault?.()
    event?.stopPropagation?.()
    suppressNextSelChange = true
    const cur = selectedIds.value
    const next = cur.includes(node.id)
      ? cur.filter(id => id !== node.id)
      : [...cur, node.id]
    selectedIds.value = next
    setNodes(getNodes.value.map(n => ({ ...n, selected: next.includes(n.id) })))
    selectedNode.value = next.length === 1 ? node : null
    return
  }
  // 普通点击：让 Vue Flow 自己处理（会触发 selection-change）
  selectedNode.value = node
  selectedIds.value = [node.id]
}
function closePanel() { selectedNode.value = null }

// 多选状态同步：Vue Flow 内部选中节点 id 列表 → selectedIds
function onSelChange(sel) {
  // Ctrl+点击时 onNodeClick 已经手动 setNodes，Vue Flow 仍会触发 selection-change → 忽略
  if (suppressNextSelChange) { suppressNextSelChange = false; return }
  // sel: { nodes: Node[], edges: Edge[] }
  selectedIds.value = (sel?.nodes || []).map(n => n.id)
  // 单选时同步右侧面板
  if (sel?.nodes?.length === 1) {
    selectedNode.value = sel.nodes[0]
  } else if (sel?.nodes?.length === 0) {
    selectedNode.value = null
  }
  // 多选时不切面板（保留上次）
}
function onPaneClick() {
  // 框选结束自动触发 selection-change；这里只关面板
  // 注意：点击空白不立即清空面板（用户可能想看），仅在双击或右键菜单选择时清
}

const panelTitle = computed(() => {
  if (!selectedNode.value) return ''
  const s = selectedNode.value.data
  if (s.stage === 'segment' || s.stage === 'video') {
    return `${NODE_META[s.stage].title} #${s.seg.index} · 详情`
  }
  if (s.stage === 'scene') {
    return `${NODE_META[s.stage].title} #${s.scene.index} · 详情`
  }
  return `${NODE_META[s.stage]?.title || '节点'} · 详情`
})
const panelData = computed(() => {
  if (!selectedNode.value || !pipeline.value) return null
  const stage = selectedNode.value.data.stage
  const d = pipeline.value
  switch (stage) {
    case 'info': return { kind: 'info', ...d.project }
    case 'novel': return { kind: 'novel', ...d.novel }
    case 'script': return { kind: 'script', ...d.script, scenes: d.script?.detailed?.scenes || [], setting: d.script?.detailed?.setting || {} }
    case 'segments': return { kind: 'segments', segments: d.segments, stats: d.stats }
    case 'videos': return { kind: 'videos', segments: d.segments, stats: d.stats }
    case 'scenes-group':   return { kind: 'scenes-group', scenes: d.script?.detailed?.scenes || [], setting: d.script?.detailed?.setting || {} }
    case 'segments-group': return { kind: 'segments-group', segments: d.segments, stats: d.stats, shotTotal: d.segments.reduce((sum, s) => sum + (s.shots_count || 0), 0), avgShotsPerSeg: d.segments.length ? Math.round(d.segments.reduce((sum, s) => sum + (s.shots_count || 0), 0) * 10 / d.segments.length) / 10 : 0 }
    case 'videos-group':   return { kind: 'videos-group', segments: d.segments, stats: d.stats, vids: d.segments.filter(s => s.video_url) }
    case 'scene-sub':  return { kind: 'scene-sub',  ...selectedNode.value.data.payload }
    case 'shot-sub':   return { kind: 'shot-sub',   ...selectedNode.value.data.payload }
    case 'video-sub':  return { kind: 'video-sub',  ...selectedNode.value.data.payload }
    case 'synth': return { kind: 'synth', ...d.synthesis }
    case 'output': return { kind: 'output', ...d.synthesis }
  }
  return null
})

const refreshPipeline = async () => {
  try {
    const p = await getProjectPipeline(pid)
    pipeline.value = p
    project.name = p.project.name
    rebuildGraph()
    ElMessage.success('流程已刷新')
  } catch (e) {
    ElMessage.error('刷新失败: ' + e.message)
  }
}

function rebuildGraph() {
  const p = pipeline.value
  nodes.value = buildAllNodes(p)
  edges.value = buildAllEdges(p)
}

function viewAt(path) { router.push(path) }
function onSynthesize() { router.push(`/projects/${pid}/production`) }

// ============================================================================
// 右键菜单动作
// ============================================================================
const vf = useVueFlow()
const { fitView, setNodes, getNodes, getSelectedNodes, getEdges, getViewport, setViewport, zoomIn: vfZoomIn, zoomOut: vfZoomOut, setCenter } = vf
const zoomLevel = ref(0.9)
const locked = ref(false)

// 关键修复：Vue Flow 不会把 selectionKeyCode prop 的变化同步进 store
// （useWatchProps 只同步 nodes/edges）。所以必须手动 setState，
// 否则 store 里 selectionKeyCode 一直是默认 "Shift"，框选永远需要按住 Shift。
// selectionKeyCode === true → 开启"拖拽即框选"模式
// selectionMode: 'partial' → 只要节点与框相交即选中（默认 'full' 是完全包含）
watch([toolMode, locked], () => {
  vf.setState({
    selectionKeyCode: toolMode.value === 'select' && !locked.value,
    selectionMode: 'partial',
  })
}, { immediate: true })

// 同步 zoomLevel 状态（来自 Vue Flow viewport 变化）
watch(() => vf.viewport.value?.zoom, (z) => { if (z != null) zoomLevel.value = z }, { immediate: true })

function zoomIn()  { vfZoomIn({ duration: 200 }); zoomLevel.value = (vf.viewport.value?.zoom || 0.9) * 1.2 }
function zoomOut() { vfZoomOut({ duration: 200 }); zoomLevel.value = (vf.viewport.value?.zoom || 0.9) * 0.83 }
function resetView() {
  zoomLevel.value = 0.9
  setViewport({ x: 20, y: 80, zoom: 0.9 }, { duration: 300 })
}
function fitAll() {
  fitView({ padding: 0.15, duration: 400 })
  nextTick(() => { zoomLevel.value = vf.viewport.value?.zoom || 0.9 })
}
function focusNode() {
  if (!selectedNode.value) return
  const pos = selectedNode.value.position
  if (!pos) return
  const w = selectedNode.value.width || 240
  const h = selectedNode.value.height || 120
  setCenter(pos.x + w / 2, pos.y + h / 2, { zoom: 1.0, duration: 500 })
  zoomLevel.value = 1.0
}
function lockToggle() {
  locked.value = !locked.value
  // 锁定 = 关闭平移 + 关闭框选
  if (locked.value) {
    toolMode.value = 'select'  // 切到 select 但禁用平移
  }
}

// 复制节点（创建副本，向右下方偏移 40px）
function ctxDuplicate() {
  if (ctxMenu.type !== 'node' || !ctxMenu.target) return closeCtxMenu()
  const src = ctxMenu.target
  const newId = `${src.id}-copy-${Date.now()}`
  const copy = {
    ...src,
    id: newId,
    position: { x: (src.position?.x || 0) + 40, y: (src.position?.y || 0) + 40 },
    selected: true,
  }
  // 取消其他选中
  setNodes(getNodes.value.map(n => ({ ...n, selected: false })).concat([copy]))
  ElMessage.success(`已复制：${src.id}`)
  closeCtxMenu()
}

// 删除选中节点
function ctxDelete() {
  const sels = getSelectedNodes.value
  if (sels.length === 0) return closeCtxMenu()
  const removeIds = new Set(sels.map(n => n.id))
  setNodes(getNodes.value.filter(n => !removeIds.has(n.id)))
  ElMessage.success(`已删除 ${sels.length} 个节点`)
  if (selectedNode.value && removeIds.has(selectedNode.value.id)) selectedNode.value = null
  closeCtxMenu()
}

// 选中全部
function ctxSelectAll() {
  setNodes(getNodes.value.map(n => ({ ...n, selected: true })))
  closeCtxMenu()
}

// 清除选择
function ctxClearSelection() {
  setNodes(getNodes.value.map(n => ({ ...n, selected: false })))
  selectedIds.value = []
  closeCtxMenu()
}

// 适配视图
function ctxFitView() {
  fitView({ padding: 0.15, duration: 400 })
  closeCtxMenu()
}

// 刷新
function ctxRefresh() {
  closeCtxMenu()
  refreshPipeline()
}

// 查看详情 → 打开右侧面板
function ctxViewDetail() {
  if (ctxMenu.type === 'node' && ctxMenu.target) {
    selectedNode.value = ctxMenu.target
  }
  closeCtxMenu()
}

// 跳到对应阶段
function ctxJumpTo(stage) {
  closeCtxMenu()
  const map = {
    novel:   `/projects/${pid}/planning`,
    script:  `/projects/${pid}/planning`,
    segments: `/projects/${pid}/planning`,
    videos:  `/projects/${pid}/production`,
    synth:   `/projects/${pid}/production`,
    output:  `/projects/${pid}/production`,
  }
  const path = map[stage]
  if (path) router.push(path)
}

// 复制节点 ID（调试用）
function ctxCopyId() {
  if (ctxMenu.type === 'node' && ctxMenu.target) {
    navigator.clipboard?.writeText(ctxMenu.target.id)
    ElMessage.success('已复制节点 ID')
  }
  closeCtxMenu()
}

onMounted(async () => {
  try {
    const p = await getProjectPipeline(pid)
    pipeline.value = p
    project.name = p.project.name
    rebuildGraph()
  } catch (e) {
    ElMessage.error('加载项目流程失败: ' + e.message)
  }
})
</script>

<template>
  <ProjectBookShell class="page canvas-page" :step="5" @synthesize="onSynthesize">
    <div class="canvas-shell">
      <div class="canvas-banner">
        <div class="cb-tag"><span class="cb-dot"></span>项目流程图 · Vue Flow</div>
        <div class="cb-text">
          <strong>Coze / ComfyUI</strong> 同款工作流编辑器，可视化展示项目从<strong>初版小说</strong>到<strong>完整成片</strong>的全链路生产过程。
          <span class="cb-hint">
            <kbd>拖动</kbd>节点调整布局 · <kbd>空白</kbd>处平移 · <kbd>滚轮</kbd>缩放 · <kbd>点击</kbd>节点查看详情
          </span>
        </div>
        <div class="cb-actions">
          <el-button size="small" @click="refreshPipeline" round>
            <span style="margin-right:4px">↻</span>刷新
          </el-button>
        </div>
      </div>

      <div class="canvas-wrap" ref="wrap" @contextmenu.prevent>
        <VueFlow
          v-model:nodes="nodes"
          v-model:edges="edges"
          :node-types="nodeTypes"
          :edge-types="edgeTypes"
          :default-viewport="{ zoom: 0.9, x: 20, y: 80 }"
          :min-zoom="0.3"
          :max-zoom="2.0"
          :nodes-draggable="toolMode === 'select' && !locked"
          :nodes-connectable="false"
          :edges-updatable="false"
          :elements-selectable="true"
          :select-nodes-on-drag="toolMode === 'select' && !locked"
          :pan-on-drag="panOnDragValue"
          :zoom-on-double-click="false"
          :elevate-nodes-on-select="false"
          :prevent-scrolling="false"
          :auto-pan-on-node-drag="false"
          :only-render-visible-elements="false"
          :multi-selection-key-code="null"
          :delete-key-code="['Backspace', 'Delete']"
          fit-view-on-init
          class="vf-canvas"
          :class="{ 'vf-mode-pan': toolMode === 'pan', 'vf-mode-select': toolMode === 'select' }"
          @node-click="onNodeClick"
          @selection-change="onSelChange"
          @pane-click="onPaneClick"
          @pane-context-menu="onPaneContextMenu"
          @node-context-menu="onNodeContextMenu"
          @nodes-change="onNodesChange"
        >
          <Background pattern="dots" :gap="20" :size="1" color="rgba(148, 163, 184, 0.12)" />
          <MiniMap pannable zoomable node-color="#475569" mask-color="rgba(10, 15, 31, 0.7)" class="vf-minimap" />
        </VueFlow>

        <!-- ============== 左下角自定义工具栏 ============== -->
        <div class="toolbar">
          <div class="tool-group">
            <button class="tool-btn" :class="{ active: toolMode === 'pan' }" @click="toolMode = 'pan'" title="移动画布（拖动空白处平移视图）">
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M5 9l4-4 4 4M5 15l4 4 4-4M9 5v14M15 9l4-4M15 15l4 4"/>
              </svg>
              <span>移动画布</span>
            </button>
            <button class="tool-btn" :class="{ active: toolMode === 'select' }" @click="toolMode = 'select'" title="框选（拖动空白处拉框多选）">
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <rect x="3" y="3" width="18" height="18" rx="2" stroke-dasharray="3 2"/>
                <path d="M7 9v6M7 9h4M7 15h4"/>
              </svg>
              <span>框选</span>
            </button>
          </div>
          <div class="tool-divider"></div>
          <div class="tool-group">
            <button class="tool-btn" @click="zoomOut" title="缩小">
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="5" y1="12" x2="19" y2="12"/></svg>
            </button>
            <button class="tool-zoom" @click="resetView" title="点击复位">{{ Math.round(zoomLevel * 100) }}%</button>
            <button class="tool-btn" @click="zoomIn" title="放大">
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
            </button>
          </div>
          <div class="tool-divider"></div>
          <div class="tool-group">
            <button class="tool-btn" @click="fitAll" title="适配全部节点">
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M4 9V5a1 1 0 011-1h4M15 4h4a1 1 0 011 1v4M20 15v4a1 1 0 01-1 1h-4M9 20H5a1 1 0 01-1-1v-4"/>
              </svg>
            </button>
            <button class="tool-btn" :disabled="!selectedNode" @click="focusNode" title="定位到选中节点">
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <circle cx="12" cy="10" r="3"/><path d="M12 2a8 8 0 00-8 8c0 5 8 12 8 12s8-7 8-12a8 8 0 00-8-8z"/>
              </svg>
            </button>
            <button class="tool-btn" @click="lockToggle" :class="{ active: locked }" title="锁定/解锁平移">
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <rect x="5" y="11" width="14" height="9" rx="1.5"/>
                <path :d="locked ? 'M8 11V8a4 4 0 118 0v3' : 'M8 11V8a4 4 0 117 0'"/>
              </svg>
            </button>
          </div>
        </div>

        <!-- 自定义右键菜单 -->
        <transition name="ctx-fade">
          <div
            v-if="ctxMenu.visible"
            id="ctx-menu"
            class="ctx-menu"
            :style="{ left: ctxMenu.x + 'px', top: ctxMenu.y + 'px' }"
            @click.stop
          >
            <template v-if="ctxMenu.type === 'node'">
              <div class="ctx-header">
                <span class="ctx-icon">{{ NODE_META[ctxMenu.target?.data?.stage]?.icon || '◇' }}</span>
                <span class="ctx-title">{{ NODE_META[ctxMenu.target?.data?.stage]?.title || '节点' }}</span>
                <span class="ctx-sub">#{{ ctxMenu.target?.id?.slice(0, 12) }}</span>
              </div>
              <div class="ctx-divider"></div>
              <div class="ctx-item" @click="ctxViewDetail">
                <span class="ctx-i">👁</span><span>查看详情</span>
              </div>
              <div class="ctx-item" @click="ctxDuplicate">
                <span class="ctx-i">⎘</span><span>复制节点</span><span class="ctx-k">Ctrl+D</span>
              </div>
              <div class="ctx-item ctx-danger" @click="ctxDelete">
                <span class="ctx-i">🗑</span><span>删除</span><span class="ctx-k">Del</span>
              </div>
              <div class="ctx-divider"></div>
              <div class="ctx-item" @click="ctxJumpTo(ctxMenu.target?.data?.stage)">
                <span class="ctx-i">→</span><span>跳到此阶段</span>
              </div>
              <div class="ctx-item" @click="ctxCopyId">
                <span class="ctx-i">⧉</span><span>复制节点 ID</span>
              </div>
            </template>
            <template v-else>
              <div class="ctx-header ctx-header-pane">
                <span class="ctx-icon">▣</span>
                <span class="ctx-title">画布</span>
              </div>
              <div class="ctx-divider"></div>
              <div class="ctx-item" @click="ctxSelectAll">
                <span class="ctx-i">☐</span><span>全选</span><span class="ctx-k">Ctrl+A</span>
              </div>
              <div class="ctx-item" @click="ctxClearSelection">
                <span class="ctx-i">⌧</span><span>清除选择</span><span class="ctx-k">Esc</span>
              </div>
              <div class="ctx-divider"></div>
              <div class="ctx-item" @click="ctxFitView">
                <span class="ctx-i">⊡</span><span>适配视图</span>
              </div>
              <div class="ctx-item" @click="ctxRefresh">
                <span class="ctx-i">↻</span><span>刷新数据</span>
              </div>
            </template>
          </div>
        </transition>

        <!-- 右侧属性面板 -->
        <transition name="slide-fade">
          <div v-if="selectedNode && panelData" class="property-panel">
            <div class="pp-header" :style="{ '--node-color': NODE_META[selectedNode.data.stage].color }">
              <span class="pp-icon">{{ NODE_META[selectedNode.data.stage].icon }}</span>
              <div class="pp-titles">
                <div class="pp-title">{{ panelTitle }}</div>
                <div class="pp-subtitle">{{ NODE_META[selectedNode.data.stage].subtitle }}</div>
              </div>
              <button class="pp-close" @click="closePanel">×</button>
            </div>
            <div class="pp-body">
              <template v-if="selectedNode.data.stage === 'info'">
                <h4>📌 项目基本信息</h4>
                <div class="kv"><span>项目名</span><b>{{ panelData.name || '—' }}</b></div>
                <div class="kv"><span>项目 ID</span><code>{{ panelData.project_id }}</code></div>
                <div class="kv"><span>创建时间</span><b>{{ fmtTime(panelData.created_at) }}</b></div>
                <div class="kv"><span>更新时间</span><b>{{ fmtTime(panelData.updated_at) }}</b></div>
                <div class="kv"><span>剧本版本</span><b>v{{ panelData.story_version }}</b></div>
              </template>
              <template v-else-if="selectedNode.data.stage === 'novel'">
                <h4>📖 初版小说（用户原始输入）</h4>
                <div class="kv"><span>字数</span><b>{{ panelData.char_count }}</b></div>
                <div class="kv"><span>版本</span><b>v{{ panelData.version }}</b></div>
                <div class="kv"><span>状态</span>
                  <b :class="panelData.has_text ? 'ok' : 'missing'">{{ panelData.has_text ? '✓ 已输入' : '○ 未输入' }}</b>
                </div>
                <h5>原文</h5>
                <pre class="text-block">{{ panelData.text || '（暂无初版小说，请到「项目策划」提交）' }}</pre>
              </template>
              <template v-else-if="selectedNode.data.stage === 'script'">
                <h4>📜 扩写后的剧本（P1 AI 产物）</h4>
                <div class="kv-row">
                  <div class="kv"><span>角色数</span><b>{{ panelData.characters_count }}</b></div>
                  <div class="kv"><span>场景数</span><b>{{ panelData.scenes_in_setting_count }}</b></div>
                  <div class="kv"><span>分场数</span><b>{{ panelData.scenes_count }}</b></div>
                </div>

                <!-- 总设定表 -->
                <h5>🎬 总设定表</h5>
                <div v-if="panelData.setting && Object.keys(panelData.setting).length" class="setting-block">
                  <div class="setting-section" v-if="panelData.setting.theme || panelData.setting.conflict || panelData.setting.tone">
                    <div class="kv"><span>主题</span><b>{{ panelData.setting.theme || '—' }}</b></div>
                    <div class="kv"><span>冲突</span><b>{{ panelData.setting.conflict || '—' }}</b></div>
                    <div class="kv"><span>风格</span><b>{{ panelData.setting.tone || '—' }}</b></div>
                  </div>
                  <div v-if="panelData.setting.characters && panelData.setting.characters.length" class="setting-section">
                    <div class="setting-head">角色（{{ panelData.setting.characters.length }}）</div>
                    <div v-for="(c, i) in panelData.setting.characters" :key="i" class="char-card">
                      <div class="char-head">
                        <span class="char-name">{{ c.name || '未命名角色' }}</span>
                        <span class="char-meta">{{ c.gender || '?' }} · {{ c.age || '?' }}</span>
                      </div>
                      <div class="kv"><span>外貌</span><b>{{ c.appearance || '—' }}</b></div>
                      <div class="kv"><span>服饰</span><b>{{ c.clothing || '—' }}</b></div>
                      <div class="kv"><span>性格</span><b>{{ c.personality || '—' }}</b></div>
                    </div>
                  </div>
                  <div v-if="panelData.setting.scenes && panelData.setting.scenes.length" class="setting-section">
                    <div class="setting-head">场景（{{ panelData.setting.scenes.length }}）</div>
                    <div v-for="(s, i) in panelData.setting.scenes" :key="i" class="scn-card">
                      <div class="scn-head">
                        <b class="scn-name">{{ s.name || '未命名场景' }}</b>
                        <span class="scn-time">{{ s.time || '—' }}</span>
                      </div>
                      <div class="kv"><span>地点</span><b>{{ s.location || '—' }}</b></div>
                      <div class="scn-desc">{{ s.description || '—' }}</div>
                    </div>
                  </div>
                </div>
                <div v-else class="empty">（暂未扩写）</div>

                <!-- 分场列表 -->
                <h5>🎬 分场列表（{{ panelData.scenes.length }}）</h5>
                <div class="scenes-block">
                  <div v-for="s in panelData.scenes" :key="s.index" class="scene-card" :class="{ 'has-shot': true }">
                    <div class="scene-head">
                      <span class="scene-idx">#{{ s.index }}</span>
                      <b class="scene-title">{{ s.title || '未命名分场' }}</b>
                    </div>
                    <p class="scene-summary">{{ s.summary || '（无简介）' }}</p>
                    <div class="scene-meta">
                      <span v-if="s.characters && s.characters.length" class="scene-tag">👥 {{ s.characters.join('、') }}</span>
                      <span class="scene-tag">📌 {{ s.beat || '—' }}</span>
                    </div>
                  </div>
                </div>
              </template>
              <template v-else-if="selectedNode.data.stage === 'segments'">
                <h4>🎬 拆分的片段剧情（P2 产物）</h4>
                <div class="kv"><span>片段总数</span><b>{{ panelData.segments.length }}</b></div>
                <div class="kv"><span>已生成视频</span><b>{{ panelData.stats.segments_with_video }}</b></div>
                <div class="kv"><span>完成度</span>
                  <div class="progress-bar" style="flex:1;max-width:200px">
                    <div class="progress-fill" :style="{ width: panelData.stats.completion_rate + '%' }"></div>
                    <span class="progress-text">{{ panelData.stats.completion_rate }}%</span>
                  </div>
                </div>
                <h5>片段列表</h5>
                <ol class="seg-list">
                  <li v-for="s in panelData.segments" :key="s.segment_id" :class="{ 'has-video': s.video_url }">
                    <div class="seg-head">
                      <span class="seg-idx">#{{ s.seg_index }}</span>
                      <b class="seg-title">{{ s.title || '未命名片段' }}</b>
                      <el-tag size="small" :type="s.video_url ? 'success' : 'info'" effect="dark">
                        {{ s.video_url ? '✓ 已生成' : '○ 未生成' }}
                      </el-tag>
                    </div>
                    <p class="seg-prompt">{{ s.prompt || '（无提示词）' }}</p>
                  </li>
                </ol>
              </template>
              <template v-else-if="selectedNode.data.stage === 'videos'">
                <h4>🎥 片段对应的分镜视频（P4 产物）</h4>
                <div class="kv"><span>已生成视频</span><b>{{ panelData.segments.filter(s => s.video_url).length }} / {{ panelData.segments.length }}</b></div>
                <div class="video-grid">
                  <div v-for="s in panelData.segments.filter(x => x.video_url)" :key="s.segment_id" class="video-cell">
                    <video :src="s.video_url" controls preload="metadata"></video>
                    <div class="seg-cap">#{{ s.seg_index }} {{ s.title }}</div>
                  </div>
                  <div v-if="panelData.segments.filter(s => s.video_url).length === 0" class="empty">（暂无分镜视频）</div>
                </div>
                <el-button type="primary" plain @click="viewAt(`/projects/${pid}/production`)" style="margin-top:14px">前往生成生产</el-button>
              </template>
              <template v-else-if="selectedNode.data.stage === 'synth'">
                <h4>🎞️ 合成全集（P5 合并任务）</h4>
                <div class="kv"><span>任务 ID</span><code style="font-size:11px">{{ panelData.task_id || '（未提交）' }}</code></div>
                <div class="kv"><span>状态</span>
                  <b v-if="panelData.status === 'succeeded'" class="ok">✓ 已完成</b>
                  <b v-else-if="panelData.status === 'failed'" class="fail">✗ 失败</b>
                  <b v-else-if="panelData.status" class="pending">⏳ {{ panelData.status }}</b>
                  <b v-else>未开始</b>
                </div>
                <div class="kv"><span>创建时间</span><b>{{ fmtTime(panelData.created_at) }}</b></div>
                <div class="kv"><span>完成时间</span><b>{{ fmtTime(panelData.finished_at) }}</b></div>
                <el-button v-if="!panelData.task_id" type="primary" @click="viewAt(`/projects/${pid}/production`)" style="margin-top:14px">前往生产页合成</el-button>
              </template>
              <template v-else-if="selectedNode.data.stage === 'output'">
                <h4>📦 完整成片（最终输出）</h4>
                <div v-if="panelData.result_url" class="player-wrap">
                  <video :src="panelData.result_url" controls preload="metadata" style="width:100%; max-height:360px; background:#000; border-radius:8px"></video>
                  <a :href="panelData.result_url" target="_blank" download class="dl-btn">⬇ 下载完整成片</a>
                </div>
                <div v-else class="empty">（尚未合成完整成片）</div>
              </template>
              <template v-else-if="selectedNode.data.stage === 'scenes-group'">
                <h4>🎬 分场景（剧本拆解，{{ panelData.scenes.length }} 个）</h4>
                <div class="hint">💡 由扩写剧本拆解而成。每个分场对应一个分镜</div>
                <div class="scenes-block">
                  <div v-for="s in panelData.scenes" :key="s.index" class="scene-card">
                    <div class="scene-head">
                      <span class="scene-idx">#{{ s.index }}</span>
                      <b class="scene-title">{{ s.title || '未命名分场' }}</b>
                    </div>
                    <p class="scene-summary">{{ s.summary || '（无简介）' }}</p>
                    <div class="scene-meta">
                      <span v-if="s.characters && s.characters.length" class="scene-tag">👥 {{ s.characters.join('、') }}</span>
                      <span class="scene-tag">📌 {{ s.beat || '—' }}</span>
                    </div>
                  </div>
                </div>
              </template>
              <template v-else-if="selectedNode.data.stage === 'segments-group'">
                <h4>🎞️ 分镜（共 {{ panelData.shotTotal || 0 }} 个 = {{ panelData.segments.length }} 分场 × 平均 {{ panelData.avgShotsPerSeg || 0 }} 镜/场）</h4>
                <div class="hint">💡 每个分场（片段）包含多个分镜。每个片段的多个分镜共享同一段视频</div>
                <div v-for="s in panelData.segments" :key="s.segment_id" class="scene-card">
                  <div class="scene-head">
                    <span class="scene-idx">场{{ s.index }}</span>
                    <b class="scene-title">{{ s.title || '未命名分场' }}</b>
                    <span :class="s.video_url ? 'meta-pill ok' : 'meta-pill pending'" style="margin-left:auto">
                      {{ s.video_url ? '✓ 视频' : '○ 待生成' }}
                    </span>
                  </div>
                  <div class="shot-dots-row">
                    <span v-for="i in (s.shots_count || 0)" :key="i" class="shot-dot" :title="`分镜 ${i}`">{{ i }}</span>
                    <span v-if="!s.shots_count" class="empty">无分镜</span>
                  </div>
                  <p class="scene-summary">{{ (s.prompt || '（无分镜描述）').slice(0, 140) }}{{ (s.prompt || '').length > 140 ? '…' : '' }}</p>
                  <div class="scene-meta">
                    <span class="scene-tag">🎬 {{ s.shots_count || 0 }} 镜</span>
                    <span class="scene-tag">⏱ {{ s.duration_sec || 0 }}s</span>
                  </div>
                </div>
              </template>
              <template v-else-if="selectedNode.data.stage === 'videos-group'">
                <h4>🎥 片段视频（{{ panelData.vids.length }} / {{ panelData.segments.length }} 个片段）</h4>
                <div class="hint">💡 每个片段（含 N 个分镜）对应 1 段视频。所有片段视频自动拼接成完整成片</div>
                <div v-for="s in panelData.vids" :key="s.segment_id" class="scene-card">
                  <div class="scene-head">
                    <span class="scene-idx">场{{ s.index }}</span>
                    <b class="scene-title">{{ s.title || '未命名' }}（{{ s.shots_count || 0 }} 镜）</b>
                    <span class="meta-pill ok" style="margin-left:auto">✓ 视频</span>
                  </div>
                  <video v-if="s.video_url" :src="s.video_url" controls preload="metadata" style="width:100%; max-height:240px; background:#000; border-radius:8px; margin:6px 0"></video>
                </div>
                <div v-if="!panelData.vids.length" class="empty">（暂无视频）</div>
              </template>
              <template v-else-if="selectedNode.data.stage === 'scene-sub'">
                <h4>🎬 分场 #{{ panelData.scene?.index }} · {{ panelData.scene?.title || '未命名' }}</h4>
                <div class="kv"><span>分场 ID</span><code style="font-size:11px">场 {{ panelData.scene?.index }}</code></div>
                <h5>分场简介</h5>
                <pre class="text-block">{{ panelData.scene?.summary || '（无简介）' }}</pre>
                <h5>出场角色</h5>
                <div class="char-list">
                  <span v-for="c in (panelData.scene?.characters || [])" :key="c" class="char-pill">{{ c }}</span>
                  <span v-if="!panelData.scene?.characters || !panelData.scene?.characters.length" class="empty">（无）</span>
                </div>
                <h5>节奏设定</h5>
                <pre class="text-block">{{ panelData.scene?.beat || '—' }}</pre>
                <div class="hint">💡 此分场对应下方 <b>{{ panelData.scene?.shots_count || 3 }} 个分镜</b> 子节点</div>
              </template>
              <template v-else-if="selectedNode.data.stage === 'shot-sub'">
                <h4>🎞️ 分镜 #{{ panelData.shotIdx }} · 场 {{ panelData.segment?.index }}（共 {{ panelData.totalShots }} 镜）</h4>
                <div class="kv-row">
                  <div class="kv"><span>所属分场</span><b>场 {{ panelData.segment?.index }}</b></div>
                  <div class="kv"><span>分镜序号</span><b>{{ panelData.shotIdx }} / {{ panelData.totalShots }}</b></div>
                </div>
                <div class="kv-row">
                  <div class="kv"><span>时长</span><b>{{ panelData.segment?.duration_sec || 0 }}s</b></div>
                  <div class="kv"><span>分镜视频</span>
                    <b :class="panelData.segment?.video_url ? 'ok' : 'pending'">{{ panelData.segment?.video_url ? '✓ 已生成' : '○ 待生成' }}</b>
                  </div>
                </div>
                <h5>分镜描述（场景）</h5>
                <pre class="text-block">{{ panelData.segment?.prompt || '（无分镜描述）' }}</pre>
                <div class="hint">💡 同一分场的 {{ panelData.totalShots }} 个分镜共享同一段视频</div>
              </template>
              <template v-else-if="selectedNode.data.stage === 'video-sub'">
                <h4>🎥 视频 · 场 {{ panelData.segment?.index }}（{{ panelData.segment?.shots_count || 0 }} 镜）</h4>
                <video v-if="panelData.segment?.video_url" :src="payload.video_url" controls preload="metadata" style="width:100%; max-height:300px; background:#000; border-radius:8px"></video>
                <h5>所属分场信息</h5>
                <div class="kv"><span>分场标题</span><b>{{ panelData.segment?.title || '未命名' }}</b></div>
                <div class="kv"><span>分场 ID</span><code style="font-size:11px">{{ panelData.segment?.segment_id }}</code></div>
                <div class="kv"><span>分镜数</span><b>{{ panelData.segment?.shots_count || 0 }} 个</b></div>
                <div class="hint">💡 本视频含 {{ panelData.segment?.shots_count || 0 }} 个分镜，融合为 1 段视频</div>
              </template>
            </div>
          </div>
        </transition>
      </div>
    </div>
  </ProjectBookShell>
</template>

<style scoped>
.canvas-shell { height: 100%; display: flex; flex-direction: column; }

/* ============== 顶部 banner ============== */
.canvas-banner {
  display: flex; align-items: center; gap: 14px; padding: 10px 16px;
  margin: 10px 12px 0;
  background: linear-gradient(135deg, rgba(139, 92, 246, 0.10) 0%, rgba(59, 130, 246, 0.08) 100%);
  backdrop-filter: blur(20px) saturate(180%);
  -webkit-backdrop-filter: blur(20px) saturate(180%);
  border: 1px solid rgba(148, 163, 184, 0.12);
  border-radius: 12px; color: var(--txt); flex-wrap: wrap;
}
.cb-tag {
  display: inline-flex; align-items: center; gap: 6px;
  font-weight: 700; font-size: 12.5px; color: #c4b5fd;
  background: rgba(139, 92, 246, 0.18);
  border: 1px solid rgba(139, 92, 246, 0.4);
  border-radius: 999px; padding: 4px 12px; white-space: nowrap;
}
.cb-dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: #a78bfa; box-shadow: 0 0 8px #a78bfa;
  animation: pulse 1.6s ease-in-out infinite;
}
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
.cb-text { font-size: 12.5px; line-height: 1.6; color: var(--sub); flex: 1; min-width: 280px; }
.cb-text strong { color: var(--txt); font-weight: 700; }
.cb-hint { display: block; margin-top: 2px; font-size: 11.5px; color: #94a3b8; }
.cb-hint kbd {
  display: inline-block; padding: 1px 6px; margin: 0 2px;
  background: rgba(148, 163, 184, 0.12);
  border: 1px solid rgba(148, 163, 184, 0.2);
  border-radius: 4px; font-family: ui-monospace, monospace;
  font-size: 10.5px; color: #cbd5e1;
}
.cb-actions { flex: 0 0 auto; }

/* ============== 画布 ============== */
.canvas-wrap {
  position: relative; flex: 1; overflow: hidden;
  /* 背景：截图风格 —— 深灰底 + 极淡密点 + 中央微亮（无 backdrop-filter，性能最优） */
  background:
    radial-gradient(ellipse 70% 50% at 50% 30%, rgba(99, 102, 241, 0.06) 0%, transparent 60%),
    radial-gradient(ellipse 50% 40% at 50% 80%, rgba(34, 211, 238, 0.04) 0%, transparent 60%),
    #0d1117;
  margin: 10px 12px 12px;
  border-radius: 14px;
  border: 1px solid rgba(148, 163, 184, 0.08);
  box-shadow: inset 0 0 80px rgba(0, 0, 0, 0.4);
  min-height: 540px;
}
.vf-canvas { width: 100%; height: 100%; }

/* ============== Vue Flow 主题覆盖 ============== */
:deep(.vue-flow__node) {
  width: auto; border: none; padding: 0; background: transparent;
}
:deep(.vue-flow__node.pipeline) {
  /* 节点用 .pipeline-node-vf 接管样式 */
}
:deep(.vue-flow__edge-path) { /* 让 BaseEdge 的 stroke 生效 */ }
:deep(.vue-flow__edge.selected .vue-flow__edge-path) { filter: brightness(1.4); }
:deep(.vue-flow__handle) {
  width: 10px; height: 10px; background: var(--node-color, #63b3ed);
  border: 2px solid #0a0f1f; border-radius: 50%;
  box-shadow: 0 0 8px var(--node-color, #63b3ed);
  transition: transform 0.18s, box-shadow 0.18s;
}
:deep(.vue-flow__handle:hover) { transform: scale(1.4); box-shadow: 0 0 16px var(--node-color, #63b3ed); }
:deep(.vue-flow__handle.target) { left: -5px; }
:deep(.vue-flow__handle.source) { right: -5px; }
:deep(.vue-flow__attribution) { display: none; }

/* 框选矩形（拖动空白处出现的虚线框） */
:deep(.vue-flow__selection) {
  background: rgba(99, 179, 237, 0.08);
  border: 1px solid rgba(99, 179, 237, 0.6);
  border-radius: 2px;
}
:deep(.vue-flow__nodesselection-rect) {
  background: rgba(99, 179, 237, 0.1);
  border: 1px dashed rgba(99, 179, 237, 0.8);
}
:deep(.vue-flow__node.selected) { outline: none; }

/* ============== 右键菜单 ============== */
.ctx-menu {
  position: fixed;
  z-index: 9999;
  min-width: 220px;
  background: linear-gradient(180deg, #1e293b 0%, #0f172a 100%);
  border: 1px solid rgba(99, 179, 237, 0.25);
  border-radius: 10px;
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.6), 0 0 0 1px rgba(99, 179, 237, 0.1), 0 0 24px rgba(99, 179, 237, 0.15);
  padding: 4px;
  user-select: none;
  font-size: 13px;
  color: #e2e8f0;
  backdrop-filter: blur(20px);
  -webkit-backdrop-filter: blur(20px);
}
.ctx-header {
  display: flex; align-items: center; gap: 8px;
  padding: 8px 10px 6px;
  font-size: 11.5px;
  color: #94a3b8;
  letter-spacing: 0.3px;
}
.ctx-header-pane { color: #64748b; }
.ctx-icon { font-size: 14px; }
.ctx-title { font-weight: 600; color: #cbd5e1; }
.ctx-sub {
  margin-left: auto;
  font-family: ui-monospace, monospace;
  font-size: 10.5px;
  color: #64748b;
  padding: 1px 6px;
  background: rgba(148, 163, 184, 0.08);
  border-radius: 4px;
}
.ctx-divider {
  height: 1px; margin: 4px 6px;
  background: linear-gradient(90deg, transparent, rgba(99, 179, 237, 0.15), transparent);
}
.ctx-item {
  display: flex; align-items: center; gap: 10px;
  padding: 7px 10px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.12s ease, color 0.12s ease;
}
.ctx-item:hover {
  background: rgba(99, 179, 237, 0.12);
  color: #fff;
}
.ctx-item.ctx-danger { color: #fca5a5; }
.ctx-item.ctx-danger:hover { background: rgba(239, 68, 68, 0.15); color: #fecaca; }
.ctx-item .ctx-i { font-size: 14px; width: 16px; text-align: center; opacity: 0.85; }
.ctx-item .ctx-k {
  margin-left: auto;
  font-family: ui-monospace, monospace;
  font-size: 10.5px;
  color: #64748b;
  padding: 1px 6px;
  background: rgba(148, 163, 184, 0.06);
  border-radius: 4px;
}
.ctx-fade-enter-active, .ctx-fade-leave-active { transition: opacity 0.12s ease, transform 0.12s ease; }
.ctx-fade-enter-from, .ctx-fade-leave-to { opacity: 0; transform: scale(0.96) translateY(-4px); }

/* ============== 左下角自定义工具栏 ============== */
.toolbar {
  position: absolute;
  left: 16px;
  bottom: 16px;
  z-index: 100;
  display: flex;
  align-items: center;
  gap: 0;
  padding: 4px;
  background: linear-gradient(180deg, rgba(30, 41, 59, 0.92) 0%, rgba(15, 23, 42, 0.95) 100%);
  border: 1px solid rgba(99, 179, 237, 0.18);
  border-radius: 10px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5), 0 0 0 1px rgba(0, 0, 0, 0.2), 0 0 18px rgba(99, 179, 237, 0.08);
  backdrop-filter: blur(16px) saturate(160%);
  -webkit-backdrop-filter: blur(16px) saturate(160%);
  user-select: none;
}
.tool-group {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 0 4px;
}
.tool-divider {
  width: 1px;
  height: 22px;
  background: linear-gradient(180deg, transparent, rgba(148, 163, 184, 0.25), transparent);
}
.tool-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 10px;
  border-radius: 6px;
  background: transparent;
  border: 1px solid transparent;
  color: #94a3b8;
  font-size: 12px;
  cursor: pointer;
  transition: background 0.12s ease, color 0.12s ease, border-color 0.12s ease;
  white-space: nowrap;
  line-height: 1;
}
.tool-btn:hover:not(:disabled) {
  background: rgba(99, 179, 237, 0.10);
  color: #e2e8f0;
}
.tool-btn.active {
  background: linear-gradient(180deg, rgba(99, 179, 237, 0.25) 0%, rgba(99, 179, 237, 0.15) 100%);
  border-color: rgba(99, 179, 237, 0.5);
  color: #fff;
  box-shadow: 0 0 12px rgba(99, 179, 237, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.08);
}
.tool-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.tool-btn span {
  font-weight: 500;
  letter-spacing: 0.2px;
}
.tool-zoom {
  min-width: 54px;
  height: 28px;
  padding: 0 8px;
  border-radius: 6px;
  background: rgba(99, 179, 237, 0.06);
  border: 1px solid rgba(99, 179, 237, 0.15);
  color: #cbd5e1;
  font-size: 12px;
  font-family: ui-monospace, monospace;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.12s ease, color 0.12s ease;
}
.tool-zoom:hover { background: rgba(99, 179, 237, 0.15); color: #fff; }

/* 模式光标 */
:deep(.vf-canvas.vf-mode-pan) { cursor: grab; }
:deep(.vf-canvas.vf-mode-pan:active) { cursor: grabbing; }
:deep(.vf-canvas.vf-mode-select) { cursor: default; }
:deep(.vf-canvas.vf-mode-pan .vue-flow__node) { cursor: grab; }

/* 隐藏默认 Controls（用自定义工具栏） */
:deep(.vue-flow__controls) { display: none; }

/* 关键：Background 的 svg 默认会拦截 mousedown，导致框选框选不出来。
   必须让背景层穿透，mousedown 才能落到 .vue-flow__pane 触发框选 */
:deep(.vue-flow__background) { pointer-events: none; }

/* ============== 节点 ============== */
.pipeline-node-vf {
  position: relative;
  /* solid 渐变背景 —— 去掉 backdrop-filter，避免 67 节点 67 次合成导致卡顿 */
  background: linear-gradient(180deg, #1e293b 0%, #0f172a 100%);
  border-radius: 14px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5), 0 2px 6px rgba(0, 0, 0, 0.3), inset 0 1px 0 rgba(255, 255, 255, 0.06);
  cursor: move;
  width: 240px !important;
  min-width: 240px !important;
  max-width: 240px !important;
  overflow: hidden !important;
  transition: box-shadow 0.15s ease, outline-color 0.15s ease;
  outline: 1.5px solid transparent;
  outline-offset: -1.5px;
}
/* Vue Flow 把 .selected 加在外层 .vue-flow__node 上，高亮要作用到内层 .pipeline-node-vf */
:deep(.vue-flow__node.selected .pipeline-node-vf) {
  /* 仅 outline 变化 + 强化 box-shadow，不做 transform 动画 */
  outline-color: var(--node-color, #63b3ed);
  box-shadow: 0 0 0 1px var(--node-color, #63b3ed), 0 0 24px rgba(99, 179, 237, 0.35), 0 8px 24px rgba(0, 0, 0, 0.5);
  z-index: 10;
}
.pipeline-node-vf .node-border {
  position: absolute; inset: 0; border-radius: 14px; padding: 1.5px;
  background: linear-gradient(135deg, var(--node-color) 0%, transparent 40%, transparent 60%, var(--node-color) 100%);
  -webkit-mask: linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0);
  -webkit-mask-composite: xor; mask-composite: exclude;
  pointer-events: none; opacity: 0.85;
}
.pipeline-node-vf.status-empty {
  background: linear-gradient(180deg, rgba(30, 41, 59, 0.5) 0%, rgba(15, 23, 42, 0.6) 100%);
  opacity: 0.7;
}
.pipeline-node-vf.status-empty .node-border {
  background: linear-gradient(135deg, #475569 0%, transparent 50%, #475569 100%);
  opacity: 0.5;
}

.node-header {
  display: flex; align-items: center; gap: 10px;
  padding: 12px 14px;
  background: linear-gradient(90deg, color-mix(in srgb, var(--node-color) 18%, transparent) 0%, transparent 100%);
  border-bottom: 1px solid rgba(148, 163, 184, 0.08);
  border-radius: 14px 14px 0 0;
  position: relative;
  z-index: 1;
}
.node-icon {
  width: 36px; height: 36px; display: flex; align-items: center; justify-content: center;
  background: linear-gradient(135deg, var(--node-color) 0%, color-mix(in srgb, var(--node-color) 60%, #000) 100%);
  border-radius: 10px; font-size: 18px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.3), inset 0 1px 0 rgba(255, 255, 255, 0.15);
  flex: 0 0 auto;
}
.node-titles { flex: 1; min-width: 0; }
.node-title { font-size: 14px; font-weight: 700; color: #f8fafc; letter-spacing: 0.2px; }
.node-subtitle { font-size: 10.5px; color: #94a3b8; font-weight: 500; text-transform: uppercase; letter-spacing: 0.6px; margin-top: 1px; }
.node-status {
  display: flex; align-items: center; gap: 5px;
  padding: 3px 9px;
  background: rgba(148, 163, 184, 0.1);
  border: 1px solid rgba(148, 163, 184, 0.15);
  border-radius: 999px;
  font-size: 10.5px; font-weight: 600; color: #cbd5e1;
  flex: 0 0 auto;
}
.node-status .dot { width: 6px; height: 6px; border-radius: 50%; background: #94a3b8; }
.node-status.dot-success { background: rgba(74, 222, 128, 0.12); border-color: rgba(74, 222, 128, 0.4); color: #4ade80; }
.node-status.dot-success .dot { background: #4ade80; box-shadow: 0 0 6px #4ade80; }
.node-status.dot-partial { background: rgba(250, 204, 21, 0.12); border-color: rgba(250, 204, 21, 0.4); color: #facc15; }
.node-status.dot-partial .dot { background: #facc15; box-shadow: 0 0 6px #facc15; animation: pulse 1.4s ease-in-out infinite; }
.node-status.dot-failed { background: rgba(248, 113, 113, 0.12); border-color: rgba(248, 113, 113, 0.4); color: #f87171; }
.node-status.dot-failed .dot { background: #f87171; box-shadow: 0 0 6px #f87171; }
.node-status.dot-empty { background: rgba(148, 163, 184, 0.08); border-color: rgba(148, 163, 184, 0.15); color: #94a3b8; }
.node-status.dot-empty .dot { background: #64748b; }

.node-body {
  padding: 12px 14px;
  font-size: 12px; color: #cbd5e1;
  display: flex; flex-direction: column; gap: 6px;
  position: relative; z-index: 1;
}
.data-row { display: flex; justify-content: space-between; align-items: center; padding: 3px 0; gap: 10px; }
.data-row .lbl { color: #94a3b8; font-size: 11px; font-weight: 500; flex: 0 0 auto; }
.data-row .val { color: #f1f5f9; font-weight: 600; font-size: 12px; text-align: right; word-break: break-all; }
.data-row .val.big { font-size: 18px; font-weight: 700; color: var(--node-color); }
.data-row .val.small { font-size: 11px; }
.data-row .val.mono { font-family: ui-monospace, monospace; }
.data-row .val.ok { color: #4ade80; }
.data-row .val.fail { color: #f87171; }
.data-row .val.pending { color: #facc15; }
.data-row .val.missing { color: #f87171; }

.text-preview {
  margin-top: 6px; padding: 8px 10px;
  background: rgba(0, 0, 0, 0.35);
  border-radius: 8px;
  font-size: 11px; color: #cbd5e1; line-height: 1.5;
  max-height: 64px; overflow: hidden; font-style: italic;
  border-left: 2px solid var(--node-color);
}
.text-preview .quote { color: var(--node-color); font-size: 14px; font-weight: 700; margin: 0 2px; }

.progress-bar {
  position: relative; height: 18px;
  background: rgba(0, 0, 0, 0.35);
  border-radius: 999px; overflow: hidden; margin: 4px 0;
}
.progress-fill {
  position: absolute; top: 0; left: 0; bottom: 0;
  border-radius: 999px; transition: width 0.4s ease;
  box-shadow: 0 0 8px var(--node-color, #63b3ed);
}
.progress-text {
  position: absolute; inset: 0;
  display: flex; align-items: center; justify-content: center;
  font-size: 10.5px; font-weight: 700; color: #fff;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.6);
}

.mini-seg-list { list-style: none; padding: 0; margin: 4px 0 0; font-size: 11px; max-height: 140px; overflow-y: auto; }
.mini-seg-list li {
  display: flex; align-items: center; gap: 6px;
  padding: 4px 7px; margin-bottom: 3px;
  background: rgba(0, 0, 0, 0.25);
  border-radius: 6px; border-left: 2px solid #475569;
}
.mini-seg-list li.ok { border-left-color: #4ade80; }
.mini-seg-list li .seg-idx { color: #60a5fa; font-weight: 700; font-family: ui-monospace, monospace; min-width: 24px; }
.mini-seg-list li .seg-title { flex: 1; color: #cbd5e1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mini-seg-list li .seg-mark { color: #94a3b8; font-weight: 700; }
.mini-seg-list li.ok .seg-mark { color: #4ade80; }
.mini-seg-list li.more { color: #94a3b8; font-style: italic; border-left: none; justify-content: center; padding: 6px; }

.video-thumb-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; margin: 4px 0; }
.video-thumb-cell { position: relative; border-radius: 6px; overflow: hidden; background: #000; box-shadow: 0 2px 6px rgba(0, 0, 0, 0.4); width: 100%; height: 50px; }
.video-thumb { width: 100% !important; height: 50px !important; min-height: 50px !important; max-height: 50px !important; object-fit: cover !important; display: block; }
.video-cap { position: absolute; bottom: 2px; left: 2px; background: rgba(0, 0, 0, 0.75); color: #fff; font-size: 9px; font-weight: 600; padding: 1px 5px; border-radius: 4px; font-family: ui-monospace, monospace; }
.output-video { width: 100% !important; height: 110px !important; min-height: 110px !important; max-height: 110px !important; background: #000; border-radius: 8px; margin-bottom: 6px; object-fit: cover !important; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.4); }

.video-grid-mini { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; margin: 6px 0; }
.video-mini-cell {
  display: flex; align-items: center; justify-content: center; gap: 4px;
  height: 36px;
  background: linear-gradient(135deg, rgba(74, 222, 128, 0.12) 0%, rgba(34, 197, 94, 0.04) 100%);
  border: 1px solid rgba(74, 222, 128, 0.3);
  border-radius: 6px;
  font-size: 10px;
  font-weight: 600;
}
.video-mini-cell.empty { background: rgba(0, 0, 0, 0.2); border-color: rgba(148, 163, 184, 0.15); color: #94a3b8; grid-column: span 2; }
.video-mini-cell .mini-cap { color: #60a5fa; font-weight: 700; font-family: ui-monospace, monospace; }
.video-mini-cell .mini-mark { color: #4ade80; font-size: 11px; }

.output-preview {
  display: flex; align-items: center; justify-content: center; gap: 8px;
  height: 60px;
  background: linear-gradient(135deg, rgba(74, 222, 128, 0.18) 0%, rgba(34, 197, 94, 0.05) 100%);
  border: 1px solid rgba(74, 222, 128, 0.4);
  border-radius: 8px;
  margin: 6px 0;
}
.output-icon {
  width: 32px; height: 32px;
  display: flex; align-items: center; justify-content: center;
  background: linear-gradient(135deg, #4ade80 0%, #22c55e 100%);
  color: #000;
  border-radius: 50%;
  font-size: 14px;
  font-weight: 700;
}
.output-text { font-size: 12px; color: #4ade80; font-weight: 600; }

.empty-state { padding: 18px 12px; text-align: center; color: #64748b; font-size: 11px; background: rgba(0, 0, 0, 0.2); border-radius: 8px; border: 1px dashed rgba(148, 163, 184, 0.2); }
.empty-icon { font-size: 22px; margin-bottom: 4px; opacity: 0.5; }

.pill-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  margin-top: 6px; padding: 6px 12px;
  background: linear-gradient(135deg, var(--node-color, #63b3ed) 0%, color-mix(in srgb, var(--node-color, #63b3ed) 70%, #000) 100%);
  color: #000; border: none; border-radius: 999px;
  font-size: 11px; font-weight: 700; cursor: pointer; text-decoration: none;
  box-shadow: 0 2px 8px color-mix(in srgb, var(--node-color, #63b3ed) 40%, transparent);
  transition: transform 0.15s, box-shadow 0.15s;
}
.pill-btn:hover { transform: translateY(-1px); box-shadow: 0 4px 14px color-mix(in srgb, var(--node-color, #63b3ed) 60%, transparent); }
.dl-btn { color: #000; background: linear-gradient(135deg, #4ade80 0%, #22c55e 100%); }

.loading-skel { padding: 8px 0; }
.skel-line { height: 12px; background: linear-gradient(90deg, rgba(148, 163, 184, 0.1) 0%, rgba(148, 163, 184, 0.2) 50%, rgba(148, 163, 184, 0.1) 100%); background-size: 200% 100%; border-radius: 4px; margin-bottom: 8px; animation: shimmer 1.5s infinite; }
.skel-line.short { width: 60%; }
@keyframes shimmer { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }

/* ============== Vue Flow 控件/小地图主题 ============== */
:deep(.vue-flow__controls) {
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5) !important;
  border: 1px solid rgba(148, 163, 184, 0.12);
  border-radius: 12px !important;
  overflow: hidden;
  background: rgba(15, 23, 42, 0.85) !important;
  backdrop-filter: blur(20px);
}
:deep(.vue-flow__controls-button) {
  background: rgba(15, 23, 42, 0.85) !important;
  border-bottom: 1px solid rgba(148, 163, 184, 0.1) !important;
  color: #cbd5e1 !important;
  width: 32px; height: 32px;
}
:deep(.vue-flow__controls-button:hover) { background: rgba(99, 179, 237, 0.15) !important; color: #60a5fa !important; }
:deep(.vue-flow__controls-button svg) { fill: currentColor; }

:deep(.vue-flow__minimap) {
  background: rgba(15, 23, 42, 0.85) !important;
  border: 1px solid rgba(148, 163, 184, 0.12) !important;
  border-radius: 10px !important;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5) !important;
  backdrop-filter: blur(20px);
}
:deep(.vue-flow__minimap-mask) { fill: rgba(15, 23, 42, 0.7) !important; }
:deep(.vue-flow__minimap-node) { fill: #475569 !important; stroke: #60a5fa !important; }

:deep(.vue-flow__background) { background-color: transparent !important; }

/* ============== 右侧属性面板 ============== */
.property-panel {
  position: absolute;
  top: 16px; right: 16px; bottom: 16px;
  width: 400px;
  background: linear-gradient(180deg, rgba(15, 23, 42, 0.95) 0%, rgba(10, 15, 31, 0.98) 100%);
  backdrop-filter: blur(20px) saturate(180%);
  -webkit-backdrop-filter: blur(20px) saturate(180%);
  border: 1px solid rgba(148, 163, 184, 0.12);
  border-radius: 14px;
  box-shadow: 0 16px 40px rgba(0, 0, 0, 0.6);
  z-index: 100;
  display: flex; flex-direction: column;
  overflow: hidden;
}
.pp-header {
  display: flex; align-items: center; gap: 12px;
  padding: 14px 18px;
  background: linear-gradient(90deg, color-mix(in srgb, var(--node-color) 20%, transparent) 0%, transparent 100%);
  border-bottom: 1px solid rgba(148, 163, 184, 0.12);
  flex: 0 0 auto;
}
.pp-icon {
  width: 38px; height: 38px;
  display: flex; align-items: center; justify-content: center;
  background: linear-gradient(135deg, var(--node-color) 0%, color-mix(in srgb, var(--node-color) 60%, #000) 100%);
  border-radius: 10px; font-size: 20px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.3);
}
.pp-titles { flex: 1; min-width: 0; }
.pp-title { font-size: 15px; font-weight: 700; color: #f8fafc; }
.pp-subtitle { font-size: 11px; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.6px; margin-top: 1px; }
.pp-close {
  width: 28px; height: 28px;
  display: flex; align-items: center; justify-content: center;
  background: transparent; border: none;
  color: #94a3b8; font-size: 20px; line-height: 1;
  border-radius: 8px; cursor: pointer; transition: all 0.15s;
}
.pp-close:hover { background: rgba(248, 113, 113, 0.15); color: #f87171; }
.pp-body { flex: 1; overflow-y: auto; padding: 16px 20px 24px; }
.pp-body h4 { margin: 4px 0 14px; font-size: 16px; color: #f8fafc; border-bottom: 1px solid rgba(148, 163, 184, 0.12); padding-bottom: 8px; }
.pp-body h5 { margin: 14px 0 8px; font-size: 13px; color: #cbd5e1; font-weight: 700; }
.pp-body .kv { display: flex; justify-content: space-between; align-items: center; padding: 7px 0; border-bottom: 1px dashed rgba(148, 163, 184, 0.12); gap: 10px; }
.pp-body .kv > span { color: #94a3b8; font-size: 13px; flex: 0 0 auto; }
.pp-body .kv > b, .pp-body .kv > code { color: #f1f5f9; font-weight: 600; font-size: 13px; text-align: right; word-break: break-all; }
.pp-body .kv > b.ok { color: #4ade80; }
.pp-body .kv > b.fail { color: #f87171; }
.pp-body .kv > b.pending { color: #facc15; }
.pp-body .kv > b.missing { color: #f87171; }
.pp-body .text-block {
  max-height: 320px; overflow: auto; white-space: pre-wrap; word-break: break-all;
  background: rgba(0, 0, 0, 0.4); border-radius: 8px; padding: 12px; font-size: 12px;
  line-height: 1.55; color: #cbd5e1;
  font-family: ui-monospace, monospace; margin: 0;
}
.pp-body .empty { padding: 24px; text-align: center; color: #94a3b8; background: rgba(0, 0, 0, 0.3); border-radius: 8px; margin: 14px 0; font-size: 13px; }
.pp-body .seg-list { padding-left: 0; list-style: none; margin: 10px 0; max-height: 480px; overflow: auto; }
.pp-body .seg-list li { padding: 10px 12px; margin-bottom: 8px; background: rgba(0, 0, 0, 0.3); border-radius: 8px; border-left: 3px solid #6b7280; }
.pp-body .seg-list li.has-video { border-left-color: #4ade80; }
.pp-body .seg-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.pp-body .seg-idx { color: #63b3ed; font-weight: 700; font-family: monospace; font-size: 12px; }
.pp-body .seg-title { color: #f1f5f9; font-size: 13px; flex: 1; min-width: 0; }
.pp-body .seg-prompt { margin: 6px 0 4px; color: #94a3b8; font-size: 12px; line-height: 1.5; }
.pp-body .video-grid { display: grid; grid-template-columns: 1fr; gap: 14px; margin-top: 10px; }
.pp-body .video-cell video { width: 100%; max-height: 220px; background: #000; border-radius: 6px; }
.pp-body .seg-cap { padding-top: 4px; font-size: 12px; color: #cbd5e1; }
.pp-body .player-wrap { margin-top: 8px; }
.pp-body .dl-btn { display: inline-block; margin-top: 12px; padding: 8px 16px; background: #4ade80; color: #000; border-radius: 8px; text-decoration: none; font-weight: 600; font-size: 13px; }
.pp-body .progress-bar { max-width: 200px; }

/* ============== 总设定表（setting）============== */
.pp-body .setting-block { display: flex; flex-direction: column; gap: 12px; margin: 6px 0 14px; }
.pp-body .setting-section { background: rgba(34, 211, 238, 0.05); border: 1px solid rgba(34, 211, 238, 0.2); border-radius: 10px; padding: 10px 12px; }
.pp-body .setting-section .setting-head { font-size: 12px; font-weight: 700; color: #22d3ee; margin-bottom: 8px; letter-spacing: 0.3px; }
.pp-body .char-card { background: rgba(0, 0, 0, 0.3); border-radius: 8px; padding: 8px 10px; margin-bottom: 6px; border-left: 2px solid #a78bfa; }
.pp-body .char-card .char-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 6px; }
.pp-body .char-card .char-name { font-size: 13px; font-weight: 700; color: #f1f5f9; }
.pp-body .char-card .char-meta { font-size: 11px; color: #94a3b8; font-family: ui-monospace, monospace; }
.pp-body .scn-card { background: rgba(0, 0, 0, 0.3); border-radius: 8px; padding: 8px 10px; margin-bottom: 6px; border-left: 2px solid #22d3ee; }
.pp-body .scn-card .scn-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
.pp-body .scn-card .scn-name { font-size: 13px; font-weight: 700; color: #f1f5f9; }
.pp-body .scn-card .scn-time { font-size: 10.5px; color: #94a3b8; font-family: ui-monospace, monospace; flex: 0 0 auto; }
.pp-body .scn-card .scn-desc { font-size: 11.5px; color: #cbd5e1; line-height: 1.5; margin-top: 4px; }

/* ============== 分场列表（scenes）============== */
.pp-body .scenes-block { display: flex; flex-direction: column; gap: 8px; margin: 6px 0 14px; }
.pp-body .scene-card { background: rgba(0, 0, 0, 0.35); border: 1px solid rgba(148, 163, 184, 0.15); border-radius: 8px; padding: 9px 11px; border-left: 3px solid #22d3ee; }
.pp-body .scene-card.has-shot { border-left-color: #34d399; }
.pp-body .scene-card .scene-head { display: flex; align-items: center; gap: 8px; margin-bottom: 5px; }
.pp-body .scene-card .scene-idx { color: #22d3ee; font-weight: 700; font-family: ui-monospace, monospace; font-size: 12px; }
.pp-body .scene-card .scene-title { color: #f1f5f9; font-size: 13px; font-weight: 700; }
.pp-body .scene-card .scene-summary { color: #cbd5e1; font-size: 12px; line-height: 1.5; margin: 4px 0 6px; }
.pp-body .scene-card .scene-meta { display: flex; flex-wrap: wrap; gap: 5px; }
.pp-body .scene-tag { font-size: 10.5px; color: #94a3b8; background: rgba(148, 163, 184, 0.1); border: 1px solid rgba(148, 163, 184, 0.18); padding: 2px 7px; border-radius: 999px; }
.pp-body .shot-dots-row { display: flex; flex-wrap: wrap; gap: 4px; margin: 4px 0 6px; }
.pp-body .shot-dots-row .shot-dot { min-width: 18px; height: 18px; padding: 0 5px; display: inline-flex; align-items: center; justify-content: center; background: rgba(52, 211, 153, 0.18); border: 1px solid rgba(52, 211, 153, 0.45); color: #34d399; border-radius: 4px; font-size: 10px; font-weight: 700; font-family: ui-monospace, monospace; }
.pp-body .char-list { display: flex; flex-wrap: wrap; gap: 5px; margin: 6px 0 12px; }
.pp-body .char-pill { font-size: 11.5px; color: #a78bfa; background: rgba(167, 139, 250, 0.15); border: 1px solid rgba(167, 139, 250, 0.4); padding: 3px 9px; border-radius: 999px; font-weight: 600; }

/* ============== kv-row（3 列参数）============== */
.pp-body .kv-row { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; margin: 6px 0; }
.pp-body .kv-row .kv { padding: 7px 9px; background: rgba(0, 0, 0, 0.3); border-radius: 6px; flex-direction: column; align-items: flex-start; gap: 3px; }
.pp-body .kv-row .kv span { font-size: 10.5px; }
.pp-body .kv-row .kv b { font-size: 12px; }
.pp-body .kv-row .kv b.mono { font-family: ui-monospace, monospace; font-size: 11px; }

/* ============== 提示 ============== */
.pp-body .hint { margin-top: 12px; padding: 8px 10px; background: rgba(96, 165, 250, 0.08); border: 1px solid rgba(96, 165, 250, 0.25); border-radius: 6px; font-size: 11.5px; color: #93c5fd; line-height: 1.5; }
.pp-body .hint b { color: #60a5fa; }

.slide-fade-enter-active, .slide-fade-leave-active { transition: transform 0.25s ease, opacity 0.25s ease; }
.slide-fade-enter-from, .slide-fade-leave-to { transform: translateX(20px); opacity: 0; }
</style>
