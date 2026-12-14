<template>
  <div class="aw u2-root">
    <header class="aw__top">
      <a class="aw__brand" href="/v2"><b>万能短剧</b><span class="u2-mono">UI v2</span></a>
      <div class="aw__crumb">
        <em>项目</em><em>/</em><strong>{{ projLabel }}</strong><em>/</em><span>声音</span>
      </div>
      <div class="u2-grow" />
      <div class="aw__phase">
        <a :href="scriptHref">01 剧本</a>
        <a :href="boardHref">03 分镜</a>
        <a :href="genHref">04 生成</a>
        <span class="is-on">05 声音</span>
        <a :href="tlHref">06 后期</a>
      </div>
      <div class="u2-grow" />
      <a class="u2-btn u2-btn--ghost u2-btn--sm" href="/v2">返回</a>
    </header>

    <!-- 四页签：配音/音色库可用，音乐音效与字幕留后续 -->
    <div class="aw__tabs">
      <button v-for="t in TABS" :key="t.key"
              class="aw__tab" :class="{ 'is-on': tab === t.key }"
              :disabled="t.disabled" @click="tab = t.key">
        {{ t.label }}
        <em v-if="t.disabled">后续</em>
      </button>
    </div>

    <!-- 统计 -->
    <div class="aw__stats">
      <div v-for="s in STATS" :key="s.key" class="aw__stat">
        <b>{{ statValue(s.key) }}</b><span>{{ s.label }}</span>
      </div>
      <div class="u2-grow" />
      <div class="aw__redline">台词改动不会自动重配 · 已确认才进口型与合成</div>
    </div>

    <div v-if="notice" class="aw__notice" @click="notice = ''">
      {{ notice }}（点掉）
    </div>

    <div class="aw__body">
      <!-- 配音表 -->
      <template v-if="tab === 'dubs'">
        <nav class="aw__nav">
          <div class="aw__hd">状态</div>
          <div v-for="f in FILTERS" :key="f.value" class="aw__row"
               :class="{ 'is-on': filter === f.value }" @click="filter = f.value">
            <span>{{ f.label }}</span>
            <span class="u2-mono u2-tiny u2-dim">{{ countOf(f.value) }}</span>
          </div>
        </nav>

        <main class="aw__stage">
          <div class="aw__head">
            <h1>配音表</h1>
            <span class="u2-mono u2-tiny u2-dim">{{ visible.length }} 句</span>
            <div class="u2-grow" />
            <button class="u2-btn u2-btn--sm" @click="sync">手动同步台词</button>
          </div>
          <div class="aw__scroll">
            <div v-if="loading" class="aw__hint">正在读配音表…</div>
            <div v-else-if="error" class="aw__hint is-err">{{ error }}</div>

            <template v-else-if="visible.length">
              <div v-if="alignment.length" class="aw__align">
                <b>{{ alignment.length }} 句台词超出对应镜头时长</b>
                <span>处理办法：压缩语速 / 回分镜延长镜头 / 拆分台词（都不自动执行）</span>
              </div>

              <article v-for="d in visible" :key="d.dub_id" class="aw__line"
                       :class="{ 'is-sel': d.dub_id === curId }" @click="curId = d.dub_id">
                <span class="aw__no">{{ d.line_kind === 'narration' ? '旁白' : '对白' }}</span>
                <span class="aw__who">{{ d.character_name || '未指定' }}</span>
                <span class="aw__text">{{ d.line_text }}</span>
                <span class="aw__voice">{{ d.voice_name || '未选音色' }}</span>
                <span class="aw__emo">{{ d.emotion || '—' }}</span>
                <span class="aw__secs">{{ (d.est_secs || 0).toFixed(1) }}s</span>
                <span class="aw__track">
                  <span v-if="d.adopted_track" class="aw__ok">已采用</span>
                  <span v-else class="aw__dim">无音轨</span>
                </span>
                <UiStatus :state="tone(d.status)" :label="label(d.status)" />
              </article>
            </template>

            <div v-else class="aw__empty">
              <div class="u2-empty">
                <h4>配音表还是空的</h4>
                <p>先点「手动同步台词」，把剧本里的台词拉成配音条目。</p>
                <button class="u2-btn u2-btn--solid" @click="sync">手动同步台词</button>
              </div>
            </div>
          </div>
        </main>

        <!-- 检查器 -->
        <aside class="aw__insp">
          <div class="aw__insp-hd">
            <h5>{{ current?.character_name || '配音详情' }}</h5>
            <div class="u2-grow" />
            <UiStatus v-if="current" :state="tone(current.status)" :label="label(current.status)" />
          </div>

          <template v-if="current">
            <div class="aw__sec2">
              <h4>台词</h4>
              <p class="aw__quote">{{ current.line_text }}</p>
              <div class="aw__kv"><span>估算时长</span><b>{{ (current.est_secs || 0).toFixed(1) }}s</b></div>
              <div class="aw__kv"><span>语速</span><b>{{ current.speed }}×</b></div>
            </div>

            <div class="aw__sec2">
              <h4>音色与情绪</h4>
              <select class="u2-select" :value="current.voice_id || ''" @change="setVoice">
                <option value="">未选音色</option>
                <option v-for="v in voices" :key="v.voice_id" :value="v.voice_id">{{ v.name }}</option>
              </select>
              <input class="u2-input" style="margin-top: 7px" placeholder="情绪，如 压抑"
                     :value="current.emotion || ''" @blur="saveField('emotion', $event)" />
            </div>

            <div class="aw__sec2">
              <h4>音轨 <span class="u2-tag">{{ current.tracks?.length || 0 }}</span></h4>
              <div v-for="t in current.tracks || []" :key="t.track_id" class="aw__track-row"
                   :class="{ 'is-adopted': t.adopted }">
                <span class="u2-mono u2-tiny">v{{ t.version }}</span>
                <span>{{ t.file_path || '（待生成）' }}</span>
                <button v-if="!t.adopted" class="u2-btn u2-btn--sm" @click="adopt(t.track_id)">采用</button>
                <span v-else class="aw__ok">采用中</span>
              </div>
              <button class="u2-btn u2-btn--sm aw__addtrack" @click="addTrack">登记音轨</button>
              <p class="u2-tiny u2-dim" style="margin-top: 6px; line-height: 1.7">
                这里只登记「音轨已就位」。真实配音在既有链路上手动生成，不会自动触发。
              </p>
            </div>

            <div class="aw__sec2 aw__last">
              <div class="aw__actions">
                <button v-if="current.status === 'unvoiced'" class="u2-btn u2-btn--sm u2-btn--primary"
                        @click="act('voiced')">标为已配</button>
                <button v-if="current.status === 'voiced'" class="u2-btn u2-btn--sm u2-btn--primary"
                        @click="act('confirm')">确认</button>
                <button v-if="current.status === 'confirmed'" class="u2-btn u2-btn--sm"
                        @click="act('revoice')">需重配</button>
              </div>
              <p class="u2-tiny u2-dim" style="margin-top: 6px; line-height: 1.7">
                确认后才进入口型与合成。改台词不会让已确认条目自动退回。
              </p>
            </div>
          </template>
          <div v-else class="aw__sec2 u2-tiny u2-dim">选一句台词看详情。</div>
        </aside>
      </template>

      <!-- 音色库 -->
      <template v-else-if="tab === 'voices'">
        <main class="aw__stage aw__stage--full">
          <div class="aw__head">
            <h1>音色库</h1>
            <span class="u2-mono u2-tiny u2-dim">{{ voices.length }} 个</span>
            <div class="u2-grow" />
            <button class="u2-btn u2-btn--sm u2-btn--solid" @click="showVoiceForm = !showVoiceForm">新建音色</button>
          </div>
          <div class="aw__scroll">
            <div v-if="showVoiceForm" class="aw__voiceform">
              <input v-model="newVoiceName" class="u2-input" placeholder="音色名，如 青年男·冷" />
              <select v-model="newVoiceKind" class="u2-select" style="width: 90px">
                <option value="preset">预设</option><option value="clone">克隆</option><option value="upload">上传</option>
              </select>
              <input v-model="newVoiceSource" class="u2-input" style="width: 110px" placeholder="来源" />
              <input v-model="newVoiceLicense" class="u2-input" style="width: 110px" placeholder="授权" />
              <button class="u2-btn u2-btn--sm u2-btn--solid" @click="createVoice">建</button>
            </div>
            <div class="aw__voices">
              <article v-for="v in voices" :key="v.voice_id" class="aw__vcard">
                <div class="aw__vhead">
                  <b>{{ v.name }}</b>
                  <span class="u2-tag" :class="v.kind === 'preset' ? '' : 'u2-tag--warn'">
                    {{ kindLabel(v.kind) }}
                  </span>
                </div>
                <div class="aw__vmeta">
                  <span>{{ v.language || '中文' }} · {{ v.gender || '未指定' }}</span>
                  <span class="u2-tiny u2-dim">{{ v.source || '内置' }}</span>
                </div>
                <div class="aw__vmeta">
                  <span class="u2-tiny" :class="v.license ? 'aw__ok' : 'aw__dim'">
                    {{ v.license ? '授权：' + v.license : '无外部授权记录' }}
                  </span>
                </div>
              </article>
            </div>
            <div v-if="!voices.length" class="aw__empty">
              <div class="u2-empty">
                <h4>还没有音色</h4>
                <p>内置预设或你自己的音色都记在这里，外部音色必须写来源和授权。</p>
              </div>
            </div>
          </div>
        </main>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import UiStatus from '../components/ui/UiStatus.vue'
