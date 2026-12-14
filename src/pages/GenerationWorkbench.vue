<template>
  <div class="gnw u2-root">
    <header class="gnw__top">
      <a class="gnw__brand" href="/v2"><b>万能短剧</b><span class="u2-mono">UI v2</span></a>
      <div class="gnw__crumb">
        <em>项目</em><em>/</em><strong>{{ projLabel }}</strong><em>/</em><span>生成</span>
      </div>
      <div class="u2-grow" />
      <div class="gnw__phase">
        <a :href="scriptHref">01 剧本</a>
        <a :href="boardHref">03 分镜</a>
        <span class="is-on">04 生成</span>
        <a :href="tlHref">06 后期</a>
      </div>
      <div class="u2-grow" />
      <a class="u2-btn u2-btn--ghost u2-btn--sm" href="/v2">返回</a>
    </header>

    <!-- 统计条 -->
    <div class="gnw__stats">
      <div v-for="s in STAT_CARDS" :key="s.key" class="gnw__stat">
        <b>{{ statValue(s.key) }}</b>
        <span>{{ s.label }}</span>
      </div>
      <div class="u2-grow" />
      <div class="gnw__redline">
        未确认不产生任何模型调用 · 生成由你手动触发
      </div>
    </div>

    <div class="gnw__body">
      <nav class="gnw__nav">
        <div class="gnw__hd">队列状态</div>
        <div
          v-for="f in FILTERS"
          :key="f.value"
          class="gnw__row"
          :class="{ 'is-on': filter === f.value }"
          @click="filter = f.value"
        >
          <span>{{ f.label }}</span>
          <span class="u2-mono u2-tiny u2-dim">{{ countOf(f.value) }}</span>
        </div>
      </nav>

      <main class="gnw__stage">
        <div class="gnw__head">
          <h1>生成队列</h1>
          <span class="u2-mono u2-tiny u2-dim">{{ visible.length }} 条</span>
          <div class="u2-grow" />
          <button class="u2-btn u2-btn--sm" :disabled="!shots.length" @click="openConfirm">从分镜提交</button>
        </div>

        <div class="gnw__scroll">
          <div v-if="loading" class="gnw__hint">正在读队列…</div>
          <div v-else-if="error" class="gnw__hint is-err">{{ error }}</div>
          <template v-else-if="visible.length">
            <article v-for="t in visible" :key="t.task_id" class="gnw__task">
              <div class="gnw__task-l">
                <span class="gnw__no">#{{ shotIndex(t.shot_id) }}</span>
                <b>{{ shotLabel(t.shot_id) }}</b>
                <span class="u2-tiny u2-dim">{{ t.recipe_snapshot }}</span>
              </div>
              <div class="gnw__task-m">
                <span class="u2-tag">{{ t.model_name }}</span>
                <span class="u2-tiny u2-dim">{{ t.shot_size || '未定' }} · {{ t.camera_move || '未定' }}</span>
              </div>
              <div class="gnw__task-r">
                <UiStatus :state="statusTone(t.status)" :label="statusLabel(t.status)" />
              </div>
              <div class="gnw__task-cost">
                <span class="u2-mono u2-tiny">￥{{ (t.cost_spent || 0).toFixed(2) }}</span>
                <span class="u2-tiny u2-dim">/ ￥{{ (t.cost_est || 0).toFixed(2) }}</span>
              </div>
              <div class="gnw__task-act">
                <button
                  v-if="t.status === 'draft'"
                  class="u2-btn u2-btn--sm u2-btn--primary"
                  @click="confirmOne(t.task_id)"
                >确认</button>
                <button
                  v-else-if="t.status === 'confirmed'"
                  class="u2-btn u2-btn--sm"
                  @click="move(t.task_id, 'queued')"
                >排入队列</button>
                <button
                  v-else-if="t.status === 'queued'"
                  class="u2-btn u2-btn--sm"
                  @click="move(t.task_id, 'running')"
                >手动开跑</button>
                <button
                  v-else-if="t.status === 'running'"
                  class="u2-btn u2-btn--sm"
                  @click="move(t.task_id, 'qc')"
                >交质检</button>
                <button
                  v-else-if="t.status === 'qc'"
                  class="u2-btn u2-btn--sm u2-btn--primary"
                  @click="move(t.task_id, 'done')"
                >通过</button>
                <button
                  v-else-if="['failed', 'needs_human', 'cancelled'].includes(t.status)"
                  class="u2-btn u2-btn--sm"
                  @click="retry(t.task_id)"
                >重试</button>
                <span v-else class="u2-tiny u2-dim">—</span>
              </div>
            </article>
          </template>

          <!-- 空状态 -->
          <div v-else class="gnw__empty">
            <div class="u2-empty">
              <h4>{{ filter === 'all' ? '队列还是空的' : '这个状态下没有任务' }}</h4>
              <p>从分镜里挑几个镜头提交。提交前会先让你确认范围、模型和成本。</p>
              <button class="u2-btn u2-btn--solid" :disabled="!shots.length" @click="openConfirm">
                从分镜提交
              </button>
            </div>
          </div>
        </div>
      </main>
    </div>

    <GenerationConfirmModal
      v-if="confirmOpen"
      :project-id="pid"
      :shot-ids="selectedShotIds"
      @cancel="confirmOpen = false"
      @confirmed="onConfirmed"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import UiStatus from '../components/ui/UiStatus.vue'
