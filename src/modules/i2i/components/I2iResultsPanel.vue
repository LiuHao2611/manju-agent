<script setup>
import { useI2i } from '../composables/useI2i.js'
import { useGalleryLayout } from '../../shared/composables/useGalleryLayout.js'
import LoadingLines from '../../shared/components/LoadingLines.vue'
import HistoryListRow from '../../shared/components/HistoryListRow.vue'
import HistoryFilterBar from '../../shared/components/HistoryFilterBar.vue'
import AlbumGallery from '../../shared/components/AlbumGallery.vue'

// 画廊布局切换（与文生图共用同一 composable 与 localStorage key，两页切换行为一致）
const { layoutMode, setLayout, layoutOptions } = useGalleryLayout()

const {
  results, compareBefore, compareAfter, slider, afterClip,
  historyTab, historyItems, trashItems, loadingHistory,
  historyPage, historyHasPrev, historyHasNext, historyTotal, trashTotal, trashHasNext,
  batchMode, selectedIds, itemModel, itemPlatform, modeLabelOf,
  loadHistory, loadMoreHistory, loadMoreTrash, onHistoryTab, useHistoryPrompt, useAsSource, deleteHistoryItem,
  toggleSelect, loadTrash, restoreItem, batchDelete, onHistoryCardClick,
  openPreview, imgLoadLog, download,
  // 活跃任务（队列可见性）
  i2iActiveCount, isI2iActive, i2iStatusLabel, cancelI2iTask,
  // 历史筛选（关键词/工作流模板/排序，与文生图共用 HistoryFilterBar）
  i2iTemplates,
  histSearchInput, histTemplateId, histSort, histFilterActive,
  onHistSearchInput, applyHistSearchNow, clearHistSearch, pickHistTemplate, toggleHistSort, resetHistFilters,
} = useI2i()

// 缩略图 URL（与文生图对齐）：历史记录指向磁盘原图，实测单张可达数 MB，
// 相册模式一次渲染上百张必须走后端缩略图，否则带宽与内存会被打满。
const THUMB_SIZE = 512
function thumbUrl (u) {
  if (!u) return u
  return u + (u.includes('?') ? '&' : '?') + 'thumb=' + THUMB_SIZE
}

function selAll(e) {
  if (e.target.checked) selectedIds.value = historyItems.value.map(h => h.task_id)
  else selectedIds.value = []
}

// ---- 列表模式行操作（与文生图同一套 HistoryListRow，操作项按图生图语义给）----
function historyRowActions(h) {
  if (isI2iActive(h)) return [{ key: 'cancel', label: '取消任务', tone: 'danger' }]
  const acts = [{ key: 'reuse', label: '载入参数' }, { key: 'source', label: '作源图' }]
  if ((h.images || []).length) acts.push({ key: 'open', label: '预览' })
  acts.push({ key: 'delete', label: '删除', tone: 'danger' })
  return acts
}
function trashRowActions() {
  return [{ key: 'restore', label: '恢复' }, { key: 'open', label: '预览' }]
}
function onRowAction(key, h) {
  if (key === 'cancel') return cancelI2iTask(h)
  if (key === 'reuse') return useHistoryPrompt(h)
  if (key === 'source') return useAsSource(h)
  if (key === 'open') return onHistoryCardClick(h)
  if (key === 'delete') return deleteHistoryItem(h)
  if (key === 'restore') return restoreItem(h)
}
</script>