import { get, post, patch } from '../api.js'
import { fetchTree, fetchEpisode } from '../modules/script/api.js'

const route = useRoute()
const pid = computed(() => String(route.params.id || ''))
const scriptHref = computed(() => `/projects/${pid.value}/script`)
const boardHref = computed(() => `/projects/${pid.value}/storyboard`)
const genHref = computed(() => `/projects/${pid.value}/generation`)
const tlHref = computed(() => `/projects/${pid.value}/timeline`)
const projLabel = ref('项目 ' + pid.value.slice(0, 8))

const TABS = [
  { key: 'dubs', label: '配音' },
  { key: 'voices', label: '音色库' },
  { key: 'music', label: '音乐音效', disabled: true },
  { key: 'subs', label: '字幕', disabled: true },
]
const FILTERS = [
  { value: 'all', label: '全部' },
  { value: 'unvoiced', label: '未配' },
  { value: 'voiced', label: '已配' },
  { value: 'confirmed', label: '已确认' },
  { value: 'needs_revoice', label: '需重配' },
]
const STATS = [
  { key: 'unvoiced', label: '未配' },
  { key: 'voiced', label: '已配' },
  { key: 'confirmed', label: '已确认' },
  { key: 'adopted_tracks', label: '采用音轨' },
]

const tab = ref('dubs')
const filter = ref('all')
const dubs = ref([])
const voices = ref([])
const stats = ref({})
const alignment = ref([])
const curId = ref('')
const loading = ref(true)
const error = ref('')
const notice = ref('')
const showVoiceForm = ref(false)
const newVoiceName = ref('')
const newVoiceKind = ref('preset')
const newVoiceSource = ref('')
const newVoiceLicense = ref('')

