<template>
  <div class="swb u2-root" :data-density="'compact'">
    <!-- 顶栏：项目 / 阶段 / 主操作。v2 自带骨架，不套旧侧栏 -->
    <header class="swb__top">
      <a class="swb__brand" href="/projects">
        <b>万能短剧</b>
        <span class="u2-mono">UI v2</span>
      </a>
      <div class="swb__crumb">
        <em>项目</em><em>/</em>
        <strong>{{ project?.name || projectNameFallback }}</strong>
        <em>/</em><span>剧本</span>
      </div>
      <div class="u2-grow" />
      <div class="swb__phase">
        <span class="is-on">01 剧本</span>
        <span>02 资产</span>
        <span>03 分镜</span>
        <span>04 生成</span>
        <span>05 音频</span>
        <span>06 后期</span>
      </div>
      <div class="u2-grow" />
      <span class="u2-tag" v-if="seasonTitle">{{ seasonTitle }}</span>
      <a class="u2-btn u2-btn--ghost u2-btn--sm" href="/projects">返回项目</a>
    </header>

    <div class="swb__body">
      <ScriptTree
        :episodes="episodes"
        :characters="characters"
        :current-eid="curEid"
        :scenes="detail?.scenes || []"
        :current-sid="curSid"
        :lines-by-scene="linesByScene"
        @select-episode="selectSceneFromTree"
        @select-scene="selectScene"
        @select-character="selectBio"
        @open-relations="openRelations"
        @open-events="openEvents"
        @add-episode="addEpisode"
      />

      <main class="swb__stage">
        <div class="swb__stage-head">
          <h1>{{ detail?.title || '剧本' }}</h1>
          <span class="u2-mono u2-tiny u2-dim" v-if="detail">
            {{ breadcrumb }}
          </span>
          <div class="u2-grow" />
          <UiStatus v-if="detail" :state="detail.locked ? 'lock' : 'draft'" :label="detail.locked ? '已锁定' : '草稿'" />
          <button
            v-if="detail"
            class="u2-btn u2-btn--sm u2-btn--solid"
            :disabled="detail.locked"
            :title="detail.locked ? '这一集已锁定，解锁后才能新增场' : ''"
            @click="addScene"
          >新增一场</button>
        </div>

        <div class="swb__scroll">
          <div v-if="loading" class="swb__hint">正在读剧本…</div>

          <!-- 旧结构项目：明确只读，不假装能编辑 -->
          <div v-else-if="legacy" class="swb__legacy">
            <div class="u2-empty">
              <h4>这是旧结构的项目，已转为只读归档</h4>
              <p>旧项目可以打开看、可以导出，但不再支持按集/场/镜编辑。想继续写，就以它为参照新建一个项目。</p>
              <div class="u2-row">
                <a class="u2-btn u2-btn--solid" href="/projects">去项目中心</a>
                <a class="u2-btn" href="/projects">以它为参照新建</a>
              </div>
            </div>
          </div>

          <div v-else-if="error" class="swb__hint is-err">
            {{ error }}
            <button class="u2-btn u2-btn--sm" style="margin-left: 10px" @click="load">重试</button>
          </div>

          <EventTable
            v-else-if="view === 'events'"
            :events="events"
            @add="onAddEvent"
            @patch="onPatchEvent"
          />

          <RelationGraph
            v-else-if="view === 'relations'"
            :characters="characters"
            :relations="relations"
            :scenes="relScenes"
            :selected-id="curBioId"
            @select-node="selectRelNode"
            @add-relation="onAddRelation"
          />

          <BioPanel
            v-else-if="view === 'bio'"
            :characters="characters"
            :bios="bios"
            :current-id="curBioId"
            @select="curBioId = $event"
            @save="onSaveBio"
            @status="onBioStatus"
          />

          <SceneEditor
            v-else-if="view === 'scene' && currentScene"
            :scene="currentScene"
            :episode="detail"
            :lines="linesByScene[curSid] || []"
            :characters="characters"
            :locked="!!detail?.locked"
            @patch-scene="onPatchScene"
            @patch-line="onPatchLineFull"
            @add-line="addLineInScene"
          />

          <ScriptPaper
            v-else
            :episode="detail"
            :scenes="detail?.scenes || []"
            :lines="linesByScene"
            :characters="characters"
            :current-scene-id="curSid"
            @select-scene="selectScene"
            @patch-line="onPatchLine"
            @add-line="onAddLine"
            @add-scene="addScene"
            @add-episode="addEpisode"
          />
        </div>
      </main>

      <ScriptInspector
        :episode="detail"
        :stats="stats"
        :scenes="detail?.scenes || []"
        :lines-by-scene="linesByScene"
        @patch-episode="onPatchEpisode"
        @toggle-lock="toggleLock"
      />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import UiStatus from '../components/ui/UiStatus.vue'
