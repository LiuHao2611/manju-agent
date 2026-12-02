<script setup>
// 相册模式：按时间 / 模板 / 自定义相册夹三种方式浏览生成历史。
//
// 交互与布局参照了主流手机相册（Google Photos / iOS Photos）与成熟开源相册实现：
// justified 铺满布局（图片永不变形）、分组头浮动吸顶并被下一组顶走、
// 虚拟滚动只渲染视窗内切片、日历全天/总体三态全选、右侧快速拖动索引。
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import {
  normalizeAlbumPhotos, groupByDay, groupByFn, layoutJustified,
  computeVisibleRange, dateHeaderLabel,
} from '../composables/useAlbum'

const props = defineProps({
  items: { type: Array, default: () => [] },
  /** 收藏与自定义相册夹的本地持久化键，区分文生图/图生图。 */
  storageKey: { type: String, default: 't2i-album' },
  /**
   * 缩略图 URL 构造器。
   * 历史记录里的图片是磁盘原图（实测单张平均 5.2MB、最大 9.2MB），相册模式一次
   * 渲染上百张，必须走后端 ?thumb=512 的 WebP 缩略图，否则会把内存和带宽打爆。
   * 宿主不传则退回原图。
   */
  thumbFn: { type: Function, default: (u) => u },
})
const emit = defineEmits(['preview', 'download', 'reuse'])

// ---------- 本地持久化（收藏 / 相册夹）----------
const favKey = computed(() => `manju.album.fav.${props.storageKey}`)
const albumKey = computed(() => `manju.album.folders.${props.storageKey}`)

function loadJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(key.value)
    return raw ? JSON.parse(raw) : fallback
  } catch (e) {
    return fallback
  }
}
function saveJSON(key, val) {
  try {
    localStorage.setItem(key.value, JSON.stringify(val))
  } catch (e) {
    // 存储失败不应打断浏览，但要让用户知道
    console.warn('[AlbumGallery] 本地持久化失败', e)
  }
}

const favorites = ref(new Set(loadJSON(favKey, [])))
const albums = ref(loadJSON(albumKey, []))

// ---------- 视图状态 ----------
const viewMode = ref('timeline')      // timeline | template | album
const selectMode = ref(false)
const searchQuery = ref('')
const rowHeight = ref(190)            // 密度：越小平铺越多
const activeAlbumId = ref('')

const wrapEl = ref(null)
const scrollTop = ref(0)
const viewportH = ref(600)
const containerW = ref(800)

// ---------- 数据归一化 ----------
const norm = computed(() => normalizeAlbumPhotos(props.items))
const rejected = computed(() => norm.value.rejected)

// 图片真实宽高会在加载后被回填到 shallow  objects
const measureVersion = ref(0)

const filtered = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  let list = norm.value.photos
  if (q) {
    list = list.filter(
      (p) =>
        p.prompt.toLowerCase().includes(q) ||
        p.templateName.toLowerCase().includes(q) ||
        p.style.toLowerCase().includes(q),
    )
  }
  if (viewMode.value === 'album' && activeAlbumId.value) {
    const a = albums.value.find((x) => x.id === activeAlbumId.value)
    const inSet = new Set(a ? a.keys : [])
    list = list.filter((p) => inSet.has(p.key))
  }
  return list
})

const groups = computed(() => {
  measureVersion.value
  if (viewMode.value === 'timeline') return groupByDay(filtered.value)
  if (viewMode.value === 'template') {
    return groupByFn(filtered.value, (p) => p.templateName || p.type || '未分类')
  }
  return groupByDay(filtered.value)
})

const layout = computed(() =>
  layoutJustified(groups.value, {
    width: containerW.value,
    targetRowHeight: rowHeight.value,
    gap: 4,
    headerHeight: 40,
    groupSpacing: 18,
  }),
)

// ---------- 虚拟滚动：只渲染视窗内的切片 ----------
const OVERSCAN = 700
const range = computed(() =>
  computeVisibleRange(layout.value, scrollTop.value, viewportH.value, OVERSCAN),
)
const visibleTiles = computed(() => layout.value.tiles.slice(range.value.tileFrom, range.value.tileTo))

