<template>
  <div
    class="wf-node"
    :class="{ selected, injected: injectList.length }"
    :style="{ '--acc': accent }"
    @mouseenter="hovered = true"
    @mouseleave="hovered = false"
    @click.capture="emit('node-click')"
    @contextmenu.stop="emit('context-menu', $event)"
  >
    <!-- 自由画布 NodeToolbar：悬停/选中时浮出的节点工具条（仅视图操作：定位 / 复制ID） -->
    <div v-if="selected || hovered" class="wf-nodebar" @click.stop @mouseenter="hovered = true" @mouseleave="hovered = false">
      <button class="wf-nb-btn" title="在画布中定位该节点" @click.stop="focusSelf">◎ 定位</button>
      <button class="wf-nb-btn" title="复制节点 ID" @click.stop="copySelfId">⧉ 复制ID</button>
    </div>
    <!-- 端口沿用自由画布 NodeCard 的右侧圆形端口（视觉元素一致；本视图不提供连线交互） -->
    <span class="wf-port" aria-hidden="true" />
    <div class="wf-head">
      <span class="wf-dot" aria-hidden="true" />
      <span class="wf-step">#{{ data.step }}</span>
      <span class="wf-type" :title="data.classType">{{ data.classType || '(unknown)' }}</span>
      <span v-if="injectList.length" class="wf-inj-badge" title="生图时会注入前台填写的参数">前台</span>
    </div>
    <div v-if="data.title" class="wf-title" :title="data.title">{{ data.title }}</div>

    <!-- 输入字段列表（类 ComfyUI） -->
    <div v-if="visibleInputs.length" class="wf-inputs">
      <div
        v-for="it in visibleInputs"
        :key="it.key"
        class="wf-row"
        :class="{ 'wf-row-bound': it.kind === 'bound', 'wf-row-link': it.kind === 'link' }"
      >
        <span class="wf-key" :title="it.key">{{ it.key }}</span>

        <!-- 连线：仅提示已连接 -->
        <span v-if="it.kind === 'link'" class="wf-val wf-val-link">⤓ #{{ it.raw[0] }}</span>

        <!-- 已绑定到前台参数 -->
        <span
          v-else-if="it.kind === 'bound'"
          class="wf-val wf-val-bound"
          :title="'已绑到前台参数：' + (paramLabel(it.param) || it.param) + '（点击切换/解绑）'"
          @click.stop="openPicker(it, $event)"
        >⟶ {{ paramLabel(it.param) || it.param }} ▾</span>

        <!-- 普通字面值 -->
        <span
          v-else
          class="wf-val"
          :class="'wf-val-' + it.type"
          :title="String(it.value)"
          @click.stop="onLiteralClick(it, $event)"
        >{{ formatValue(it) }}</span>

        <!-- 字面值 + 可绑定：右侧「🔗 绑定」按钮（仅当未绑定时显示） -->
        <button
          v-if="it.kind === 'literal' && it.bindable && pickerKey !== it.key"
          :ref="(el) => registerBindBtn(it.key, el)"
          class="wf-bind"
          :title="'把 ' + it.key + ' 绑定到前台参数（' + (it.bindableParams || []).map(paramLabel).join('/') + '）'"
          @click.stop="openPicker({key: it.key, currentParam: (it.bindableParams && it.bindableParams[0]) || it.key, bindableParams: it.bindableParams}, $event)"
        >🔗</button>

        <!-- LoadImage 节点的 image 输入带有残留文件名：提供「清除」按钮（运行时会被源图覆盖，但会让人误以为被绑死） -->
        <button
          v-if="data.classType === 'LoadImage' && it.key === 'image' && it.kind === 'literal' && it.value && String(it.value).trim()"
          class="wf-clear-img"
          title="清除导入时残留的源图文件名（运行时仍会被左侧上传的源图覆盖）"
          @click.stop="clearImage(it)"
        >🗑 清图</button>
      </div>

      <!-- 折叠/展开剩余输入 -->
      <button
        v-if="hiddenCount > 0"
        class="wf-more"
        @click="expanded = !expanded"
      >{{ expanded ? '收起' : '+' + hiddenCount + ' 个输入' }}</button>
    </div>

    <!-- 绑定选择器：Teleport 到 body，按钮下方 fixed 定位（避免被 Vue Flow 其它节点遮挡） -->
    <Teleport to="body">
      <div
        v-if="pickerKey"
        class="wf-picker"
        :style="pickerStyle"
        @click.stop
      >
        <div class="wf-picker-title">绑定「{{ pickerKey }}」到前台参数：</div>
        <button
          v-for="k in (pickerSource && pickerSource.bindableParams) || BINDABLE_PARAM_KEYS"
          :key="k"
          class="wf-picker-opt"
          :class="{ on: pickerCurrentParam === k }"
          @click="confirmBind(k)"
        >{{ paramLabel(k) }} <span class="wf-picker-key">({{ k }})</span></button>
        <div class="wf-picker-divider" />
        <button
          v-if="pickerIsBound"
          class="wf-picker-opt wf-picker-unbind"
          @click="confirmUnbind"
        >解绑（解除绑定）</button>
        <button class="wf-picker-cancel" @click="closePicker">取消</button>
      </div>
    </Teleport>

    <!-- 注入参数芯片（在前台参数徽标后展示） -->
    <div v-if="injectList.length" class="wf-inject">
      <span v-for="k in injectList" :key="'inj-' + k" class="wf-chip">{{ labelOf(k) }}</span>
    </div>

  </div>
