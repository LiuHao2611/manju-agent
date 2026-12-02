<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { useConfirm } from '../composables/useConfirm'
import { toast } from '../store'
import {
  t2iBatchGenerate, t2iBatchStatus, t2iBatchPause, t2iBatchResume, t2iCheckParams,
} from '../api'
import {
  validatePlan, downloadPlanTemplate, planFingerprint,
} from '../modules/batch/constants/planSchema'

// =====================================================================
// 生图计划批量下发（v1：仅文生图 t2i）
// 流程：下载模板 → 填写 → 导入 → 校验预览（含模板预检）→ 提交 → 依次执行 → 进度可视
// 关键语义（§2.3）：批量走 POST /t2i/batch-generate 直接入队，
//   不调用 /t2i/generate —— 后者有「资源独占」逻辑，会把前 N-1 条批量任务全部取消。
// =====================================================================

const router = useRouter()
const confirm = useConfirm()

const plan = ref(null)
const rawText = ref('')
const fileName = ref('')
const errors = ref([])
const warnings = ref([])
const tplIssues = ref({})
const submitting = ref(false)

const submitted = ref(null)      // { batch_id, plan_name, total }
const progress = ref(null)
const recent = ref([])
let ptimer = null

const LS_KEY = 'manju_batch_plans'
const MAX_FILE = 2 * 1024 * 1024

const STATUS_TXT = {
  queued: '排队中', running: '生成中', retrying: '重试中', processing: '生成中',
  succeeded: '已完成', failed: '失败', cancelled: '已取消',
}

// ---------------------------------------------------------------- 导入
function readFile(f) {
  if (!/\.json$/i.test(f.name)) {
    confirm.alertError({ title: '格式不支持', message: '仅支持 .json 计划文件。' })
    return
  }
  if (f.size > MAX_FILE) {
    confirm.alertError({ title: '文件过大', message: `计划文件需 ≤ 2MB（当前 ${(f.size / 1048576).toFixed(2)}MB）。` })
    return
  }
  const r = new FileReader()
  r.onload = () => parseText(String(r.result || ''), f.name)
  r.onerror = () => confirm.alertError({ title: '文件读取失败', message: '无法读取该文件，请确认文件未被占用。' })
  r.readAsText(f, 'UTF-8')
}
const onPick = (e) => { const f = e.target.files && e.target.files[0]; if (f) readFile(f); e.target.value = '' }
const onDrop = (e) => {
  e.preventDefault()
  const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]
  if (f) readFile(f)
}
const onDragOver = (e) => e.preventDefault()

function parseText(text, name) {
  let obj = null
  try {
    obj = JSON.parse(text)
  } catch (e) {
    confirm.alertError({
      title: 'JSON 解析失败',
      message: (e && e.message ? e.message : String(e)) + '\n\n请确认文件是 UTF-8 编码的合法 JSON（可用记事本另存为 UTF-8）。',
    })
    return
  }
  const r = validatePlan(obj)
  errors.value = r.errors
  warnings.value = r.warnings
  if (r.errors.length) {
    plan.value = null
    const head = r.errors.slice(0, 8)
      .map((x) => (x.index >= 0 ? `第 ${x.index + 1} 条 ` : '') + `${x.field}：${x.reason}`)
      .join('\n')
    confirm.alertError({
      title: `计划校验失败（${r.errors.length} 处）`,
      message: head + (r.errors.length > 8 ? `\n…等共 ${r.errors.length} 处` : ''),
    })
    return
  }
  plan.value = obj
  rawText.value = text
  fileName.value = name || ''
  submitted.value = null
  progress.value = null
  precheckTemplates()
}

// ---------------------------------------------------------------- 模板预检（check-params 红线）
async function precheckTemplates() {
  tplIssues.value = {}
  if (!plan.value) return
  const ids = [...new Set([
    (plan.value.defaults || {}).template_id,
    ...(plan.value.tasks || []).map((t) => t.template_id),
  ].filter(Boolean))]
  for (const id of ids) {
    try {
      const t = (plan.value.tasks || []).find((x) => x.template_id === id) || (plan.value.tasks || [])[0] || {}
      const d = plan.value.defaults || {}
      const r = await t2iCheckParams({
        template_id: id,
        prompt: t.prompt || '',
        negative: t.negative || d.negative || '',
        width: t.width || d.width,
        height: t.height || d.height,
        resolution: t.resolution || d.resolution || '',
        ratio: t.ratio || d.ratio || '',
        steps: t.steps || d.steps,
        cfg: t.cfg || d.cfg,
        seed: t.seed != null ? t.seed : d.seed,
      })
      if (r && r.issues && r.issues.length) tplIssues.value[id] = r.issues
    } catch (e) {
      // 预检失败降级为「无预检继续」，不阻断导入（console.warn + 弱提示）
      console.warn('[batch] check-params 预检失败（已降级）', e && e.message)
    }
  }
}
const issueCount = computed(() =>
  Object.values(tplIssues.value).reduce((a, b) => a + (b ? b.length : 0), 0))