import ScriptTree from '../modules/script/ScriptTree.vue'
import ScriptPaper from '../modules/script/ScriptPaper.vue'
import ScriptInspector from '../modules/script/ScriptInspector.vue'
import SceneEditor from '../modules/script/SceneEditor.vue'
import BioPanel from '../modules/script/BioPanel.vue'
import RelationGraph from '../modules/script/RelationGraph.vue'
import EventTable from '../modules/script/EventTable.vue'
import { getProject } from '../api.js'
import {
  fetchTree, fetchEpisode, fetchLines, fetchCharacters,
  createEpisodes, createScene, createLine, patchLine, patchScene, patchEpisode,
  fetchBios, saveBio, fetchRelations, createRelation, fetchCharacterScenes, fetchEvents, createEvent, patchEvent,
  humanizeError,
} from '../modules/script/api.js'

const route = useRoute()
const pid = computed(() => String(route.params.id || ''))

const project = ref(null)
// /projects/{id} 按当前单用户过滤，跨用户/临时项目会返回「项目不存在」；
// 剧本本身按 project_id 直查仍可读，所以这里只做名字兜底，不阻断页面。
const projectNameFallback = ref('未命名项目')
const tree = ref([])
const characters = ref([])
const curEid = ref('')
const curSid = ref('')
const view = ref('episode')   // episode | scene | bio
const curBioId = ref('')
const bios = ref([])
const relations = ref([])
const relScenes = ref([])
const events = ref([])
const currentScene = computed(() => (detail.value?.scenes || []).find((s) => s.scene_id === curSid.value) || null)
const detail = ref(null)
const linesByScene = reactive({})

const loading = ref(true)
const error = ref('')
const legacy = ref(false)

const episodes = computed(() => tree.value[0]?.episodes || [])
const seasonId = computed(() => tree.value[0]?.season_id || '')
const seasonTitle = computed(() => tree.value[0]?.title || '')

const totalLines = computed(() =>
  Object.values(linesByScene).reduce((n, arr) => n + (arr?.length || 0), 0)
)

const breadcrumb = computed(() => {
  const d = detail.value
  if (view.value === 'bio') return '人物小传'
  if (view.value === 'relations') return '人物关系图谱'
  if (view.value === 'scene' && currentScene.value) return `第 ${d?.index || 1} 集 · 第 ${currentScene.value.index} 场`
  return d ? `第 ${d.index} 集 · ${d.scenes?.length || 0} 场 · ${totalLines.value} 句` : ''
})

const stats = computed(() => {
  const lines = totalLines.value
  const secs = Object.values(linesByScene)
    .flat()
    .reduce((n, l) => n + (Number(l?.est_secs) || 0), 0)
  return { scenes: detail.value?.scenes?.length || 0, lines, secs: Math.round(secs) }
})

async function load() {
  loading.value = true
  error.value = ''
  legacy.value = false
  try {
    project.value = await getProject(pid.value).catch(() => null)
    if (!project.value) projectNameFallback.value = '项目 ' + pid.value.slice(0, 8)
    tree.value = await fetchTree(pid.value)
    characters.value = await fetchCharacters(pid.value).catch(() => [])
    await loadBios()
    const first = tree.value[0]?.episodes?.[0]
    if (first) await selectEpisode(first.episode_id)
  } catch (e) {
    if (e?.code === 20052) legacy.value = true
    else error.value = humanizeError(e)
  } finally {
    loading.value = false
  }
}

