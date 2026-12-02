<script setup>
// 参考图生成 · 共享面板（角色卡 & 资产初始化右侧 共用同一套逻辑）
// - 两个一键生成按钮同源：角色卡传 assetIds=[roleId]（单独生成），资产页传当前过滤列表（批量生成）
// - 工作流在顶部「创作模型条」统一配置（本地创作 → ComfyUI 模板；在线创作 → 顶部生图模型），
//   本面板只读展示当前配置（reference.workflow / settings），不做现场自定义
// - 前台对后台生成过程可视化：进度 + 当前模板/底模/采样器/尺寸/LoRA/节点/参数
//   （WS task:<id> 实时 meta + asset_ref_tasks.render_plan 持久化，刷新不丢）
// - 队列持久化 + 2.5s 轮询兜底（REDUN-01：WS 断线进度不丢）+ 导演校验动作（通过/忽略/重试）

import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import {
  getReferenceWorkflow, generateReferenceSetBatch, getReferenceQueue,
  reviewReferenceSet, resourceEstimate, clearReferenceTask,
} from '../api'
import * as ws from '../ws'
import { useConfirm } from '../composables/useConfirm'
import { usePersistedState } from '../composables/usePersist'
import { createMode } from '../composables/useCreateMode'

const props = defineProps({
  pid: { type: String, required: true },
  // 指定资产（角色卡传 [roleId] = 单独生成）；省略/批量由调用方传当前列表
  assetIds: { type: Array, default: () => [] },
  compact: { type: Boolean, default: false },
  // 隐藏任务列表（角色卡内只留参数+按钮；任务统一在资产初始化右侧面板展示/滚动）
  hideQueue: { type: Boolean, default: false },
  // 资产设定长度元信息 [{id, promptLen}]：用于提示词最短校验（设定 <10 字 → 禁用生成并提示）
  assetsMeta: { type: Array, default: () => [] },
})
const emit = defineEmits(['generated', 'update:runningIds'])

// 2026-09-18 顶部全局模型选择：生图配置由 ProjectModelBar 持久化到 settings.modelSettings.create.online.t2i；
// 创作模式（在线/本地）由顶部切换，本面板只读引用
const settings = usePersistedState('wn_settings', {})

// ---- 提示词最短校验（2026-09-18 智能操作）：设定 <10 字不出图 ----
// metaById：asset_id → {promptLen, refComplete}（refComplete = 已生成完整 6 张链式参考图）
const MIN_PROMPT_LEN = 10
const metaById = computed(() => {
  const m = {}
  for (const it of props.assetsMeta) if (it && it.id) m[it.id] = { promptLen: it.promptLen || 0, refComplete: !!it.refComplete, name: it.name || it.id }
  return m
})
const blockedShortIds = computed(() => {
  const s = new Set()
  for (const id of props.assetIds) {
    const meta = metaById.value[id]
    if (meta && meta.promptLen != null && meta.promptLen < MIN_PROMPT_LEN) s.add(id)
  }
  return s
})
const hasBlockedShort = computed(() => blockedShortIds.value.size > 0)
const runDisabledTip = computed(() => {
  if (!props.assetIds.length) return '暂无可生成的目标资产'
  if (hasBlockedShort.value) return '部分资产「角色设定」不足 ' + MIN_PROMPT_LEN + ' 字，请先在角色卡完善设定（描述外貌/性格/语气等）'
  return ''
})

// ---- 当前工作流（只读；变更入口在顶部「创作模型条」本地创作 → ComfyUI 模板）----
const selection = ref({ source: 'builtin' })
const analysis = ref(null)
const workflowName = computed(() => {
  const s = selection.value || {}
  if (s.source === 'template') return s.template_id || '已导入模板'
  if (s.source === 'custom') return '自定义工作流'
  return '内置 SD1.5 文生图'
})
const nodeSummary = computed(() => {
  const a = analysis.value
  if (!a || !a.nodes) return '-'
  return a.nodes.map((n) => n.class_type).join(' / ')
})