<template>
  <div class="panel glass right results-panel">
    <!-- 顶部统一 tabs：本次结果 / 编辑历史 / 回收站（互斥，与 t2i 对齐） -->
    <div class="res-tabs">
      <button :class="{ active: historyTab === 'current' }" @click="onHistoryTab('current')">
        本次结果<small v-if="results.length" class="muted">（{{ results.length }}）</small>
      </button>
      <button :class="{ active: historyTab === 'history' }" @click="onHistoryTab('history')">
        编辑历史<small v-if="historyTotal" class="muted">（{{ historyTotal }}）</small>
      </button>
      <button :class="{ active: historyTab === 'trash' }" @click="onHistoryTab('trash')">回收站</button>
      <div class="res-spacer"></div>
      <!-- 布局切换（与文生图一致：网格 / 瀑布流 / 紧凑 / 列表） -->
      <div class="layout-switcher" v-if="historyTab === 'history' || historyTab === 'trash'">
        <button
          v-for="opt in layoutOptions"
          :key="opt.value"
          :class="['btn', 'sm', 'ghost', 'layout-btn', { active: layoutMode === opt.value }]"
          :title="opt.description"
          @click="setLayout(opt.value)"
        >{{ opt.icon }}</button>
      </div>
      <button v-if="historyTab === 'history'" class="btn sm ghost" @click="batchMode = !batchMode; selectedIds = []">
        {{ batchMode ? '退出批量' : '批量管理' }}
      </button>
      <button v-if="historyTab === 'history' && batchMode" class="btn sm danger" :disabled="!selectedIds.length" @click="batchDelete()">
        删除（{{ selectedIds.length }}）
      </button>
    </div>

    <div class="res-content">
    <!-- ========== 本次结果 ========== -->
    <div v-if="historyTab === 'current'">
      <!-- 前后对比（本次结果顶部，保留原 UX） -->
      <div class="param-group" v-if="compareBefore && compareAfter">
        <div class="g-title">前后对比（拖动滑块）</div>
        <div class="compare">
          <div class="compare-after"><img :src="compareAfter" @error="imgLoadLog($event, false)" alt="处理后" /></div>
          <img class="compare-before" :src="compareBefore" :style="afterClip" @error="imgLoadLog($event, false)" alt="原图" />
        </div>
        <input type="range" min="0" max="100" v-model="slider" class="c-slider" />
      </div>

      <div v-if="!results.length" class="empty">
        还没有生成结果。左侧填写提示词后点击「开始生成」，由本地 ComfyUI 实时产出。
      </div>
      <div v-else class="gen-grid">
        <div class="gen-item" v-for="(r, i) in results" :key="i" @click="openPreview(r)">
          <img :src="r.url" @error="imgLoadLog(r, false, $event)" alt="结果" draggable="false" />
          <div class="gen-badge">{{ r.mode }}</div>
          <div class="gen-actions">
            <button @click.stop="useAsSource(r)">作源图</button>
            <button @click.stop="openPreview(r)">预览</button>
          </div>
        </div>
      </div>
    </div>

    <!-- ========== 编辑历史 ========== -->
    <div v-else-if="historyTab === 'history'">
      <!-- 队列状态提示（与 t2i 侧一致） -->
      <div v-if="i2iActiveCount > 0" class="queue-banner" @click="$router.push('/tasks')">
        <span class="qb-pulse"></span>
        <span>有 <b>{{ i2iActiveCount }}</b> 个任务在排队或生成中，点击前往「推理监控」查看/取消</span>
        <span class="qb-arrow">→</span>
      </div>
      <!-- 筛选栏（2026-09-21）：关键词搜索 + 工作流模板 + 排序，服务端筛选与「加载更多」分页兼容 -->
      <HistoryFilterBar
        :templates="i2iTemplates"
        v-model:search-input="histSearchInput"
        v-model:template-id="histTemplateId"
        v-model:sort="histSort"
        :active="histFilterActive"
        @search-input="onHistSearchInput"
        @search-clear="clearHistSearch"
        @search-enter="applyHistSearchNow"
        @pick-template="pickHistTemplate"
        @toggle-sort="toggleHistSort"
        @reset="resetHistFilters"
      />
      <div class="hist-tools" v-if="batchMode">
        <label><input type="checkbox" :checked="selectedIds.length === historyItems.length && historyItems.length" @change="selAll" /> 全选</label>
        <button class="btn ghost sm" :disabled="!selectedIds.length" @click="batchDelete">批量删除</button>
      </div>
      <LoadingLines v-if="loadingHistory && !historyItems.length" text="加载历史中…" :lines="4" />
      <div v-else-if="!historyItems.length" class="empty small">
        {{ histFilterActive ? '没有符合筛选条件的编辑历史，可调整关键词或清除筛选。' : '暂无编辑历史。生成成功后会出现在这里。' }}
      </div>
      <!-- 相册模式：手机相册式浏览（justified 铺满 + 时间/模板/相册夹分组 + 虚拟滚动） -->
      <AlbumGallery v-else-if="layoutMode === 'album'" class="hist-album" style="height:100%;min-height:0" :items="historyItems" :thumb-fn="thumbUrl" storage-key="i2i" @preview="(imgs, idx, meta) => openPreview(meta)" @download="download" @reuse="useHistoryPrompt" />
      <!-- 列表模式：高信息密度行（提示词 + 参数/元信息 chips + 常显操作） -->
      <div v-else-if="layoutMode === 'list'" class="hist-rows">
        <HistoryListRow
          v-for="h in historyItems" :key="h.task_id"
          :item="h" scene="i2i"
          :mode-label="modeLabelOf(h)"
          :platform="itemPlatform(h)"
          :status-text="i2iStatusLabel(h.status)"
          :active="isI2iActive(h)"
          :batch-mode="batchMode" :selected="selectedIds.includes(h.task_id)"
          :actions="historyRowActions(h)"
          @open="onHistoryCardClick(h)"
          @select="toggleSelect(h.task_id)"
          @action="(k) => onRowAction(k, h)"
        />
      </div>
      <div v-else class="asset-grid">
        <div class="cell" v-for="h in historyItems" :key="h.task_id"
          :class="{ sel: selectedIds.includes(h.task_id), 'cell-active': isI2iActive(h) }" @click="onHistoryCardClick(h)">
          <!-- 活跃任务无图时显示状态占位 -->
          <img v-if="(h.images && h.images.length)" :src="(h.images[0] && h.images[0].url) || h.url || (h.result && h.result.url)"
            @error="imgLoadLog(h, false, $event)" alt="历史" draggable="false" />
          <div v-else class="ph-placeholder">
            <span class="ph-status">{{ i2iStatusLabel(h.status) }}</span>
          </div>
          <!-- 活跃任务状态徽标 -->
          <div v-if="isI2iActive(h)" class="card-status-badge" :class="'csb-' + h.status">
            {{ i2iStatusLabel(h.status) }}
          </div>
          <div class="cell-mode" v-if="modeLabelOf(h)">{{ modeLabelOf(h) }}</div>
          <div class="cell-ov">
            <div class="cell-tip">{{ itemPlatform(h) }} · {{ itemModel(h) }} · {{ h.status || 'queued' }}</div>
            <div class="cell-acts" v-if="!batchMode">
              <button v-if="isI2iActive(h)" @click.stop="cancelI2iTask(h)">取消</button>
              <template v-if="!isI2iActive(h)">
                <button @click.stop="useHistoryPrompt(h)">载入</button>
                <button @click.stop="useAsSource(h)">源图</button>
                <button @click.stop="deleteHistoryItem(h)">删除</button>
              </template>
            </div>
          </div>
          <input v-if="batchMode" type="checkbox" class="cell-sel" :checked="selectedIds.includes(h.task_id)" />
        </div>
      </div>
      <div class="load-more" v-if="historyItems.length">
        <span class="lm-meta">已展示 {{ historyItems.length }} / 共 {{ historyTotal }} 张</span>
        <LoadingLines v-if="loadingHistory" class="lm-loading" compact text="加载中…" :lines="2" />
        <button v-else-if="historyHasNext" class="btn sm primary lm-btn" @click="loadMoreHistory">加载更多</button>
        <span v-else class="lm-end">— 已展示全部 {{ historyTotal }} 张 —</span>
      </div>
    </div>

    <!-- ========== 回收站 ========== -->
    <div v-else>
      <LoadingLines v-if="loadingHistory && !trashItems.length" text="加载回收站中…" :lines="4" />
      <div v-else-if="!trashItems.length" class="empty small">回收站为空</div>
      <div v-else-if="layoutMode === 'list'" class="hist-rows">
        <HistoryListRow
          v-for="h in trashItems" :key="h.task_id"
          :item="h" scene="i2i"
          :mode-label="modeLabelOf(h)"
          platform="已删除"
          status-text="已删除"
          :actions="trashRowActions()"
          @open="restoreItem(h)"
          @action="(k) => onRowAction(k, h)"
        />
      </div>
      <div v-else class="asset-grid">
        <div class="cell" v-for="h in trashItems" :key="h.task_id" @click="restoreItem(h)">
          <img :src="(h.images && h.images[0] && h.images[0].url) || h.url" @error="imgLoadLog(h, false, $event)" alt="回收站" draggable="false" />
          <div class="cell-mode" v-if="modeLabelOf(h)">{{ modeLabelOf(h) }}</div>
          <div class="cell-ov"><div class="cell-tip">点击恢复</div></div>
        </div>
      </div>
      <div class="load-more" v-if="trashItems.length">
        <span class="lm-meta">已展示 {{ trashItems.length }} / 共 {{ trashTotal }} 张</span>
        <LoadingLines v-if="loadingHistory" class="lm-loading" compact text="加载中…" :lines="2" />
        <button v-else-if="trashHasNext" class="btn sm primary lm-btn" @click="loadMoreTrash">加载更多</button>
        <span v-else class="lm-end">— 已展示全部 {{ trashTotal }} 张 —</span>
      </div>
    </div>
    </div>
  </div>