async function selectEpisode(eid) {
  if (!eid) return
  curEid.value = eid
  curSid.value = ''   // 切集回到集视图
  try {
    detail.value = await fetchEpisode(eid)
    Object.keys(linesByScene).forEach((k) => delete linesByScene[k])
    await Promise.all(
      (detail.value.scenes || []).map(async (sc) => {
        linesByScene[sc.scene_id] = await fetchLines(sc.scene_id).catch(() => [])
      })
    )
  } catch (e) {
    error.value = humanizeError(e)
  }
}

async function refreshTree() {
  tree.value = await fetchTree(pid.value)
}

async function addEpisode() {
  if (!seasonId.value) return
  try {
    await createEpisodes(pid.value, seasonId.value, 1)
    await refreshTree()
    const last = episodes.value[episodes.value.length - 1]
    if (last) await selectEpisode(last.episode_id)
  } catch (e) {
    error.value = humanizeError(e)
  }
}

async function addScene() {
  if (!detail.value) return
  try {
    await createScene(detail.value.episode_id, {
      location: '未标地点',
      time_weather: '日 · 内',
      summary: '',
    })
    await selectEpisode(detail.value.episode_id)
    await refreshTree()
  } catch (e) {
    error.value = humanizeError(e)
  }
}

async function onAddLine(payload) {
  try {
    await createLine(payload.scene_id, {
      text: payload.text,
      character_id: payload.character_id,
      kind: payload.kind,
    })
    linesByScene[payload.scene_id] = await fetchLines(payload.scene_id)
    await refreshTree()
  } catch (e) {
    error.value = humanizeError(e)
  }
}

function selectSceneFromTree(eid) {
  curSid.value = ''
  view.value = 'episode'
  selectEpisode(eid)
}

async function selectScene(sid) {
  curSid.value = sid
  view.value = 'scene'
}

async function selectBio(cid) {
  curBioId.value = cid
  view.value = 'bio'
  await loadBios()
}

async function openEvents() {
  view.value = 'events'
  try { events.value = await fetchEvents(pid.value) } catch (e) { error.value = humanizeError(e) }
}

async function onAddEvent(fields) {
  try {
    await createEvent(pid.value, fields)
    events.value = await fetchEvents(pid.value)
  } catch (e) { error.value = humanizeError(e) }
}

async function onPatchEvent(eid, fields) {
  try {
    await patchEvent(pid.value, eid, fields)
    events.value = await fetchEvents(pid.value)
  } catch (e) { error.value = humanizeError(e) }
}

async function openRelations() {
  view.value = 'relations'
  try { relations.value = await fetchRelations(pid.value) } catch (e) { error.value = humanizeError(e) }
}

async function selectRelNode(cid) {
  curBioId.value = cid
  try { relScenes.value = await fetchCharacterScenes(pid.value, cid) } catch (e) { error.value = humanizeError(e) }
}

async function onAddRelation(fields) {
  try {
    await createRelation(pid.value, fields)
    relations.value = await fetchRelations(pid.value)
  } catch (e) { error.value = humanizeError(e) }
}

async function loadBios() {
  try { bios.value = await fetchBios(pid.value) } catch (e) { error.value = humanizeError(e) }
}

async function onSaveBio(cid, fields) {
  try {
    const updated = await saveBio(cid, { project_id: pid.value, ...fields })
    const i = bios.value.findIndex((b) => b.character_id === cid)
    if (i >= 0) bios.value[i] = updated
    else bios.value.push(updated)
  } catch (e) { error.value = humanizeError(e) }
}

async function onBioStatus(cid, status) {
  await onSaveBio(cid, { status })
}

async function onPatchScene(fields) {
  if (!currentScene.value) return
  try {
    const updated = await patchScene(currentScene.value.scene_id, fields)
    const idx = (detail.value?.scenes || []).findIndex((s) => s.scene_id === currentScene.value.scene_id)
    if (idx >= 0) detail.value.scenes[idx] = { ...detail.value.scenes[idx], ...updated }
    await refreshTree()
  } catch (e) {
    error.value = humanizeError(e)
  }
}

