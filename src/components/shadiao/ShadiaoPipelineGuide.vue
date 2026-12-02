<script setup>
// 制作向导（设计文档 §3.4 / §8.3 / §8.6）+ V1.0 一键成片（§6 渲染管线 / §9）
// 8 步垂直步骤条 + 步骤卡 + 红线提示 + 六路线对比 + 三手法/景别映射表 + 渲染区
import { ref, computed, reactive, onUnmounted } from 'vue'
import { SHADIAO_PIPELINE_STEPS, SHADIAO_ANIM_ROUTES, SHADIAO_MOTION_TECHNIQUES, SHADIAO_SHOT_SCALE } from '../../data/pipelineRoutes'
import { shadiaoPipelineDone, shadiaoStoryboards, copyText, injectRigsToRows } from '../../composables/useShadiaoData'
import { shadiaoRenderApi } from '../../api'
import ShadiaoStepCard from './ShadiaoStepCard.vue'

// §8.6 景别→关键帧模板（与渲染管线 keyframes 模型一致，复制即用）
const SHADIAO_KF_TEMPLATES = [
  { id: 'wide', label: '远景/全景 · 静止', hint: '初始 100%，镜头不动（真片 99% 静止）',
    json: '[{"t":0,"prop":"scale","value":1.0},{"t":1,"prop":"scale","value":1.0}]' },
  { id: 'medium', label: '中景 · 渐进推近', hint: '初始 120%，Ken Burns 慢推至 140%',
    json: '[{"t":0,"prop":"scale","value":1.2},{"t":1,"prop":"scale","value":1.4,"ease":"linear"}]' },
  { id: 'close', label: '近景/特写 · 推近+微抖', hint: '初始 150%，推近 160% 后回弹，±6px 手持微抖',
    json: '[{"t":0,"prop":"scale","value":1.5},{"t":0.5,"prop":"scale","value":1.6,"ease":"easeOut"},{"t":1,"prop":"scale","value":1.5},{"t":0,"prop":"shake","value":0},{"t":1,"prop":"shake","value":6}]' },
  { id: 'pullback', label: '拉远 · 反向退镜', hint: '初始 140%，缓慢拉回 100%',
    json: '[{"t":0,"prop":"scale","value":1.4},{"t":1,"prop":"scale","value":1.0,"ease":"linear"}]' },
]
async function copyKf(tmpl) {
  try {
    await copyText(tmpl.json)
    tmpl.copied = true
    setTimeout(() => { tmpl.copied = false }, 1500)
  } catch (e) {
    // copyText 内部已降级，静默
  }
}

// 响应式副本：运行时修改 s.done 必须触发重渲染（直接改导入常量无响应性 → 进度/步骤条不刷新）
const steps = reactive(SHADIAO_PIPELINE_STEPS.map((s) => ({ ...s })))
const activeIdx = ref(0)
const activeStep = computed(() => steps[activeIdx.value])

const doneCount = computed(() => steps.filter((s) => s.done).length)

function toggleDone(stepNo) {
  const s = steps.find((x) => x.step === stepNo)
  if (!s) return
  s.done = !s.done
  shadiaoPipelineDone.steps[String(stepNo)] = s.done
}

// 持久化还原
steps.forEach((s) => { s.done = !!shadiaoPipelineDone.steps[String(s.step)] })

// ================= V1.0 一键成片（渲染管线） =================
const drafts = computed(() => (shadiaoStoryboards.items || []).filter((s) => (s.rows || []).length > 0))
const selectedDraftId = ref('')
const selectedComposition = ref('default')
const compositions = ref([])
const renderState = ref('idle') // idle | syncing | queued | running | succeeded | failed | cancelled
const renderProgress = ref(0)
const renderId = ref('')
const resultUrl = ref('')
const renderError = ref('')
let pollTimer = null

const renderBusy = computed(() => ['syncing', 'queued', 'running'].includes(renderState.value))
const canRender = computed(() => drafts.value.length > 0 && !renderBusy.value)

async function loadCompositions() {
  try {
    const d = await shadiaoRenderApi.listCompositions()
    compositions.value = d?.compositions || []
    if (compositions.value.length && !compositions.value.find((c) => c.id === selectedComposition.value)) {
      selectedComposition.value = compositions.value[0].id
    }
  } catch (e) {
    // 后端未就绪时保持默认组合（列表加载失败不阻断）
    compositions.value = [{ id: 'default', name: '拼贴动画 · 默认', desc: '' }]
  }
}