</template>

<script setup>
import { ref, computed, onBeforeUnmount, onMounted, inject } from 'vue'
import { ElMessage } from 'element-plus'
import { INJECT_PARAM_LABELS, BINDABLE_PARAMS, BINDABLE_PARAM_KEYS } from '../composables/workflowGraph.js'

const props = defineProps({
  data: { type: Object, required: true },
  selected: { type: Boolean, default: false },
  x: { type: Number, default: 0 },
  y: { type: Number, default: 0 },
})
const emit = defineEmits(['bind-input', 'unbind-input', 'node-click', 'focus-node', 'context-menu'])

// 自由画布 NodeToolbar：节点级浮出工具条（仅视图操作，不影响生图逻辑）
const hovered = ref(false)
// 引擎命令 API 由 WorkflowCanvas 以 inject('wfEngine') 注入（自由画布 NodeCard 同款契约）
const engine = inject('wfEngine', null)
function focusSelf() {
  if (engine && typeof engine.centerOn === 'function') {
    engine.centerOn(props.x + 122, props.y + 40, 1.2)
  }
  emit('focus-node')
}
async function copySelfId() {
  const id = props.data.nodeId
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(id)
    ElMessage.success('已复制节点 ID：' + id)
  } catch { ElMessage.warning('复制失败：' + id) }
}

const injectList = computed(() => Array.isArray(props.data.inject) ? props.data.inject : [])

// 节点主色：按 class_type 稳定散列到一组克制的品牌色。
// 纯视觉分层（让同类节点色彩一致、异类可辨），不参与任何绑定/生图逻辑。
const ACCENTS = ['#3fa2ff', '#00a1d6', '#22d3ee', '#8b7cff', '#f59e0b', '#22c55e', '#f472b6']
const accent = computed(() => {
  const s = String(props.data.classType || '')
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0
  return ACCENTS[h % ACCENTS.length]
})
const allInputs = computed(() => Array.isArray(props.data.inputs) ? props.data.inputs : [])
// 把已绑定 + 可绑的字面值排在前面
const orderedInputs = computed(() => {
  const arr = [...allInputs.value]
  arr.sort((a, b) => {
    const aw = (a.kind === 'bound' || a.bindable) ? 0 : (a.kind === 'link' ? 2 : 1)
    const bw = (b.kind === 'bound' || b.bindable) ? 0 : (b.kind === 'link' ? 2 : 1)
    return aw - bw
  })
  return arr
})
const expanded = ref(false)
const MAX_VISIBLE = 8
const visibleInputs = computed(() => expanded.value ? orderedInputs.value : orderedInputs.value.slice(0, MAX_VISIBLE))
const hiddenCount = computed(() => Math.max(0, orderedInputs.value.length - MAX_VISIBLE))