async function onPatchLineFull(line_id, fields) {
  try {
    const updated = await patchLine(line_id, fields)
    const sid = updated?.scene_id || curSid.value
    if (sid) linesByScene[sid] = await fetchLines(sid)
  } catch (e) {
    error.value = humanizeError(e)
  }
}

async function addLineInScene() {
  if (!currentScene.value) return
  try {
    await createLine(currentScene.value.scene_id, { text: '', kind: 'dialogue' })
    linesByScene[currentScene.value.scene_id] = await fetchLines(currentScene.value.scene_id)
  } catch (e) {
    error.value = humanizeError(e)
  }
}

async function onPatchLine({ line_id, text }) {
  try {
    const updated = await patchLine(line_id, { text })
    const sid = updated?.scene_id
    if (sid) linesByScene[sid] = await fetchLines(sid)
  } catch (e) {
    error.value = humanizeError(e)
  }
}

async function onPatchEpisode(fields) {
  if (!detail.value) return
  try {
    detail.value = { ...detail.value, ...(await patchEpisode(detail.value.episode_id, fields)) }
    await refreshTree()
  } catch (e) {
    error.value = humanizeError(e)
  }
}

async function toggleLock() {
  if (!detail.value) return
  await onPatchEpisode({ locked: !detail.value.locked })
}

onMounted(load)
</script>

<style scoped>
.swb {
  /* 覆盖旧侧栏与顶栏（旧 body 是 overflow:hidden，页面必须自己滚） */
  position: fixed;
  inset: 0;
  /* 旧全局浮层：模型日志抽屉 3000-3002、硬件球 2680-2681。v2 是全屏工作台，
     必须盖住它们；确认弹窗与 toast 在 9000+，仍可见。 */
  z-index: 3300;
  display: flex;
  flex-direction: column;
  background: var(--u2-void);
  color: var(--u2-ink);
  font-family: var(--u2-f-ui);
}

.swb__top {
  display: flex;
  align-items: center;
  gap: 14px;
  height: 46px;
  flex: none;
  padding: 0 14px;
  background: var(--u2-surface);
  border-bottom: 1px solid var(--u2-line);
}
.swb__brand { display: flex; align-items: baseline; gap: 8px; }
.swb__brand b { font-size: 13px; font-weight: 600; }
.swb__brand span { font-size: 9px; color: var(--u2-ink-4); }

.swb__crumb { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--u2-ink-2); }
.swb__crumb em { font-style: normal; color: var(--u2-ink-4); }
.swb__crumb strong { color: var(--u2-ink); font-weight: 500; }

.swb__phase { display: flex; height: 26px; border: 1px solid var(--u2-line); border-radius: 2px; overflow: hidden; background: var(--u2-void); }
.swb__phase span {
  display: flex; align-items: center; padding: 0 9px;
  font-size: 11px; color: var(--u2-ink-3);
  border-right: 1px solid var(--u2-line);
  white-space: nowrap;
}
.swb__phase span:last-child { border-right: none; }
.swb__phase span.is-on { background: var(--u2-raise); color: var(--u2-ink); }

.swb__body {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 236px 1fr 336px;
}

.swb__stage { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.swb__stage-head {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 16px;
  flex: none;
  background: var(--u2-surface);
  border-bottom: 1px solid var(--u2-line);
}
.swb__stage-head h1 { font-size: 14px; font-weight: 600; }
.swb__scroll { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; }

.swb__hint { padding: 40px 20px; font-size: 12px; color: var(--u2-ink-3); }
.swb__hint.is-err { color: var(--u2-rose); }
.swb__legacy { display: flex; justify-content: center; padding-top: 8vh; }

@media (max-width: 1200px) {
  .swb__body { grid-template-columns: 200px 1fr 300px; }
  .swb__phase span:nth-child(n + 5) { display: none; }
}
@media (max-width: 980px) {
  .swb__body { grid-template-columns: 1fr; }
  .swb__body > :first-child,
  .swb__body > :last-child { display: none; }
}
</style>