</template>

<style scoped>
/* 图生图历史卡片：常显模式标签（高清放大 / 局部重绘 …），与文生图历史区分 */
.cell-mode {
  position: absolute;
  top: 6px;
  left: 6px;
  z-index: 2;
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  color: #fff;
  background: rgba(20, 20, 30, 0.62);
  backdrop-filter: blur(4px);
  -webkit-backdrop-filter: blur(4px);
  border: 1px solid rgba(255, 255, 255, 0.14);
  pointer-events: none;
}
/* 加载更多分页器（与文生图 T2iResultsPanel 风格统一） */
.load-more {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14px;
  flex-wrap: wrap;
  margin: 18px 0 8px;
  padding-top: 14px;
  border-top: 1px dashed var(--line, rgba(255, 255, 255, 0.08));
}
.lm-meta {
  font-size: 12.5px;
  color: var(--sub);
  letter-spacing: 0.2px;
  font-variant-numeric: tabular-nums;
}
.lm-btn {
  min-width: 116px;
  border-radius: 999px;
  padding: 7px 18px;
  font-weight: 600;
  transition: transform 0.12s ease, box-shadow 0.12s ease, opacity 0.12s ease;
}
.lm-btn:not(:disabled):hover { transform: translateY(-1px); box-shadow: 0 4px 14px rgba(124, 108, 255, 0.35); }
.lm-btn:disabled { opacity: 0.6; cursor: progress; }
.lm-end {
  font-size: 12px;
  color: var(--sub);
  opacity: 0.7;
  letter-spacing: 1px;
}