import GenerationConfirmModal from '../modules/generation/GenerationConfirmModal.vue'
import { get, post } from '../api.js'
import { fetchTree, fetchEpisode } from '../modules/script/api.js'
import { fetchShots } from '../modules/storyboard/api.js'
import { humanizeShotError } from '../modules/storyboard/api.js'

const route = useRoute()
const pid = computed(() => String(route.params.id || ''))
const scriptHref = computed(() => `/projects/${pid.value}/script`)
const boardHref = computed(() => `/projects/${pid.value}/storyboard`)
const tlHref = computed(() => `/projects/${pid.value}/timeline`)
const projLabel = ref('项目 ' + pid.value.slice(0, 8))

const STAT_CARDS = [
  { key: 'pending_confirm', label: '待确认' },
  { key: 'queued', label: '排队中' },
  { key: 'running', label: '运行中' },
  { key: 'done', label: '已完成' },
  { key: 'cost_spent', label: '已耗成本' },
]
const FILTERS = [
  { value: 'all', label: '全部' },
  { value: 'draft', label: '待确认' },
  { value: 'confirmed', label: '已确认' },
  { value: 'queued', label: '排队中' },
  { value: 'running', label: '运行中' },
  { value: 'qc', label: '质检' },
  { value: 'done', label: '已完成' },
  { value: 'failed', label: '失败' },
]

const tasks = ref([])
const stats = ref({})
const shots = ref([])
const filter = ref('all')
const loading = ref(true)
const error = ref('')
const confirmOpen = ref(false)
const selectedShotIds = ref([])

const visible = computed(() =>
  filter.value === 'all' ? tasks.value : tasks.value.filter((t) => t.status === filter.value)
)

function statValue(key) {
  if (key === 'cost_spent') return '￥' + (stats.value?.cost_spent || 0).toFixed(2)
  const v = stats.value?.by_status?.[key]
  return v ? v.count : 0
}

function countOf(f) {
  if (f === 'all') return tasks.value.length
  return tasks.value.filter((t) => t.status === f).length
}

function shotIndex(sid) {
  const i = shots.value.findIndex((s) => s.shot_id === sid)
  return i < 0 ? '?' : shots.value[i].index
}

function shotLabel(sid) {
  const s = shots.value.find((x) => x.shot_id === sid)
  return s ? `镜 ${s.index} · ${s.shot_size || '未定'}` : sid.slice(0, 10)
}

function statusTone(s) {
  return ({ draft: 'draft', confirmed: 'review', queued: 'run', running: 'run',
    qc: 'review', done: 'ready', failed: 'fail', needs_human: 'fail', cancelled: 'lock' })[s] || 'draft'
}
function statusLabel(s) {
  return ({ draft: '待确认', confirmed: '已确认', queued: '排队中', running: '运行中',
    qc: '质检中', done: '已完成', failed: '失败', needs_human: '需人工', cancelled: '已取消' })[s] || s
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [list, st] = await Promise.all([
      get(`/projects/${pid.value}/gen-tasks`),
      get(`/projects/${pid.value}/gen-stats`),
    ])
    tasks.value = list || []
    stats.value = st || {}
    await loadShots()
  } catch (e) {
    error.value = humanizeShotError(e)
  } finally {
    loading.value = false
  }
}

async function loadShots() {
  try {
    const tree = await fetchTree(pid.value)
    const ep = tree[0]?.episodes?.[0]
    if (!ep) return
    const detail = await fetchEpisode(ep.episode_id)
    const sc = detail.scenes?.[0]
    if (sc) shots.value = await fetchShots(sc.scene_id)
  } catch (e) { /* 镜头读不到不阻断队列 */ }
}

async function confirmOne(id) {
  try {
    await post(`/gen-tasks/${id}/confirm`, { user: 'local' })
    await load()
  } catch (e) { error.value = humanizeShotError(e) }
}