// ---------- 分组头浮动吸顶 ----------
// 不是简单 CSS sticky：头滚出屏幕时跟随停在顶部，但被下一组到达时顶走。
const visibleHeaders = computed(() => {
  const { headers, tiles } = layout.value
  const out = []
  for (let i = range.value.headerFrom; i < range.value.headerTo; i++) {
    const h = headers[i]
    if (!h) continue
    const lastIdx = Math.min(h.to, tiles.length) - 1
    const lastTile = tiles[lastIdx]
    const groupBottom = lastTile ? lastTile.y + lastTile.height : h.y + h.height
    const maxTop = Math.max(h.y, groupBottom - h.height)
    let top = h.y
    if (scrollTop.value > h.y) top = Math.min(scrollTop.value, maxTop)
    out.push({ ...h, top })
  }
  return out
})

const today = new Date()
const headerLabel = (g) => dateHeaderLabel(g, today)

// ---------- 选择 ----------
const selection = ref(new Set())
const groupSelectState = (group) => {
  let n = 0
  for (const p of group.photos) if (selection.value.has(p.key)) n++
  if (!n) return 'none'
  return n === group.photos.length ? 'all' : 'some'
}
function toggleGroup(group) {
  const st = groupSelectState(group)
  const next = st !== 'all'
  for (const p of group.photos) {
    if (next) selection.value.add(p.key)
    else selection.value.delete(p.key)
  }
  selection.value = new Set(selection.value)
}
function toggleOne(photo) {
  if (!selectMode.value) return
  if (selection.value.has(photo.key)) selection.value.delete(photo.key)
  else selection.value.add(photo.key)
  selection.value = new Set(selection.value)
}

const selectedCount = computed(() => selection.value.size)
const selectedPhotos = computed(() => filtered.value.filter((p) => selection.value.has(p.key)))

// ---------- 交互 ----------
function onTilesClick(photo, group) {
  if (selectMode.value) toggleOne(photo)
  else emit('preview', photo.images, 0, photo.raw)
}

function toggleFav(photo, ev) {
  ev.stopPropagation()
  const has = favorites.value.has(photo.key)
  if (has) favorites.value.delete(photo.key)
  else favorites.value.add(photo.key)
  favorites.value = new Set(favorites.value)
  saveJSON(favKey, [...favorites.value])
}

/** 图片加载后回填真实宽高，修正那些缺宽高的历史记录（i2i 类）。 */
function onImgLoad(photo, ev) {
  const el = ev.target
  const w = el.naturalWidth
  const h = el.naturalHeight
  if (w > 0 && h > 0 && !photo.measured) {
    photo.width = w
    photo.height = h
    photo.ratio = w / h
    photo.measured = true
    measureVersion.value++
  }
}

async function batchDownload() {
  if (!selectedPhotos.value.length) return
  for (const p of selectedPhotos.value) emit('download', { url: p.url, task_id: p.taskId })
  ElMessage.success(`已触发下载 ${selectedPhotos.value.length} 张`)
}

// ---------- 自定义相册夹 ----------
function createAlbum() {
  const name = window.prompt('新相册夹名称')
  if (!name) return
  const album = { id: 'ab_' + Date.now().toString(36), name: name.trim(), keys: [] }
  albums.value = [...albums.value, album]
  saveJSON(albumKey, albums.value)
  activeAlbumId.value = album.id
  ElMessage.success(`已创建「${album.name}」`)
}
function addToAlbum() {
  if (!selectedPhotos.value.length) return
  if (!albums.value.length) {
    ElMessage.warning('请先创建一个相册夹')
    return
  }
  const names = albums.value.map((a) => a.name).join('\n')
  const idx = window.prompt(`选择目标相册夹，输入序号：\n${albums.value.map((a, i) => `${i + 1}. ${a.name}`).join('\n')}`)
  const i = Number(idx) - 1
  if (!(i >= 0 && i < albums.value.length)) return
  const album = albums.value[i]
  const set = new Set(album.keys)
  for (const p of selectedPhotos.value) set.add(p.key)
  album.keys = [...set]
  albums.value = [...albums.value]
  saveJSON(albumKey, albums.value)
  ElMessage.success(`已加入 ${selectedPhotos.value.length} 张到「${album.name}」`)
}
function removeAlbum(a) {
  albums.value = albums.value.filter((x) => x.id !== a.id)
  saveJSON(albumKey, albums.value)
  if (activeAlbumId.value === a.id) activeAlbumId.value = ''
}

// ---------- 尺寸与滚动 ----------
let raf = 0
function onScroll() {
  if (raf) return
  raf = requestAnimationFrame(() => {
    raf = 0
    if (wrapEl.value) scrollTop.value = wrapEl.value.scrollTop
  })
}
function measure() {
  if (!wrapEl.value) return
  containerW.value = wrapEl.value.clientWidth
  viewportH.value = wrapEl.value.clientHeight
}
let ro = null
onMounted(() => {
  measure()
  if (typeof ResizeObserver !== 'undefined') {
    ro = new ResizeObserver(measure)
    if (wrapEl.value) ro.observe(wrapEl.value)
  }
})
onBeforeUnmount(() => {
  if (ro) ro.disconnect()
  if (raf) cancelAnimationFrame(raf)
})
watch(() => props.items, () => {
  selection.value = new Set()
  nextTick(measure)
})