// ---- 引擎随顶部「在线/本地创作」切换动态展示（2026-09-18）----
// 顶部创作模型条是唯一配置入口：本地创作 → ComfyUI 工作流；在线创作 → 生图平台/模型（create.online.t2i）
const engineMode = computed(() => (createMode.value === 'local' ? 'local' : 'online'))
const T2I_PROVIDER_NAMES = { siliconflow: '硅基流动', volcano: '火山引擎', dashscope: '阿里百炼', hunyuan: '腾讯混元', openai: 'OpenAI 兼容' }
const onlineT2i = computed(() => {
  const t = settings.modelSettings?.create?.online?.t2i || {}
  return { provider: t.provider || '', model: t.model || '' }
})
const onlineProviderName = computed(() => T2I_PROVIDER_NAMES[onlineT2i.value.provider] || onlineT2i.value.provider || '未选择生图平台')
const engineTag = computed(() => (engineMode.value === 'local' ? '本地 ComfyUI' : '在线生图'))
const engineWorkflowName = computed(() => (engineMode.value === 'local' ? workflowName.value : (onlineT2i.value.model || '未选择生图模型')))
const engineHint = computed(() => (engineMode.value === 'local'
  ? '模板与引擎：顶部「创作模型条」→ 本地创作 → ComfyUI 模板'
  : '引擎与模型：顶部「创作模型条」→ 在线创作 → 生图平台/模型'))

watch(engineMode, (v) => { if (v === 'local') load() })

// ---- 生成与队列 ----
const force = ref(false)
const busy = ref(false)
const manualParallel = ref(0) // 0 = 自动（依资源探测）
const queue = ref([])         // 持久化队列（后端 asset_ref_tasks，含 render_plan）
const live = ref({})          // task_id → WS 实时覆盖层 {step_name, progress, meta, log, status}
const resInfo = ref({ recommended_parallelism: 1, comfy_available: false, running_tasks: 0 })
const unsubs = []
let _pollTimer = null
const polling = ref(false)

const QSTATUS_TXT = {
  queued: '排队中', running: '生成中', review: '待校验',
  succeeded: '就绪', failed: '失败', cancelled: '已取消',
}

const runLabel = computed(() => {
  if (busy.value) return '生成中…'
  const n = props.assetIds.length
  return n ? `⚡ 一键生成参考图（${n} 个资产）` : '⚡ 一键生成参考图'
})

// 持久化队列 × WS 实时覆盖层 → 展示任务（实时优先，持久兜底）
const mergedTasks = computed(() => queue.value.map((t) => {
  const ov = live.value[t.task_id] || {}
  return {
    ...t,
    step_name: ov.step_name || '',
    progress: ov.progress != null ? ov.progress : (t.progress || 0),
    status: ov.status || t.status,
    plan: ov.meta || t.render_plan || null,
    log: ov.log || '',
  }
}))
const hasActive = computed(() => mergedTasks.value.some((t) => t.status === 'queued' || t.status === 'running'))
import { watch as _watchRT } from 'vue'
_watchRT(mergedTasks, (ts) => {
  const ids = ts.filter((t) => t.status === 'queued' || t.status === 'running').map((t) => t.asset_id)
  emit('update:runningIds', ids)
}, { immediate: true })

function planNodes(plan) {
  if (!plan || !plan.nodes || !plan.nodes.length) return ''
  return plan.nodes.map((n) => n.class_type).join(' / ')
}
function planPositive(plan) {
  const p = plan && plan.positive
  if (!p) return ''
  return p.length > 160 ? p.slice(0, 160) + '…' : p
}

// ---- 工作流加载（只读：读顶部/设置里配置好的工作流）----
async function load() {
  try {
    const b = await getReferenceWorkflow()
    selection.value = b.selection || { source: 'builtin' }
    analysis.value = b.analysis || null
  } catch (e) {
    ElMessage.error('参考图工作流配置加载失败：' + (e.message || e))
  }
}

// ---- 队列加载 / 轮询兜底 / 资源探测 ----
async function loadQueue() {
  try {
    const r = await getReferenceQueue(props.pid)
    queue.value = r.tasks || []
  } catch (_) { /* 队列读取失败不打扰 */ }
}
function loadResource() {
  return resourceEstimate().then((r) => { resInfo.value = r || resInfo.value }).catch(() => {})
}
function startPolling() {
  if (polling.value) return
  polling.value = true
  const tick = async () => {
    if (!polling.value) return
    await loadQueue()
    await loadResource()
    _pollTimer = setTimeout(tick, 2500)
  }
  _pollTimer = setTimeout(tick, 2500)
}
function stopPolling() {
  polling.value = false
  if (_pollTimer) { clearTimeout(_pollTimer); _pollTimer = null }
}