const rowHasIssue = (t) => {
  const id = t.template_id || (plan.value.defaults || {}).template_id
  return !!(id && tplIssues.value[id] && tplIssues.value[id].length)
}

// ---------------------------------------------------------------- 预览表格
const rows = computed(() => {
  if (!plan.value || !Array.isArray(plan.value.tasks)) return []
  const d = plan.value.defaults || {}
  return plan.value.tasks.map((t, i) => ({
    i,
    name: t.name || `任务${i + 1}`,
    prompt: t.prompt || '',
    template_id: t.template_id || d.template_id || '',
    size: `${t.width || d.width || '-'}×${t.height || d.height || '-'}`,
    steps: t.steps ?? d.steps ?? '-',
    count: t.count ?? d.count ?? '-',
    err: (errors.value || []).filter((e) => e.index === i),
  }))
})

// ---------------------------------------------------------------- 提交
async function submit() {
  if (!plan.value) return
  const n = (plan.value.tasks || []).length
  const ok = await confirm.open({
    title: '提交批量生图计划',
    message: `共 ${n} 条任务，提交后进入全局队列依次执行（单并发）。\n\n` +
      `⚠️ 注意：文生图页手动点「生成」会取消本计划【包括正在执行那一条在内】的全部任务。\n\n` +
      `确定提交？`,
    confirmText: '提交执行',
    cancelText: '暂不提交',
  })
  if (!ok) return
  submitting.value = true
  try {
    const r = await t2iBatchGenerate({
      plan: plan.value,
      client_token: planFingerprint(rawText.value || JSON.stringify(plan.value)),
    })
    submitted.value = { batch_id: r.batch_id, plan_name: r.plan_name, total: r.total }
    pushRecent({ batch_id: r.batch_id, plan_name: r.plan_name, total: r.total })
    toast(`已提交 ${r.total} 条任务${r.idempotent ? '（幂等命中，未重复入队）' : ''}`)
    startProgress(r.batch_id)
  } catch (e) {
    confirm.alertError({ title: '提交失败', message: (e && e.message) || String(e) })
  } finally {
    submitting.value = false
  }
}

// ---------------------------------------------------------------- 进度
function startProgress(bid) {
  stopProgress()
  const tick = async () => {
    try { progress.value = await t2iBatchStatus(bid) } catch (e) { /* 轮询失败静默，下轮再试 */ }
  }
  tick()
  ptimer = setInterval(tick, 3000)
}
function stopProgress() { if (ptimer) { clearInterval(ptimer); ptimer = null } }
const pctOf = (p) => {
  if (!p || !p.total) return 0
  const done = (p.counts.succeeded || 0) + (p.counts.failed || 0) + (p.counts.cancelled || 0)
  return Math.round((done / p.total) * 100)
}

const doPause = async () => {
  if (!submitted.value) return
  try { await t2iBatchPause(submitted.value.batch_id); toast('计划已暂停（正在执行的一条会跑完）'); startProgress(submitted.value.batch_id) }
  catch (e) { confirm.alertError({ title: '暂停失败', message: (e && e.message) || String(e) }) }
}
const doResume = async () => {
  if (!submitted.value) return
  try { await t2iBatchResume(submitted.value.batch_id); toast('计划已恢复'); startProgress(submitted.value.batch_id) }
  catch (e) { confirm.alertError({ title: '恢复失败', message: (e && e.message) || String(e) }) }
}
const watchRecent = (item) => {
  submitted.value = { batch_id: item.batch_id, plan_name: item.plan_name, total: item.total }
  plan.value = null
  startProgress(item.batch_id)
}

// ---------------------------------------------------------------- 最近计划（刷新可恢复观察）
function loadRecent() {
  try { recent.value = JSON.parse(localStorage.getItem(LS_KEY) || '[]') } catch (e) { recent.value = [] }
}
function pushRecent(item) {
  const arr = [item, ...recent.value.filter((x) => x.batch_id !== item.batch_id)].slice(0, 5)
  recent.value = arr
  try { localStorage.setItem(LS_KEY, JSON.stringify(arr)) } catch (e) { /* 隐私模式忽略 */ }
}