// 当前打开的绑定选择器（哪个 input key，正在绑定/改绑到哪个 param）
const pickerKey = ref(null)
const pickerCurrentParam = ref(null)
const pickerIsBound = ref(false)
const pickerSource = ref(null)
// picker 的视口坐标（Teleport 后按按钮位置算）
const pickerStyle = ref({ left: '0px', top: '0px' })
// 记录每个 🔗 按钮的 DOM ref（按 input key 索引）
const bindBtnRefs = ref({})
function registerBindBtn(key, el) {
  if (el) bindBtnRefs.value[key] = el
  else delete bindBtnRefs.value[key]
}
function onLiteralClick(it, evt) {
  if (!it.bindable) return
  openPicker({ key: it.key, currentParam: (it.bindableParams && it.bindableParams[0]) || it.key, bindableParams: it.bindableParams }, evt)
}
function openPicker(it, evt) {
  // 取触发元素位置：优先用事件 currentTarget（点击瞬间即存在且稳定），
  // 其次回退到 🔗 按钮 ref（literal bindable 路径），二者皆无才落到 (8,8)。
  // 关键修复：已绑定值 span 没有登记 bindBtnRefs，旧逻辑会走 (8,8) 回退导致选择器跑到画布左上角。
  let rect = null
  const trigger = evt && (evt.currentTarget || evt.target)
  if (trigger && typeof trigger.getBoundingClientRect === 'function') {
    rect = trigger.getBoundingClientRect()
  } else {
    const btn = bindBtnRefs.value[it.key]
    if (btn) rect = btn.getBoundingClientRect()
  }
  if (rect) {
    pickerStyle.value = {
      position: 'fixed',
      left: `${Math.max(8, Math.min(window.innerWidth - 240, rect.left))}px`,
      top: `${rect.bottom + 6}px`,
      zIndex: 9999,
    }
  } else {
    pickerStyle.value = { position: 'fixed', left: '8px', top: '8px', zIndex: 9999 }
  }
  pickerKey.value = it.key
  pickerSource.value = it
  // 优先用 it.param（已绑定 item 自带），其次取该输入允许绑的第一个参数
  pickerCurrentParam.value = it.param || it.currentParam || (it.bindableParams && it.bindableParams[0]) || it.key
  pickerIsBound.value = it.kind === 'bound' || !!it.isBound
}
function closePicker() { pickerKey.value = null; pickerSource.value = null }
function confirmBind(paramKey) {
  if (!pickerKey.value) return
  if (typeof props.data.onBind === 'function') {
    props.data.onBind({ nodeId: props.data.nodeId, inputKey: pickerKey.value, paramKey })
  }
  closePicker()
}
function confirmUnbind() {
  if (!pickerKey.value) return
  if (typeof props.data.onUnbind === 'function') {
    props.data.onUnbind({ nodeId: props.data.nodeId, inputKey: pickerKey.value })
  }
  closePicker()
}
function clearImage(it) {
  if (typeof props.data.onClearImage === 'function') {
    props.data.onClearImage({ nodeId: props.data.nodeId, inputKey: it.key })
  }
}
function onDocClick(e) {
  if (!pickerKey.value) return
  // picker 已在 body，节点卡片在 .wf-node；点击不在 .wf-node 也不在 .wf-picker 内即关闭
  const t = e.target
  if (!t.closest('.wf-node') && !t.closest('.wf-picker')) closePicker()
}
function onEsc(e) {
  if (e.key !== 'Escape' || !pickerKey.value) return
  closePicker()
  // stopImmediatePropagation 阻止 element-plus el-dialog / focus-trap 的 Esc 关闭（否则整个管理弹窗一起关）
  e.stopImmediatePropagation()
  e.preventDefault()
}
// 滚动/缩放窗口时 picker 位置失真，直接关闭（避免飘在错误位置）
function onScrollOrResize() { if (pickerKey.value) closePicker() }
onMounted(() => {
  document.addEventListener('click', onDocClick)
  // keydown 用 capture：抢在 element-plus el-dialog 之前拦截 Esc，避免关掉整个管理弹窗
  document.addEventListener('keydown', onEsc, true)
  window.addEventListener('scroll', onScrollOrResize, true) // capture: 抓所有祖先滚动
  window.addEventListener('resize', onScrollOrResize)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocClick)
  document.removeEventListener('keydown', onEsc, true)
  window.removeEventListener('scroll', onScrollOrResize, true)
  window.removeEventListener('resize', onScrollOrResize)
})

