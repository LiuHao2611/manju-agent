<script setup>
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useConfirm } from '../composables/useConfirm'
import { enqueueAbTest, listAbTestRuns, listStaleSegments, regenerateStaleSegment } from '../api'

defineOptions({ name: 'AbTestPanel' })

const props = defineProps({
  segmentId: { type: String, default: '' },
  projectId: { type: String, default: '' },
  modelValue: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue'])

const activeTab = ref('ab')

// 常用可试跑模板（与设置页模板 registry 对齐，允许手输覆盖）
const TEMPLATE_OPTIONS = [
  'shot_txt2img', 'shot_img2img', 'shot_video_text2video', 'shot_video_with_anchor',
  'shot_video_gen_wan', 'character_genesis', 'scene_genesis',
]

// ---- T3.1 A/B 试跑 ----
const rows = ref([{ template_id: 'shot_txt2img', seed: 1, weight: 0.85, note: '' }])
const enqueuing = ref(false)
const runs = ref([])
const loadingRuns = ref(false)

// ---- T3.3 失效片段 ----
const staleSegments = ref([])
const loadingStale = ref(false)
const regeneratingId = ref('')

function emptyRow() { return { template_id: 'shot_txt2img', seed: 1, weight: 0.85, note: '' } }
function addRow() { rows.value.push(emptyRow()) }
function removeRow(i) { rows.value.splice(i, 1) }

function close() { emit('update:modelValue', false) }

async function refreshRuns() {
  loadingRuns.value = true
  try {
    runs.value = await listAbTestRuns({ segment_id: props.segmentId, project_id: props.projectId })
  } catch (e) {
    runs.value = []
    ElMessage.error('加载试跑记录失败: ' + (e.message || e))
  } finally {
    loadingRuns.value = false
  }
}

async function onEnqueue() {
  const cfgs = rows.value
    .filter((r) => (r.template_id || '').trim())
    .map((r) => ({
      template_id: (r.template_id || '').trim(),
      seed: r.seed,
      weight: r.weight,
      note: r.note || '',
    }))
  if (!props.segmentId) { ElMessage.warning('请先在左侧选择一个片段'); return }
  if (!cfgs.length) { ElMessage.warning('至少保留一行有效的试跑配置'); return }
  enqueuing.value = true
  try {
    const res = await enqueueAbTest(props.segmentId, cfgs, props.projectId)
    ElMessage.success(`已入队 ${res.count || cfgs.length} 条独立试跑任务（低优先级，不抢占正式生成）`)
    await refreshRuns()
  } catch (e) {
    ElMessage.error('入队失败: ' + (e.message || e))
  } finally {
    enqueuing.value = false
  }
}

// ---- 展示辅助 ----
function cfgOf(r) { return (r && r.configs) || {} }
function lastResult(r) {
  const arr = (r && r.results) || []
  return arr.length ? arr[arr.length - 1] : null
}
function statusText(s) {
  return { queued: '排队中', running: '试跑中', succeeded: '完成', failed: '失败', retrying: '重试' }[s] || s
}
function statusCls(s) {
  return { succeeded: 'ok', failed: 'bad', running: 'run', queued: 'q', retrying: 'q' }[s] || 'q'
}
function fmtTs(ts) {
  if (!ts) return '—'
  const d = new Date(Number(ts) * 1000)
  if (isNaN(d.getTime())) return String(ts)
  const p = (n) => (n < 10 ? '0' + n : '' + n)
  return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes())
}

// ---- T3.3 ----
async function refreshStale() {
  loadingStale.value = true
  try {
    staleSegments.value = await listStaleSegments(props.projectId)
  } catch (e) {
    staleSegments.value = []
    ElMessage.error('加载失效片段失败: ' + (e.message || e))
  } finally {
    loadingStale.value = false
  }
}

async function onRegenStale(s) {
  // 自研确认弹窗（替代 ElMessageBox.confirm，支持点外部/Esc 关闭）
  const confirm = useConfirm().open
  const ok = await confirm({
    title: '确认重生成',
    message: `确认将片段「${s.title || s.segment_id}」清除失效标记并回到草稿态？\n（随后你可在编辑器手动重新生成；系统不会静默重生成币烧算力）`,
    confirmText: '确认',
    cancelText: '取消',
    danger: true,
  })
  if (!ok) return
  regeneratingId.value = s.segment_id
  try {
    const r = await regenerateStaleSegment(s.segment_id, true)
    if (r && r.regenerated) {
      ElMessage.success('已重置并清除失效标记，可手动重新生成')
      await refreshStale()
    } else {
      ElMessage.error('重置失败: ' + ((r && r.reason) || '未知'))
    }
  } catch (e) {
    ElMessage.error('重置失败: ' + (e.message || e))
  } finally {
    regeneratingId.value = ''
  }
}

watch(() => props.modelValue, (v) => {
  if (v) {
    refreshRuns()
    refreshStale()
  }
})
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    @update:model-value="(v) => emit('update:modelValue', v)"
    title="试跑工作台（A/B 对比 · 失效重生成）"
    width="860px"
    top="6vh"
    :close-on-click-modal="false"
  >
    <el-tabs v-model="activeTab">
      <!-- T3.1 A/B 试跑 -->
      <el-tab-pane label="A/B 试跑" name="ab">
        <div class="abp-head muted">
          同一分镜 × 多配置（模板 / seed / 权重）批量入队到「独立低优先级试跑队列」，不抢占正式生成资源。
          当前片段：<code>{{ segmentId || '（未选择）' }}</code>
        </div>

        <div class="abp-cfg">
          <div v-for="(r, i) in rows" :key="i" class="abp-cfg-row">
            <el-input v-model="r.template_id" size="small" style="width:200px" placeholder="模板 task_type" />
            <div class="abp-num">
              <label>seed</label>
              <el-input-number v-model="r.seed" size="small" :min="-1" :step="1" controls-position="right" style="width:110px" />
            </div>
            <div class="abp-num">
              <label>权重</label>
              <el-input-number v-model="r.weight" size="small" :min="0" :max="1" :step="0.05" controls-position="right" style="width:110px" />
            </div>
            <el-input v-model="r.note" size="small" style="flex:1;min-width:120px" placeholder="备注（可选）" />
            <el-button size="small" text type="danger" :disabled="rows.length <= 1" @click="removeRow(i)">删除</el-button>
          </div>
          <div class="abp-cfg-actions">
            <el-button size="small" text type="primary" @click="addRow">＋ 加一行配置</el-button>
            <el-button size="small" type="primary" :loading="enqueuing" @click="onEnqueue">批量试跑</el-button>
            <el-button size="small" @click="refreshRuns">刷新</el-button>
          </div>
        </div>

        <div class="abp-hint muted">可用模板示例：{{ TEMPLATE_OPTIONS.join(' / ') }}（也可手输自定义 task_type）</div>

        <el-table :data="runs" v-loading="loadingRuns" size="small" border empty-text="暂无试跑记录">
          <el-table-column label="配置" min-width="150">
            <template #default="{ row }">
              <div class="abp-cell">
                <span class="abp-tpl">{{ cfgOf(row).template_id || cfgOf(row).model_id || '—' }}</span>
                <span class="muted">seed {{ cfgOf(row).seed ?? '—' }} · 权重 {{ cfgOf(row).weight ?? '—' }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <span class="abp-status" :class="statusCls(row.status)">{{ statusText(row.status) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="耗时(s)" width="86">
            <template #default="{ row }">
              <span>{{ lastResult(row)?.duration_s ?? '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="产物" min-width="150">
            <template #default="{ row }">
              <a v-if="lastResult(row)?.result_url" class="abp-link" :href="lastResult(row).result_url" target="_blank" rel="noopener">查看产物</a>
              <span v-else class="muted">{{ lastResult(row)?.note || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="时间" width="150">
            <template #default="{ row }">
              <span class="muted">{{ fmtTs(row.finished_at || row.created_at) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- T3.3 失效片段（资产更新 → 血缘标 stale → 一键确认重生成）-->
      <el-tab-pane name="stale">
        <template #label>
          <span>失效片段 <el-badge v-if="staleSegments.length" :value="staleSegments.length" type="danger" /></span>
        </template>

        <div class="abp-head muted">
          角色/场景资产更新后，引用它的分镜会被血缘标记为「失效」。确认后回到草稿态，随后可手动重新生成。
        </div>

        <el-table :data="staleSegments" v-loading="loadingStale" size="small" border empty-text="当前项目没有失效片段">
          <el-table-column label="片段" min-width="120">
            <template #default="{ row }">
              <span>{{ row.title || row.segment_id }}</span>
            </template>
          </el-table-column>
          <el-table-column label="失效原因" min-width="180">
            <template #default="{ row }">
              <span class="muted">{{ row.stale_reason || '资产已更新' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <el-button size="small" type="warning" :loading="regeneratingId === row.segment_id"
                         @click="onRegenStale(row)">确认重生成</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <template #footer>
      <el-button size="small" @click="close">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.abp-head { font-size: 12px; line-height: 1.5; margin-bottom: 10px; }
.abp-head code { font-family: ui-monospace, Menlo, Consolas, monospace; }
.abp-cfg { display: flex; flex-direction: column; gap: 8px; margin-bottom: 6px; }
.abp-cfg-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.abp-num { display: flex; flex-direction: column; gap: 1px; }
.abp-num label { font-size: 10px; color: var(--sub); }
.abp-cfg-actions { display: flex; justify-content: flex-end; gap: 8px; }
.abp-hint { font-size: 11px; line-height: 1.5; margin-bottom: 10px; }
.abp-cell { display: flex; flex-direction: column; gap: 2px; }
.abp-tpl { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; }
.abp-status { font-size: 11px; padding: 2px 7px; border-radius: 5px; white-space: nowrap; }
.abp-status.ok { background: rgba(74,222,128,.16); color: #4ade80; }
.abp-status.bad { background: rgba(248,113,113,.16); color: #f87171; }
.abp-status.run { background: rgba(96,165,250,.16); color: #60a5fa; }
.abp-status.q { background: var(--bg-2); color: var(--sub); }
.abp-link { color: var(--pur); text-decoration: none; font-size: 12px; }
.abp-link:hover { text-decoration: underline; }
.muted { color: var(--sub); font-size: 12px; }
</style>