// ---- WS 实时订阅（回调签名与 ws.subscribeTask 对齐：(event, data)）----
function onEvent(taskId, event, data) {
  if (!data) return
  const key = String(taskId)
  const ov = live.value[key] || {}
  if (data.step_name != null) ov.step_name = data.step_name
  if (typeof data.progress === 'number') ov.progress = data.progress
  if (data.meta != null) ov.meta = data.meta   // 本次实际使用的 模板/模型/节点/参数
  if (data.log) ov.log = data.log
  if (event === 'completed') { ov.status = 'succeeded'; ov.progress = 1 }
  else if (event === 'failed') { ov.status = 'failed'; ov.log = data.log || ov.log }
  live.value = { ...live.value, [key]: ov }
  // 终态：回读持久化队列拿最终状态（succeeded/review/failed）与 render_plan
  if (event === 'completed' || event === 'failed') {
    loadQueue()
    emit('generated')
  }
}
function subscribeTaskLive(taskId) {
  const unsub = ws.subscribeTask(taskId, (event, data) => onEvent(taskId, event, data))
  if (typeof unsub === 'function') unsubs.push(unsub)
}

// ---- 一键生成（两个按钮同一逻辑，区别仅在 assetIds 单/批）----
// 引擎与生图模型完全来自顶部「创作模型条」：本地创作 → ComfyUI；在线创作 → 顶部生图平台/模型
async function run(doForce = false) {
  if (busy.value) return
  if (hasBlockedShort.value) { ElMessage.warning(runDisabledTip.value); return }
  // 2026-09-18 胶囊多选：勾选中存在「已生成完整参考图（6 张齐全）」的资产 →
  // 弹窗确认是否重新生成；选「否」跳过这些资产，只生成未完成的
  let ids = props.assetIds
  let regenExisting = false
  if (!doForce) {
    const completed = props.assetIds.filter((id) => { const m = metaById.value[id]; return m && m.refComplete })
    if (completed.length) {
      const names = completed.map((id) => metaById.value[id].name)
      const confirm = useConfirm().open
      const go = await confirm({
        title: '已生成完整参考图',
        message: `${completed.length} 个资产已生成完整参考图（6 张齐全）：\n${names.join('、')}\n\n是否重新生成？\n· 重新生成（覆盖）：全部重跑这 ${completed.length} 个资产\n· 跳过这些资产：只生成尚未完成的资产`,
        confirmText: '重新生成（覆盖）',
        cancelText: '跳过这些资产',
      })
      if (go) {
        regenExisting = true
      } else {
        ids = ids.filter((id) => !completed.includes(id))
        if (!ids.length) { ElMessage.info('已跳过全部已生成参考图的资产，无待生成'); return }
      }
    }
  }
  busy.value = true
  try {
    const _mode = createMode.value === 'local' ? 'local' : 'online'
    const imgCfg = _mode === 'online'
      ? { provider: (settings.modelSettings?.create?.online?.t2i || {}).provider || '', model: (settings.modelSettings?.create?.online?.t2i || {}).model || '' }
      : null
    const res = await generateReferenceSetBatch(props.pid, {
      asset_ids: ids.length ? ids : null,
      parallelism: manualParallel.value || null,
      force: !!doForce,
      regen_existing: regenExisting,
      engine: _mode,
      img_cfg: imgCfg,
    })
    const queued = res.queued || []
    const skipped = res.skipped_incomplete || []
    await loadQueue()
    await loadResource()
    for (const q of queued) subscribeTaskLive(q.task_id)
    if (queued.length) startPolling()
    if (skipped.length && queued.length) {
      ElMessage.warning('已入队 ' + queued.length + ' 个；' + skipped.length + ' 个角色身份卡未填被拦下：'
        + skipped.map((s) => s.name).join('、'))
    } else if (skipped.length && !queued.length) {
      // 全被闸门拦下：诚实告知 + 显式确认才放行（失败开放，绝不静默降级）
      // 二次确认：自研弹窗（替代浏览器原生 confirm，支持点外部/Esc 关闭）
      const confirm = useConfirm().open
      const names = skipped.map((s) => s.name).join('、')
      const go = await confirm({
        title: '角色身份卡未填',
        message: '以下角色身份卡未填（服装/发型/体型全空），生成提示词将无法锚定角色外观，已拦截：\n\n' + names
          + '\n\n建议：先在角色卡填写身份卡再生成。是否仍要强行生成？（不推荐）',
        confirmText: '仍要生成',
        cancelText: '取消（先填身份卡）',
        danger: true,
      })
      if (go) { await run(true); return }
      ElMessage.info('已拦截 ' + skipped.length + ' 个角色：请先填写身份卡（服装/发型/体型）')
    } else if (!queued.length) {
      ElMessage.info('无待生成资产（均已生成或已在队列）')
    }
  } catch (e) {
    ElMessage.error('启动失败：' + (e.message || e))
  } finally {
    busy.value = false
    emit('generated')
  }
}

