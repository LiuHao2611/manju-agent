<script setup>
import { useT2i } from '../composables/useT2i.js'
import { useDragToI2i } from '../composables/useDragToI2i.js'
import { useGalleryLayout } from '../../shared/composables/useGalleryLayout.js'
import LoadingLines from '../../shared/components/LoadingLines.vue'
import HistoryListRow from '../../shared/components/HistoryListRow.vue'
import HistoryFilterBar from '../../shared/components/HistoryFilterBar.vue'
import AlbumGallery from '../../shared/components/AlbumGallery.vue'
// 历史网格缩略图（2026-09-26）：
// 网格一次渲染 40 张，此前 img src 直指磁盘原图 —— 实测单张平均 5.2MB（最大 9.2MB），
// 一页 40 张 = 201.6MB，是「进页面空格子一片」的根因。改走后端 ?thumb=512 的 WebP
// 缩略图（≈60KB/张，一页 ≈2.4MB，约 84 倍）；点开大图预览仍走原图，清晰度不受影响。
// 本次结果区保持原图（刚生成、已在内存/本地，无需二次转换）。
const THUMB_SIZE = 512
function thumbUrl (u) {
  if (!u) return u
  return u + (u.includes('?') ? '&' : '?') + 'thumb=' + THUMB_SIZE
}

const {
  historyTab, histories, loadingHistory, loadHistory, loadTrash, loadMoreHistory, loadMoreTrash, onHistoryTab,
  useHistoryPrompt, deleteHistoryItem, batchDelete, restoreItem, toggleSelect,
  onHistoryCardClick, batchMode, selectedIds,
  historyPage, historyTotal, historyHasNext, historyHasPrev,
  trashItems, trashPage, trashTotal, trashHasNext, trashHasPrev,
  itemPlatform, mode,
  // 活跃任务（队列可见性）
  activeQueueCount, isTaskActive, statusLabel, cancelHistoryTask,
  results, generating, task,
  openPreview, imgLoadLog, download,
  // 历史筛选（关键词/工作流模板/排序）
  templates,
  histSearchInput, histTemplateId, histSort, histFilterActive,
  onHistSearchInput, applyHistSearchNow, clearHistSearch, pickHistTemplate, toggleHistSort, resetHistFilters,
} = useT2i()

// 画廊布局切换（参考 macOS Photos / Google Photos / Pinterest）
const { layoutMode, layout, setLayout, layoutOptions } = useGalleryLayout()

const drag = useDragToI2i()

// 归一化为拖拽载荷：本次结果是 {url,...}，历史/回收站是 {images:[{url}],...}
function pickDragItem(it) {
  if (!it) return null
  const images = it.images && it.images.length ? it.images : (it.url ? [it] : [])
  if (!images.length) return null
  const first = images[0]
  if (!first.url) return null
  return { url: first.url, seed: first.seed, width: first.width, height: first.height, images }
}