const visible = computed(() =>
  filter.value === 'all' ? dubs.value : dubs.value.filter((d) => d.status === filter.value)
)
const current = computed(() => dubs.value.find((d) => d.dub_id === curId.value) || null)

function statValue(k) {
  if (k === 'adopted_tracks') return stats.value?.adopted_tracks || 0
  return stats.value?.by_status?.[k] || 0
}
function countOf(f) {
  return f === 'all' ? dubs.value.length : dubs.value.filter((d) => d.status === f).length
}
function tone(s) {
  return ({ unvoiced: 'draft', voiced: 'review', confirmed: 'ready', needs_revoice: 'fail' })[s] || 'draft'
}
function label(s) {
  return ({ unvoiced: '未配', voiced: '已配', confirmed: '已确认', needs_revoice: '需重配' })[s] || s
}
function kindLabel(k) {
  return ({ preset: '预设', clone: '克隆', upload: '上传' })[k] || k
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [dl, vl, st, al] = await Promise.all([
      get(`/projects/${pid.value}/dubs`),
      get(`/projects/${pid.value}/voices`),
      get(`/projects/${pid.value}/dub-stats`),
      get(`/projects/${pid.value}/dub-alignment`),
    ])
    dubs.value = dl || []
    voices.value = vl || []
    stats.value = st || {}
    alignment.value = al || []
    if (!curId.value && dubs.value.length) curId.value = dubs.value[0].dub_id
  } catch (e) {
    error.value = e?.message || '读不到配音表'
  } finally {
    loading.value = false
  }
}

async function sync() {
  try {
    await post(`/projects/${pid.value}/dubs/sync`, {})
    await load()
  } catch (e) { notice.value = e?.message || '同步失败' }
}

async function setVoice(e) {
  if (!current.value) return
  await patch(`/dubs/${current.value.dub_id}`, { voice_id: e.target.value || null })
  await load()
}

async function saveField(key, e) {
  if (!current.value) return
  await patch(`/dubs/${current.value.dub_id}`, { [key]: e.target.value })
  await load()
}

async function act(kind) {
  if (!current.value) return
  const paths = { voiced: 'voiced', confirm: 'confirm', revoice: 'revoice' }
  try {
    await post(`/dubs/${current.value.dub_id}/${paths[kind]}`, {})
    await load()
  } catch (e) {
    notice.value = e?.message || '改不了状态'
  }
}

