<template>
  <div class="sbw u2-root">
    <header class="sbw__top">
      <a class="sbw__brand" href="/projects"><b>万能短剧</b><span class="u2-mono">UI v2</span></a>
      <div class="sbw__crumb">
        <em>项目</em><em>/</em><strong>{{ projectName }}</strong><em>/</em><span>分镜</span>
      </div>
      <div class="u2-grow" />
      <div class="sbw__phase">
        <a href="#" @click.prevent>01 剧本</a>
        <span>02 资产</span>
        <span class="is-on">03 分镜</span>
        <span>04 生成</span>
        <span>05 音频</span>
        <span>06 后期</span>
      </div>
      <div class="u2-grow" />
      <span class="u2-tag" v-if="scene">场 {{ scene.index }}</span>
      <a class="u2-btn u2-btn--ghost u2-btn--sm" :href="scriptHref">回剧本</a>
    </header>

    <div class="sbw__body">
      <nav class="sbw__nav">
        <div class="sbw__sec">
          <div class="sbw__hd"><span>本集场次</span><div class="u2-grow" /><span class="u2-tag">{{ scenes.length }}</span></div>
          <div
            v-for="sc in scenes"
            :key="sc.scene_id"
            class="sbw__row"
            :class="{ 'is-on': sc.scene_id === sceneId }"
            @click="selectScene(sc.scene_id)"
          >
            <span class="sbw__no">{{ sc.index }}</span>
            <span class="sbw__ttl">{{ sc.location || '未标地点' }}</span>
            <span class="u2-mono u2-tiny u2-dim">{{ sc.line_count || 0 }}</span>
          </div>
          <div v-if="!scenes.length" class="sbw__empty">这一集还没有场。先回剧本拆场。</div>
        </div>

        <div class="sbw__sec" v-if="cameras.length">
          <div class="sbw__hd"><span>本场机位</span></div>
          <div v-for="c in cameras" :key="c" class="sbw__row sbw__row--plain">
            <span class="sbw__dot" />
            <span class="sbw__ttl">{{ c }}</span>
          </div>
        </div>

        <div class="u2-grow" />
        <div class="sbw__foot">
          <div class="u2-tiny u2-dim" style="line-height: 1.8">
            {{ shots.length }} 镜 · {{ totalSecs }}s<br />
            成本 ￥{{ totalCost.toFixed(2) }}
          </div>
        </div>
      </nav>

      <main class="sbw__stage">
        <div class="sbw__head">
          <h1>{{ scene ? `场 ${scene.index} ${scene.location || ''}` : '分镜' }}</h1>
          <span class="u2-mono u2-tiny u2-dim" v-if="scene">{{ shots.length }} 镜 · {{ totalSecs }}s</span>
          <div class="u2-grow" />
          <!-- 导演台才需要场景绑定：选一个场景资产，机位用 02 里的真实坐标 -->
          <template v-if="view === 'stage'">
            <select class="u2-select" style="width: 128px" :value="scene?.asset_id || ''" @change="bindScene($event)">
              <option value="">未绑定场景</option>
              <option v-for="a in sceneAssets" :key="a.asset_id" :value="a.asset_id">{{ a.name }}</option>
            </select>
          </template>
          <UiSeg v-model="view" :options="VIEWS" />
          <button class="u2-btn u2-btn--sm" :disabled="!scene" @click="addShot">加一镜</button>
          <button class="u2-btn u2-btn--sm u2-btn--solid" :disabled="!scene" @click="batchAdd">
            宫格批产 <span class="u2-btn__cost">8 镜</span>
          </button>
        </div>

        <PrecheckBar :items="precheck" @jump="jumpTo" />

        <div class="sbw__scroll">
          <div v-if="loading" class="sbw__hint">正在读分镜…</div>
          <div v-else-if="error" class="sbw__hint is-err">
            {{ error }}<button class="u2-btn u2-btn--sm" style="margin-left: 10px" @click="loadAll">重试</button>
          </div>
          <ShotTable
            v-else-if="view === 'table'"
            :shots="shots"
            :current-id="curShotId"
            @select="selectShot"
          />
          <ShotGrid
            v-else-if="view === 'grid'"
            :shots="shots"
            :current-id="curShotId"
            @select="selectShot"
            @add="addShot"
          />
          <template v-else>
            <div v-if="missingCamCount > 0 && layoutSpots.length" class="sbw__camhint">
              <span>{{ missingCamCount }} 个镜还没选机位，机位点不会出现在房间布局里</span>
              <button class="u2-btn u2-btn--sm" @click="fillMissingCam">用布局机位补齐</button>
            </div>
            <ShotStage :shots="shots" :current="currentShot" :layout-spots="layoutSpots" />
          </template>
        </div>
      </main>

      <ShotInspector
        :shot="currentShot"
        :characters="characters"
        :scene-spots="layoutSpots"
        @patch="onPatchShot"
        @toggle-lock="toggleShotLock"
      />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import UiSeg from '../components/ui/UiSeg.vue'
