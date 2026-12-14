<template>
  <aside class="exp">
    <div class="exp__head">
      <h5>导出</h5>
      <div class="u2-grow" />
      <span class="u2-tag" :class="check?.can_export ? 'u2-tag--pk' : 'u2-tag--warn'">
        {{ check?.can_export ? '可导出' : (check?.blocking_count || 0) + ' 项待处理' }}
      </span>
    </div>

    <div class="exp__sec">
      <h4><span class="exp__idx">01</span>目的</h4>
      <div class="exp__chips">
        <button
          v-for="p in PURPOSES"
          :key="p.value"
          class="u2-chip"
          :class="{ 'is-on': purpose === p.value }"
          @click="purpose = p.value"
        >{{ p.label }}</button>
      </div>
    </div>

    <div class="exp__sec">
      <h4><span class="exp__idx">02</span>参数</h4>
      <div class="exp__row">
        <div class="u2-field">
          <label class="u2-field__label">分辨率</label>
          <select v-model="res" class="u2-select">
            <option>1080×1920</option>
            <option>1920×1080</option>
            <option>720×1280</option>
          </select>
        </div>
        <div class="u2-field">
          <label class="u2-field__label">帧率</label>
          <select v-model="fps" class="u2-select">
            <option :value="25">25</option>
            <option :value="30">30</option>
          </select>
        </div>
      </div>
      <div class="exp__kv"><span>总时长</span><b>{{ shortDur(check?.duration_ms || 0) }}</b></div>
      <div class="exp__kv"><span>格式</span><b>MP4 / H.264</b></div>
    </div>

    <div class="exp__sec">
      <h4><span class="exp__idx">03</span>导前检查</h4>
      <div class="exp__list">
        <div v-for="i in check?.items || []" :key="i.code" class="exp__ci" :class="{ 'is-no': !i.ok }">
          <span class="exp__mk">{{ i.ok ? '✓' : '!' }}</span>
          <span class="exp__tx">
            {{ i.text }}
            <em v-if="i.hint">{{ i.hint }}</em>
          </span>
        </div>
      </div>
    </div>

    <!-- 剪映草稿必须显式列出丢失项，禁止宣称无损（06 §7 硬规则） -->
    <div class="exp__sec" v-if="purpose === 'jianying'">
      <h4><span class="exp__idx">04</span>剪映草稿：会丢什么</h4>
      <ul class="exp__loss">
        <li>保留：镜头顺序、分段、音轨、字幕、基础转场</li>
        <li class="is-loss">会丢：复杂调色、部分特效、特定动画曲线</li>
        <li class="is-loss">会丢：本平台的配方说明与质检标记</li>
      </ul>
      <p class="u2-tiny u2-dim" style="line-height: 1.7; margin-top: 6px">
        导出后请在剪映里核对这三类，不要按「无损」验收。
      </p>
    </div>

    <div class="exp__foot">
      <!-- 导出任务状态：排队/渲染中/完成/失败都如实显示 -->
      <div v-if="job" class="exp__job">
        <div class="exp__job-row">
          <span class="u2-tiny">{{ jobLabel(job.status) }}</span>
          <div class="u2-grow" />
          <span class="u2-mono u2-tiny u2-dim">{{ job.progress }}%</span>
        </div>
        <div class="exp__bar"><i :style="{ width: job.progress + '%' }" /></div>
        <p v-if="job.status === 'done'" class="u2-tiny exp__ok" style="word-break: break-all">
          产物：{{ job.output_path }}（{{ (job.output_bytes / 1024).toFixed(0) }} KB）
        </p>
        <p v-if="job.status === 'done' && job.placeholder_count" class="u2-tiny exp__warn">
          其中 {{ job.placeholder_count }} 镜是占位画面，不是真实素材。
        </p>
        <p v-if="job.status === 'failed'" class="u2-tiny exp__err">{{ job.fail_reason }}</p>
      </div>

      <button
        class="u2-btn u2-btn--solid"
        style="width: 100%"
        :disabled="!canExportNow || busy"
        @click="$emit('export', purpose)"
      >
        {{ busy ? '导出中…' : (canExportNow ? '开始导出' : '先处理待办') }}
      </button>
      <p class="u2-tiny u2-dim" style="margin-top: 6px; line-height: 1.7">
        导出由你点按钮触发，不自动排队。缺素材的镜会用占位片顶替并在成片里标明。
      </p>
    </div>
  </aside>