const reset = () => {
  plan.value = null; rawText.value = ''; fileName.value = ''
  errors.value = []; warnings.value = []; tplIssues.value = {}
}

onMounted(loadRecent)
onUnmounted(stopProgress)
</script>

<template>
  <div class="page">
    <div class="page-head nc-page-head">
      <div>
        <h1 class="nc-title">📦 生图计划批量下发</h1>
        <p class="muted">JSON 计划文件导入 · 批量生图依次执行（v1 仅支持文生图 t2i）</p>
      </div>
      <div class="head-ops">
        <el-button size="small" @click="downloadPlanTemplate('min')">⬇ 极简模板</el-button>
        <el-button size="small" @click="downloadPlanTemplate('full')">⬇ 完整模板</el-button>
      </div>
    </div>

    <!-- A. 导入区 -->
    <div v-if="!plan && !submitted" class="bp-drop" @drop="onDrop" @dragover="onDragOver">
      <p class="bp-drop-ico">📄</p>
      <p>将 JSON 计划文件拖到此处，或
        <label class="bp-link">点击选择文件<input type="file" accept=".json" hidden @change="onPick" /></label>
      </p>
      <p class="muted small">仅支持 .json · ≤ 2MB · ≤ 500 条任务 · UTF-8 编码</p>
    </div>

    <!-- B. 预览区 -->
    <div v-if="plan && !submitted" class="bp-panel">
      <div class="bp-head">
        <b>{{ plan.plan_name }}</b>
        <span class="nc-tag">{{ plan.plan_type }}</span>
        <span class="muted">共 {{ (plan.tasks || []).length }} 条</span>
        <span class="muted">on_failure={{ plan.on_failure || 'continue' }}</span>
        <span v-if="fileName" class="muted small">{{ fileName }}</span>
        <el-button size="small" text class="bp-x" @click="reset">✕ 重新导入</el-button>
      </div>

      <div v-if="issueCount" class="bp-warn">
        ⚠ {{ Object.keys(tplIssues).length }} 个模板存在 {{ issueCount }} 项未注入参数，
        相关任务将按工作流内置值生成 —— 继续提交视为确认。
      </div>
      <div v-if="warnings.length" class="bp-warn bp-warn--soft">
        提示：{{ warnings.slice(0, 3).join('；') }}{{ warnings.length > 3 ? ' …' : '' }}
      </div>

      <div class="bp-table">
        <div class="btr bhead">
          <span>#</span><span>任务名</span><span>提示词</span><span>模板</span>
          <span>尺寸</span><span>步数</span><span>张数</span><span>状态</span>
        </div>
        <div v-for="r in rows" :key="r.i" class="btr" :class="{ bad: r.err.length, warn: rowHasIssue(r) }">
          <span>{{ r.i + 1 }}</span>
          <span :title="r.name">{{ r.name }}</span>
          <span class="bp-prompt" :title="r.prompt">{{ r.prompt }}</span>
          <span :title="r.template_id">{{ r.template_id || '—' }}</span>
          <span>{{ r.size }}</span>
          <span>{{ r.steps }}</span>
          <span>{{ r.count }}</span>
          <span>
            <i v-if="r.err.length" class="bad">✕ {{ r.err[0].reason }}</i>
            <i v-else-if="rowHasIssue(r)" class="warn">⚠ 模板硬编码</i>
            <i v-else class="ok">✓</i>
          </span>
        </div>
      </div>

      <div class="bp-submit">
        <el-button @click="reset">✋ 暂不提交</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">
          ▶ 提交执行（{{ (plan.tasks || []).length }} 条）
        </el-button>
      </div>
    </div>

    <!-- D. 计划进度 -->
    <div v-if="submitted" class="bp-panel">
      <div class="bp-head">
        <b>📦 {{ submitted.plan_name }}</b>
        <span class="muted">共 {{ submitted.total }} 条</span>
        <el-button size="small" @click="doPause">⏸ 暂停计划</el-button>
        <el-button size="small" @click="doResume">▶ 恢复计划</el-button>
        <el-button size="small" @click="router.push('/tasks')">去监控页</el-button>
        <el-button size="small" text @click="reset">＋ 新建计划</el-button>
      </div>
      <template v-if="progress">
        <el-progress :percentage="pctOf(progress)" :stroke-width="10" />
        <div class="bp-counts">
          <span class="ok">完成 {{ progress.counts.succeeded || 0 }}</span>
          <span class="run">生成中 {{ progress.counts.running || 0 }}</span>
          <span>排队 {{ progress.counts.queued || 0 }}</span>
          <span class="bad">失败 {{ progress.counts.failed || 0 }}</span>
          <span class="muted">已取消 {{ progress.counts.cancelled || 0 }}</span>
        </div>
        <div class="bp-items">
          <div v-for="it in progress.items" :key="it.task_id" class="bp-item">
            <i class="dot" :class="it.status" />
            <span class="nm">{{ it.index != null ? it.index + 1 : '-' }}. {{ it.name || it.task_id.slice(0, 8) }}</span>
            <span class="st">{{ STATUS_TXT[it.status] || it.status }}</span>
            <span v-if="it.error_message" class="err" :title="it.error_message">⚠ {{ it.error_message }}</span>
          </div>
        </div>
      </template>
      <div v-else class="muted small">进度加载中…</div>
    </div>

    <!-- 最近计划（刷新后可恢复观察） -->
    <div v-if="recent.length" class="bp-recent">
      <span class="muted small">最近提交：</span>
      <button v-for="it in recent" :key="it.batch_id" class="bp-chip" @click="watchRecent(it)">
        📦 {{ it.plan_name }} · {{ it.total }} 条
      </button>
    </div>
  </div>
