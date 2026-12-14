<template>
  <div class="tlw u2-root">
    <header class="tlw__top">
      <a class="tlw__brand" href="/projects"><b>万能短剧</b><span class="u2-mono">UI v2</span></a>
      <div class="tlw__crumb">
        <em>项目</em><em>/</em><strong>{{ projectName }}</strong><em>/</em><span>后期</span>
      </div>
      <div class="u2-grow" />
      <div class="tlw__phase">
        <a :href="scriptHref">01 剧本</a>
        <span>02 资产</span>
        <a :href="boardHref">03 分镜</a>
        <span>04 生成</span>
        <span>05 音频</span>
        <span class="is-on">06 后期</span>
      </div>
      <div class="u2-grow" />
      <span class="u2-tag" v-if="data">{{ shortDur(data.duration_ms) }}</span>
      <a class="u2-btn u2-btn--ghost u2-btn--sm" :href="boardHref">回分镜</a>
    </header>

    <div class="tlw__body">
      <nav class="tlw__nav">
        <div class="tlw__sec">
          <div class="tlw__hd"><span>本集</span></div>
          <div class="tlw__row is-on">
            <span class="tlw__no">第 {{ data?.episode?.index || 1 }} 集</span>
            <span class="tlw__ttl">{{ data?.episode?.title || '—' }}</span>
          </div>
        </div>
        <div class="tlw__sec">
          <div class="tlw__hd"><span>素材</span></div>
          <div v-for="m in materials" :key="m.label" class="tlw__row tlw__row--plain">
            <span class="tlw__dot" />
            <span class="tlw__ttl">{{ m.label }}</span>
            <span class="u2-mono u2-tiny u2-dim">{{ m.count }}</span>
          </div>
        </div>
        <div class="u2-grow" />
        <div class="tlw__foot">
          <div class="u2-tiny u2-dim" style="line-height: 1.8">
            {{ data?.stats?.shot_count || 0 }} 镜 · {{ data?.stats?.line_count || 0 }} 句<br />
            成本 ￥{{ (data?.stats?.cost_est || 0).toFixed(2) }}
          </div>
        </div>
      </nav>

      <main class="tlw__stage">
        <div class="tlw__head">
          <h1>时间线 · 第 {{ data?.episode?.index || 1 }} 集</h1>
          <span class="u2-mono u2-tiny u2-dim" v-if="data">{{ shortDur(data.duration_ms) }} · {{ data.scenes.length }} 场</span>
          <div class="u2-grow" />
          <span class="u2-tag">派生视图</span>
          <span class="u2-tiny u2-dim">改镜时长请回分镜</span>
        </div>

        <div v-if="loading" class="tlw__hint">正在读时间线…</div>
        <div v-else-if="error" class="tlw__hint is-err">
          {{ error }}<button class="u2-btn u2-btn--sm" style="margin-left: 10px" @click="load">重试</button>
        </div>

        <template v-else-if="data">
          <!-- 预览区：显示播放头所在的镜，不是真解码 -->
          <div class="tlw__preview">
            <div class="tlw__screen">
              <div class="tlw__safe" />
              <span class="tlw__tc">{{ timecode(playheadMs) }}</span>
              <span class="tlw__shot" v-if="currentShot">{{ sizeText(currentShot) }}</span>
              <span class="tlw__shot" v-else>空档</span>
              <span class="tlw__mark">AI 生成内容标识预览</span>
            </div>
            <div class="tlw__meta">
              <div class="tlw__kv"><span>画幅</span><b>16:9</b></div>
              <div class="tlw__kv"><span>帧率</span><b>25</b></div>
              <div class="tlw__kv"><span>镜头</span><b>{{ data.stats.shot_count }}</b></div>
              <div class="tlw__kv"><span>字幕</span><b>{{ data.tracks.s.length }}</b></div>
              <div class="u2-grow" />
              <div class="u2-tiny u2-dim" v-if="selected">
                已选：{{ selected.track.toUpperCase() }} · {{ selected.clip.index }}
              </div>
            </div>
          </div>

          <TimelineTracks
            :data="data"
            :zoom="zoom"
            :playhead-ms="playheadMs"
            :selected-id="selected?.id || ''"
            @update:zoom="zoom = $event"
            @seek="playheadMs = $event"
            @select="selected = $event"
          />
        </template>
      </main>

      <ExportPanel :check="check" :job="exportJob" :busy="exportBusy" @export="onExport" />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import TimelineTracks from '../modules/timeline/TimelineTracks.vue'
