<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import {
  taskMonitorUnified, taskStats, servicesStatus,
  cancelTask, retryTask, updateTaskPriority, clearComfyCache,
  t2iBatchStatus, fmtTime, getSettings, updateSettings,
} from '../api'
import { toast } from '../store'
import { subscribeTask } from '../ws'
import VideoLogPanel from './VideoLogPanel.vue'

// =====================================================================
// 推理监控（Mission Control 四段式）：KPI 带 → 工具行 → 主数据区 → 详情抽屉
// 数据源：GET /tasks/unified（generation_tasks ∪ image_tasks，文生图不再缺席）
//        GET /tasks/stats（KPI）  GET /services/status（真实引擎状态，替代写死 ONLINE）
// 实时：WS 订阅 task:{id}（仅当前页 queued/running，上限 50） + 30s 兜底轮询
//       （WS 断线自动降为 5s 轮询，REDUN-01）
// =====================================================================

const rows = ref([])
const loading = ref(false)
const total = ref(0)
const page = ref(1)
const size = ref(30)

const stats = ref({})
const engine = ref({ comfy: null, ollama: null })

// 过滤器（与状态 tab 正交组合）
const fStatus = ref('')
const fType = ref('')
const fQ = ref('')
const fBatch = ref('')
const view = ref('table')          // table | card
const autoRefresh = ref(true)

const STATUS_TXT = {
  queued: '排队中', running: '生成中', retrying: '重试中', processing: '生成中',
  succeeded: '已完成', failed: '失败', cancelled: '已取消',
}
const TYPE_TXT = { video: '片段生成', synth: '合成全集', tts: '语音合成', image: '文生图' }

const normStatus = (s) => (s === 'retrying' || s === 'processing') ? 'running' : (s || 'queued')
const typeOf = (t) => (t.source === 'image' ? 'image' : (t.task_type || 'video'))
const pct = (t) => {
  const p = Number(t.progress || 0)
  return Math.max(0, Math.min(100, p <= 1 ? Math.round(p * 100) : Math.round(p)))
}
const durOf = (t) => {
  if (!t.started_at) return ''
  const end = t.finished_at || Math.floor(Date.now() / 1000)
  const d = Number(end) - Number(t.started_at)
  if (!(d > 0)) return ''
  return d >= 60 ? Math.floor(d / 60) + 'm' + (d % 60) + 's' : d + 's'
}

// ---------------------------------------------------------------- 数据加载
const load = async () => {
  loading.value = true
  try {
    const p = { page: page.value, size: size.value }
    if (fStatus.value) p.status = fStatus.value
    if (fType.value) p.type = fType.value
    if (fQ.value) p.q = fQ.value
    if (fBatch.value) p.batch_id = fBatch.value
    const r = await taskMonitorUnified(p)
    rows.value = r.items || []
    total.value = (r.pagination || {}).total || 0
  } catch (e) {
    toast('任务列表加载失败: ' + (e.message || e))
  } finally {
    loading.value = false
  }
  syncSubs()
}

const loadMeta = async () => {
  try { stats.value = await taskStats() } catch (e) { /* best-effort */ }
  try {
    const s = await servicesStatus()
    engine.value = { comfy: !!s.comfy, ollama: !!s.ollama }
  } catch (e) { engine.value = { comfy: null, ollama: null } }
}

// 批量计划进度（仅在按计划筛选时展示）
const batchInfo = ref(null)
const loadBatch = async () => {
  if (!fBatch.value) { batchInfo.value = null; return }
  try { batchInfo.value = await t2iBatchStatus(fBatch.value) } catch (e) { batchInfo.value = null }
}