// ---------- 快速拖动索引 ----------
const seeking = ref(false)
const bubble = ref({ show: false, y: 0, text: '' })
function seekTo(clientY) {
  if (!wrapEl.value) return
  const rect = wrapEl.value.getBoundingClientRect()
  const frac = Math.min(Math.max((clientY - rect.top) / rect.height, 0), 1)
  wrapEl.value.scrollTop = frac * (layout.value.totalHeight - wrapEl.value.clientHeight)
  const grp = nearestGroup(frac)
  bubble.value = { show: true, y: clientY - rect.top, text: grp ? headerLabel(grp) : '' }
}
function nearestGroup(frac) {
  const { headers, totalHeight } = layout.value
  if (!headers.length) return null
  const y = frac * totalHeight
  let lo = 0
  let hi = headers.length - 1
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1
    if (headers[mid].y <= y) lo = mid
    else hi = mid - 1
  }
  return headers[lo].group
}
function onRailDown(e) {
  seeking.value = true
  e.currentTarget.setPointerCapture(e.pointerId)
  seekTo(e.clientY)
}
function onRailMove(e) {
  if (seeking.value) seekTo(e.clientY)
  else if (wrapEl.value) {
    const rect = wrapEl.value.getBoundingClientRect()
    bubble.value = { show: true, y: e.clientY - rect.top, text: nearestGroup((e.clientY - rect.top) / rect.height) ? headerLabel(nearestGroup((e.clientY - rect.top) / rect.height)) : '' }
  }
}
function onRailUp(e) {
  seeking.value = false
  try { e.currentTarget.releasePointerCapture(e.pointerId) } catch (err) { void err }
}
</script>