function paramLabel(k) { return BINDABLE_PARAMS[k] || INJECT_PARAM_LABELS[k] || k }
function labelOf(k) { return INJECT_PARAM_LABELS[k] || k }

function formatValue(it) {
  const v = it.value
  if (v == null) return 'null'
  if (typeof v === 'boolean') return v ? '✓' : '✗'
  if (typeof v === 'number') return String(v)
  if (typeof v === 'string') {
    if (v.length > 32) return v.slice(0, 32) + '…'
    return v
  }
  return JSON.stringify(v)
}
</script>

<style scoped>
/* ------------------------------------------------------------------
   自由画布 Free-CANVAS 视觉（2026-09-25 复刻）
   规格取自官方画布实测：卡片 #262626 / 圆角 8px / 文字 #fafafa /
   次要文字 #737373~#a1a1a1 / 无重阴影；浮层玻璃 rgba(23,23,23,.75)+blur。
   纯样式层，节点功能（连线/绑定/清图/折叠）完全不变。
------------------------------------------------------------------- */
.wf-node {
  position: relative;
  width: 244px;
  background: var(--fc-node-bg, #262626);
  border: 1px solid var(--fc-line, rgba(255, 255, 255, 0.08));
  border-radius: 8px;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.28);
  color: var(--fc-txt, #fafafa);
  font-family: "PingFang SC", ui-sans-serif, system-ui, -apple-system, "Microsoft YaHei", sans-serif;
  overflow: visible; /* 让选择器能溢出节点 */
  padding-bottom: 4px;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.wf-node:hover {
  border-color: var(--fc-line-strong, rgba(255, 255, 255, 0.16));
}
.wf-node.selected {
  border-color: var(--fc-blue, #3fa2ff);
  box-shadow: 0 0 0 1.5px rgba(63, 162, 255, 0.55), 0 2px 14px rgba(0, 0, 0, 0.4);
}
/* 会被前台参数注入的节点：青色高亮边框 + 辉光（语义色保留） */
.wf-node.injected {
  border-color: var(--fc-cyan, #22d3ee);
  box-shadow: 0 0 0 1.5px rgba(34, 211, 238, 0.5), 0 0 18px rgba(34, 211, 238, 0.28),
    0 2px 12px rgba(0, 0, 0, 0.4);
}
.wf-head {
  display: flex; align-items: center; gap: 7px;
  padding: 8px 10px;
  background: var(--fc-node-head, #1f1f1f);
  border-bottom: 1px solid var(--fc-line, rgba(255, 255, 255, 0.07));
  border-radius: 8px 8px 0 0;
}
.wf-dot {
  flex: none;
  width: 7px; height: 7px; border-radius: 50%;
  background: var(--acc, var(--fc-blue, #3fa2ff));
  box-shadow: 0 0 7px var(--acc, var(--fc-blue, #3fa2ff));
}
.wf-step {
  flex: none;
  min-width: 26px; text-align: center;
  font-family: ui-monospace, 'JetBrains Mono', monospace;
  font-size: 10.5px; font-weight: 800; color: #061018;
  background: var(--fc-blue, #3fa2ff);
  border-radius: 5px; padding: 1px 5px;
}
.wf-type {
  font-size: 12.5px; font-weight: 600; color: var(--fc-txt, #fafafa);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  flex: 1; min-width: 0;
}
.wf-inj-badge {
  flex: none;
  font-size: 9.5px;
  font-weight: 700;
  color: #04222a;
  background: var(--fc-cyan, #22d3ee);
  border-radius: 999px;
  padding: 1px 7px;
  white-space: nowrap;
}
.wf-title {
  padding: 6px 10px 0;
  font-size: 11px; color: var(--fc-dim, #a1a1a1);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

/* 输入字段列表 */
.wf-inputs { padding: 6px 8px 4px; display: flex; flex-direction: column; gap: 2px; }
.wf-row {
  display: flex; align-items: center; gap: 6px;
  min-height: 22px;
  padding: 2px 5px; border-radius: 5px;
  font-size: 11px;
}
.wf-row:hover { background: var(--fc-panel, rgba(255, 255, 255, 0.05)); }
.wf-row-bound { background: rgba(34, 211, 238, 0.09); border: 1px solid rgba(34, 211, 238, 0.24); }
.wf-row-link { opacity: 0.6; }
.wf-key {
  flex: none;
  font-family: ui-monospace, 'JetBrains Mono', monospace;
  font-size: 10.5px; color: var(--fc-dim, #8a8a8a);
  min-width: 76px; max-width: 90px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.wf-val {
  flex: 1; min-width: 0;
  font-family: ui-monospace, 'JetBrains Mono', monospace;
  font-size: 10.5px; color: var(--fc-txt, #fafafa);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  text-align: right;
}
.wf-val-link { color: var(--fc-dimmer, #737373); font-style: italic; }
.wf-val-bool { color: #f5c451; }
.wf-val-int, .wf-val-float { color: var(--fc-blue, #9ec5ff); }
.wf-val-string { color: var(--fc-txt, #e5e5e5); }
.wf-val-long { color: var(--fc-dim, #a1a1a1); }
.wf-val-bound {
  flex: 1; min-width: 0;
  text-align: right;
  color: #04222a; font-weight: 700;
  background: var(--fc-cyan, #22d3ee);
  border-radius: 5px;
  padding: 1px 8px;
  cursor: pointer;
}
.wf-val-bound:hover { filter: brightness(1.08); }
.wf-bind {
  flex: none;
  font-size: 11px;
  background: rgba(63, 162, 255, 0.14);
  border: 1px solid rgba(63, 162, 255, 0.42);
  border-radius: 5px;
  padding: 0 6px;
  cursor: pointer;
  line-height: 18px;
}
.wf-bind:hover { background: rgba(63, 162, 255, 0.28); }
.wf-clear-img {
  flex: none;
  font-size: 10.5px;
  background: rgba(248, 113, 113, 0.12);
  border: 1px solid rgba(248, 113, 113, 0.38);
  border-radius: 5px;
  color: #fca5a5;
  padding: 0 6px;
  cursor: pointer;
  line-height: 18px;
}
.wf-clear-img:hover { background: rgba(248, 113, 113, 0.24); }
.wf-more {
  margin-top: 4px;
  font-size: 10.5px;
  color: var(--fc-dim, #a1a1a1);
  background: transparent;
  border: 1px dashed var(--fc-line-strong, rgba(255, 255, 255, 0.16));
  border-radius: 5px;
  padding: 3px 8px;
  cursor: pointer;
  text-align: center;
}
.wf-more:hover { background: var(--fc-panel, rgba(255, 255, 255, 0.05)); }

/* 绑定选择器（popover，Teleport 到 body，position/坐标由 inline style 控制） */
.wf-picker {
  min-width: 220px;
  max-width: 280px;
  max-height: 70vh;
  overflow-y: auto;
  background: var(--fc-surface, rgba(23, 23, 23, 0.92));
  border: 1px solid var(--fc-border-strong, #404040);
  border-radius: 10px;
  padding: 8px;
  box-shadow: 0 24px 80px rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(20px) saturate(1.5);
  display: flex; flex-direction: column; gap: 4px;
  font-family: "PingFang SC", ui-sans-serif, system-ui, sans-serif;
  color: var(--fc-txt, #fafafa);
}
.wf-picker-title {
  font-size: 10.5px; color: var(--fc-cyan, #cffafe); font-weight: 600;
  padding: 2px 4px 4px;
}
.wf-picker-opt {
  font-size: 11px;
  text-align: left;
  background: rgba(63, 162, 255, 0.1);
  border: 1px solid rgba(63, 162, 255, 0.3);
  border-radius: 6px;
  color: var(--fc-txt, #cfe6ff);
  padding: 4px 8px;
  cursor: pointer;
}
.wf-picker-opt:hover { background: rgba(63, 162, 255, 0.22); }
.wf-picker-opt.on {
  background: var(--fc-blue, #3fa2ff);
  color: #061018; font-weight: 700;
}
.wf-picker-key { color: var(--fc-dimmer, #737373); font-family: ui-monospace, monospace; font-size: 10px; }
.wf-picker-divider { height: 1px; background: var(--fc-line, rgba(255, 255, 255, 0.1)); margin: 2px 0; }
.wf-picker-unbind { color: #fca5a5; border-color: rgba(248, 113, 113, 0.4); background: rgba(248, 113, 113, 0.06); }
.wf-picker-cancel { font-size: 10.5px; color: var(--fc-dim, #a1a1a1); background: transparent; border: none; cursor: pointer; padding: 3px 4px; }

.wf-inject {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 4px 10px 8px;
}
.wf-chip {
  font-size: 10px;
  font-weight: 600;
  color: var(--fc-cyan, #cffafe);
  background: rgba(34, 211, 238, 0.12);
  border: 1px solid rgba(34, 211, 238, 0.36);
  border-radius: 999px;
  padding: 1px 7px;
  white-space: nowrap;
}
.wf-handle {
  width: 9px; height: 9px;
  background: var(--fc-blue, #3fa2ff);
  border: 2px solid var(--fc-bg, #0a0a0a);
  box-shadow: 0 0 6px rgba(63, 162, 255, 0.7);
}

/* 自由画布 NodeToolbar：节点工具条（悬停/选中浮出） */
.wf-nodebar {
  position: absolute;
  top: -32px; left: 50%; transform: translateX(-50%);
  display: flex; gap: 4px; z-index: 20;
  padding: 3px;
  background: var(--fc-surface, rgba(23, 23, 23, 0.92));
  border: 1px solid var(--fc-border-strong, #404040);
  border-radius: 999px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
}
/* 工具按钮：对齐自由画布 NodeCard 活采值 h26 / br16 / fs12 / fw500 */
.wf-nb-btn {
  height: 26px;
  display: inline-flex; align-items: center;
  font-size: 12px; font-weight: 500; line-height: 1; color: var(--fc-txt, #eaf2ff);
  background: rgba(63, 162, 255, 0.14);
  border: 1px solid rgba(63, 162, 255, 0.34);
  border-radius: 16px; padding: 0 10px; cursor: pointer; white-space: nowrap;
  transition: background .15s ease;
}
.wf-nb-btn:hover { background: rgba(63, 162, 255, 0.3); }
</style>