import ExportPanel from '../modules/timeline/ExportPanel.vue'
import { get, post } from '../api.js'
import { fetchTimeline, fetchExportCheck, shortDur, timecode } from '../modules/timeline/api.js'
import { fetchTree } from '../modules/script/api.js'
import { sizeLabel, moveLabel } from '../modules/storyboard/api.js'

const route = useRoute()
const pid = computed(() => String(route.params.id || ''))
const scriptHref = computed(() => `/projects/${pid.value}/script`)
const boardHref = computed(() => `/projects/${pid.value}/storyboard`)

const data = ref(null)
const check = ref(null)
const loading = ref(true)
const error = ref('')
const zoom = ref(1)
const playheadMs = ref(0)
const selected = ref(null)
const projectName = ref('项目 ' + pid.value.slice(0, 8))

const materials = computed(() => [
  { label: '片段', count: data.value?.tracks?.v1?.length || 0 },
  { label: '对白', count: data.value?.tracks?.a1?.length || 0 },
  { label: '字幕', count: data.value?.tracks?.s?.length || 0 },
  { label: '音乐', count: data.value?.tracks?.a2?.length || 0 },
  { label: '音效', count: data.value?.tracks?.a3?.length || 0 },
])

// 播放头落在哪个镜：用它显示预览区的「当前画面」
const currentShot = computed(() => {
  if (!data.value) return null
  return data.value.tracks.v1.find(
    (s) => playheadMs.value >= s.start_ms && playheadMs.value < s.start_ms + s.dur_ms
  ) || null
})

function sceneIndexOf(sceneId) {
  return data.value?.scenes?.find((g) => g.scene_id === sceneId)?.index ?? '?'
}

function sizeText(s) {
  return `场 ${sceneIndexOf(s.scene_id)} · 镜 ${s.index} · ${sizeLabel(s.shot_size)} · ${moveLabel(s.camera_move)}`
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const tree = await fetchTree(pid.value)
    const ep = tree[0]?.episodes?.[0]
    if (!ep) {
      error.value = '这一集还没有剧本内容。'
      return
    }
    data.value = await fetchTimeline(ep.episode_id)
    check.value = await fetchExportCheck(ep.episode_id).catch(() => null)
    playheadMs.value = 0
  } catch (e) {
    error.value = e?.message || '读取失败'
  } finally {
    loading.value = false
  }
}

const exportJob = ref(null)
const exportBusy = ref(false)
let pollTimer = null

async function onExport(purpose) {
  if (exportBusy.value) return
  exportBusy.value = true
  error.value = ''
  try {
    const job = await post(`/projects/${pid.value}/export-jobs`, { purpose: purpose || 'submission' })
    exportJob.value = job
    pollJob(job.job_id)
  } catch (e) {
    error.value = e?.message || '导出没能开始'
    exportBusy.value = false
  }
}

function pollJob(jobId) {
  clearInterval(pollTimer)
  pollTimer = setInterval(async () => {
    try {
      const j = await get(`/export-jobs/${jobId}`)
      exportJob.value = j
      if (j.status === 'done' || j.status === 'failed' || j.status === 'cancelled') {
        clearInterval(pollTimer)
        exportBusy.value = false
        if (j.status === 'failed') error.value = j.fail_reason || '渲染失败'
      }
    } catch (e) {
      clearInterval(pollTimer)
      exportBusy.value = false
    }
  }, 1200)
}

onMounted(load)
onUnmounted(() => clearInterval(pollTimer))
</script>