import PrecheckBar from '../modules/storyboard/PrecheckBar.vue'
import ShotTable from '../modules/storyboard/ShotTable.vue'
import ShotGrid from '../modules/storyboard/ShotGrid.vue'
import ShotStage from '../modules/storyboard/ShotStage.vue'
import ShotInspector from '../modules/storyboard/ShotInspector.vue'
import { fetchTree, fetchEpisode, fetchCharacters } from '../modules/script/api.js'
import { get, patch } from '../api.js'
import {
  fetchShots, createShot, batchShots, patchShot, precheckShots, humanizeShotError,
} from '../modules/storyboard/api.js'

const route = useRoute()
const pid = computed(() => String(route.params.id || ''))
const scriptHref = computed(() => `/projects/${pid.value}/script`)

const VIEWS = [
  { value: 'table', label: '表' },
  { value: 'grid', label: '宫格' },
  { value: 'stage', label: '导演台' },
]

const eps = ref([])
const scenes = ref([])
const sceneId = ref('')
const shots = ref([])
const sceneAssets = ref([])
const layoutSpots = ref([])
const characters = ref([])
const curShotId = ref('')
const view = ref('grid')

const loading = ref(true)
const error = ref('')
const projectName = ref('项目 ' + pid.value.slice(0, 8))

const scene = computed(() => scenes.value.find((s) => s.scene_id === sceneId.value) || null)
const currentShot = computed(() => shots.value.find((s) => s.shot_id === curShotId.value) || null)
const precheck = computed(() => precheckShots(shots.value))
const totalSecs = computed(() =>
  Math.round(shots.value.reduce((n, s) => n + (s.duration_ms || 0), 0) / 100) / 10
)
const totalCost = computed(() => shots.value.reduce((n, s) => n + (s.cost_est || 0), 0))
const cameras = computed(() => [...new Set(shots.value.map((s) => s.camera_pos).filter(Boolean))])

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    const tree = await fetchTree(pid.value)
    eps.value = tree[0]?.episodes || []
    characters.value = await fetchCharacters(pid.value).catch(() => [])
    sceneAssets.value = await get(`/projects/${pid.value}/asset-v2?type=scene`).catch(() => [])
    const firstEp = eps.value[0]
    if (!firstEp) {
      loading.value = false
      return
    }
    const detail = await fetchEpisode(firstEp.episode_id)
    scenes.value = detail.scenes || []
    if (scenes.value.length) await selectScene(scenes.value[0].scene_id)
  } catch (e) {
    error.value = humanizeShotError(e)
  } finally {
    loading.value = false
  }
}

async function selectScene(sid) {
  sceneId.value = sid
  try {
    shots.value = await fetchShots(sid)
    curShotId.value = shots.value[0]?.shot_id || ''
    await loadLayout()
  } catch (e) {
    error.value = humanizeShotError(e)
  }
}

const missingCamCount = computed(() =>
  shots.value.filter((s) => !s.camera_pos).length
)

/** 显式补齐：只填空机位，绝不覆盖用户已选的值 */
async function fillMissingCam() {
  const spot = layoutSpots.value[0]?.name
  if (!spot) return
  const targets = shots.value.filter((s) => !s.camera_pos)
  for (const s of targets) {
    await patch(`/script/shots/${s.shot_id}`, { camera_pos: spot })
  }
  await refresh()
}

async function loadLayout() {
  const aid = scene.value?.asset_id
  if (!aid) { layoutSpots.value = []; return }
  try {
    const lay = await get(`/asset-v2/${aid}/layout`)
    layoutSpots.value = lay.spots || []
  } catch (e) {
    layoutSpots.value = []
  }
}

async function bindScene(e) {
  const aid = e.target.value || null
  if (!scene.value) return
  try {
    const updated = await patch(`/script/scenes/${scene.value.scene_id}`, { asset_id: aid })
    scenes.value = scenes.value.map((s) => s.scene_id === updated.scene_id ? { ...s, ...updated } : s)
    await loadLayout()
  } catch (err) {
    error.value = humanizeShotError(err)
  }
}

function selectShot(id) {
  curShotId.value = id
}

// 视图切换前兜底：没有选中镜就选第一镜，避免导演台空白
function ensureSelection() {
  if (!curShotId.value && shots.value.length) curShotId.value = shots.value[0].shot_id
}

async function addShot() {
  if (!sceneId.value) return
  try {
    const s = await createShot(sceneId.value, {
      shot_size: 'medium', camera_move: 'fixed',
      camera_pos: layoutSpots.value[0]?.name || '',
    })
    await refresh()
    curShotId.value = s.shot_id
  } catch (e) {
    error.value = humanizeShotError(e)
  }
}

async function batchAdd() {
  if (!sceneId.value) return
  try {
    // 机位名要与场景布局一致：绑定了场景就用布局里的第一个机位，
    // 否则留空（不写死 'C1'——场景里没有 C1 时导演台会退回示意位置）
    const defaultSpot = layoutSpots.value[0]?.name || ''
    await batchShots(sceneId.value, 8, {
      shot_size: 'medium', camera_move: 'fixed',
      camera_pos: defaultSpot, duration_ms: 3000,
    })
    await refresh()
    curShotId.value = shots.value[0]?.shot_id || ''
    view.value = 'grid'
  } catch (e) {
    error.value = humanizeShotError(e)
  }
}