// ---- 导演校验动作（§3.4）----
async function reviewTask(assetId, verdict) {
  try {
    await reviewReferenceSet(assetId, { verdict, issues: [] })
    await loadQueue()
    const txt = verdict === 'pass' ? '导演确认通过 → 就绪'
      : verdict === 'ignore' ? '已忽略瑕疵 → 就绪'
      : verdict === 'retry' ? '已重排生成（换 seed）'
      : '已标记需人工'
    ElMessage.success(txt)
  } catch (e) {
    ElMessage.error('操作失败：' + (e.message || e))
  }
}

// ---- 手动清除单条终态任务（后端拒绝进行中的，诚实抦截）----
function canClear(t) {
  return t.status === 'failed' || t.status === 'cancelled' || t.status === 'succeeded' || t.status === 'review'
}
async function clearTask(t) {
  try {
    await clearReferenceTask(props.pid, t.task_id)
    await loadQueue()
  } catch (e) {
    ElMessage.error('清除失败：' + (e.message || e))
  }
}

watch(hasActive, (v) => { if (v) startPolling() })
onMounted(async () => {
  await Promise.all([load(), loadQueue(), loadResource()])
  // 刷新恢复：仍在跑的任务重新订阅 WS + 起轮询兜底
  for (const t of queue.value) {
    if (t.status === 'running' || t.status === 'queued') subscribeTaskLive(t.task_id)
  }
  if (hasActive.value) startPolling()
})
onUnmounted(() => {
  stopPolling()
  unsubs.forEach((u) => u && u())
})
</script>

<template>
  <div class="rgp" :class="{ 'rgp-compact': compact }">
    <!-- 顶部固定区：工作流信息 + 参数 + 一键生成按钮（不随任务列表滚动）-->
    <div class="rgp-top">
      <!-- 生成引擎 + 当前工作流（只读展示；配置入口在顶部「创作模型条」：本地 → ComfyUI 模板 / 在线 → 生图模型）-->
      <div class="rgp-row">
        <span class="rgp-label">生成引擎</span>
        <el-tag size="small" :type="engineMode === 'local' ? 'primary' : 'success'" effect="plain">{{ engineTag }}</el-tag>
        <el-tag size="small" type="info" effect="plain">{{ engineWorkflowName }}</el-tag>
        <span class="rgp-hint">{{ engineHint }}</span>
      </div>

      <!-- 本地引擎：模板 / 模型 / 节点 / 参数（后台将如何使用该工作流）-->
      <div v-if="analysis && engineMode === 'local'" class="rgp-analysis">
        <div class="rgp-line"><b>模板</b>：{{ analysis.template_name }}
          <el-tag size="small" type="info">{{ analysis.mode }}</el-tag></div>
        <div class="rgp-line" v-if="analysis.model">
          <b>底模</b>：{{ analysis.model.type }} / {{ analysis.model.name || '（自动选择已安装权重）' }}</div>
        <div class="rgp-line" v-if="analysis.sampler">
          <b>采样器</b>：{{ analysis.sampler.class_type }} · steps {{ analysis.sampler.steps }}
          · cfg {{ analysis.sampler.cfg }} · denoise {{ analysis.sampler.denoise }}</div>
        <div class="rgp-line" v-if="analysis.size">
          <b>尺寸</b>：{{ analysis.size.width || '-' }} × {{ analysis.size.height || '-' }}</div>
        <div class="rgp-line" v-if="analysis.loras && analysis.loras.length">
          <b>LoRA</b>：
          <span v-for="(l, i) in analysis.loras" :key="i" class="rgp-lora">
            {{ l.name || '（无）' }} ({{ l.strength_model }}/{{ l.strength_clip }})</span>
        </div>
        <div class="rgp-line"><b>节点</b>：{{ nodeSummary }}</div>
      </div>

      <!-- 在线引擎：生图平台 / 模型 / 生成链路说明 -->
      <div v-if="engineMode === 'online'" class="rgp-analysis">
        <div class="rgp-line"><b>生图平台</b>：{{ onlineProviderName }}</div>
        <div class="rgp-line"><b>生图模型</b>：{{ onlineT2i.model || '未选择（将使用默认生图模型）' }}</div>
        <div class="rgp-line"><b>生成链路</b>：基础设定图（文生图）→ 定妆照 → 正面半身 / 正面全身 / 侧面全身 / 背面全身（图生图，以定妆照为参考）→ 总览图拼接</div>
      </div>

      <!-- 生成 + 并行度 + 资源 -->
      <div class="rgp-row">
