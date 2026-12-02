<template>
  <el-dialog
    :model-value="visible"
    @update:model-value="(v) => emit('update:visible', v)"
    :title="scene === 'i2i' ? '模板管理（图生图）' : '模板管理（文生图）'"
    width="92vw"
    top="3vh"
    align-center
    append-to-body
    destroy-on-close
    class="tm-dialog"
  >
    <div class="tm">
      <!-- 左侧：模板列表（占 1/5，可滚动） -->
      <aside class="tm-left">
        <div class="tm-left-head">
          <span class="tm-left-title">模板列表</span>
          <button class="tm-import" @click="emit('import')">+ 导入</button>
        </div>
        <div v-if="!templates.length" class="tm-empty">
          暂无模板，点击右上「导入」从 ComfyUI 导出工作流导入。
        </div>
        <ul v-else class="tm-list">
          <li
            v-for="t in templates"
            :key="t.id"
            class="tm-item"
            :class="{ active: t.id === selectedId }"
            @click="selectTemplate(t)"
          >
            <div class="tm-item-top">
              <div class="tm-item-name">
                {{ t.name }}
                <el-tag size="small" :type="t.scene === 'i2i' ? 'warning' : 'success'">
                  {{ t.scene === 'i2i' ? '图生图' : '文生图' }}
                </el-tag>
              </div>
              <button class="tm-del" @click.stop="emit('delete', t)">删除</button>
            </div>
            <div class="tm-item-sub">
              <span v-if="t.category" class="tm-cat">{{ t.category }}</span>
              <span v-if="t.checkpoint" class="tm-ckpt">{{ t.checkpoint }}</span>
              <span class="tm-nc">{{ (t.node_summary || []).length }} 节点</span>
            </div>
          </li>
        </ul>
      </aside>

      <!-- 右侧：模板内容（占 4/5） -->
      <section class="tm-right">
        <template v-if="detail">
          <div class="tm-right-head">
            <div class="tm-meta">
              <span class="tm-name">{{ detail.name }}</span>
              <el-tag size="small" :type="detail.scene === 'i2i' ? 'warning' : 'success'">
                {{ detail.scene === 'i2i' ? '图生图' : '文生图' }}
              </el-tag>
              <span v-if="detail.category" class="tm-cat">{{ detail.category }}</span>
              <span v-if="detail.checkpoint" class="tm-ckpt">底模：{{ detail.checkpoint }}</span>
              <span class="tm-nc">{{ (detail.node_summary || []).length }} 节点</span>
              <span v-if="boundTotal" class="tm-bound-pill" :title="'当前已绑定到前台参数的标准参数共 ' + boundTotal + ' 处'">
                🔗 {{ boundTotal }} 处绑定
              </span>
              <span v-if="isDirty" class="tm-dirty" title="有未保存的修改">● 未保存</span>
            </div>
            <div class="tm-right-tools">
              <button
                v-if="isDirty"
                class="tm-save"
                :disabled="saving"
                @click="saveTemplate"
              >{{ saving ? '保存中…' : '💾 保存' }}</button>
              <div class="tm-switch">
                <button :class="{ on: viewMode === 'graph' }" @click="viewMode = 'graph'">流程图</button>
                <button :class="{ on: viewMode === 'json' }" @click="viewMode = 'json'">原生 JSON</button>
              </div>
            </div>
          </div>

          <div class="tm-body">
            <div v-if="loadingDetail" class="tm-loading">加载中…</div>
            <template v-else>
              <div v-show="viewMode === 'graph'" class="wf-wrap">
                <!-- 自由画布同构引擎画布（自研 CanvasEngine + 自由画布控件/像素值） -->
                <WorkflowCanvas
                  ref="canvasRef"
                  v-if="graphOk"
                  :nodes="graph.nodes"
                  :edges="graph.edges"
                  :selected="selectedNodeId"
                  @node-click="onNodeClickById"
                  @pane-click="onPaneClick"
                  @context-menu="(e, nid) => onCtxEvent(e, nid)"
                />

                <!-- ============== 真实画布控件：右键菜单（画布 / 节点） ============== -->
                  <transition name="tm-ctx-fade">
                    <div
                      v-if="ctxMenu.visible"
                      class="tm-ctx"
                      :style="{ left: ctxMenu.x + 'px', top: ctxMenu.y + 'px' }"
                      @click.stop
                    >
                      <template v-if="ctxMenu.type === 'node'">
                        <div class="tm-ctx-head"><span class="tm-ctx-id">#{{ ctxMenu.targetId }}</span></div>
                        <div class="tm-ctx-item" @click="ctxViewDetail"><span>查看详情</span></div>
                        <div class="tm-ctx-item" @click="focusNodeFromCtx"><span>定位节点</span></div>
                        <div class="tm-ctx-item" @click="ctxCopyId"><span>复制节点 ID</span></div>
                      </template>
                      <template v-else>
                        <div class="tm-ctx-head"><span class="tm-ctx-id">画布</span></div>
                        <div class="tm-ctx-item" @click="ctxFitView"><span>适配视图</span></div>
                        <div class="tm-ctx-item" @click="ctxResetZoom"><span>重置缩放</span></div>
                      </template>
                    </div>
                  </transition>

                <!-- ============== 真实画布控件：右侧属性面板（选中节点详情） ============== -->
                  <transition name="tm-panel-slide">
                    <div v-if="selectedNodeData" class="tm-panel">
                      <div class="tm-panel-head">
                        <span class="tm-panel-step">#{{ selectedNodeData.step }}</span>
                        <div class="tm-panel-titles">
                          <div class="tm-panel-type">{{ selectedNodeData.classType || '节点' }}</div>
                          <div class="tm-panel-sub">{{ selectedNodeData.title || ('#' + selectedNodeId) }}</div>
                        </div>
                        <button class="tm-panel-close" @click="selectedNodeId = null" title="关闭">×</button>
                      </div>
                      <div class="tm-panel-body">
                        <div v-if="selectedNodeData.inject && selectedNodeData.inject.length" class="tm-panel-inj">
                          <span class="tm-panel-inj-label">前台参数注入：</span>
                          <span v-for="k in selectedNodeData.inject" :key="k" class="tm-chip">{{ INJECT_PARAM_LABELS[k] || k }}</span>
                        </div>
                        <div v-if="selectedNodeData.inputs && selectedNodeData.inputs.length" class="tm-panel-rows">
                          <div v-for="it in selectedNodeData.inputs" :key="it.key" class="tm-panel-kv" :class="'tm-kv-' + it.kind">
                            <span class="tm-k" :title="it.key">{{ it.key }}</span>
                            <span class="tm-v" :title="String(it.value)">{{ formatInputVal(it) }}</span>
                          </div>
                        </div>
                        <div v-else class="tm-panel-empty">该节点无输入</div>
                      </div>
                    </div>
                  </transition>

                <div v-if="graphError" class="wf-err">
                  ⚠ {{ graphError }}<br />可切换到「原生 JSON」查看原始工作流。
                </div>
                <div v-else class="wf-legend">
                  <div class="wf-legend-title">
                    <span class="wf-legend-dot"></span>青色边框 = 生图时会被注入「前台填写的参数」
                  </div>
                  <div class="wf-legend-keys">
                    <span class="wf-chip">提示词</span>
                    <span class="wf-chip">负向词</span>
                    <span class="wf-chip">步数</span>
                    <span class="wf-chip">CFG</span>
                    <span class="wf-chip">宽</span>
                    <span class="wf-chip">高</span>
                    <span class="wf-chip">批次</span>
                    <span v-if="scene === 'i2i'" class="wf-chip">源图</span>
                  </div>
                  <div class="wf-legend-note">
                    字面值右侧的「🔗」按钮可把该输入绑到前台参数；已绑的输入显示为「⟶ 步数」青色徽标，点击可切换/解绑。改完别忘了点右上「💾 保存」。
                  </div>
                </div>
              </div>
              <div v-show="viewMode === 'json'" class="json-wrap">
                <button class="tm-copy" @click="copyJson">复制</button>
                <pre class="tm-json">{{ prettyJson }}</pre>
              </div>
            </template>
          </div>
        </template>

        <div v-else class="tm-pick">
          <div class="tm-pick-ico">🗂️</div>
          <div>从左侧选择一个模板查看内容</div>
          <div class="tm-pick-sub">支持「流程图」（按真实生图执行顺序）与「原生 JSON」两种视图</div>
        </div>
      </section>
    </div>

    <template #footer>
      <button class="dlg-cancel" @click="emit('update:visible', false)">关闭</button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'