async function addTrack() {
  if (!current.value) return
  try {
    await post(`/dubs/${current.value.dub_id}/tracks`, {
      kind: 'dialogue', file_path: '（待生成）', duration_ms: Math.round((current.value.est_secs || 2) * 1000),
      source: '手动登记',
    })
    await load()
  } catch (e) { notice.value = e?.message || '登记失败' }
}

async function adopt(id) {
  await post(`/tracks/${id}/adopt`, {})
  await load()
}

async function createVoice() {
  const name = newVoiceName.value.trim()
  if (!name) return
  try {
    await post(`/projects/${pid.value}/voices`, {
      name, kind: newVoiceKind.value,
      source: newVoiceSource.value.trim() || undefined,
      license: newVoiceLicense.value.trim() || undefined,
    })
    newVoiceName.value = ''; newVoiceSource.value = ''; newVoiceLicense.value = ''
    showVoiceForm.value = false
    await load()
  } catch (e) { notice.value = e?.message || '建不了音色' }
}

onMounted(load)
</script>

<style scoped>
.aw {
  position: fixed; inset: 0; z-index: 3300;
  display: flex; flex-direction: column;
  background: var(--u2-void); color: var(--u2-ink);
  font-family: var(--u2-f-ui);
}
.aw__top {
  display: flex; align-items: center; gap: 14px;
  height: 46px; flex: none; padding: 0 14px;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.aw__brand { display: flex; align-items: baseline; gap: 8px; }
.aw__brand b { font-size: 13px; font-weight: 600; }
.aw__brand span { font-size: 9px; color: var(--u2-ink-4); }
.aw__crumb { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--u2-ink-2); }
.aw__crumb em { font-style: normal; color: var(--u2-ink-4); }
.aw__crumb strong { color: var(--u2-ink); font-weight: 500; }
.aw__phase { display: flex; height: 26px; border: 1px solid var(--u2-line); border-radius: 2px; overflow: hidden; background: var(--u2-void); }
.aw__phase > * { display: flex; align-items: center; padding: 0 9px; font-size: 11px; color: var(--u2-ink-3); border-right: 1px solid var(--u2-line); white-space: nowrap; }
.aw__phase > *:last-child { border-right: none; }
.aw__phase .is-on { background: var(--u2-raise); color: var(--u2-ink); }

.aw__tabs { display: flex; gap: 2px; padding: 0 14px; flex: none; background: var(--u2-surface); border-bottom: 1px solid var(--u2-line); }
.aw__tab {
  display: flex; align-items: center; gap: 5px;
  border: none; border-bottom: 2px solid transparent;
  background: none; color: var(--u2-ink-3);
  font-size: 12px; padding: 9px 14px; cursor: pointer;
}
.aw__tab.is-on { color: var(--u2-ink); border-bottom-color: var(--u2-primary); }
.aw__tab:disabled { opacity: 0.4; cursor: not-allowed; }
.aw__tab em { font-style: normal; font-size: 9px; color: var(--u2-ink-4); }

