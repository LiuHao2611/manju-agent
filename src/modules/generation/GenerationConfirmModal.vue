<template>
  <div class="gcm">
    <div class="gcm__mask" @click.self="$emit('cancel')">
      <div class="gcm__box" role="dialog" aria-modal="true" aria-labelledby="gcm-title">
        <header class="gcm__head">
          <h2 id="gcm-title">提交前确认</h2>
          <span class="u2-tag u2-tag--warn">未确认不产生任何调用</span>
          <div class="u2-grow" />
          <button class="gcm__x" aria-label="关闭" @click="$emit('cancel')">×</button>
        </header>

        <div v-if="loading" class="gcm__load">正在算配方与成本…</div>
        <div v-else-if="error" class="gcm__load is-err">{{ error }}</div>
        <template v-else-if="plan">
          <div class="gcm__scroll">
            <!-- 范围 -->
            <section class="gcm__sec">
              <h4>范围</h4>
              <div class="gcm__range">
                <div><b>{{ plan.summary.shot_count }}</b><span>镜头</span></div>
                <div><b>{{ (plan.summary.total_duration_ms / 1000).toFixed(1) }}s</b><span>总时长</span></div>
                <div><b>16:9</b><span>画幅</span></div>
                <div><b>1080p</b><span>分辨率</span></div>
              </div>
              <div class="gcm__shots">
                <span v-for="s in plan.shots" :key="s.shot_id" class="u2-tag">
                  镜 {{ s.index }} · {{ (s.duration_ms / 1000).toFixed(1) }}s
                </span>
              </div>
              <p v-if="hasExisting" class="gcm__warn">
                有镜头已有未完成任务，确认后会再建一条；请在队列里避免重复排队。
              </p>
            </section>

            <!-- 模型：可逐项改 -->
            <section class="gcm__sec">
              <h4>模型 <span class="u2-tiny u2-dim">可逐项改</span></h4>
              <div v-for="s in plan.shots" :key="s.shot_id" class="gcm__model">
                <span class="gcm__model-name">镜 {{ s.index }}</span>
                <select class="u2-select" :value="s.model_name" @change="setModel(s.shot_id, $event)">
                  <option v-for="m in MODELS" :key="m.value" :value="m.value">{{ m.label }}</option>
                </select>
                <span class="u2-tiny u2-dim">{{ modelReason(s.model_name) }}</span>
              </div>
            </section>

            <!-- 参考 -->
            <section class="gcm__sec">
              <h4>参考摘要</h4>
              <div v-for="s in plan.shots" :key="s.shot_id" class="gcm__ref">
                <span class="gcm__ref-k">镜 {{ s.index }}</span>
                <span>{{ s.recipe_summary }}</span>
                <span class="u2-tiny" :class="s.qc_status === 'pass' ? 'gcm__ok' : 'gcm__dim'">
                  {{ s.qc_status === 'pass' ? '质检通过' : '质检未过' }}
                </span>
              </div>
            </section>

            <!-- 成本 -->
            <section class="gcm__sec">
              <h4>成本</h4>
              <div class="gcm__cost">
                <div><span>预计</span><b>￥{{ plan.summary.cost_est.toFixed(2) }}</b></div>
                <div><span>最坏（含重试）</span><b>￥{{ plan.summary.cost_worst.toFixed(2) }}</b></div>
                <div><span>本月已耗</span><b>￥{{ plan.summary.cost_spent_this_month.toFixed(2) }}</b></div>
              </div>
              <p v-if="plan.summary.over_threshold" class="gcm__warn">
                本次加上已耗会超过阈值，确认前请再想一下。
              </p>
            </section>

            <!-- 质检 -->
            <section class="gcm__sec">
              <h4>将执行的检查</h4>
              <div class="gcm__qcs">
                <span v-for="q in plan.qc_checks" :key="q.key" class="u2-tag">{{ q.label }}</span>
              </div>
            </section>
          </div>

          <footer class="gcm__foot">
            <div class="gcm__notice">{{ plan.notice }}</div>
            <div class="u2-grow" />
            <button class="u2-btn" @click="$emit('cancel')">再想想</button>
            <button class="u2-btn u2-btn--solid" :disabled="!plan.shots.length" @click="confirm">
              确认提交 {{ plan.shots.length }} 镜
            </button>
          </footer>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { post } from '../../api.js'

const props = defineProps({
  projectId: { type: String, required: true },
  shotIds: { type: Array, required: true },
})
const emit = defineEmits(['cancel', 'confirmed'])