import { t2iTemplateDetail, t2iTemplatesUpdate } from '../../../api.js'
import { buildGraph, defaultForParam, INJECT_PARAM_LABELS } from '../composables/workflowGraph.js'
import WorkflowCanvas from '../flowCanvas/WorkflowCanvas.vue'
import { setTemplateDirty, markTemplateClean } from '../composables/templateDirtyStore.js'

const props = defineProps({
  visible: { type: Boolean, default: false },
  scene: { type: String, default: 't2i' }, // 't2i' | 'i2i'
  templates: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:visible', 'delete', 'import', 'updated'])

const selectedId = ref(null)
const detail = ref(null)
const loadingDetail = ref(false)
const viewMode = ref('graph') // 'graph' | 'json'
const saving = ref(false)

// 备份「绑定前的原始字面值」，用于解绑时恢复。
// 结构：{ [nodeId]: { [inputKey]: originalRawValue } }
const origValues = ref({})
// 持久化已保存的 workflow 字符串快照，用于判 dirty
const savedSnapshot = ref('')

const graphHandlers = computed(() => ({
  onBind: ({ nodeId, inputKey, paramKey }) => doBind(nodeId, inputKey, paramKey),
  onUnbind: ({ nodeId, inputKey }) => doUnbind(nodeId, inputKey),
  onClearImage: ({ nodeId, inputKey }) => doClearImage(nodeId, inputKey),
}))
const graph = computed(() => detail.value
  ? buildGraph(detail.value.workflow, props.scene, graphHandlers.value)
  : { nodes: [], edges: [] })
const graphOk = computed(() => !!graph.value && Array.isArray(graph.value.nodes) && graph.value.nodes.length > 0)
const graphError = computed(() => (graph.value && graph.value.error) || null)

// ============================================================================
// 画布交互（自由画布同构引擎：WorkflowCanvas / CanvasEngine）
// 仅做「视图操作 + 选中态维护」，绝不改动 workflow JSON 或生图逻辑。
// 生图链路（workflowGraph.buildGraph / doBind / doUnbind / dirty / save）零改动。
// ============================================================================
// 选中节点：点击节点 → 打开右侧属性面板，并可作为「定位」目标
const selectedNodeId = ref(null)
const selectedNode = computed(() => {
  if (!selectedNodeId.value || !graph.value || !Array.isArray(graph.value.nodes)) return null
  return graph.value.nodes.find((n) => n.id === selectedNodeId.value) || null
})
const selectedNodeData = computed(() => (selectedNode.value ? selectedNode.value.data : null))

function onNodeClickById(id) {
  if (id) selectedNodeId.value = id
}
function onPaneClick() {
  // 点画布空白处：取消节点高亮并关闭右侧属性面板（F11），同时关右键菜单
  selectedNodeId.value = null
  closeCtxMenu()
}
// 画布右键：WorkflowCanvas 转发原生事件 + 目标节点（纯视图菜单）
function onCtxEvent(e, nodeId) {
  if (nodeId) openCtxMenu(e, 'node', { id: nodeId })
  else openCtxMenu(e, 'pane', null)
}

// 右键菜单（画布 / 节点）—— 仅视图操作，不增删改节点
const canvasRef = ref(null)
const ctxMenu = ref({ visible: false, x: 0, y: 0, type: 'pane', targetId: null })
function openCtxMenu(e, type, node) {
  const ev = e && e.event ? e.event : e
  ctxMenu.value = {
    visible: true,
    x: ev ? ev.clientX : 0,
    y: ev ? ev.clientY : 0,
    type,
    targetId: node && node.id ? node.id : null,
  }
}
function closeCtxMenu() { ctxMenu.value = { ...ctxMenu.value, visible: false } }
function ctxFitView() { canvasRef.value?.fitAll(); closeCtxMenu() }
function ctxResetZoom() { canvasRef.value?.resetZoom(); closeCtxMenu() }
function ctxViewDetail() {
  if (ctxMenu.value.targetId) selectedNodeId.value = ctxMenu.value.targetId
  closeCtxMenu()
}
async function copyNodeId(id) {
  const text = id || ctxMenu.value.targetId || ''
  if (!text) return
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(text)
    ElMessage.success('已复制节点 ID：' + text)
  } catch { ElMessage.warning('复制失败：' + text) }
  closeCtxMenu()
}
function ctxCopyId() { copyNodeId(ctxMenu.value.targetId) }
function onDocCtxClose(e) {
  if (!ctxMenu.value.visible) return
  if (e.target.closest && e.target.closest('.tm-ctx')) return
  closeCtxMenu()
}
onMounted(() => document.addEventListener('click', onDocCtxClose))
onBeforeUnmount(() => document.removeEventListener('click', onDocCtxClose))

// 属性面板里完整输入项的展示
function formatInputVal(it) {
  if (it.kind === 'link') return String(it.value || '')
  const v = it.value
  if (v == null) return 'null'
  if (typeof v === 'boolean') return v ? 'true' : 'false'
  if (typeof v === 'string') return v.length > 60 ? v.slice(0, 60) + '…' : v
  return String(v)
}

// 总绑定数（所有节点 .bound 数组长度求和）
const boundTotal = computed(() => {
  if (!graph.value || !Array.isArray(graph.value.nodes)) return 0
  return graph.value.nodes.reduce((s, n) => s + ((n.data && n.data.bound) ? n.data.bound.length : 0), 0)
})
const isDirty = computed(() => {
  if (!detail.value) return false
  return (detail.value.workflow || '') !== savedSnapshot.value
})

// 把 dirty 状态同步到模块 store（useT2i.generate 在提交生图前会读它，
// dirty=true 时阻断生成，弹「请先保存模板」确认框，避免用户的「绑定到前台表单」
// 改动只存在前端内存里就被提交、后端仍按 DB 字面量执行导致参数不生效）。
// 2026-09-02 任务 acc31b39 真实复现：绑定 {{width}} 后没保存就提交 → 后端读 1280。
// 注意：弹窗关闭时「不清」dirty——否则用户绑了没保存就关弹窗、再点生成，
// store 已清 → 不阻断 → 后端按 DB 字面量出图，参数照样不生效，修复形同虚设。
// dirty 只在「保存成功」或「切换到其它模板」时通过 isDirty 重新归位。
watch(isDirty, (v) => {
  if (v) setTemplateDirty(selectedId.value, detail.value?.name)
  else markTemplateClean()
})

const prettyJson = computed(() => {
  if (!detail.value || detail.value.workflow == null) return ''
  try {
    return JSON.stringify(JSON.parse(detail.value.workflow), null, 2)
  } catch (e) {
    return typeof detail.value.workflow === 'string' ? detail.value.workflow : JSON.stringify(detail.value.workflow, null, 2)
  }
})

// 工作流数据变化时选中态失效（画布自行做自适应视图 fitView，无需外部推节点）
watch(graph, () => { selectedNodeId.value = null })

// 把模板详情写入 detail.value，并把 workflow 统一规整成「字符串」形式。
// 关键：t2iTemplateDetail 接口返回的 tpl.workflow 是对象（axios 已 JSON 解析），
// 而 modifyWorkflowInput / readInputRaw / isDirty 都假设 detail.value.workflow 是
// 字符串（调 JSON.parse）。若直接 detail.value = tpl（workflow=对象），
// JSON.parse(对象) 会抛错被 catch 吞掉 → 绑定/解绑静默失败（2026-09-02 任务
// acc31b39 真实复现：用户点 🔗 绑 width 报「该输入已不存在」，模板参数永远不生效）。
function setDetail(tpl) {
  const wfStr = typeof tpl.workflow === 'string' ? tpl.workflow : JSON.stringify(tpl.workflow || {})
  detail.value = { ...tpl, workflow: wfStr }
  savedSnapshot.value = wfStr
}

async function selectTemplate(t) {
  selectedId.value = t.id
  loadingDetail.value = true
  try {
    const r = await t2iTemplateDetail(t.id)
    const tpl = (r && r.template) || null
    if (!tpl) {
      ElMessage.error('模板不存在或已删除')
      return
    }
    setDetail(tpl)
    origValues.value = {} // 切模板时清空备份
  } catch (e) {
    ElMessage.error('加载模板详情失败：' + (e.message || e))
  } finally {
    loadingDetail.value = false
  }
}

function modifyWorkflowInput(nodeId, inputKey, mutator) {
  if (!detail.value) return
  const wfStr = detail.value.workflow
  if (!wfStr) return
  let wf
  try { wf = JSON.parse(wfStr) } catch { return }
  const node = wf && wf[nodeId]
  if (!node || !node.inputs || !(inputKey in node.inputs)) return
  mutator(node.inputs, inputKey)
  // 重写：浅替换整体 inputs（Vue 对 string 重赋值要 .value 触发 reactivity）
  detail.value = { ...detail.value, workflow: JSON.stringify(wf) }
}

function doBind(nodeId, inputKey, paramKey) {
  // 备份原值：记录「绑定前的真实字面量」，用于解绑时恢复。
  // 若当前值已是 {{...}} 占位符（导入时就有绑定），没有字面量可备份，
  // 则用该参数的默认值作为备份，保证后续「解绑」一定能回到一个具体数值。
  const cur = readInputRaw(nodeId, inputKey)
  if (cur === undefined) {
    ElMessage.warning('该输入已不存在（可能已断开连线），无法绑定')
    return
  }
  if (!origValues.value[nodeId]) origValues.value[nodeId] = {}
  const isPlaceholder = typeof cur === 'string' && /\{\{\w+\}\}/.test(cur)
  if (!(inputKey in origValues.value[nodeId])) {
    origValues.value[nodeId][inputKey] = isPlaceholder ? defaultForParam(paramKey) : cur
  }
  const placeholder = '{{' + paramKey + '}}'
  modifyWorkflowInput(nodeId, inputKey, (ins, k) => { ins[k] = placeholder })
}

function doUnbind(nodeId, inputKey) {
  const nodeBackups = origValues.value[nodeId] || {}
  const orig = nodeBackups[inputKey]
  if (orig !== undefined) {
    // 有原值备份（字面量或导入占位符时的默认值）→ 直接恢复
    modifyWorkflowInput(nodeId, inputKey, (ins, k) => { ins[k] = orig })
    delete nodeBackups[inputKey]
    return
  }
  // 没有原值备份（导入时已是占位符、本会话从未绑定过）→ 用参数默认值兜底，
  // 直接解绑成具体数值，不再弹「无法解绑」错误（2026-09-13 优化）。
  const cur = readInputRaw(nodeId, inputKey)
  const m = typeof cur === 'string' && cur.match(/\{\{(\w+)\}\}/)
  const paramKey = m && m[1]
  const fallback = defaultForParam(paramKey || inputKey)
  modifyWorkflowInput(nodeId, inputKey, (ins, k) => { ins[k] = fallback })
}

function readInputRaw(nodeId, inputKey) {
  if (!detail.value) return undefined
  try {
    const wf = JSON.parse(detail.value.workflow || '{}')
    const node = wf[nodeId]
    if (!node || !node.inputs) return undefined
    return node.inputs[inputKey]
  } catch { return undefined }
}

// 清除图像输入节点的「残留文件名」（LoadImage.image）。
// 这些文件名是导入时从 ComfyUI 带出来的历史图片，运行时会被源图覆盖，
// 但会让人误以为「被绑死」，故提供手动清除（导入时也会询问）。
function doClearImage(nodeId, inputKey) {
  const cur = readInputRaw(nodeId, inputKey)
  if (cur === undefined) {
    ElMessage.warning('该输入已不存在，无法清除')
    return
  }
  if (typeof cur === 'string' && cur.trim() === '') {
    ElMessage.info('该图像输入已是空的，无需清除')
    return
  }
  modifyWorkflowInput(nodeId, inputKey, (ins, k) => { ins[k] = '' })
  ElMessage.success('已清除残留图片（别忘了点「💾 保存」）')
}

async function saveTemplate() {
  if (!detail.value || saving.value) return
  saving.value = true
  try {
    const payload = { ...detail.value, id: detail.value.id }
    const r = await t2iTemplatesUpdate(payload)
    const tpl = (r && r.template) || null
    if (tpl) {
      setDetail(tpl)
      ElMessage.success('保存成功（' + (tpl.name || '模板') + '）')
      emit('updated', tpl)
    } else {
      // 兼容无 template 回包：用当前（已 stringify 的）workflow 快照
      savedSnapshot.value = detail.value.workflow || ''
      ElMessage.success('保存成功')
      emit('updated', detail.value)
    }
  } catch (e) {
    ElMessage.error('保存失败：' + (e.message || e))
  } finally {
    saving.value = false
  }
}

function copyJson() {
  const text = prettyJson.value
  if (!text) return
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(
      () => ElMessage.success('已复制工作流 JSON'),
      () => ElMessage.warning('复制失败，请手动选择')
    )
  } else {
    ElMessage.warning('当前环境不支持复制')
  }
}
</script>