.aw__stats {
  display: flex; align-items: center; gap: 22px;
  padding: 9px 18px; flex: none;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.aw__stat { display: flex; align-items: baseline; gap: 6px; }
.aw__stat b { font-family: var(--u2-f-mono); font-size: 16px; font-weight: 400; }
.aw__stat span { font-size: 10px; color: var(--u2-ink-4); }
.aw__redline { font-size: 10.5px; color: var(--u2-primary); }

.aw__body { flex: 1; min-height: 0; display: grid; grid-template-columns: 160px 1fr 336px; }
.aw__body:has(.aw__stage--full) { grid-template-columns: 1fr; }
.aw__nav { background: var(--u2-surface); border-right: 1px solid var(--u2-line); padding: 12px 8px; }
.aw__hd { padding: 0 8px 8px; font-size: 10px; letter-spacing: 0.1em; color: var(--u2-ink-4); text-transform: uppercase; }
.aw__row {
  display: flex; align-items: center; gap: 8px;
  height: 30px; padding: 0 8px; border-radius: 2px;
  color: var(--u2-ink-2); font-size: 12.5px; cursor: pointer;
}
.aw__row:hover { background: var(--u2-panel); }
.aw__row.is-on { background: var(--u2-raise); color: var(--u2-ink); }
.aw__row > span:first-child { flex: 1; }

.aw__stage { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.aw__head {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 16px; flex: none;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.aw__head h1 { font-size: 14px; font-weight: 600; }
.aw__scroll { flex: 1; min-height: 0; overflow-y: auto; }
.aw__hint { padding: 40px 20px; font-size: 12px; color: var(--u2-ink-3); }
.aw__hint.is-err { color: var(--u2-rose); }
.aw__empty { padding-top: 8vh; display: flex; justify-content: center; }
.aw__align {
  display: flex; flex-direction: column; gap: 3px;
  margin: 12px 16px 0; padding: 8px 10px;
  background: var(--u2-amber-soft); border: 1px solid #55401f; border-radius: 3px;
  font-size: 10.5px; color: var(--u2-amber); line-height: 1.6;
}

.aw__line {
  display: grid;
  grid-template-columns: 38px 70px 1fr 100px 56px 48px 62px 76px;
  gap: 8px; align-items: center;
  padding: 10px 16px; border-bottom: 1px solid var(--u2-line);
  cursor: pointer;
}
.aw__line:hover { background: var(--u2-panel); }
.aw__line.is-sel { background: var(--u2-raise); }
.aw__no, .aw__voice, .aw__emo { font-size: 10.5px; color: var(--u2-ink-3); }
.aw__who { font-size: 11px; color: var(--u2-ink-2); }
.aw__text {
  font-family: var(--u2-f-read); font-size: 13.5px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.aw__secs { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-ink-3); }
.aw__ok { color: var(--u2-primary); font-size: 10px; }
.aw__dim { color: var(--u2-ink-4); font-size: 10px; }

.aw__insp {
  display: flex; flex-direction: column; min-height: 0; overflow-y: auto;
  background: var(--u2-surface); border-left: 1px solid var(--u2-line);
}
.aw__insp-hd {
  display: flex; align-items: center; gap: 8px;
  padding: 10px 14px; border-bottom: 1px solid var(--u2-line);
  position: sticky; top: 0; background: var(--u2-surface); z-index: 2;
}
.aw__insp-hd h5 { font-size: 11px; font-weight: 500; letter-spacing: 0.08em; text-transform: uppercase; color: var(--u2-ink-3); }
.aw__sec2 { padding: 13px 14px; border-bottom: 1px solid var(--u2-line); }
.aw__last { border-bottom: none; }
.aw__sec2 h4 { display: flex; align-items: center; gap: 6px; font-size: 11px; font-weight: 600; color: var(--u2-ink-2); margin-bottom: 8px; }
.aw__quote {
  font-family: var(--u2-f-read); font-size: 13px; line-height: 1.8;
  padding: 7px 9px; border-left: 2px solid var(--u2-primary-dim);
  background: var(--u2-panel); margin-bottom: 8px;
}
.aw__kv { display: flex; justify-content: space-between; font-size: 11px; color: var(--u2-ink-3); padding: 2px 0; }
.aw__kv b { font-family: var(--u2-f-mono); font-weight: 400; color: var(--u2-ink-2); }
.aw__track-row {
  display: flex; align-items: center; gap: 6px;
  padding: 5px 0; font-size: 10.5px; color: var(--u2-ink-3);
}
.aw__track-row > span:nth-child(2) { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.aw__track-row.is-adopted { color: var(--u2-primary); }
.aw__addtrack { margin-top: 8px; width: 100%; }
.aw__actions { display: flex; gap: 6px; }

.aw__voiceform {
  display: flex; gap: 6px; flex-wrap: wrap;
  margin: 14px 16px; padding: 10px;
  border: 1px solid var(--u2-line-2); border-radius: 4px;
  background: var(--u2-surface);
}
.aw__voices {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 10px; padding: 16px;
}
.aw__vcard {
  display: flex; flex-direction: column; gap: 6px;
  padding: 12px; border: 1px solid var(--u2-line); border-radius: 6px;
  background: var(--u2-panel);
}
.aw__vhead { display: flex; align-items: center; gap: 6px; }
.aw__vhead b { font-size: 12px; font-weight: 500; flex: 1; }
.aw__vmeta { display: flex; justify-content: space-between; font-size: 10.5px; color: var(--u2-ink-3); }

@media (max-width: 1200px) {
  .aw__body { grid-template-columns: 140px 1fr 300px; }
  .aw__line { grid-template-columns: 34px 60px 1fr 80px 46px 58px 70px; }
  .aw__emo { display: none; }
}

.aw__notice {
  display: flex; align-items: center; gap: 8px;
  margin: 12px 16px 0; padding: 8px 10px;
  background: rgba(200, 146, 62, 0.12);
  border: 1px solid #55401f; border-radius: 3px;
  font-size: 11px; color: var(--u2-amber); cursor: pointer;
  line-height: 1.6;
}
</style>