</template>

<style scoped>
.head-ops { display: flex; gap: 8px; }
.bp-drop {
  border: 2px dashed color-mix(in srgb, var(--txt) 24%, transparent);
  border-radius: 16px; padding: 46px 20px; text-align: center; color: var(--sub);
  background: color-mix(in srgb, var(--card) 50%, transparent);
}
.bp-drop-ico { font-size: 40px; margin: 0 0 8px; }
.bp-link { color: var(--pur); cursor: pointer; text-decoration: underline; }
.small { font-size: 12px; }
.bp-panel {
  border-radius: 14px; padding: 14px; margin-top: 12px;
  background: color-mix(in srgb, var(--card) 70%, transparent);
  border: 1px solid color-mix(in srgb, var(--txt) 12%, transparent);
}
.bp-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.bp-head b { color: var(--txt); font-size: 15px; }
.bp-x { margin-left: auto; }
.bp-warn {
  font-size: 12px; padding: 7px 10px; border-radius: 8px; margin-bottom: 8px;
  color: #f5c542; background: rgba(245, 197, 66, .12);
  border: 1px solid rgba(245, 197, 66, .35);
}
.bp-warn--soft { color: var(--sub); background: color-mix(in srgb, var(--txt) 6%, transparent); border-color: var(--line); }
.bp-table { border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.btr {
  display: grid;
  grid-template-columns: 40px 130px minmax(160px, 2fr) 110px 96px 56px 56px 120px;
  gap: 8px; padding: 6px 10px; font-size: 12px; align-items: center;
  border-bottom: 1px solid color-mix(in srgb, var(--txt) 8%, transparent);
}
.btr:last-child { border-bottom: none; }
.bhead { background: color-mix(in srgb, var(--txt) 6%, transparent); color: var(--sub); font-weight: 600; }
.btr.bad { background: rgba(255, 90, 122, .10); }
.btr.warn { background: rgba(245, 197, 66, .10); }
.bp-prompt { color: var(--sub); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.btr i { font-style: normal; }
.btr .ok { color: var(--green); }
.btr .warn { color: #f5c542; }
.btr .bad { color: #ff5a7a; }
.bp-submit { display: flex; justify-content: flex-end; gap: 10px; margin-top: 12px; }
.bp-counts { display: flex; gap: 14px; font-size: 12px; margin: 8px 0; }
.bp-counts .ok { color: var(--green); }
.bp-counts .run { color: var(--blue); }
.bp-counts .bad { color: #ff5a7a; }
.bp-items { display: flex; flex-direction: column; gap: 4px; max-height: 300px; overflow: auto; }
.bp-item { display: flex; gap: 8px; align-items: center; font-size: 12px; color: var(--sub); }
.bp-item .nm { min-width: 160px; color: var(--txt); }
.bp-item .err { color: #ff5a7a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.dot { width: 7px; height: 7px; border-radius: 50%; background: var(--sub); flex: none; }
.dot.running, .dot.retrying, .dot.processing { background: var(--blue); }
.dot.succeeded { background: var(--green); }
.dot.failed { background: #ff5a7a; }
.bp-recent { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 14px; }
.bp-chip {
  border: 1px solid var(--line); background: transparent; color: var(--sub);
  border-radius: 999px; padding: 3px 12px; font-size: 12px; cursor: pointer;
}
.bp-chip:hover { color: var(--txt); border-color: var(--pur); }
</style>