// ---------------------------------------------------------------- WS 订阅
const unsubs = new Map()
const WS_MAX = 50   // 批量 500 条时全订阅会压垮连接，只订阅当前页活跃任务
const syncSubs = () => {
  const want = rows.value
    .filter((t) => ['queued', 'running'].includes(normStatus(t.status)))
    .slice(0, WS_MAX)
    .map((t) => t.task_id)
  for (const [id, un] of Array.from(unsubs)) {
    if (!want.includes(id)) { try { un() } catch (e) { /* noop */ } unsubs.delete(id) }
  }
  for (const id of want) {
    if (unsubs.has(id)) continue
    unsubs.set(id, subscribeTask(id, (ev, data) => onWsEvent(id, ev, data)))
  }
}
const onWsEvent = (id, ev, data) => {
  const row = rows.value.find((r) => r.task_id === id)
  if (!row) return
  if (ev === 'status_update' || ev === 'completed' || ev === 'failed') {
    if (data && data.status) row.status = data.status
    loadMeta()
  }
  if (ev === 'progress' && data && data.progress != null) row.progress = data.progress
  if (ev === 'completed' || ev === 'failed') {
    try { unsubs.get(id) && unsubs.get(id)(); unsubs.delete(id) } catch (e) { /* noop */ }
    setTimeout(load, 600)   // 终态后拉一次全量，保证计数与分页一致
  }
}

// ---------------------------------------------------------------- 兜底轮询
let timer = null
const restartTimer = () => {
  if (timer) clearInterval(timer)
  timer = setInterval(() => { if (autoRefresh.value) { load(); loadMeta(); loadBatch() } }, 30000)
}

// ---------------------------------------------------------------- 交互
const applyFilter = () => { page.value = 1; load(); loadBatch() }
const goPage = (p) => { page.value = p; load() }
const clearBatchFilter = () => { fBatch.value = ''; applyFilter() }

// 详情抽屉：用独立布尔控制显隐（默认关闭，绝不自动弹出），与选中任务 id 解耦
const drawerOpen = ref(false)
const drawerId = ref('')
const openDetail = (t) => { drawerId.value = t.task_id; drawerOpen.value = true }
const closeDetail = () => { drawerOpen.value = false }
const current = computed(() => rows.value.find((r) => r.task_id === drawerId.value) || null)

const cancel = async (t) => {
  try { await cancelTask(t.task_id); toast('已取消：' + (t.name || t.task_id)); load() }
  catch (e) { toast('取消失败: ' + (e.message || e)) }
}
const retry = async (t) => {
  try { await retryTask(t.task_id); toast('已重试：' + (t.name || t.task_id)); load() }
  catch (e) { toast('重试失败: ' + (e.message || e)) }
}
const adjustPriority = async (t, delta) => {
  const np = (t.priority || 0) + delta
  try { await updateTaskPriority(t.task_id, np); t.priority = np; toast('优先级已调整为 ' + np) }
  catch (e) { toast('调整失败: ' + (e.message || e)) }
}

const clearing = ref(false)
const clearVram = async () => {
  clearing.value = true
  try { const r = await clearComfyCache(); toast('显存清理：' + (r.result || 'done')) }
  catch (e) { toast('清理失败: ' + (e.message || e)) }
  finally { clearing.value = false }
}

// ---------------------------------------------------------------- ComfyUI 出图超时（全局，涵盖全部文生图 / 图生图页签）
// 存 settings.comfy.pollTimeout（秒）；前端改完即时生效，无需重启后端（后端每次出图实时读取）。
const pollTimeoutMin = ref(40)
const savingPoll = ref(false)
const loadPollTimeout = async () => {
  try {
    const s = await getSettings()
    const sec = Number(s['comfy.pollTimeout']) || 2400
    pollTimeoutMin.value = Math.max(1, Math.min(300, Math.round(sec / 60)))
  } catch (e) { /* best-effort */ }
}
const savePollTimeout = async () => {
  savingPoll.value = true
  try {
    const sec = Math.max(60, Math.min(18000, Math.round(pollTimeoutMin.value * 60)))
    await updateSettings({ 'comfy.pollTimeout': sec })
    await loadPollTimeout()
    toast('ComfyUI 出图超时已保存：' + Math.round(sec / 60) + ' 分钟')
  } catch (e) { toast('保存失败: ' + (e.message || e)) }
  finally { savingPoll.value = false }
}

onMounted(() => { load(); loadMeta(); loadBatch(); loadPollTimeout(); restartTimer() })
onUnmounted(() => {
  if (timer) clearInterval(timer)
  for (const [, un] of unsubs) { try { un() } catch (e) { /* noop */ } }
  unsubs.clear()
})
watch(view, () => { /* 视图切换不影响数据 */ })
</script>