// 时间戳（unix 秒）转可读文本；后端 deleted_at 为数字，防御式避免 .slice 崩溃导致整页空白
function fmtTs(ts) {
  if (ts == null || ts === '') return ''
  const n = Number(ts)
  if (!Number.isFinite(n)) return String(ts)
  const d = new Date(n * 1000)
  const p = (x) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

// ---- 列表模式行的操作按钮与分发（列表模式常显按钮，不再依赖 hover 浮层）----
function rowActions(h) {
  if (isTaskActive(h)) return [{ key: 'cancel', label: '取消任务', tone: 'danger' }]
  const acts = [{ key: 'reuse', label: '复用参数' }]
  if ((h.images || []).length) acts.push({ key: 'open', label: '放大' })
  acts.push({ key: 'download', label: '下载' })
  acts.push({ key: 'delete', label: '删除', tone: 'danger' })
  return acts
}
function trashRowActions() {
  return [{ key: 'restore', label: '恢复' }, { key: 'open', label: '放大' }]
}
function onRowAction(key, h) {
  if (key === 'cancel') return cancelHistoryTask(h)
  if (key === 'reuse') return useHistoryPrompt(h)
  if (key === 'open') return openPreview(h.images, 0, h)
  if (key === 'download') return download((h.images || [])[0])
  if (key === 'delete') return deleteHistoryItem(h)
  if (key === 'restore') return restoreItem(h)
}
function trashExtraChips(h) {
  return [{ k: '删除于', v: fmtTs(h.deleted_at) }]
}
</script>

<template>
  <div class="panel results-panel">
    <div class="res-tabs">
      <span :class="{ active: historyTab === 'current' }" @click="onHistoryTab('current')">本次结果</span>
      <span :class="{ active: historyTab === 'history' }" @click="onHistoryTab('history')">
        历史记录 <small v-if="historyTotal" class="muted">{{ historyTotal }}</small>
      </span>
      <span :class="{ active: historyTab === 'trash' }" @click="onHistoryTab('trash')">回收站</span>
      <div class="res-spacer"></div>
      <!-- 布局切换按钮组（参考 macOS Photos） -->
      <div class="layout-switcher" v-if="historyTab === 'history' || historyTab === 'trash'">
        <button
          v-for="opt in layoutOptions"
          :key="opt.value"
          :class="['btn', 'sm', 'ghost', 'layout-btn', { active: layoutMode === opt.value }]"
          :title="opt.description"
          @click="setLayout(opt.value)"
        >
          {{ opt.icon }}
        </button>
      </div>
      <button v-if="historyTab === 'history'" class="btn sm ghost" @click="batchMode = !batchMode; selectedIds = []">
        {{ batchMode ? '退出批量' : '批量管理' }}
      </button>
      <button v-if="historyTab === 'history' && batchMode" class="btn sm danger" :disabled="!selectedIds.length" @click="batchDelete()">
        删除选中（{{ selectedIds.length }}）
      </button>
    </div>

    <div class="res-content">
    <!-- 本次结果 -->
    <div v-if="historyTab === 'current'">
      <div class="g-title" style="margin-bottom:4px">
        生成结果 <span class="muted">（{{ results.length }} 张）</span>
        <span v-if="results.length" class="drag-hint">· 长按缩略图可拖到「图生图」功能</span>
      </div>
      <div v-if="!results.length && !generating" class="empty">
        还没有生成结果。左侧填写提示词后点击「开始生成」，图像由本地 ComfyUI 实时产出。
      </div>
      <div :class="['asset-grid', `layout-${layoutMode}`]">
        <!-- 传整个 task（含 prompt / negative_prompt / params / result / progress_detail），
             预览弹窗才能展示正负面原文与完整生成参数；只传 {params,result} 会丢提示词原文 -->
        <div class="asset-card" v-for="(item, i) in results" :key="i" @click="openPreview(item, 0, task)"
             @pointerdown="drag.onPointerDown(pickDragItem(item), $event)" @contextmenu.prevent>
          <div class="ph">
            <img :src="item.url" alt="生成图" loading="lazy" draggable="false" @load="imgLoadLog(item, true, $event)" @error="imgLoadLog(item, false, $event)" />
            <div class="ph-acts" @click.stop>
              <button class="btn sm ghost" @click.stop="download(item)">下载</button>
              <button class="btn sm ghost" @click.stop="openPreview(item, 0, task)">放大</button>
            </div>
          </div>
          <div class="info">
            <div class="name">图 {{ i + 1 }}</div>
            <div class="type">seed {{ item.seed }} · {{ item.width }}×{{ item.height }}</div>
          </div>
        </div>
      </div>
      <div v-if="task?.result?.orchestrator_used === 'dict_fallback'" class="dict-fallback-warn">
        ⚠️ AI 翻译服务不可用（Dify/Ollama 均未就绪），已使用内置词典做基础中英翻译。
        提示词质量有限，建议启动 Ollama 并加载模型以获得最佳效果。
      </div>
      <div v-if="task?.result?.prompt_used" class="prompt-used">
        <div class="g-title">实际使用的提示词（{{ task.result.orchestrator_used || '原文' }}）</div>
        <pre>{{ task.result.prompt_used }}</pre>
      </div>
    </div>

    <!-- 历史记录（持久化画廊 + 分页 + 移入回收站） -->
    <div v-else-if="historyTab === 'history'">
      <!-- 队列状态提示：有活跃（queued/running）任务时展示，可跳转推理监控全量管理 -->
      <div v-if="activeQueueCount > 0" class="queue-banner" @click="$router.push('/tasks')">
        <span class="qb-pulse"></span>
        <span>有 <b>{{ activeQueueCount }}</b> 个任务在排队或生成中，点击前往「推理监控」查看/取消</span>
        <span class="qb-arrow">→</span>
      </div>
      <div class="g-title" style="margin-bottom:4px">
        历史生成 <span class="muted">（本地数据库留存，刷新不丢失）</span>
      </div>

      <!-- 筛选栏（2026-09-21）：关键词搜索 + 工作流模板 + 排序，服务端筛选与「加载更多」分页兼容 -->
      <HistoryFilterBar
        :templates="templates"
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

      <!-- 首次加载：几条线加载动画；「加载更多」不覆盖已有列表（见下方内联线条），
           避免点一次加载更多整列结果先消失再重排 -->
      <LoadingLines v-if="loadingHistory && !histories.length" text="加载历史中…" :lines="4" />
      <div v-else-if="!histories.length" class="empty small">
        {{ histFilterActive ? '没有符合筛选条件的历史记录，可调整关键词或清除筛选。' : '暂无历史记录。生成成功后会出现在这里。' }}
      </div>
      <!-- 相册模式：手机相册式浏览（justified 铺满 + 时间/模板/相册夹分组 + 虚拟滚动） -->
      <AlbumGallery v-else-if="layoutMode === 'album'" class="hist-album" :items="histories" :thumb-fn="thumbUrl" storage-key="t2i" @preview="(imgs, idx, meta) => openPreview(imgs, idx, meta)" @download="download" @reuse="useHistoryPrompt" />
      <!-- 列表模式：高信息密度行（提示词全文 + 参数/元信息 chips + 常显操作） -->
      <div v-else-if="layoutMode === 'list'" class="hist-rows">
        <HistoryListRow
          v-for="h in histories" :key="h.task_id"
          :item="h" scene="t2i"
          :platform="itemPlatform(h)"
          :status-text="statusLabel(h.status)"
          :active="isTaskActive(h)"
          :batch-mode="batchMode" :selected="selectedIds.includes(h.task_id)"
          :actions="rowActions(h)"
          @open="onHistoryCardClick(h)"
          @select="toggleSelect(h.task_id)"
          @action="(k) => onRowAction(k, h)"
          @pointerdown="drag.onPointerDown(pickDragItem(h), $event)"
          @contextmenu.prevent
        />
      </div>
      <div v-else :class="['asset-grid', `layout-${layoutMode}`]">
        <div class="asset-card" v-for="h in histories" :key="h.task_id" @click="onHistoryCardClick(h)"
             @pointerdown="drag.onPointerDown(pickDragItem(h), $event)" @contextmenu.prevent
             :class="{ 'card-active': isTaskActive(h) }">
          <div class="ph">
            <!-- 活跃任务（queued/running）：无图时显示状态占位 -->
            <img v-if="(h.images || []).length" :src="thumbUrl(h.images[0].url)" alt="历史图" loading="lazy" decoding="async" draggable="false" @error="imgLoadLog(h.images[0], false, $event)" />
            <div v-else class="ph-placeholder">
              <span class="ph-status">{{ statusLabel(h.status) }}</span>
            </div>
            <div v-if="h.images.length > 1" class="img-count">{{ h.images.length }} 张</div>
            <!-- 活跃任务状态徽标 -->
            <div v-if="isTaskActive(h)" class="card-status-badge" :class="'csb-' + h.status">
              {{ statusLabel(h.status) }}
            </div>
            <div v-if="batchMode" class="card-check" :class="{ sel: selectedIds.includes(h.task_id) }" @click.stop="toggleSelect(h.task_id)"></div>
            <div class="ph-acts" @click.stop>
              <button v-if="isTaskActive(h)" class="btn sm danger" @click.stop="cancelHistoryTask(h)">取消任务</button>
              <template v-if="!batchMode">
                <button v-if="!isTaskActive(h)" class="btn sm ghost" @click.stop="useHistoryPrompt(h)">复用参数</button>
                <button v-if="(h.images || []).length" class="btn sm ghost" @click.stop="openPreview(h.images, 0, h)">放大</button>
                <button v-if="!isTaskActive(h)" class="btn sm ghost" @click.stop="deleteHistoryItem(h)">删除</button>
              </template>
            </div>
          </div>
          <div class="info">
            <div class="name" :title="h.prompt">{{ (h.prompt || '（等待中）').slice(0, 14) }}{{ (h.prompt || '').length > 14 ? '…' : '' }}</div>
            <div class="type">{{ itemPlatform(h) }} · {{ (h.images || []).length }} 张 · {{ h.status || 'queued' }}</div>
          </div>
        </div>
      </div>
      <div v-if="histories.length" class="load-more">
        <span class="lm-meta">已展示 {{ histories.length }} / 共 {{ historyTotal }} 张</span>
        <LoadingLines v-if="loadingHistory" class="lm-loading" compact text="加载中…" :lines="2" />
        <button v-else-if="historyHasNext" class="btn sm primary lm-btn" @click="loadMoreHistory">加载更多</button>
        <span v-else class="lm-end">— 已展示全部 {{ historyTotal }} 张 —</span>
      </div>
    </div>

    <!-- 回收站（软删除，可恢复） -->
    <div v-else>
      <div class="g-title" style="margin-bottom:4px">
        回收站 <span class="muted">（删除的历史记录，可恢复）</span>
      </div>
      <LoadingLines v-if="loadingHistory && !trashItems.length" text="加载回收站中…" :lines="4" />
      <div v-else-if="!trashItems.length" class="empty small">
        回收站为空。删除的历史记录会出现在这里，可随时恢复。
      </div>
      <div v-else-if="layoutMode === 'list'" class="hist-rows">
        <HistoryListRow
          v-for="h in trashItems" :key="h.task_id"
          :item="h" scene="t2i"
          platform="已删除"
          status-text="已删除"
          :extra-chips="trashExtraChips(h)"
          :actions="trashRowActions()"
          @open="openPreview(h.images, 0, h)"
          @action="(k) => onRowAction(k, h)"
          @pointerdown="drag.onPointerDown(pickDragItem(h), $event)"
          @contextmenu.prevent
        />
      </div>
      <div v-else :class="['asset-grid', `layout-${layoutMode}`]">
        <div class="asset-card" v-for="h in trashItems" :key="h.task_id" @click="openPreview(h.images, 0, h)"
             @pointerdown="drag.onPointerDown(pickDragItem(h), $event)" @contextmenu.prevent>
          <div class="ph">
            <img :src="thumbUrl(h.images[0].url)" alt="回收站图" loading="lazy" draggable="false" @error="imgLoadLog(h.images[0], false, $event)" />
            <div v-if="h.images.length > 1" class="img-count">{{ h.images.length }} 张</div>
            <div class="ph-acts" @click.stop>
              <button class="btn sm ghost" @click.stop="restoreItem(h)">恢复</button>
              <button class="btn sm ghost" @click.stop="openPreview(h.images, 0, h)">放大</button>
            </div>
          </div>
          <div class="info">
            <div class="name" :title="h.prompt">{{ h.prompt.slice(0, 14) }}{{ h.prompt.length > 14 ? '…' : '' }}</div>
            <div class="type">{{ (h.images || []).length }} 张 · 删除于 {{ fmtTs(h.deleted_at) }}</div>
          </div>
        </div>
      </div>
      <div v-if="trashItems.length" class="load-more">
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
/* 拖拽可用性：结果缩略图支持「长按拖到图生图子页签」 */
.asset-card {
  cursor: grab;
  -webkit-user-select: none;
  user-select: none;
  -webkit-touch-callout: none;
  /* 画面外跳过渲染（2026-09-26 卡顿修复）：历史一页 40 张卡，容器视口仅 391px、
     内容 7244px ≈ 18.5 屏。此前 40 张卡全部参与布局与绘制，滚动到底时 30 张同时
     重排重绘 → 实测帧时 P95 85.8ms / 最长 372ms（肉眼「一卡一卡」）。
     content-visibility:auto 让视口外卡片直接跳过渲染；contain-intrinsic-size:auto
     记住实测尺寸，避免滚动条反复抖动。只影响渲染，不影响 DOM / 数据 / 交互。 */
  content-visibility: auto;
  contain-intrinsic-size: auto 338px;
}
.asset-card:active { cursor: grabbing; }
/* 禁用图片原生拖拽：否则浏览器原生 drag 会劫持 pointer 事件，导致自定义拖拽失效 */
.asset-card .ph img {
  -webkit-user-drag: none;
  user-drag: none;
}
.drag-hint {
  margin-left: 6px;
  font-size: 11px;
  font-weight: 400;
  color: var(--sub);
  opacity: 0.85;
}

/* 历史/回收站「加载更多」分页器（取代传统页码分页）：
   - 进度感：已展示 N / 共 M 张
   - 无上限：点「加载更多」累加下一页，直到全部
   - 终点感：已全部时给明确收尾（解决无限滚动无终点的焦虑）
   设计取舍：图片画廊属「浏览/发现」场景，Google 图片/ Pinterest 用无限加载更自然；
   但纯无限滚动刷新后丢位置、页脚不可达，故采用「手动加载更多 + 进度指示」折中方案。 */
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

/* 历史筛选栏样式已统一抽到共享组件 src/modules/shared/components/HistoryFilterBar.vue（文生图/图生图共用），本页不再重复定义 */

/* 标题固定，内容区独立滚动 */
.results-panel { display: flex; flex-direction: column; overflow: hidden; min-height: 0; }
.res-content { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
/* 相册模式：接管 res-content 的全部高度，由组件内部自行虚拟滚动，避免嵌套滚动条 */
.hist-album { height: 100%; min-height: 0; }

/* ========== 列表模式：高信息密度行容器 ==========
   行内排版与 chips 样式在共享组件 shared/components/HistoryListRow.vue（文生图/图生图同一实现） */
.hist-rows { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
/* 「加载更多」进行中：内联线条，保持已加载列表可见 */
.lm-loading { min-width: 160px; }

/* ========== 布局切换按钮组（参考 macOS Photos / Google Photos）========== */
.layout-switcher {
  display: flex;
  gap: 3px;
  background: rgba(255, 255, 255, 0.04);
  border-radius: 8px;
  padding: 3px;
}
.layout-btn {
  min-width: 32px;
  height: 30px;
  padding: 0 8px;
  font-size: 14px;
  border-radius: 6px;
  transition: all 0.15s ease;
  color: var(--sub);
  border: 1px solid transparent;
}
.layout-btn:hover {
  background: rgba(255, 255, 255, 0.08);
  color: var(--txt);
}
.layout-btn.active {
  background: rgba(139, 126, 216, 0.2);
  color: #8B7ED8;
  border-color: rgba(139, 126, 216, 0.3);
}

/* ========== 布局模式：Grid（默认，等大正方形网格）========== */
/* 继承全局 .asset-grid 的 grid 布局，无需额外样式 */

/* ========== 布局模式：Masonry（瀑布流，Pinterest 风格）========== */
.layout-masonry.asset-grid {
  display: block;
  column-count: 4;
  column-gap: 14px;
}
.layout-masonry .asset-card {
  break-inside: avoid;
  margin-bottom: 14px;
  display: inline-block;
  width: 100%;
}
.layout-masonry .asset-card .ph {
  aspect-ratio: auto;
  min-height: 120px;
}
.layout-masonry .asset-card img {
  aspect-ratio: auto;
  height: auto;
  min-height: 120px;
}

/* ========== 布局模式：Compact（紧凑网格，高密度小卡片）========== */
.layout-compact.asset-grid {
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
}
.layout-compact .asset-card { border-radius: 10px; }
.layout-compact .asset-card .ph { border-radius: 6px; }
.layout-compact .asset-card .info { padding: 8px 10px; }
.layout-compact .asset-card .name { font-size: 11.5px; }
.layout-compact .asset-card .type { font-size: 10px; }

/* ========== 布局模式：List（横向列表，左侧图+右侧信息）========== */
.layout-list.asset-grid {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.layout-list .asset-card {
  display: flex;
  flex-direction: row;
  border-radius: 12px;
  max-height: 140px;
}
.layout-list .asset-card .ph {
  width: 180px;
  min-width: 180px;
  aspect-ratio: auto;
  height: 100%;
  border-radius: 12px 0 0 12px;
  overflow: hidden;
}
.layout-list .asset-card .ph img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  aspect-ratio: auto;
}
.layout-list .asset-card .info {
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 12px 16px;
  min-width: 0;
}
.layout-list .asset-card .name {
  font-size: 13.5px;
  white-space: normal;
  overflow: visible;
  text-overflow: clip;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  line-height: 1.4;
}
.layout-list .asset-card .type {
  white-space: nowrap;
  margin-top: 6px;
}
.layout-list .img-count {
  top: 6px;
  right: 6px;
}
.layout-list .card-check {
  top: 6px;
  right: 6px;
}

/* 响应式：窄屏减少瀑布流列数 */
@media (max-width: 1200px) {
  .layout-masonry.asset-grid { column-count: 3; }
}
@media (max-width: 900px) {
  .layout-masonry.asset-grid { column-count: 2; }
  .layout-list .asset-card .ph { width: 140px; min-width: 140px; }
}
@media (max-width: 600px) {
  .layout-masonry.asset-grid { column-count: 1; }
  .layout-list .asset-card { flex-direction: column; max-height: none; }
  .layout-list .asset-card .ph { width: 100%; min-width: 100%; height: 200px; border-radius: 10px 10px 0 0; }
}

/* ========== 队列状态横幅（活跃任务提示 + 跳转推理监控）========== */
.queue-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 14px;
  margin-bottom: 12px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--blue) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--blue) 30%, transparent);
  cursor: pointer;
  font-size: 13px;
  color: var(--txt);
  transition: background 0.15s;
}
.queue-banner:hover { background: color-mix(in srgb, var(--blue) 20%, transparent); }
.qb-pulse {
  width: 8px; height: 8px; border-radius: 50%;
  background: var(--blue);
  animation: qbBlink 1.4s infinite;
  flex-shrink: 0;
}
@keyframes qbBlink { 0%,100%{opacity:1} 50%{opacity:.3} }
.qb-arrow { margin-left: auto; color: var(--blue); font-weight: 700; }

/* ========== 活跃任务卡片状态 ========== */
.card-active { border-color: var(--blue); box-shadow: 0 0 0 2px color-mix(in srgb, var(--blue) 15%, transparent); }
.ph-placeholder {
  display: flex; align-items: center; justify-content: center;
  height: 100%; min-height: 120px;
  background: color-mix(in srgb, var(--card-2) 80%, transparent);
  font-size: 12px; color: var(--sub);
}
.ph-status {
  display: flex; align-items: center; gap: 6px;
  padding: 6px 14px; border-radius: 999px;
  background: color-mix(in srgb, var(--blue) 15%, transparent);
  color: var(--blue); font-weight: 600; font-size: 12px;
}
.card-status-badge {
  position: absolute; top: 8px; left: 8px;
  padding: 2px 10px; border-radius: 999px;
  font-size: 11px; font-weight: 600; color: #fff;
  z-index: 2;
}
.csb-queued, .csb-retrying { background: var(--sub); color: var(--bg); }
.csb-running, .csb-processing { background: var(--blue); animation: qbBlink 1.4s infinite; }
</style>