const MODELS = [
  { value: 'seedance-2.0-mini', label: 'Seedance 2.0 mini', reason: '便宜，适合先出草稿' },
  { value: 'seedance-2.0-pro', label: 'Seedance 2.0 pro', reason: '贵一些，运动更稳' },
  { value: 'wan-2.2', label: 'WAN 2.2', reason: '本地部署，不花积分' },
]

const plan = ref(null)
const loading = ref(true)
const error = ref('')
const overrides = ref({})

const hasExisting = computed(() => plan.value?.shots?.some((s) => s.existing_task))

function modelReason(v) {
  return MODELS.find((m) => m.value === v)?.reason || ''
}

function setModel(shotId, e) {
  overrides.value = { ...overrides.value, [shotId]: e.target.value }
  const s = plan.value.shots.find((x) => x.shot_id === shotId)
  if (s) s.model_name = e.target.value
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    plan.value = await post(`/projects/${props.projectId}/gen-preview`, {
      shot_ids: props.shotIds,
    })
  } catch (e) {
    error.value = e?.message || '算不出来，请重试'
  } finally {
    loading.value = false
  }
}

async function confirm() {
  // 只创建 draft 并人工确认，绝不自动排队/运行/调用模型
  try {
    const created = []
    for (const s of plan.value.shots) {
      const task = await post(`/projects/${props.projectId}/gen-tasks`, {
        shot_id: s.shot_id,
        model_name: overrides.value[s.shot_id] || s.model_name,
        cost_est: s.cost_est,
      })
      created.push(task)
    }
    emit('confirmed', created)
  } catch (e) {
    error.value = e?.message || '建任务失败'
  }
}

onMounted(load)
</script>

<style scoped>
.gcm__mask {
  position: fixed; inset: 0; z-index: 4000;
  background: rgba(0, 0, 0, 0.72);
  display: grid; place-items: center;
}
.gcm__box {
  width: min(620px, 92vw);
  max-height: 86vh;
  display: flex; flex-direction: column;
  background: var(--u2-surface);
  border: 1px solid var(--u2-line-2);
  border-radius: var(--u2-r-card);
}
.gcm__head {
  display: flex; align-items: center; gap: 10px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--u2-line);
}
.gcm__head h2 { font-size: 15px; font-weight: 600; }
.gcm__x {
  border: none; background: none; color: var(--u2-ink-3);
  font-size: 18px; cursor: pointer; line-height: 1;
}
.gcm__x:hover { color: var(--u2-ink); }
.gcm__load { padding: 40px; font-size: 12px; color: var(--u2-ink-3); }
.gcm__load.is-err { color: var(--u2-rose); }
.gcm__scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 4px 18px 10px; }
.gcm__sec { padding: 12px 0; border-bottom: 1px solid var(--u2-line); }
.gcm__sec:last-child { border-bottom: none; }
.gcm__sec h4 {
  display: flex; align-items: baseline; gap: 8px;
  font-size: 11px; font-weight: 600; color: var(--u2-ink-2); margin-bottom: 8px;
}
.gcm__range { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.gcm__range div { display: flex; flex-direction: column; gap: 2px; }
.gcm__range b { font-family: var(--u2-f-mono); font-size: 15px; font-weight: 400; }
.gcm__range span { font-size: 10px; color: var(--u2-ink-4); }
.gcm__shots, .gcm__qcs { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 9px; }
.gcm__warn {
  margin-top: 8px; font-size: 11px; color: var(--u2-amber); line-height: 1.7;
}
.gcm__model { display: grid; grid-template-columns: 52px 160px 1fr; gap: 8px; align-items: center; margin-bottom: 6px; }
.gcm__model-name { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-ink-3); }
.gcm__ref { display: grid; grid-template-columns: 52px 1fr auto; gap: 8px; font-size: 11px; padding: 3px 0; }
.gcm__ref-k { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-ink-3); }
.gcm__ok { color: var(--u2-primary); }
.gcm__dim { color: var(--u2-ink-4); }
.gcm__cost { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.gcm__cost div { display: flex; flex-direction: column; gap: 2px; }
.gcm__cost span { font-size: 10px; color: var(--u2-ink-4); }
.gcm__cost b { font-family: var(--u2-f-mono); font-size: 13px; font-weight: 400; }

.gcm__foot {
  display: flex; align-items: center; gap: 8px;
  padding: 12px 18px;
  border-top: 1px solid var(--u2-line);
}
.gcm__notice { font-size: 10px; color: var(--u2-ink-4); max-width: 240px; line-height: 1.5; }
</style>