<style scoped>
:deep(.el-dialog__body) { padding: 0; }
:deep(.el-dialog__header) { padding: 16px 20px 0; }
:deep(.el-dialog__title) { color: var(--fc-txt); font-weight: 700; font-size: 16px; letter-spacing: .3px; }

/* 注：弹窗表面 (.el-dialog 根) 经 append-to-body 后超出本组件 scoped 作用域，
   其根元素不携带本组件 scope id；表面样式改由文件末尾的非 scoped <style> 以
   唯一 .tm-dialog 类约束，不影响其它弹窗。 */

.tm {
  height: 80vh;
  display: flex;
  background: var(--fc-surface);
  color: var(--fc-txt);
}

/* 左：列表 */
.tm-left {
  width: 20%;
  min-width: 220px;
  border-right: 1px solid var(--fc-line);
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--fc-panel);
}
.tm-left-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 11px 12px;
  border-bottom: 1px solid var(--fc-line);
}
.tm-left-title { font-weight: 700; font-size: 13px; color: var(--fc-txt); }
.tm-import {
  font-size: 12px; color: var(--fc-blue);
  background: rgba(63, 162, 255, 0.16);
  border: 1px solid rgba(63, 162, 255, 0.45);
  border-radius: 999px; padding: 3px 12px; cursor: pointer;
  transition: background .15s ease;
}
.tm-import:hover { background: rgba(63, 162, 255, 0.28); }
.tm-empty { color: var(--fc-dim); font-size: 12.5px; padding: 28px 16px; line-height: 1.7; text-align: center; }
.tm-list { list-style: none; margin: 0; padding: 0; overflow-y: auto; flex: 1; min-height: 0; }
.tm-item { padding: 10px 12px; border-bottom: 1px solid var(--fc-line); cursor: pointer; transition: background .12s ease; }
.tm-item:hover { background: var(--fc-panel); }
.tm-item.active {
  background: rgba(63, 162, 255, 0.12);
  box-shadow: inset 3px 0 0 var(--fc-blue);
}
.tm-item-top { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
.tm-item-name { font-weight: 600; font-size: 13.5px; color: var(--fc-txt); display: flex; align-items: center; gap: 6px; }
.tm-item-name .el-tag { transform: translateY(-1px); }
.tm-del {
  flex: none; font-size: 11px; color: #ff7a7a;
  background: transparent; border: 1px solid rgba(255, 122, 122, 0.4);
  border-radius: 6px; padding: 2px 8px; cursor: pointer;
  transition: background .15s ease;
}
.tm-del:hover { background: rgba(255, 122, 122, 0.15); }
.tm-item-sub { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 5px; font-size: 11.5px; color: var(--fc-dim); }
.tm-cat { font-weight: 500; }
.tm-ckpt { font-family: monospace; }
.tm-nc { color: var(--fc-dim); }

/* 右：内容 */
.tm-right { flex: 1; display: flex; flex-direction: column; min-width: 0; }
.tm-right-head {
  display: flex; justify-content: space-between; align-items: center;
  padding: 10px 14px; border-bottom: 1px solid var(--fc-line); gap: 10px;
  background: var(--fc-panel);
}
.tm-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.tm-name { font-weight: 700; font-size: 15px; color: var(--fc-txt); }
.tm-bound-pill {
  font-size: 10.5px; font-weight: 600;
  color: #04141f;
  background: linear-gradient(135deg, #22d3ee 0%, #38bdf8 100%);
  border-radius: 999px; padding: 1px 9px;
}
.tm-dirty {
  font-size: 11px; font-weight: 700;
  color: #fb923c;
  letter-spacing: 0.5px;
}
.tm-right-tools { display: flex; align-items: center; gap: 8px; flex: none; }
.tm-save {
  font-size: 12.5px; color: #04141f; font-weight: 700;
  background: linear-gradient(135deg, #3fa2ff 0%, #38bdf8 100%);
  border: 1px solid rgba(63, 162, 255, 0.55);
  border-radius: 999px; padding: 6px 16px; cursor: pointer;
  transition: filter .15s ease;
}
.tm-save:hover { filter: brightness(1.08); }
.tm-save:disabled { opacity: 0.55; cursor: not-allowed; }
.tm-switch { display: flex; border: 1px solid var(--fc-line); border-radius: 999px; overflow: hidden; flex: none; }
.tm-switch button {
  padding: 6px 16px; background: transparent; border: none;
  color: var(--fc-dim); cursor: pointer; font-size: 13px;
  transition: background .15s ease, color .15s ease;
}
.tm-switch button.on { background: rgba(63, 162, 255, 0.22); color: var(--fc-txt); font-weight: 600; }

.tm-body { flex: 1; min-height: 0; position: relative; display: flex; }
.wf-wrap { flex: 1; min-height: 0; position: relative; }

/* Vue Flow 控件 / 缩略图：自由画布玻璃胶囊 */
:deep(.vue-flow__controls) {
  border-radius: 999px;
  overflow: hidden;
  background: var(--fc-surface);
  backdrop-filter: blur(20px) saturate(1.5);
  -webkit-backdrop-filter: blur(20px) saturate(1.5);
  border: 1px solid var(--fc-line-strong);
  box-shadow: 0 4px 18px rgba(0, 0, 0, 0.5);
}
:deep(.vue-flow__controls-button) {
  background: transparent;
  border-bottom: 1px solid var(--fc-line);
  fill: var(--fc-txt);
  color: var(--fc-txt);
}
:deep(.vue-flow__controls-button:hover) { background: var(--fc-panel); }
:deep(.vue-flow__controls-button svg) { fill: var(--fc-txt); }
:deep(.vue-flow__minimap) {
  border-radius: 12px;
  overflow: hidden;
  background: var(--fc-surface);
  backdrop-filter: blur(20px) saturate(1.5);
  -webkit-backdrop-filter: blur(20px) saturate(1.5);
  border: 1px solid var(--fc-line-strong);
  box-shadow: 0 4px 18px rgba(0, 0, 0, 0.5);
}

/* 边的插槽名标签：与深色画布协调的暗色小标签 */
:deep(.vue-flow__edge-textbg) {
  fill: var(--fc-bg);
  stroke: rgba(63, 162, 255, 0.45);
  stroke-width: 1;
  rx: 4;
  ry: 4;
}
:deep(.vue-flow__edge-text) {
  fill: var(--fc-blue);
  font-family: ui-monospace, 'JetBrains Mono', monospace;
  font-size: 10px;
  font-weight: 600;
  pointer-events: none;
  user-select: none;
}
.wf-err {
  position: absolute; inset: 0; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 6px; text-align: center;
  color: var(--fc-warn); font-size: 13px; padding: 20px; pointer-events: none;
}
/* 流程图图例：青色=前台参数注入节点 */
.wf-legend {
  position: absolute; left: 12px; bottom: 12px; z-index: 5;
  max-width: 340px;
  background: var(--fc-surface);
  border: 1px solid rgba(34, 211, 238, 0.4);
  border-radius: 14px;
  padding: 9px 11px;
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  pointer-events: none;
}
.wf-legend-title {
  display: flex; align-items: center; gap: 7px;
  font-size: 11.5px; font-weight: 700; color: var(--fc-cyan);
}
.wf-legend-dot {
  width: 13px; height: 13px; border-radius: 4px; flex: none;
  background: transparent;
  border: 2px solid var(--fc-cyan);
  box-shadow: 0 0 8px rgba(34, 211, 238, 0.6);
}
.wf-legend-keys {
  display: flex; flex-wrap: wrap; gap: 4px; margin-top: 7px;
}
.wf-legend-keys .wf-chip {
  font-size: 9.5px; font-weight: 600; color: var(--fc-cyan);
  background: rgba(34, 211, 238, 0.14);
  border: 1px solid rgba(34, 211, 238, 0.4);
  border-radius: 6px; padding: 1px 6px;
}
.wf-legend-note {
  margin-top: 7px; font-size: 10px; line-height: 1.5; color: var(--fc-dim);
}
.json-wrap { flex: 1; min-height: 0; position: relative; display: flex; }
.tm-json {
  flex: 1; margin: 0; padding: 14px; overflow: auto;
  background: var(--fc-bg); color: var(--fc-txt);
  font-size: 12px; line-height: 1.5;
  white-space: pre-wrap; word-break: break-all;
}
.tm-copy {
  position: absolute; top: 8px; right: 8px; z-index: 2;
  font-size: 12px; color: var(--fc-blue);
  background: rgba(63, 162, 255, 0.18);
  border: 1px solid rgba(63, 162, 255, 0.45);
  border-radius: 999px; padding: 3px 12px; cursor: pointer;
  transition: background .15s ease;
}
.tm-copy:hover { background: rgba(63, 162, 255, 0.32); }

.tm-loading, .tm-pick { color: var(--fc-dim); }
.tm-pick {
  flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 8px; text-align: center; padding: 24px;
}
.tm-pick-ico { font-size: 40px; opacity: 0.6; }
.tm-pick-sub { font-size: 12px; opacity: 0.8; }
.dlg-cancel {
  font-size: 13px; color: var(--fc-txt);
  background: var(--fc-panel);
  border: 1px solid var(--fc-line);
  border-radius: 999px; padding: 7px 18px; cursor: pointer;
  transition: background .15s ease;
}
.dlg-cancel:hover { background: var(--fc-line); }

/* 右键菜单：玻璃浮层（画布控件已由 WorkflowCanvas 内的自由画布底栏接管） */
.tm-ctx {
  position: fixed; z-index: 9998;
  min-width: 156px;
  background: var(--fc-surface);
  border: 1px solid var(--fc-border-strong);
  border-radius: 10px;
  padding: 5px;
  box-shadow: 0 24px 80px rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(20px) saturate(1.5);
  -webkit-backdrop-filter: blur(20px) saturate(1.5);
  font-family: "PingFang SC", ui-sans-serif, system-ui, sans-serif;
  color: var(--fc-txt);
}
.tm-ctx-head {
  padding: 3px 8px 5px;
  border-bottom: 1px solid var(--fc-line);
  margin-bottom: 3px;
}
.tm-ctx-id {
  font-family: ui-monospace, 'JetBrains Mono', monospace;
  font-size: 10.5px; font-weight: 700; color: var(--fc-blue);
}
/* 右键菜单项：对齐自由画布 FcContextMenu 活采值 pad8 / br12 / fs14 / lh20 */
.tm-ctx-item {
  padding: 8px; border-radius: 12px;
  font-size: 14px; line-height: 20px; color: var(--fc-txt); cursor: pointer;
  transition: background .12s ease;
}
.tm-ctx-item:hover { background: rgba(63, 162, 255, 0.22); color: var(--fc-txt); }
.tm-ctx-fade-enter-active, .tm-ctx-fade-leave-active { transition: opacity .12s ease; }
.tm-ctx-fade-enter-from, .tm-ctx-fade-leave-to { opacity: 0; }

/* 右侧属性面板 */
.tm-panel {
  position: absolute; top: 0; right: 0; bottom: 0; z-index: 7;
  width: 300px; max-width: 60%;
  display: flex; flex-direction: column;
  background: var(--fc-surface);
  border-left: 1px solid var(--fc-border-strong);
  backdrop-filter: blur(20px) saturate(1.5);
  -webkit-backdrop-filter: blur(20px) saturate(1.5);
  box-shadow: -12px 0 40px rgba(0, 0, 0, 0.5);
}
.tm-panel-head {
  display: flex; align-items: center; gap: 9px;
  padding: 12px 12px; border-bottom: 1px solid var(--fc-line);
}
.tm-panel-step {
  flex: none; font-family: ui-monospace, monospace;
  font-size: 11px; font-weight: 800; color: #061018;
  background: var(--fc-blue); border-radius: 5px; padding: 2px 6px;
}
.tm-panel-titles { flex: 1; min-width: 0; }
.tm-panel-type {
  font-size: 13px; font-weight: 700; color: var(--fc-txt);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.tm-panel-sub {
  font-size: 11px; color: var(--fc-dim);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.tm-panel-close {
  flex: none; width: 26px; height: 26px;
  font-size: 16px; line-height: 1; color: var(--fc-dim);
  background: transparent; border: 1px solid var(--fc-line);
  border-radius: 7px; cursor: pointer;
}
.tm-panel-close:hover { background: var(--fc-panel); color: var(--fc-txt); }
.tm-panel-body { flex: 1; min-height: 0; overflow-y: auto; padding: 12px; }
.tm-panel-inj {
  display: flex; flex-wrap: wrap; align-items: center; gap: 4px;
  padding: 8px 10px; margin-bottom: 12px;
  background: rgba(34, 211, 238, 0.1);
  border: 1px solid rgba(34, 211, 238, 0.32);
  border-radius: 10px;
}
.tm-panel-inj-label { font-size: 11px; color: var(--fc-cyan); font-weight: 600; }
.tm-panel-rows { display: flex; flex-direction: column; gap: 2px; }
.tm-panel-kv {
  display: flex; align-items: baseline; gap: 8px;
  padding: 5px 8px; border-radius: 6px;
  font-size: 11.5px;
  border: 1px solid transparent;
}
.tm-panel-kv:hover { background: var(--fc-panel); }
.tm-k {
  flex: none; min-width: 86px; max-width: 110px;
  font-family: ui-monospace, monospace; font-size: 10.5px; color: var(--fc-dim);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.tm-v {
  flex: 1; min-width: 0;
  font-family: ui-monospace, monospace; font-size: 10.5px; color: var(--fc-txt);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: right;
}
.tm-kv-bound { background: rgba(34, 211, 238, 0.1); border-color: rgba(34, 211, 238, 0.28); }
.tm-kv-bound .tm-v { color: var(--fc-cyan); font-weight: 700; }
.tm-kv-link { opacity: 0.6; }
.tm-kv-link .tm-v { color: var(--fc-dimmer); font-style: italic; }
.tm-panel-empty { color: var(--fc-dim); font-size: 12px; padding: 8px; }
.tm-panel-slide-enter-active, .tm-panel-slide-leave-active { transition: transform .22s ease, opacity .22s ease; }
.tm-panel-slide-enter-from, .tm-panel-slide-leave-to { transform: translateX(20px); opacity: 0; }
</style>

<!-- 非 scoped：el-dialog 经 append-to-body 后脱离组件作用域，其根元素 (.el-dialog) 不带本组件
     scope id；此处用唯一 .tm-dialog 类约束弹窗表面，不影响平台其它弹窗。 -->
<style>
/* 深色主题：与原先硬编码深色保持一致 */
html.dark .tm-dialog {
  --fc-bg: #0a0a0a;
  --fc-surface: #171717;
  --fc-node-bg: #262626;
  --fc-node-head: #1f1f1f;
  --fc-panel: rgba(255, 255, 255, 0.03);
  --fc-line: rgba(255, 255, 255, 0.08);
  --fc-line-strong: rgba(255, 255, 255, 0.16);
  --fc-border-strong: #404040;
  --fc-txt: #fafafa;
  --fc-dim: #a1a1a1;
  --fc-dimmer: #737373;
  --fc-blue: #3fa2ff;
  --fc-cyan: #22d3ee;
  --fc-grid-dot: #202124;
  --fc-edge: #3f3f46;
  --fc-edge-hot: #22d3ee;
  --fc-dock-bg: rgba(255, 255, 255, 0.1);
  --fc-hover: #2a2a2a;
  --fc-warn: #ff6ec7;
}
/* 浅色主题：反转背景/文字，保留青色/蓝色强调色 */
html.light .tm-dialog {
  --fc-bg: #f5f5f5;
  --fc-surface: #ffffff;
  --fc-node-bg: #ffffff;
  --fc-node-head: #f0f0f0;
  --fc-panel: rgba(0, 0, 0, 0.03);
  --fc-line: rgba(0, 0, 0, 0.08);
  --fc-line-strong: rgba(0, 0, 0, 0.16);
  --fc-border-strong: #d4d4d4;
  --fc-txt: #1f1f1f;
  --fc-dim: #666666;
  --fc-dimmer: #999999;
  --fc-blue: #3fa2ff;
  --fc-cyan: #0891b2;
  --fc-grid-dot: #d4d4d4;
  --fc-edge: #a1a1aa;
  --fc-edge-hot: #0891b2;
  --fc-dock-bg: rgba(0, 0, 0, 0.08);
  --fc-hover: #e5e5e5;
  --fc-warn: #d946ef;
}

.tm-dialog.el-dialog {
  background: var(--fc-surface) !important;
  border: 1px solid var(--fc-border-strong) !important;
  border-radius: 16px !important;
  box-shadow: 0 24px 80px rgba(0, 0, 0, 0.55) !important;
  overflow: hidden;
}
html.dark .tm-dialog.el-dialog { --el-dialog-bg-color: #171717; }
html.light .tm-dialog.el-dialog { --el-dialog-bg-color: #ffffff; }
.tm-dialog .el-dialog__header { padding: 16px 20px 0; }
.tm-dialog .el-dialog__title { color: var(--fc-txt); font-weight: 700; font-size: 16px; letter-spacing: .3px; }
</style>