</template>

<script setup>
import { computed, ref } from 'vue'
import { shortDur } from './api.js'

const props = defineProps({
  check: { type: Object, default: null },
  job: { type: Object, default: null },
  busy: { type: Boolean, default: false },
})
defineEmits(['export'])

const PURPOSES = [
  { value: 'submission', label: '直接投稿' },
  { value: 'jianying', label: '剪映精剪' },
  { value: 'review', label: '审片小样' },
  { value: 'archive', label: '归档' },
]

const purpose = ref('submission')
// 投稿版必须通过导前检查；其余目的允许带占位（审片/归档/剪映草稿）
const canExportNow = computed(() =>
  props.check?.can_export || ['jianying', 'review', 'archive'].includes(purpose.value))

const res = ref('1080×1920')
const fps = ref(25)

function jobLabel(s) {
  return ({ queued: '排队中', running: '渲染中', done: '已完成', failed: '失败', cancelled: '已取消' })[s] || s
}
</script>

<style scoped>
.exp {
  display: flex; flex-direction: column;
  height: 100%; min-height: 0; overflow-y: auto;
  background: var(--u2-surface);
  border-left: 1px solid var(--u2-line);
}
.exp__head {
  display: flex; align-items: center; gap: 8px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--u2-line);
  position: sticky; top: 0; background: var(--u2-surface); z-index: 2;
}
.exp__head h5 {
  font-size: 11px; font-weight: 500; letter-spacing: 0.08em;
  text-transform: uppercase; color: var(--u2-ink-3);
}
.exp__sec { padding: 13px 14px; border-bottom: 1px solid var(--u2-line); }
.exp__sec h4 {
  display: flex; align-items: center; gap: 6px;
  font-size: 11px; font-weight: 600; color: var(--u2-ink-2);
  margin-bottom: 9px;
}
.exp__idx { font-family: var(--u2-f-mono); font-size: 9px; color: var(--u2-ink-4); }
.exp__chips { display: flex; flex-wrap: wrap; gap: 5px; }
.exp__row { display: grid; grid-template-columns: 1fr 80px; gap: 8px; margin-bottom: 8px; }
.exp__kv {
  display: flex; justify-content: space-between;
  font-size: 11.5px; color: var(--u2-ink-3); padding: 2px 0;
}
.exp__kv b { font-family: var(--u2-f-mono); font-weight: 400; color: var(--u2-ink-2); }

.exp__list { display: flex; flex-direction: column; gap: 1px; background: var(--u2-line); }
.exp__ci {
  display: grid; grid-template-columns: 16px 1fr; gap: 8px;
  padding: 8px 10px; background: var(--u2-surface); font-size: 11px; line-height: 1.6;
}
.exp__mk { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-primary); }
.exp__ci.is-no .exp__mk { color: var(--u2-amber); }
.exp__tx em {
  display: block; font-style: normal;
  font-size: 10px; color: var(--u2-ink-4); margin-top: 2px;
}
.exp__loss { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 5px; }
.exp__loss li { font-size: 11px; line-height: 1.6; color: var(--u2-ink-2); padding-left: 12px; position: relative; }
.exp__loss li::before { content: "·"; position: absolute; left: 2px; color: var(--u2-primary); }
.exp__loss li.is-loss::before { content: "−"; color: var(--u2-amber); }
.exp__foot { padding: 14px; }

.exp__job { margin-bottom: 10px; padding: 8px; border: 1px solid var(--u2-line); border-radius: 3px; background: var(--u2-void); }
.exp__job-row { display: flex; align-items: center; gap: 6px; margin-bottom: 5px; }
.exp__bar { height: 3px; background: var(--u2-line); border-radius: 2px; overflow: hidden; }
.exp__bar i { display: block; height: 100%; background: var(--u2-primary); transition: width .4s; }
.exp__ok { color: var(--u2-primary); line-height: 1.6; margin-top: 6px; }
.exp__warn { color: var(--u2-amber); line-height: 1.6; margin-top: 4px; }
.exp__err { color: var(--u2-rose); line-height: 1.6; margin-top: 4px; }
</style>