<template>
  <div class="page">
    <div class="page-head nc-page-head">
      <div>
        <h1 class="nc-title">推理监控</h1>
        <p class="muted">所有项目的生成任务队列与历史记录（跨切面诊断视图，非流程阶段页）</p>
      </div>
    </div>

    <!-- ① KPI 带 -->
    <div class="mc-kpi">
      <div class="kpi" :class="engine.comfy ? 'ok' : 'bad'">
        <span class="kpi-dot" />
        <div class="kpi-body">
          <b>{{ engine.comfy === null ? '未知' : (engine.comfy ? 'ComfyUI 在线' : 'ComfyUI 离线') }}</b>
          <small>引擎状态 · 真实探测</small>
        </div>
      </div>
      <div class="kpi">
        <div class="kpi-body"><b>{{ stats.queued ?? '-' }}</b><small>队列</small></div>
      </div>
      <div class="kpi">
        <div class="kpi-body"><b>{{ stats.running ?? '-' }}</b><small>生成中</small></div>
      </div>
      <div class="kpi">
        <div class="kpi-body"><b>{{ stats.succeeded_today ?? '-' }}</b><small>今日完成</small></div>
      </div>
      <div class="kpi">
        <div class="kpi-body"><b>{{ stats.failed_today ?? '-' }}</b><small>今日失败</small></div>
      </div>
      <div class="kpi">
        <div class="kpi-body"><b>{{ stats.avg_duration_sec_today ?? '-' }}s</b><small>今日均耗时</small></div>
      </div>
      <div class="kpi-ops">
        <label class="mc-auto"><input v-model="autoRefresh" type="checkbox" /> 自动刷新</label>
        <el-button size="small" :loading="clearing" @click="clearVram">清理显存</el-button>
      </div>
    </div>

    <!-- ①·⑤ ComfyUI 出图超时（全局，涵盖全部文生图 / 图生图页签） -->
    <div class="mc-timeout">
      <span class="mc-tt-label">ComfyUI 出图超时</span>
      <el-input-number v-model="pollTimeoutMin" :min="1" :max="300" :step="1" size="small" style="width:110px" />
      <span class="mc-tt-unit">分钟</span>
      <el-button size="small" :loading="savingPoll" @click="savePollTimeout">保存</el-button>
      <span class="mc-tt-note">作用于全部文生图 / 图生图出图（含自定义模板）；改完即时生效，无需重启</span>
    </div>

    <!-- ② 工具行 -->
    <div class="mc-tools">
      <el-select v-model="fType" size="small" placeholder="类型" clearable style="width:120px" @change="applyFilter">
        <el-option label="文生图" value="image" />
        <el-option label="视频" value="video" />
        <el-option label="合成全集" value="synth" />
        <el-option label="语音" value="tts" />
      </el-select>
      <el-select v-model="fStatus" size="small" placeholder="状态" clearable style="width:110px" @change="applyFilter">
        <el-option label="排队中" value="queued" />
        <el-option label="生成中" value="running" />
        <el-option label="已完成" value="succeeded" />
        <el-option label="失败" value="failed" />
        <el-option label="已取消" value="cancelled" />
      </el-select>
      <el-input v-model="fQ" size="small" placeholder="搜索提示词 / 名称 / 模型" clearable
                style="width:220px" @keyup.enter="applyFilter" @clear="applyFilter" />
      <el-button size="small" @click="applyFilter">筛选</el-button>
      <div class="mc-views">
        <button :class="{ on: view === 'table' }" @click="view = 'table'">☰ 表格</button>
        <button :class="{ on: view === 'card' }" @click="view = 'card'">▦ 卡片</button>
      </div>
      <span class="mc-count">共 {{ total }} 条</span>
    </div>

    <!-- 批量计划进度条（按计划筛选时出现） -->
    <div v-if="batchInfo" class="mc-batch">
      <span class="nc-tag nc-tag--cyan">📦 {{ batchInfo.plan_name || '批量计划' }}</span>
      <span>共 {{ batchInfo.total }} 条 ·</span>
      <span class="ok">完成 {{ batchInfo.counts?.succeeded || 0 }}</span>
      <span class="run">生成中 {{ batchInfo.counts?.running || 0 }}</span>
      <span>排队 {{ batchInfo.counts?.queued || 0 }}</span>
      <span class="bad">失败 {{ batchInfo.counts?.failed || 0 }}</span>
      <el-button size="small" text @click="clearBatchFilter">✕ 取消筛选</el-button>
    </div>

    <!-- ③ 主数据区 -->
    <div v-if="loading && !rows.length" class="empty nc-empty">加载中…</div>
    <div v-else-if="!rows.length" class="empty nc-empty">暂无生成任务</div>

    <template v-else>
      <!-- 表格视图（密度优先） -->
      <div v-if="view === 'table'" class="mc-table">
        <div class="tr head">
          <span class="c-thumb">缩略</span>
          <span class="c-name">名称 / 提示词</span>
          <span class="c-type">类型</span>
          <span class="c-st">状态</span>
          <span class="c-prog">进度</span>
          <span class="c-model">模型</span>
          <span class="c-time">耗时 / 创建</span>
          <span class="c-ops">操作</span>
        </div>
        <div v-for="t in rows" :key="t.task_id" class="tr" @click="openDetail(t)">
          <span class="c-thumb">
            <img v-if="t.thumbnail_url" :src="t.thumbnail_url" alt="" />
            <i v-else>{{ t.source === 'image' ? '🖼️' : '🎬' }}</i>
          </span>
          <span class="c-name">
            <b :title="t.name">{{ t.name || t.task_id.slice(0, 8) }}</b>
            <small :title="t.prompt_preview">{{ t.prompt_preview || '—' }}</small>
            <em v-if="t.batch_id" class="batch-tag" @click.stop="fBatch = t.batch_id; applyFilter()">
              📦 {{ t.batch_name || '批量计划' }}
            </em>
          </span>
          <span class="c-type"><i class="tk-type" :class="'tt-' + typeOf(t)">{{ TYPE_TXT[typeOf(t)] || '任务' }}</i></span>
          <span class="c-st"><i class="dot" :class="normStatus(t.status)" />{{ STATUS_TXT[t.status] || t.status }}</span>
          <span class="c-prog">
            <el-progress :percentage="pct(t)" :stroke-width="6"
                         :status="t.status === 'failed' ? 'exception' : (t.status === 'succeeded' ? 'success' : '')" />
          </span>
          <span class="c-model" :title="t.model_id">{{ t.model_id || '—' }}</span>
          <span class="c-time"><b>{{ durOf(t) || '—' }}</b><small>{{ fmtTime((t.created_at || 0) * 1000) }}</small></span>
          <span class="c-ops" @click.stop>
            <el-button size="small" text :disabled="!['queued', 'running'].includes(normStatus(t.status))"
                       @click="cancel(t)">取消</el-button>
            <el-button size="small" text :disabled="normStatus(t.status) === 'running'" @click="retry(t)">重试</el-button>
            <el-button size="small" text @click="adjustPriority(t, 1)">优先+</el-button>
          </span>
        </div>
      </div>

      <!-- 卡片视图（看图模式） -->
      <div v-else class="mc-cards">
        <div v-for="t in rows" :key="t.task_id" class="mc-card" @click="openDetail(t)">
          <div class="mc-media">
            <img v-if="t.thumbnail_url" :src="t.thumbnail_url" alt="" />
            <i v-else>{{ t.source === 'image' ? '🖼️' : '🎬' }}</i>
          </div>
          <div class="mc-meta">
            <b :title="t.name">{{ t.name || t.task_id.slice(0, 8) }}</b>
            <span class="dot-line"><i class="dot" :class="normStatus(t.status)" />{{ STATUS_TXT[t.status] || t.status }}</span>
            <el-progress :percentage="pct(t)" :stroke-width="6" />
            <small v-if="t.error_message" class="err" :title="t.error_message">⚠ {{ t.error_message }}</small>
          </div>
        </div>
      </div>

      <!-- 分页器 -->
      <div class="mc-pager">
        <el-button size="small" :disabled="page <= 1" @click="goPage(page - 1)">上一页</el-button>
        <span>第 {{ page }} 页 / 共 {{ Math.max(1, Math.ceil(total / size)) }} 页</span>
        <el-button size="small" :disabled="page * size >= total" @click="goPage(page + 1)">下一页</el-button>
      </div>
    </template>

    <!-- ④ 详情抽屉（默认关闭，仅在点击行/卡片时打开） -->
    <el-drawer v-model="drawerOpen" :title="current ? (current.name || '任务详情') : '任务详情'"
               size="480px" :with-header="true" :modal="true" direction="rtl" @closed="closeDetail">
      <div v-if="current" class="mc-drawer">
        <div class="dw-media">
          <img v-if="current.thumbnail_url" :src="current.thumbnail_url" alt="" />
          <i v-else>{{ current.source === 'image' ? '🖼️' : '🎬' }}</i>
        </div>
        <div class="dw-kv">
          <div><span>状态</span><b><i class="dot" :class="normStatus(current.status)" />{{ STATUS_TXT[current.status] || current.status }}</b></div>
          <div><span>类型</span><b>{{ TYPE_TXT[typeOf(current)] || current.task_type }}</b></div>
          <div><span>模型</span><b>{{ current.model_id || '—' }}</b></div>
          <div><span>优先级</span><b>{{ current.priority ?? 0 }}</b></div>
          <div><span>重试次数</span><b>{{ current.retry_count ?? 0 }}</b></div>
          <div><span>创建</span><b>{{ fmtTime((current.created_at || 0) * 1000) }}</b></div>
          <div v-if="current.params"><span>参数</span><b class="mono">{{ JSON.stringify(current.params) }}</b></div>
          <div v-if="current.error_message"><span>失败原因</span><b class="mono err">{{ current.error_message }}</b></div>
          <div v-if="current.prompt_preview"><span>提示词</span><b class="mono">{{ current.prompt_preview }}</b></div>
        </div>
        <VideoLogPanel :task-id="current.task_id" />
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.mc-kpi { display: flex; flex-wrap: wrap; gap: 10px; align-items: stretch; margin-bottom: 12px; }
.kpi {
  display: flex; align-items: center; gap: 8px; min-width: 108px; padding: 8px 12px;
  border-radius: 12px; background: color-mix(in srgb, var(--card) 70%, transparent);
  border: 1px solid color-mix(in srgb, var(--txt) 12%, transparent);
}
.kpi-body { display: flex; flex-direction: column; line-height: 1.25; }
.kpi-body b { font-size: 17px; color: var(--txt); font-variant-numeric: tabular-nums; }
.kpi-body small { font-size: 11px; color: var(--sub); }
.kpi-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--sub); flex: none; }
.kpi.ok .kpi-dot { background: var(--green); box-shadow: 0 0 0 3px color-mix(in srgb, var(--green) 25%, transparent); }
.kpi.bad .kpi-dot { background: #ff5a7a; box-shadow: 0 0 0 3px rgba(255, 90, 122, .25); }
.kpi-ops { margin-left: auto; display: flex; align-items: center; gap: 10px; }
.mc-auto { font-size: 12px; color: var(--sub); display: flex; align-items: center; gap: 4px; }

.mc-tools { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 10px; }
.mc-timeout {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px;
  padding: 9px 14px; border-radius: 12px;
  background: color-mix(in srgb, var(--blue) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--blue) 30%, transparent);
}
.mc-tt-label { font-size: 13px; font-weight: 600; color: var(--txt); }
.mc-tt-unit { font-size: 12px; color: var(--sub); }
.mc-tt-note { font-size: 12px; color: var(--sub); }
.mc-views { display: flex; gap: 2px; }
.mc-views button {
  border: 1px solid var(--line); background: transparent; color: var(--sub);
  border-radius: 8px; padding: 4px 10px; font-size: 12px; cursor: pointer;
}
.mc-views button.on { color: var(--txt); border-color: var(--pur); background: color-mix(in srgb, var(--pur) 12%, transparent); }
.mc-count { margin-left: auto; font-size: 12px; color: var(--sub); font-variant-numeric: tabular-nums; }