/* 标题固定，内容区独立滚动 */
.results-panel { display: flex; flex-direction: column; overflow: hidden; min-height: 0; }
.res-content { flex: 1 1 auto; min-height: 0; overflow-y: auto; }

/* ========== 布局切换按钮组（与文生图 T2iResultsPanel 完全一致）========== */
.layout-switcher {
  display: flex; gap: 3px;
  background: rgba(255, 255, 255, 0.04);
  border-radius: 8px; padding: 3px;
}
.layout-btn {
  min-width: 32px; height: 30px; padding: 0 8px; font-size: 14px;
  border-radius: 6px; transition: all 0.15s ease; color: var(--sub); border: 1px solid transparent;
}
.layout-btn:hover { background: rgba(255, 255, 255, 0.08); color: var(--txt); }
.layout-btn.active {
  background: rgba(139, 126, 216, 0.2); color: #8B7ED8; border-color: rgba(139, 126, 216, 0.3);
}
/* ========== 列表模式：高信息密度行容器 ==========
   行内排版与 chips 样式在共享组件 shared/components/HistoryListRow.vue（文生图/图生图同一实现） */
.hist-rows { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
.lm-loading { min-width: 160px; }

/* ========== 队列状态横幅（与 t2i 侧一致）========== */
.queue-banner {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 14px; margin-bottom: 12px; border-radius: 10px;
  background: color-mix(in srgb, var(--blue) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--blue) 30%, transparent);
  cursor: pointer; font-size: 13px; color: var(--txt); transition: background 0.15s;
}
.queue-banner:hover { background: color-mix(in srgb, var(--blue) 20%, transparent); }
.qb-pulse { width:8px; height:8px; border-radius:50%; background:var(--blue); animation:qbBlink 1.4s infinite; flex-shrink:0; }
@keyframes qbBlink { 0%,100%{opacity:1} 50%{opacity:.3} }
.qb-arrow { margin-left:auto; color:var(--blue); font-weight:700; }

/* ========== 活跃任务卡片 ========== */
.cell-active { border-color: var(--blue); box-shadow: 0 0 0 2px color-mix(in srgb, var(--blue) 15%, transparent); }
.ph-placeholder {
  display:flex; align-items:center; justify-content:center;
  height:100%; min-height:120px;
  background:color-mix(in srgb,var(--card-2) 80%,transparent);
  font-size:12px; color:var(--sub);
}
.ph-status {
  display:flex; align-items:center; gap:6px;
  padding:6px 14px; border-radius:999px;
  background:color-mix(in srgb,var(--blue) 15%,transparent);
  color:var(--blue); font-weight:600; font-size:12px;
}
.card-status-badge {
  position:absolute; top:8px; left:8px; z-index:2;
  padding:2px 10px; border-radius:999px; font-size:11px; font-weight:600; color:#fff;
}
.csb-queued,.csb-retrying{background:var(--sub);color:var(--bg);}
.csb-running,.csb-processing{background:var(--blue);animation:qbBlink 1.4s infinite;}
</style>