async function startRender() {
  const draft = drafts.value.find((s) => s.id === selectedDraftId.value)
  if (!draft) { renderError.value = '请先选择一个含分镜的草稿'; return }
  renderState.value = 'syncing'
  renderError.value = ''
  resultUrl.value = ''
  renderProgress.value = 0
  try {
    injectRigsToRows(draft.rows) // §8.8 拼装角色 rig 注入（@引用匹配 shadiao_rigs）
    const sb = await shadiaoRenderApi.syncStoryboard(draft.title, draft.rows)
    const rid = await shadiaoRenderApi.createRender(sb.storyboardId, selectedComposition.value)
    renderId.value = rid.render.renderId || rid.renderId
    renderState.value = 'queued'
    pollRender()
  } catch (e) {
    renderState.value = 'failed'
    renderError.value = e?.message || String(e)
  }
}

async function pollRender() {
  stopPoll()
  try {
    const d = await shadiaoRenderApi.getRender(renderId.value)
    const r = d?.render || {}
    renderProgress.value = Number(r.progress) || 0
    renderState.value = r.status || 'running'
    renderError.value = r.errorMessage || ''
    resultUrl.value = r.resultUrl || ''
    if (r.status === 'queued' || r.status === 'running') {
      pollTimer = setTimeout(pollRender, 1200)
    }
  } catch (e) {
    renderState.value = 'failed'
    renderError.value = e?.message || String(e)
  }
}

function stopPoll() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
}

async function cancelRender() {
  if (!renderId.value) return
  try {
    await shadiaoRenderApi.cancelRender(renderId.value)
    renderState.value = 'cancelled'
    stopPoll()
  } catch (e) {
    renderError.value = e?.message || String(e)
  }
}

function resetRender() {
  stopPoll()
  renderState.value = 'idle'
  renderProgress.value = 0
  renderId.value = ''
  resultUrl.value = ''
  renderError.value = ''
}

onUnmounted(stopPoll)
loadCompositions()
</script>