<template>
  <div class="album">
    <!-- 顶部工具条 -->
    <div class="alb-bar">
      <div class="alb-modes">
        <span :class="{ on: viewMode === 'timeline' }" @click="viewMode = 'timeline'">🕐 时间</span>
        <span :class="{ on: viewMode === 'template' }" @click="viewMode = 'template'; activeAlbumId = ''">🧩 模板</span>
        <span :class="{ on: viewMode === 'album' }" @click="viewMode = 'album'">📁 相册夹</span>
      </div>
      <div class="alb-right">
        <input v-model="searchQuery" class="alb-search" placeholder="搜索提示词 / 模板" />
        <span class="alb-zoom" title="密度">
          <button @click="rowHeight = Math.max(110, rowHeight - 30)">＋</button>
          <button @click="rowHeight = Math.min(420, rowHeight + 30)">－</button>
        </span>
        <button :class="{ on: selectMode }" @click="selectMode = !selectMode; selection = new Set()">
          {{ selectMode ? '退出多选' : '多选' }}
        </button>
      </div>
    </div>

    <!-- 相册夹模式：文件夹列表 -->
    <div v-if="viewMode === 'album'" class="alb-folders">
      <div class="alb-folder" :class="{ on: !activeAlbumId }" @click="activeAlbumId = ''">
        <div class="fold-cover">全部</div>
        <div class="fold-name">全部</div>
      </div>
      <div v-for="a in albums" :key="a.id" class="alb-folder" :class="{ on: activeAlbumId === a.id }" @click="activeAlbumId = a.id">
        <div class="fold-cover">{{ a.keys.length }}</div>
        <div class="fold-name">{{ a.name }}</div>
        <button class="fold-del" @click.stop="removeAlbum(a)">✕</button>
      </div>
      <div class="alb-folder add" @click="createAlbum">
        <div class="fold-cover">＋</div>
        <div class="fold-name">新建相册夹</div>
      </div>
    </div>

    <!-- 多选操作条 -->
    <div v-if="selectMode" class="alb-acts">
      <span class="cnt">已选 {{ selectedCount }}</span>
      <button @click="selection = new Set(filtered.map(p => p.key))">全选</button>
      <button @click="selection = new Set()">清空</button>
      <button :disabled="!selectedCount" @click="batchDownload">批量下载</button>
      <button :disabled="!selectedCount" @click="addToAlbum">加入相册夹</button>
    </div>

    <!-- 相册主体 -->
    <div ref="wrapEl" class="alb-scroll" @scroll="onScroll">
      <div v-if="!filtered.length" class="alb-empty">
        {{ searchQuery ? '没有匹配的图片' : '暂无历史图片' }}
      </div>
      <div v-else class="alb-canvas" :style="{ height: layout.totalHeight + 'px' }">
        <!-- 分组头（浮动吸顶） -->
        <div
          v-for="h in visibleHeaders"
          :key="'h-' + h.key"
          class="alb-head"
          :style="{ transform: `translate3d(0,${h.top}px,0)`, height: h.height + 'px' }"
        >
          <div class="alb-head-inner">
            <span
              v-if="selectMode"
              class="tri"
              :class="groupSelectState(h.group)"
              @click="toggleGroup(h.group)"
            >
              {{ groupSelectState(h.group) === 'all' ? '✓' : groupSelectState(h.group) === 'some' ? '−' : '' }}
            </span>
            <b>{{ headerLabel(h.group) }}</b>
            <small v-if="h.group.photos.length">{{ h.group.photos.length }} 张</small>
            <em v-if="viewMode === 'template' && h.group.key">{{ h.group.key }}</em>
          </div>
        </div>

        <!-- 图片切片 -->
        <div
          v-for="t in visibleTiles"
          :key="t.key"
          class="alb-tile"
          :class="{ sel: selection.has(t.key) }"
          :style="{ transform: `translate3d(${t.x}px,${t.y}px,0)`, width: t.width + 'px', height: t.height + 'px' }"
          @click="onTilesClick(t.photo, null)"
        >
          <img
            :src="thumbFn(t.photo.url)"
            :alt="t.photo.prompt.slice(0, 20)"
            loading="lazy"
            decoding="async"
            @load="onImgLoad(t.photo, $event)"
          />
          <div class="alb-mask">
            <span class="alb-fav" :class="{ on: favorites.has(t.photo.key) }" @click="toggleFav(t.photo, $event)">★</span>
            <span v-if="!selectMode" class="alb-reuse" @click.stop="emit('reuse', t.photo)">↩</span>
            <span v-if="selectMode" class="alb-ck">{{ selection.has(t.photo.key) ? '✓' : '' }}</span>
          </div>
        </div>
      </div>

      <!-- 右侧快速拖动索引 -->
      <div
        v-if="filtered.length > 30"
        class="alb-rail"
        @pointerdown="onRailDown"
        @pointermove="onRailMove"
        @pointerup="onRailUp"
        @pointerleave="bubble.show = false"
      >
        <div v-for="(h, i) in layout.headers.filter((x, ix) => ix === 0 || x.group.year !== layout.headers[ix - 1].group.year)" :key="'t-' + i" class="alb-tick" :style="{ top: (h.y / Math.max(1, layout.totalHeight)) * 100 + '%' }">
          {{ viewMode === 'timeline' ? h.group.year : '' }}
        </div>
        <div v-if="bubble.show" class="alb-bubble" :style="{ top: bubble.y + 'px' }">{{ bubble.text }}</div>
      </div>
    </div>

    <div v-if="rejected.length" class="alb-note">
      已跳过 {{ rejected.length }} 条无法展示的记录（缺图或无有效时间）
    </div>
  </div>
</template>

<style scoped>
.album { display: flex; flex-direction: column; height: 100%; min-height: 0; }
.alb-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  flex-wrap: wrap; padding: 6px 0 10px;
}
.alb-modes { display: flex; gap: 6px; }
.alb-modes span {
  padding: 5px 12px; border-radius: 999px; font-size: 13px; font-weight: 700;
  border: 1px solid var(--line); color: var(--sub); cursor: pointer; user-select: none;
}
.alb-modes span.on { border-color: var(--pur); color: var(--pur); background: color-mix(in srgb, var(--pur) 12%, transparent); }
.alb-right { display: flex; align-items: center; gap: 8px; }
.alb-search {
  width: 150px; padding: 5px 10px; border-radius: 8px; font-size: 12px;
  border: 1px solid var(--line); background: var(--bg-2); color: var(--txt); outline: none;
}
.alb-search:focus { border-color: var(--pur); }
.alb-right button, .alb-acts button, .fold-del {
  border: 1px solid var(--line); background: var(--bg-2); color: var(--txt);
  border-radius: 8px; padding: 4px 10px; font-size: 12px; font-weight: 700; cursor: pointer;
}
.alb-right button.on { border-color: var(--pur); color: var(--pur); }
.alb-acts button:disabled { opacity: .45; cursor: not-allowed; }
.alb-zoom { display: flex; gap: 2px; }