<style scoped>
.tlw {
  position: fixed; inset: 0; z-index: 3300;
  display: flex; flex-direction: column;
  background: var(--u2-void); color: var(--u2-ink);
  font-family: var(--u2-f-ui);
}
.tlw__top {
  display: flex; align-items: center; gap: 14px;
  height: 46px; flex: none; padding: 0 14px;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.tlw__brand { display: flex; align-items: baseline; gap: 8px; }
.tlw__brand b { font-size: 13px; font-weight: 600; }
.tlw__brand span { font-size: 9px; color: var(--u2-ink-4); }
.tlw__crumb { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--u2-ink-2); }
.tlw__crumb em { font-style: normal; color: var(--u2-ink-4); }
.tlw__crumb strong { color: var(--u2-ink); font-weight: 500; }
.tlw__phase { display: flex; height: 26px; border: 1px solid var(--u2-line); border-radius: 2px; overflow: hidden; background: var(--u2-void); }
.tlw__phase > * {
  display: flex; align-items: center; padding: 0 9px;
  font-size: 11px; color: var(--u2-ink-3);
  border-right: 1px solid var(--u2-line); white-space: nowrap;
}
.tlw__phase > *:last-child { border-right: none; }
.tlw__phase .is-on { background: var(--u2-raise); color: var(--u2-ink); }

.tlw__body { flex: 1; min-height: 0; display: grid; grid-template-columns: 210px 1fr 336px; }
.tlw__stage { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.tlw__head {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 16px; flex: none;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.tlw__head h1 { font-size: 14px; font-weight: 600; }

.tlw__preview {
  display: grid; grid-template-columns: 1fr 168px; gap: 1px;
  background: var(--u2-line); flex: none;
}
.tlw__screen {
  position: relative; aspect-ratio: 16 / 5.2;
  background: #0b0908;
  display: grid; place-items: center;
}
.tlw__safe {
  position: absolute; inset: 8% 6%;
  border: 1px dashed rgba(239, 231, 218, 0.12); border-radius: 2px;
}
.tlw__tc {
  font-family: var(--u2-f-mono); font-size: 13px; color: var(--u2-ink-3);
}
.tlw__shot {
  position: absolute; left: 10px; bottom: 9px;
  font-size: 10.5px; color: var(--u2-ink-2);
}
.tlw__mark {
  position: absolute; right: 10px; bottom: 9px;
  font-family: var(--u2-f-mono); font-size: 8.5px;
  color: var(--u2-ink-4); border: 1px solid var(--u2-line);
  padding: 1px 5px; border-radius: 2px;
}
.tlw__meta {
  background: var(--u2-surface); padding: 9px 12px;
  display: flex; flex-direction: column; gap: 3px;
}
.tlw__kv {
  display: flex; justify-content: space-between;
  font-size: 11px; color: var(--u2-ink-3);
}
.tlw__kv b { font-family: var(--u2-f-mono); font-weight: 400; color: var(--u2-ink-2); }

.tlw__nav { display: flex; flex-direction: column; background: var(--u2-surface); border-right: 1px solid var(--u2-line); }
.tlw__sec { padding: 12px 8px 4px; }
.tlw__hd {
  padding: 0 8px 6px; font-size: 10px; letter-spacing: 0.1em;
  color: var(--u2-ink-4); text-transform: uppercase;
}
.tlw__row {
  display: flex; align-items: center; gap: 7px;
  height: 30px; padding: 0 8px; border-radius: 2px;
  color: var(--u2-ink-2); font-size: 12.5px;
}
.tlw__row.is-on { background: var(--u2-raise); color: var(--u2-ink); }
.tlw__row--plain { cursor: default; height: 26px; }
.tlw__no { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-ink-4); }
.tlw__ttl { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tlw__dot { width: 5px; height: 5px; border-radius: 50%; background: var(--u2-ink-4); margin-left: 2px; }
.tlw__foot { padding: 10px 14px; border-top: 1px solid var(--u2-line); }
.tlw__hint { padding: 40px 20px; font-size: 12px; color: var(--u2-ink-3); }
.tlw__hint.is-err { color: var(--u2-rose); }

@media (max-width: 1200px) {
  .tlw__body { grid-template-columns: 180px 1fr 300px; }
}
@media (max-width: 980px) {
  .tlw__body { grid-template-columns: 1fr; }
  .tlw__body > :first-child, .tlw__body > :last-child { display: none; }
}
</style>