<template>
  <div class="sd-guide">
    <div class="sd-redline">
      ⛔ <b>红线</b>：纯手搓零模型调用（V0.1）；禁止影视截图 / 真人表情包 / 明星脸 / IP 造型 / 恶搞政治人物；素材只收 CC0 / 可商用 / 自制。
    </div>

    <div class="sd-guide-head">
      <span>已完成 {{ doneCount }} / {{ steps.length }} 步</span>
      <div class="sd-guide-progress"><i :style="{ width: (doneCount / steps.length) * 100 + '%' }"></i></div>
    </div>

    <div class="sd-guide-body">
      <!-- 左侧步骤条 -->
      <aside class="sd-steps">
        <button
          v-for="(s, i) in steps" :key="s.step"
          class="sd-step-tab" :class="{ active: i === activeIdx, done: s.done }"
          @click="activeIdx = i"
        >
          <span class="sd-tab-no">{{ s.done ? '✓' : s.step }}</span>
          <span class="sd-tab-t">{{ s.title }}</span>
        </button>
      </aside>

      <!-- 右侧详情 -->
      <div class="sd-guide-main">
        <ShadiaoStepCard :step="activeStep" @toggle="toggleDone" />

        <!-- 步骤4 附加：三手法 + 景别映射（设计文档 §8.3 / §8.6） -->
        <template v-if="activeStep.step === 4">
          <section class="sd-sub-sec">
            <h4>🦴 部位动效三手法（人物/场景局部动起来）</h4>
            <table class="sd-tbl">
              <thead><tr><th>手法</th><th>工具</th><th>成本</th><th>效果</th><th>适用</th><th>推荐</th></tr></thead>
              <tbody>
                <tr v-for="t in SHADIAO_MOTION_TECHNIQUES" :key="t.technique">
                  <td><b>{{ t.technique }}</b></td><td>{{ t.tools }}</td><td>{{ t.cost }}</td><td>{{ t.effect }}</td><td>{{ t.use }}</td>
                  <td>{{ t.recommend ? '✅' : '—' }}</td>
                </tr>
              </tbody>
            </table>
          </section>

          <section class="sd-sub-sec">
            <h4>🎥 景别 ↔ 初始缩放映射（镜头近景/远景操作）</h4>
            <table class="sd-tbl">
              <thead><tr><th>景别</th><th>初始缩放</th><th>构图要点</th></tr></thead>
              <tbody>
                <tr v-for="s in SHADIAO_SHOT_SCALE" :key="s.shot">
                  <td><b>{{ s.shot }}</b></td><td>{{ s.scale }}</td><td>{{ s.compose }}</td>
                </tr>
              </tbody>
            </table>
            <p class="sd-note">运镜默认 Ken Burns 推近（100%→140%）；每镜头按景别设置初始缩放后，再打缩放关键帧。切换景别 = 改初始缩放 + 调整构图框。</p>
          </section>

          <section class="sd-sub-sec">
            <h4>📋 关键帧模板（按景别复制即用 · keyframes 格式 [{t,prop,value,ease}]）</h4>
            <table class="sd-tbl">
              <thead><tr><th>场景</th><th>keyframes 模板</th><th>操作</th></tr></thead>
              <tbody>
                <tr v-for="tmpl in SHADIAO_KF_TEMPLATES" :key="tmpl.id">
                  <td><b>{{ tmpl.label }}</b><br><span class="sd-dim">{{ tmpl.hint }}</span></td>
                  <td><code class="sd-code">{{ tmpl.json }}</code></td>
                  <td><button class="sd-btn ghost small" @click="copyKf(tmpl)">📋 复制</button></td>
                </tr>
              </tbody>
            </table>
            <p class="sd-note">拼装器/场景工程已按此格式存 rig.keyframes；渲染管线按 rig+keyframes 逐帧合成（§8.8）。切换景别 = 换模板 + 改初始缩放。</p>
          </section>
        </template>
      </div>
    </div>

    <!-- 六路线对比 -->
    <section class="sd-sub-sec">
      <h4>🧭 动效六路线对比（选型参考）</h4>
      <table class="sd-tbl">
        <thead><tr><th>路线</th><th>成本</th><th>批量</th><th>用途</th><th>推荐</th></tr></thead>
        <tbody>
          <tr v-for="r in SHADIAO_ANIM_ROUTES" :key="r.route">
            <td><b>{{ r.route }}</b></td><td>{{ r.cost }}</td><td>{{ r.batch }}</td><td>{{ r.use }}</td>
            <td>{{ r.recommend ? '✅' : '—' }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- V1.0 一键成片（渲染管线） -->
    <section class="sd-sub-sec sd-render-sec">
      <h4>🎬 一键成片（V1.0 渲染管线 · 纯本地 ffmpeg 拼贴，零模型调用）</h4>
      <p class="sd-note">选择分镜草稿与合成组合，后端按 <code>场景铺底 → 角色/表情/特效叠加 → 花字字幕 → 转场 → 音效/BGM</code> 自动合成 mp4。</p>

      <div class="sd-render-row">
        <label>分镜草稿</label>
        <select v-model="selectedDraftId" :disabled="renderBusy">
          <option value="" disabled>— 选择草稿（共 {{ drafts.length }} 个有分镜）—</option>
          <option v-for="d in drafts" :key="d.id" :value="d.id">
            {{ d.title }}（{{ (d.rows || []).length }} 镜 · {{ d.updatedAt ? new Date(d.updatedAt).toLocaleString() : '' }}）
          </option>
        </select>
        <label>合成组合</label>
        <select v-model="selectedComposition" :disabled="renderBusy">
          <option v-for="c in compositions" :key="c.id" :value="c.id">{{ c.name }}</option>
        </select>
        <button class="sd-btn primary" :disabled="!canRender" @click="startRender">
          {{ renderState === 'syncing' ? '同步中…' : '▶ 一键成片' }}
        </button>
        <button v-if="renderBusy" class="sd-btn ghost" @click="cancelRender">✕ 取消</button>
        <button v-if="['succeeded','failed','cancelled'].includes(renderState)" class="sd-btn ghost" @click="resetRender">↺ 重置</button>
      </div>

      <div v-if="renderBusy || ['succeeded','failed','cancelled'].includes(renderState)" class="sd-render-progress">
        <span>状态：{{ { syncing: '同步草稿…', queued: '排队中…', running: '合成中…', succeeded: '已完成 ✅', failed: '失败 ❌', cancelled: '已取消' }[renderState] }}</span>
        <div class="sd-bar"><i :style="{ width: (renderProgress || 0) + '%' }"></i></div>
        <span class="sd-pct">{{ Math.round(renderProgress || 0) }}%</span>
      </div>

      <p v-if="renderError" class="sd-err">{{ renderError }}</p>

      <div v-if="resultUrl" class="sd-result">
        <video :src="resultUrl" controls playsinline style="width:100%;border-radius:12px;background:#000;max-height:420px;"></video>
        <p class="sd-note">成片已生成（{{ resultUrl }}），可在发布中心下载或直接投稿。</p>
      </div>
    </section>
  </div>
</template>

<style scoped>
.sd-guide { display: flex; flex-direction: column; gap: 12px; }
.sd-redline { background: rgba(255, 77, 141, .1); border: 1px solid rgba(255, 77, 141, .35); color: var(--pink); font-size: 12px; padding: 8px 12px; border-radius: 10px; }
.sd-guide-head { display: flex; align-items: center; gap: 10px; font-size: 12px; color: var(--sub); }
.sd-guide-progress { flex: 1; height: 6px; background: rgba(139, 147, 167, .18); border-radius: 3px; overflow: hidden; }
.sd-guide-progress i { display: block; height: 100%; background: var(--grad); transition: width .2s; }
.sd-guide-body { display: flex; gap: 12px; }
.sd-steps { width: 150px; flex-shrink: 0; display: flex; flex-direction: column; gap: 3px; }
.sd-step-tab { display: flex; align-items: center; gap: 8px; padding: 8px 9px; border: none; background: transparent; color: var(--sub); border-radius: 9px; cursor: pointer; font-size: 12px; text-align: left; }
.sd-step-tab:hover { background: rgba(138, 92, 255, .1); color: var(--txt); }
.sd-step-tab.active { background: var(--grad); color: #fff; }
.sd-step-tab.done:not(.active) { color: var(--green); }
.sd-tab-no { width: 20px; height: 20px; border-radius: 50%; background: rgba(139, 147, 167, .2); display: flex; align-items: center; justify-content: center; font-size: 11px; flex-shrink: 0; }
.sd-step-tab.active .sd-tab-no { background: rgba(255, 255, 255, .25); }
.sd-step-tab.done .sd-tab-no { background: rgba(61, 220, 132, .25); }
.sd-guide-main { flex: 1; min-width: 0; }
.sd-sub-sec { margin-top: 12px; background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px; }
.sd-sub-sec h4 { margin: 0 0 10px; font-size: 13px; }
.sd-tbl { width: 100%; border-collapse: collapse; font-size: 12px; }
.sd-tbl th { text-align: left; padding: 6px 8px; color: var(--sub); font-weight: 600; border-bottom: 1px solid var(--line); white-space: nowrap; }
.sd-tbl td { padding: 6px 8px; border-bottom: 1px solid var(--line); }
.sd-note { margin: 10px 0 0; font-size: 12px; color: var(--sub); }
.sd-note code { background: rgba(139, 147, 167, .15); padding: 1px 6px; border-radius: 6px; }
.sd-render-sec { border-color: rgba(61, 220, 132, .35); }
.sd-render-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
.sd-render-row label { font-size: 12px; color: var(--sub); }
.sd-render-row select { background: var(--card); border: 1px solid var(--line); color: var(--txt); padding: 6px 10px; border-radius: 9px; font-size: 12px; max-width: 300px; }
.sd-btn { border: none; border-radius: 9px; padding: 7px 14px; font-size: 12px; cursor: pointer; }
.sd-btn.primary { background: var(--grad); color: #fff; }
.sd-btn.primary:disabled { opacity: .5; cursor: not-allowed; }
.sd-btn.ghost { background: transparent; border: 1px solid var(--line); color: var(--sub); }
.sd-render-progress { display: flex; align-items: center; gap: 10px; margin-top: 10px; font-size: 12px; color: var(--sub); }
.sd-bar { flex: 1; height: 8px; background: rgba(139, 147, 167, .18); border-radius: 4px; overflow: hidden; }
.sd-bar i { display: block; height: 100%; background: var(--grad); transition: width .3s; }
.sd-pct { min-width: 44px; text-align: right; font-variant-numeric: tabular-nums; }
.sd-err { color: var(--red); font-size: 12px; margin-top: 8px; }
.sd-result { margin-top: 12px; }
</style>