<el-button type="primary" :loading="busy" :disabled="hasBlockedShort" :title="runDisabledTip || undefined" @click="run(force)">{{ runLabel }}</el-button>
<el-button type="warning" plain :loading="busy" :disabled="!assetIds.length || hasBlockedShort" :title="(!assetIds.length ? '暂无可生成的目标资产' : runDisabledTip) || undefined" @click="run(true)">🔄 重新生成（覆盖已有）</el-button>
        <el-checkbox v-model="force" size="small">强制（越过身份卡闸门）</el-checkbox>
        <label v-if="engineMode === 'local'" class="rgp-par">手动并行
          <input type="number" min="0" max="5" v-model.number="manualParallel" class="rgp-par-input" />
        </label>
        <span class="rgp-res" :class="{ low: engineMode === 'local' && (resInfo.recommended_parallelism || 1) <= 1 }">
          <template v-if="engineMode === 'local'">
            并行 {{ resInfo.recommended_parallelism || 1 }} · {{ resInfo.comfy_available ? 'ComfyUI 可用' : 'ComfyUI 不可用' }}
          </template>
          <template v-else>在线生图 · 引擎就绪</template>
        </span>
      </div>
    </div>

    <!-- 任务列表：独立滚动区（角色卡 hideQueue 时不渲染，任务统一在资产初始化右侧展示）-->
    <template v-if="!hideQueue">
      <div v-if="!mergedTasks.length" class="rgp-empty">暂无队列任务</div>
      <div v-else class="rgp-progress">
        <div v-for="t in mergedTasks" :key="t.task_id" class="rgp-task" :class="'st-' + t.status">
          <div class="rgp-line">
            <b>{{ t.asset_name || t.asset_id }}</b>
            <el-tag size="small" :type="t.status === 'succeeded' ? 'success' : (t.status === 'failed' ? 'danger' : 'info')">
              {{ QSTATUS_TXT[t.status] || t.status }}
            </el-tag>
            <span v-if="t.step_name" class="rgp-step">{{ t.step_name }}</span>
            <i v-if="canClear(t)" class="rgp-clear" title="清除该记录" @click="clearTask(t)">✕</i>
          </div>
          <el-progress :percentage="Math.round((t.progress || 0) * 100)" :stroke-width="10" />
          <!-- 当前实际使用的模板/底模/采样器/尺寸/LoRA/节点（后台生成过程可视化）-->
          <div v-if="t.plan" class="rgp-meta">
            <span>模板 {{ t.plan.template_name }}</span>
            <span>底模 {{ (t.plan.model && t.plan.model.name) || '自动' }}</span>
            <span v-if="t.plan.sampler">采样 {{ t.plan.sampler.class_type }} · steps {{ t.plan.sampler.steps }} · cfg {{ t.plan.sampler.cfg }}</span>
            <span v-if="t.plan.size">尺寸 {{ t.plan.size.width || '-' }}×{{ t.plan.size.height || '-' }}</span>
            <span v-if="t.plan.loras && t.plan.loras.length">LoRA {{ t.plan.loras.map((l) => l.name).join('、') }}</span>
          </div>
          <div v-if="t.plan && planNodes(t.plan)" class="rgp-nodes">节点：{{ planNodes(t.plan) }}</div>
          <div v-if="t.plan && planPositive(t.plan)" class="rgp-prompt" :title="t.plan.positive">提示词：{{ planPositive(t.plan) }}</div>
          <div v-if="t.error_message" class="rgp-err">{{ t.error_message }}</div>
          <div v-if="t.log" class="rgp-log">{{ t.log }}</div>
          <div v-if="t.status === 'review' || t.status === 'failed'" class="rgp-acts">
            <el-button size="small" @click="reviewTask(t.asset_id, 'pass')">通过</el-button>
            <el-button size="small" plain @click="reviewTask(t.asset_id, 'ignore')">忽略瑕疵</el-button>
            <el-button size="small" plain @click="reviewTask(t.asset_id, 'retry')">重试</el-button>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