async function move(id, to) {
  try {
    await post(`/gen-tasks/${id}/transition`, { to })
    await load()
  } catch (e) { error.value = humanizeShotError(e) }
}

async function retry(id) {
  try {
    await post(`/gen-tasks/${id}/retry`, { user: 'local' })
    await load()
  } catch (e) { error.value = humanizeShotError(e) }
}

function openConfirm() {
  // 默认选中全部未提交过的镜头
  const submitted = new Set(tasks.value.map((t) => t.shot_id))
  selectedShotIds.value = shots.value.filter((s) => !submitted.has(s.shot_id)).map((s) => s.shot_id)
  if (!selectedShotIds.value.length) selectedShotIds.value = shots.value.map((s) => s.shot_id)
  confirmOpen.value = true
}

async function onConfirmed() {
  confirmOpen.value = false
  await load()
}

onMounted(load)
</script>

<style scoped>
.gnw {
  position: fixed; inset: 0; z-index: 3300;
  display: flex; flex-direction: column;
  background: var(--u2-void); color: var(--u2-ink);
  font-family: var(--u2-f-ui);
}
.gnw__top {
  display: flex; align-items: center; gap: 14px;
  height: 46px; flex: none; padding: 0 14px;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.gnw__brand { display: flex; align-items: baseline; gap: 8px; }
.gnw__brand b { font-size: 13px; font-weight: 600; }
.gnw__brand span { font-size: 9px; color: var(--u2-ink-4); }
.gnw__crumb { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--u2-ink-2); }
.gnw__crumb em { font-style: normal; color: var(--u2-ink-4); }
.gnw__crumb strong { color: var(--u2-ink); font-weight: 500; }
.gnw__phase { display: flex; height: 26px; border: 1px solid var(--u2-line); border-radius: 2px; overflow: hidden; background: var(--u2-void); }
.gnw__phase > * { display: flex; align-items: center; padding: 0 9px; font-size: 11px; color: var(--u2-ink-3); border-right: 1px solid var(--u2-line); white-space: nowrap; }
.gnw__phase > *:last-child { border-right: none; }
.gnw__phase .is-on { background: var(--u2-raise); color: var(--u2-ink); }

.gnw__stats {
  display: flex; align-items: center; gap: 22px;
  padding: 9px 18px; flex: none;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.gnw__stat { display: flex; align-items: baseline; gap: 6px; }
.gnw__stat b { font-family: var(--u2-f-mono); font-size: 16px; font-weight: 400; }
.gnw__stat span { font-size: 10px; color: var(--u2-ink-4); }
.gnw__redline { font-size: 10.5px; color: var(--u2-primary); }

.gnw__body { flex: 1; min-height: 0; display: grid; grid-template-columns: 178px 1fr; }
.gnw__nav { background: var(--u2-surface); border-right: 1px solid var(--u2-line); padding: 12px 8px; }
.gnw__hd { padding: 0 8px 8px; font-size: 10px; letter-spacing: 0.1em; color: var(--u2-ink-4); text-transform: uppercase; }
.gnw__row {
  display: flex; align-items: center; gap: 8px;
  height: 30px; padding: 0 8px; border-radius: 2px;
  color: var(--u2-ink-2); font-size: 12.5px; cursor: pointer;
}
.gnw__row:hover { background: var(--u2-panel); }
.gnw__row.is-on { background: var(--u2-raise); color: var(--u2-ink); }
.gnw__row > span:first-child { flex: 1; }

.gnw__stage { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.gnw__head {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 16px; flex: none;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.gnw__head h1 { font-size: 14px; font-weight: 600; }
.gnw__scroll { flex: 1; min-height: 0; overflow-y: auto; }
.gnw__hint { padding: 40px 20px; font-size: 12px; color: var(--u2-ink-3); }
.gnw__hint.is-err { color: var(--u2-rose); }
.gnw__empty { padding-top: 8vh; display: flex; justify-content: center; }

.gnw__task {
  display: grid;
  grid-template-columns: 2.2fr 1.5fr 90px 110px 90px;
  gap: 12px; align-items: center;
  padding: 11px 16px;
  border-bottom: 1px solid var(--u2-line);
}
.gnw__task:hover { background: var(--u2-panel); }
.gnw__task-l { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.gnw__task-l b { font-size: 12px; font-weight: 500; }
.gnw__no { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-ink-4); }
.gnw__task-m { display: flex; flex-direction: column; gap: 3px; }
.gnw__task-cost { display: flex; flex-direction: column; }
.gnw__task-act { display: flex; justify-content: flex-end; }

@media (max-width: 1100px) {
  .gnw__task { grid-template-columns: 2fr 1fr 80px 90px; }
  .gnw__task-cost { display: none; }
}
</style>
