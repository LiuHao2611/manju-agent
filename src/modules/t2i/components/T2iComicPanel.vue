<script setup>
import { useT2i } from '../composables/useT2i.js'
const {
  comic, comicStyles, comicGenerating, generateComic,
  comicResults, comicPanels, comicMeta, comicStyleRef, comicProgress, comicNote,
  onRefFiles, openPreview, imgLoadLog, download,
  comicHistoryTab, comicHistories, loadingComicHistory,
  comicHistPage, comicHistSize, comicHistTotal,
  loadComicHistory, onComicHistPageChange, useComicHistory,
  resolutions, ratios,
} = useT2i()
</script>

<template>
  <div class="comic-wrap">
    <div class="comic-head">
      <div class="comic-head-text">
        <h2>漫画创作</h2>
        <p class="page-subtitle">单次点击完整生成全部 {{ comic.panels }} 格，复用导演 Agent 风格参考与角色一致性约束</p>
      </div>
      <div class="premium-badge">
        <span class="dot" />
        本地生成 · 不计积分
      </div>
    </div>

    <div class="comic-grid">
      <!-- 左侧：参数 -->
      <div class="panel comic-params">
        <div class="param-group">
          <div class="g-title">故事 / 剧情</div>
          <el-input v-model="comic.story" type="textarea" :rows="6"
            placeholder="输入一个短故事，例如：男孩在雨夜捡到一只受伤的流浪猫，带回家悉心照料，猫康复后却在一个清晨悄然离开，只留下窗台上一朵小花。" />
        </div>
        <div class="param-group">
          <div class="g-title">漫画设置</div>
          <div class="param-row"><span class="lab">风格</span>
            <el-select v-model="comic.style" style="width:240px">
              <el-option v-for="s in comicStyles" :key="s" :label="s" :value="s" />
            </el-select>
          </div>
          <div class="param-row"><span class="lab">格数</span>
            <el-select v-model="comic.panels" style="width:240px">
              <el-option :value="4" label="4 格（推荐）" />
              <el-option :value="6" label="6 格" />
              <el-option :value="3" label="3 格" />
              <el-option :value="8" label="8 格" />
            </el-select>
          </div>
          <div class="param-row"><span class="lab">分辨率</span>
            <el-select v-model="comic.resolution" style="width:240px">
              <el-option v-for="r in resolutions" :key="r" :label="r + '（长边）'" :value="r" />
            </el-select>
          </div>
          <div class="param-row"><span class="lab">比例</span>
            <el-select v-model="comic.ratio" style="width:240px">
              <el-option v-for="r in ratios" :key="r" :label="r" :value="r" />
            </el-select>
          </div>
          <div class="param-row" style="align-items:flex-start"><span class="lab" style="margin-top:6px">采样步数</span>
            <div style="width:240px"><el-slider v-model="comic.steps" :min="1" :max="50" show-input /></div>
          </div>
        </div>
        <div class="param-group">
          <div class="g-title">角色一致性参考图（可选）</div>
          <p class="muted" style="margin:0 0 8px">上传角色定妆照，保持跨格角色一致（§5.2 IP-Adapter 身份路）</p>
          <div class="comic-refs">
            <div class="ref-thumb" v-for="(r, i) in comic.charRefs" :key="i">
              <img :src="r" /><button class="ref-del" @click="comic.charRefs.splice(i, 1)">×</button>
            </div>
            <label class="ref-add">
              <input type="file" accept="image/*" multiple @change="onRefFiles" hidden />
              <span>＋ 添加</span>
            </label>
          </div>
        </div>
        <div class="generate-actions">
          <button class="generate-btn" :disabled="comicGenerating" @click="generateComic">
            <span class="generate-icon">
              <svg v-if="!comicGenerating" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
              <span v-else class="spinner" />
            </span>
            <span class="generate-label">{{ comicGenerating ? '正在生成漫画…' : '一键生成 ' + comic.panels + ' 格漫画' }}</span>
            <span v-if="!comicGenerating" class="generate-hint">Enter</span>
          </button>
        </div>
        <div class="progress" v-if="comicGenerating || comicNote">
          <div class="lab">
            <span>{{ comicNote || '准备中…' }}</span>
            <span>{{ comicProgress.done }}/{{ comicProgress.total }}</span>
          </div>
          <el-progress :percentage="comicProgress.total ? Math.round(comicProgress.done / comicProgress.total * 100) : 0"
            :stroke-width="8" :color="['#8B7ED8', '#5A96E3']" />
        </div>
      </div>

      <!-- 右侧：结果 -->
      <div class="panel comic-result">
        <div v-if="comicStyleRef" class="comic-style-ref">
          <span class="g-title">统一风格参考图（N03）</span>
          <img :src="comicStyleRef" @click="openPreview([{ url: comicStyleRef }], 0, { params: comicMeta.value?.params || {}, result: comicMeta.value || {} })" />
        </div>

        <div class="res-tabs">
          <span :class="{ active: comicHistoryTab === 'current' }" @click="comicHistoryTab = 'current'">本次结果</span>
          <span :class="{ active: comicHistoryTab === 'history' }" @click="comicHistoryTab = 'history'; loadComicHistory()">
            生成历史 <small v-if="comicHistTotal" class="muted">{{ comicHistTotal }}</small>
          </span>
        </div>

        <!-- 本次结果 -->
        <div v-if="comicHistoryTab === 'current'">
          <div class="g-title" style="margin-bottom:4px">
            漫画结果 <span class="muted">（{{ comicResults.length }} 格）</span>
          </div>
          <div v-if="!comicResults.length && !comicGenerating" class="empty">
            还没有生成结果。左侧输入故事后点击「一键生成 {{ comic.panels }} 格漫画」，{{ comic.panels }} 格由本地 ComfyUI 一次性产出。
          </div>
          <div class="comic-panels" :class="'cols-' + comic.panels">
            <div class="comic-cell" v-for="(img, i) in comicResults" :key="i" @click="openPreview(comicResults, i, { params: comicMeta.value?.params || {}, result: comicMeta.value || {}, panels: comicPanels.value })">
              <div class="ph">
                <img :src="img.url" alt="漫画格" loading="lazy" @load="imgLoadLog(img, true, $event)" @error="imgLoadLog(img, false, $event)" />
                <div class="ph-acts" @click.stop>
                  <button class="btn sm ghost" @click.stop="download(img)">下载</button>
                  <button class="btn sm ghost" @click.stop="openPreview(comicResults, i, { params: comicMeta.value?.params || {}, result: comicMeta.value || {}, panels: comicPanels.value })">放大</button>
                </div>
              </div>
              <div class="cap">{{ (comicPanels[i] && comicPanels[i].caption) || ('第 ' + (i + 1) + ' 格') }}</div>
            </div>
          </div>
        </div>

        <!-- 生成历史（分页，避免结果丢失） -->
        <div v-else>
          <div class="g-title" style="margin-bottom:4px">
            漫画生成历史 <span class="muted">（{{ comicHistTotal }} 条）</span>
          </div>
          <div v-if="loadingComicHistory" class="empty">加载历史中…</div>
          <div v-else-if="!comicHistories.length" class="empty">暂无历史漫画记录</div>
          <div v-else class="asset-grid">
            <div class="asset-card" v-for="(h, i) in comicHistories" :key="h.task_id || i" @click="useComicHistory(h)">
              <div class="ph">
                <img :src="(h.result && h.result.images && h.result.images[0] && h.result.images[0].url) || ''" alt="历史漫画" loading="lazy" @error="imgLoadLog((h.result && h.result.images && h.result.images[0]) || {}, false, $event)" />
                <div class="img-count" v-if="h.result && h.result.images && h.result.images.length">{{ h.result.images.length }} 格</div>
                <div class="ph-acts" @click.stop>
                  <button class="btn sm ghost" @click.stop="useComicHistory(h)">载入</button>
                </div>
              </div>
              <div class="info">
                <div class="name" :title="h.prompt">{{ (h.prompt || '漫画').slice(0, 14) }}{{ (h.prompt || '').length > 14 ? '…' : '' }}</div>
                <div class="type">{{ ((h.result && h.result.images) || []).length }} 格 · {{ h.status }}</div>
              </div>
            </div>
          </div>
          <div v-if="comicHistTotal > comicHistSize" class="hist-pagination">
            <el-pagination
              v-model:current-page="comicHistPage"
              :page-size="comicHistSize"
              :total="comicHistTotal"
              layout="prev, pager, next"
              @current-change="onComicHistPageChange"
            />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