async function onPatchShot(fields) {
  if (!currentShot.value) return
  try {
    await patchShot(currentShot.value.shot_id, fields)
    await refresh()
  } catch (e) {
    error.value = humanizeShotError(e)
  }
}

async function toggleShotLock() {
  if (!currentShot.value) return
  await onPatchShot({ locked: !currentShot.value.locked })
}

async function refresh() {
  if (!sceneId.value) return
  shots.value = await fetchShots(sceneId.value)
}

function jumpTo(index) {
  const s = shots.value.find((x) => x.index === index)
  if (s) {
    curShotId.value = s.shot_id
    view.value = 'grid'
  }
}

watch(view, ensureSelection)

onMounted(loadAll)
</script>

<style scoped>
.sbw {
  position: fixed;
  inset: 0;
  z-index: 3300;
  display: flex;
  flex-direction: column;
  background: var(--u2-void);
  color: var(--u2-ink);
  font-family: var(--u2-f-ui);
}
.sbw__top {
  display: flex;
  align-items: center;
  gap: 14px;
  height: 46px;
  flex: none;
  padding: 0 14px;
  background: var(--u2-surface);
  border-bottom: 1px solid var(--u2-line);
}
.sbw__brand { display: flex; align-items: baseline; gap: 8px; }
.sbw__brand b { font-size: 13px; font-weight: 600; }
.sbw__brand span { font-size: 9px; color: var(--u2-ink-4); }
.sbw__crumb { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--u2-ink-2); }
.sbw__crumb em { font-style: normal; color: var(--u2-ink-4); }
.sbw__crumb strong { color: var(--u2-ink); font-weight: 500; }

.sbw__phase { display: flex; height: 26px; border: 1px solid var(--u2-line); border-radius: 2px; overflow: hidden; background: var(--u2-void); }
.sbw__phase > * {
  display: flex; align-items: center; padding: 0 9px;
  font-size: 11px; color: var(--u2-ink-3);
  border-right: 1px solid var(--u2-line);
  white-space: nowrap;
}
.sbw__phase > *:last-child { border-right: none; }
.sbw__phase .is-on { background: var(--u2-raise); color: var(--u2-ink); }

.sbw__body { flex: 1; min-height: 0; display: grid; grid-template-columns: 220px 1fr 336px; }
.sbw__stage { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.sbw__head {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 16px; flex: none;
  background: var(--u2-surface);
  border-bottom: 1px solid var(--u2-line);
}
.sbw__head h1 { font-size: 14px; font-weight: 600; }
.sbw__scroll { flex: 1; min-height: 0; overflow: auto; }

.sbw__nav { display: flex; flex-direction: column; background: var(--u2-surface); border-right: 1px solid var(--u2-line); }
.sbw__sec { padding: 12px 8px 4px; }
.sbw__hd {
  display: flex; align-items: center; gap: 6px;
  padding: 0 8px 6px;
  font-size: 10px; letter-spacing: 0.1em; color: var(--u2-ink-4); text-transform: uppercase;
}
.sbw__row {
  display: flex; align-items: center; gap: 7px;
  height: 30px; padding: 0 8px; border-radius: 2px;
  color: var(--u2-ink-2); font-size: 12.5px; cursor: pointer;
}
.sbw__row:hover { background: var(--u2-panel); color: var(--u2-ink); }
.sbw__row.is-on { background: var(--u2-raise); color: var(--u2-ink); }
.sbw__row.is-on::before {
  content: ""; width: 2px; height: 14px; margin-left: -8px; margin-right: 6px;
  background: var(--u2-primary); border-radius: 2px;
}
.sbw__row--plain { cursor: default; height: 26px; }
.sbw__no { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-ink-4); width: 18px; }
.sbw__ttl { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sbw__dot { width: 5px; height: 5px; border-radius: 50%; background: var(--u2-primary); margin-left: 4px; }
.sbw__empty { padding: 8px 10px 14px; font-size: 11px; line-height: 1.6; color: var(--u2-ink-4); }
.sbw__foot { padding: 10px 14px; border-top: 1px solid var(--u2-line); }
.sbw__hint { padding: 40px 20px; font-size: 12px; color: var(--u2-ink-3); }
.sbw__hint.is-err { color: var(--u2-rose); }

@media (max-width: 1200px) {
  .sbw__body { grid-template-columns: 190px 1fr 300px; }
  .sbw__phase > *:nth-child(n + 5) { display: none; }
}
@media (max-width: 980px) {
  .sbw__body { grid-template-columns: 1fr; }
  .sbw__body > :first-child, .sbw__body > :last-child { display: none; }
}

.sbw__camhint {
  display: flex; align-items: center; gap: 10px;
  margin: 8px 12px 0; padding: 7px 10px;
  background: var(--u2-amber-soft); border: 1px solid #55401f; border-radius: 3px;
  font-size: 11px; color: var(--u2-amber); line-height: 1.6;
}
.sbw__camhint span { flex: 1; }
</style>