/* 面板自身为 flex 列：顶部参数/按钮区固定，任务列表区独占剩余高度并内部滚动 */
.rgp { border: 1px solid var(--el-border-color, #3a3f4d); border-radius: 8px; padding: 10px 12px; background: var(--el-fill-color-blank, #1c2029); display: flex; flex-direction: column; min-height: 0; }
.rgp-top { flex: 0 0 auto; }
.rgp-compact { padding: 8px 10px; }
.rgp-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.rgp-label { color: var(--el-text-color-secondary, #9aa3b2); font-size: 13px; }
.rgp-hint { font-size: 11.5px; color: var(--el-text-color-secondary, #9aa3b2); }
.rgp-analysis { background: var(--el-fill-color-light, #232834); border-radius: 6px; padding: 8px 10px; margin-bottom: 8px; font-size: 12.5px; line-height: 1.7; }
.rgp-line { color: var(--el-text-color-primary, #d7dbe4); }
.rgp-lora { margin-right: 10px; color: var(--el-color-warning, #e6a23c); }
.rgp-par { color: var(--el-text-color-secondary, #9aa3b2); font-size: 12.5px; display: inline-flex; align-items: center; gap: 4px; }
.rgp-par-input { width: 48px; background: transparent; border: 1px solid var(--el-border-color, #3a3f4d); border-radius: 4px; color: inherit; padding: 1px 4px; }
.rgp-res { font-size: 12px; color: var(--el-text-color-secondary, #9aa3b2); }
.rgp-res.low { color: var(--el-color-warning, #e6a23c); }
.rgp-empty { color: var(--el-text-color-secondary, #9aa3b2); font-size: 12.5px; padding: 6px 0; }
.rgp-progress { margin-top: 6px; flex: 1 1 auto; min-height: 0; overflow-y: auto; }
.rgp-task { border-top: 1px dashed var(--el-border-color, #3a3f4d); padding-top: 6px; margin-top: 6px; }
.rgp-clear { margin-left: auto; font-style: normal; font-size: 12px; color: var(--el-text-color-secondary, #9aa3b2); cursor: pointer; padding: 0 4px; }
.rgp-clear:hover { color: var(--el-color-danger, #f56c6c); }
.rgp-step { font-size: 12px; color: var(--el-text-color-secondary, #9aa3b2); }
.rgp-meta { display: flex; flex-wrap: wrap; gap: 10px; font-size: 12px; color: var(--el-color-primary, #6ea8fe); margin: 4px 0; }
.rgp-nodes { font-size: 12px; color: var(--el-text-color-secondary, #9aa3b2); word-break: break-all; }
.rgp-prompt { font-size: 11.5px; color: var(--el-text-color-secondary, #9aa3b2); word-break: break-all; }
.rgp-err { font-size: 12px; color: var(--el-color-danger, #f56c6c); margin-top: 4px; white-space: pre-wrap; }
.rgp-log { font-size: 11.5px; color: var(--el-text-color-secondary, #9aa3b2); white-space: pre-wrap; }
.rgp-acts { margin-top: 6px; display: flex; gap: 6px; }
</style>