.mc-batch {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px; color: var(--sub);
  padding: 7px 12px; margin-bottom: 10px; border-radius: 10px;
  background: color-mix(in srgb, var(--blue) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--blue) 30%, transparent);
}
.mc-batch .ok { color: var(--green); }
.mc-batch .run { color: var(--blue); }
.mc-batch .bad { color: #ff5a7a; }

.mc-table { border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
.tr {
  display: grid;
  grid-template-columns: 46px minmax(180px, 2.2fr) 84px 86px minmax(90px, 1fr) minmax(90px, 1fr) 110px 150px;
  gap: 8px; align-items: center; padding: 7px 10px; font-size: 12px;
  border-bottom: 1px solid color-mix(in srgb, var(--txt) 8%, transparent);
}
.tr:last-child { border-bottom: none; }
.tr.head { background: color-mix(in srgb, var(--txt) 6%, transparent); color: var(--sub); font-weight: 600; }
.tr:not(.head) { cursor: pointer; }
.tr:not(.head):hover { background: color-mix(in srgb, var(--pur) 8%, transparent); }
.c-thumb { width: 38px; height: 38px; border-radius: 8px; overflow: hidden; background: var(--card-2); display: flex; align-items: center; justify-content: center; }
.c-thumb img { width: 100%; height: 100%; object-fit: cover; }
.c-name { display: flex; flex-direction: column; min-width: 0; }
.c-name b { color: var(--txt); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.c-name small { color: var(--sub); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 11px; }
.batch-tag { font-style: normal; font-size: 11px; color: var(--cyan, var(--blue)); cursor: pointer; }
.c-time { display: flex; flex-direction: column; }
.c-time small { color: var(--sub); font-size: 11px; }
.c-model { color: var(--sub); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.c-ops { display: flex; gap: 2px; justify-content: flex-end; }
.dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; margin-right: 5px; background: var(--sub); }
.dot.running { background: var(--blue); animation: mcPulse 1.4s infinite; }
.dot.succeeded { background: var(--green); }
.dot.failed { background: #ff5a7a; }
.dot.queued, .dot.cancelled { background: var(--sub); }
@keyframes mcPulse { 0%, 100% { opacity: 1 } 50% { opacity: .35 } }
.tk-type { font-style: normal; font-size: 11px; padding: 1px 7px; border-radius: 6px; background: color-mix(in srgb, var(--txt) 8%, transparent); }
.tt-video { color: var(--blue); } .tt-image { color: var(--pink); }
.tt-synth { color: var(--pur); } .tt-tts { color: var(--green); }

.mc-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 12px; }
.mc-card {
  border-radius: 14px; overflow: hidden; cursor: pointer;
  background: color-mix(in srgb, var(--card) 70%, transparent);
  border: 1px solid color-mix(in srgb, var(--txt) 12%, transparent);
}
.mc-media { height: 132px; background: var(--card-2); display: flex; align-items: center; justify-content: center; font-size: 30px; }
.mc-media img { width: 100%; height: 100%; object-fit: cover; }
.mc-meta { padding: 8px 10px; display: flex; flex-direction: column; gap: 5px; }
.mc-meta b { font-size: 13px; color: var(--txt); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dot-line { font-size: 12px; color: var(--sub); }
.err { color: #ff5a7a; font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.mc-pager { display: flex; align-items: center; justify-content: center; gap: 12px; margin-top: 14px; font-size: 12px; color: var(--sub); }
.mc-drawer { display: flex; flex-direction: column; gap: 12px; }
.dw-media { border-radius: 12px; overflow: hidden; background: var(--card-2); height: 200px; display: flex; align-items: center; justify-content: center; font-size: 44px; }
.dw-media img { width: 100%; height: 100%; object-fit: contain; }
.dw-kv { display: flex; flex-direction: column; gap: 6px; font-size: 12px; }
.dw-kv > div { display: flex; gap: 10px; }
.dw-kv span { flex: none; width: 68px; color: var(--sub); }
.dw-kv b { color: var(--txt); word-break: break-all; font-weight: 600; }
.mono { font-family: ui-monospace, Menlo, Consolas, monospace; font-weight: 400 !important; }
.empty { text-align: center; color: var(--sub); padding: 60px 0; }
</style>