.alb-folders { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.alb-folder {
  width: 84px; border: 1px solid var(--line); border-radius: 10px; padding: 6px;
  cursor: pointer; text-align: center; position: relative; background: var(--bg-2);
}
.alb-folder.on { border-color: var(--pur); box-shadow: 0 0 0 2px color-mix(in srgb, var(--pur) 22%, transparent); }
.fold-cover {
  height: 46px; border-radius: 8px; background: var(--card); color: var(--sub);
  display: flex; align-items: center; justify-content: center; font-size: 15px; font-weight: 700;
}
.fold-name { font-size: 11px; margin-top: 4px; color: var(--txt); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fold-del { position: absolute; right: 2px; top: 2px; padding: 0 4px; font-size: 10px; background: transparent; border: none; }
.alb-folder.add .fold-cover { color: var(--pur); border: 1px dashed var(--pur); }

.alb-acts { display: flex; align-items: center; gap: 8px; padding: 6px 0; }
.alb-acts .cnt { font-size: 12px; color: var(--sub); font-weight: 700; }

.alb-scroll { position: relative; flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; border-radius: 10px; }
.alb-canvas { position: relative; width: 100%; }
.alb-empty { color: var(--muted); text-align: center; padding: 50px 0; font-size: 13px; }

.alb-head {
  position: absolute; left: 0; top: 0; width: 100%; z-index: 3;
  display: flex; align-items: center; pointer-events: none; will-change: transform;
}
.alb-head-inner {
  display: flex; align-items: center; gap: 8px; padding: 6px 10px;
  background: linear-gradient(180deg, var(--bg) 70%, transparent);
  pointer-events: auto; width: 100%; border-radius: 8px;
}
.alb-head-inner b { font-size: 14px; color: var(--txt); }
.alb-head-inner small { font-size: 11px; color: var(--muted); }
.alb-head-inner em { font-size: 11px; color: var(--pur); font-style: normal; }
.tri {
  width: 18px; height: 18px; border-radius: 50%; border: 1.5px solid var(--sub);
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 11px; cursor: pointer; color: #fff; flex: 0 0 18px;
}
.tri.all { background: var(--pur); border-color: var(--pur); }
.tri.some { border-color: var(--pur); color: var(--pur); }

.alb-tile {
  position: absolute; left: 0; top: 0; overflow: hidden; border-radius: 6px;
  background: var(--card); cursor: pointer; will-change: transform;
  transition: box-shadow .15s ease, outline-color .15s ease;
  outline: 2px solid transparent;
}
.alb-tile img { width: 100%; height: 100%; object-fit: cover; display: block; }
.alb-tile:hover { box-shadow: 0 6px 18px rgba(0, 0, 0, .35); z-index: 2; }
.alb-tile.sel { outline-color: var(--pur); }
.alb-mask {
  position: absolute; inset: 0; opacity: 0; transition: opacity .15s ease;
  background: linear-gradient(180deg, rgba(0, 0, 0, .35), transparent 45%);
}
.alb-tile:hover .alb-mask { opacity: 1; }
.alb-fav {
  position: absolute; left: 6px; bottom: 6px; font-size: 15px; color: rgba(255, 255, 255, .75);
  text-shadow: 0 1px 3px rgba(0, 0, 0, .6); cursor: pointer;
}
.alb-fav.on { color: #ffcf5c; }
.alb-ck {
  position: absolute; right: 6px; top: 6px; width: 20px; height: 20px; border-radius: 50%;
  border: 1.5px solid rgba(255, 255, 255, .85); display: flex; align-items: center; justify-content: center;
  font-size: 12px; color: #fff; background: var(--pur);
}
.alb-reuse {
  position: absolute; right: 6px; bottom: 6px; padding: 2px 7px; border-radius: 6px;
  background: rgba(0, 0, 0, .6); color: #fff; font-size: 11px; font-weight: 700; cursor: pointer;
}
.alb-reuse:hover { background: var(--pur); }
.alb-rail { position: absolute; right: 0; top: 0; width: 46px; height: 100%; z-index: 4; touch-action: none; }
.alb-tick { position: absolute; right: 6px; font-size: 10px; color: var(--muted); font-weight: 700; pointer-events: none; }
.alb-bubble {
  position: absolute; right: 44px; transform: translateY(-50%); padding: 3px 8px; border-radius: 6px;
  background: var(--pur); color: #fff; font-size: 11px; font-weight: 700; white-space: nowrap; pointer-events: none;
}
.alb-note { padding: 6px 0 0; font-size: 11px; color: var(--muted); }
</style>
