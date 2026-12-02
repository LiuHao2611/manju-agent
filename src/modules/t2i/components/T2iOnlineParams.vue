<template>
      <!-- 左侧：参数（在线生成），与本地共用右侧结果画廊 -->
      <div class="panel" v-if="mode === 'online'">
        <div class="param-group">
          <div class="g-title">平台</div>
          <el-select v-model="onlineState.provider" style="width:100%" @change="onlineState.model = ''">
            <el-option v-for="p in onlineProviders" :key="p.key" :label="p.name" :value="p.key" />
          </el-select>
          <small class="muted" style="display:block;margin-top:4px">{{ (onlineProviders.find(p => p.key === onlineState.provider) || {}).note || '' }}</small>
        </div>

        <div class="param-group">
          <div class="g-title">模型名</div>
          <div style="display:flex;gap:8px;align-items:center">
            <el-select v-model="onlineState.model" style="flex:1" placeholder="选择模型" filterable :loading="onlineModelsLoading">
              <el-option-group v-if="onlineModelGroups.recent.length" label="最近使用">
                <el-option v-for="m in onlineModelGroups.recent" :key="'r-'+m" :label="m" :value="m" />
              </el-option-group>
              <el-option-group label="全部模型">
                <el-option v-for="m in onlineModelGroups.rest" :key="m" :label="m" :value="m" />
              </el-option-group>
            </el-select>
            <el-button size="small" text :loading="onlineModelsLoading" @click="loadOnlineModels(true)">刷新</el-button>
          </div>
          <small class="muted" style="display:block;margin-top:2px">{{ onlineModelsNote || '切换平台或点击刷新可获取最新模型列表；默认 API Key 在 Settings→AI模型→图像生成→在线 中配置' }}</small>
        </div>

        <div class="param-group">
          <div class="g-title">提示词</div>
          <PromptTextarea v-model="onlineState.prompt" :min-rows="3" :max-rows="14"
            placeholder="描述你想要的画面（支持中文）" />
          <div class="g-title" style="margin-top:10px">反向提示词</div>
          <PromptTextarea v-model="onlineState.negative" :min-rows="2" :max-rows="8" compact placeholder="不希望出现的内容（可选）" />
        </div>

        <div class="param-group">
          <div class="g-title collapsible" @click="toggleOnlineOpts = !toggleOnlineOpts">
            <span class="fold-arrow">{{ toggleOnlineOpts ? '▸' : '▾' }}</span>图像参数
          </div>
          <div v-show="!toggleOnlineOpts" class="group-body">
            <div v-if="onlineState.provider !== 'volcano'" class="param-row">
              <span class="lab">比例</span>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button v-for="r in onlineRatios" :key="r"
                  :class="['size-chip', { active: onlineState.ratio === r }]"
                  @click="onlineApplyRatio(r)">{{ r }}</button>
              </div>
            </div>
            <div class="param-row" style="align-items:flex-start">
              <span class="lab" style="margin-top:4px">尺寸</span>
              <template v-if="onlineState.provider === 'volcano'">
                <div style="display:flex;gap:6px;flex-wrap:wrap">
                  <button v-for="p in onlinePresets" :key="p"
                    :class="['size-chip', { active: onlineState.sizePreset === p }]"
                    @click="applyOnlinePreset(p)">{{ p }}</button>
                </div>
                <small class="muted" style="margin-left:6px">火山 Seedream 仅支持 2K/3K/4K 尺寸预设</small>
              </template>
              <template v-else>
                <div class="online-size-wrap">
                  <div class="online-size-inputs">
                    <el-select v-model="onlineState.width" style="width:150px" @change="applyOnlineSize">
                      <el-option v-for="s in onlineSizes" :key="s.label" :label="`${s.label} (${s.w}×${s.h})`" :value="s.w" />
                    </el-select>
                    <span style="margin:0 6px">×</span>
                    <el-input-number v-model="onlineState.height" :min="64" :max="4096" :step="alignStore.step || 64" style="width:110px" />
                    <button class="btn sm ghost snap-btn" :title="`按当前档位对齐到 ${alignStore.step || 64} 的整数倍`" @click="snapOnlineSize">⇄ {{ alignStore.step || 64 }}</button>
                  </div>
                  <div class="size-hint" style="margin-top:6px">
                    <span class="size-tag">{{ sizeInfo.tag }}</span>
                    <span class="ratio-text">{{ sizeInfo.ratioText }}</span>
                    <span v-if="sizeInfo.ok" class="size-badge ok" :title="`宽高均为 ${sizeInfo.step} 的整数倍（满足 ${sizeInfo.align} 对齐）`">✓ {{ sizeInfo.step }}对齐</span>
                    <span v-else class="size-badge warn" :title="`${sizeInfo.warn}；该尺寸实际满足 ${sizeInfo.align} 对齐，可点 ⇄ 对齐或切换档位`">⚠ {{ sizeInfo.warn }}</span>
                  </div>
                  <div style="margin-top:8px">
                    <SizePresetPicker :w="sizeInfo.w" :h="sizeInfo.h" @apply="applyPreset" />
                  </div>
                </div>
              </template>
            </div>
            <div class="param-row" v-if="mode === 'online'">
              <span class="lab">水印</span>
              <el-switch v-model="onlineState.watermark" />
              <small class="muted" style="margin-left:6px">开启后平台会在图上加水印</small>
            </div>
            <div class="param-row">
              <span class="lab">张数</span>
              <el-input-number v-model="onlineState.count" :min="1" :max="4" style="width:220px" />
            </div>
            <div class="param-row">
              <span class="lab">种子</span>
              <el-input-number v-model="onlineState.seed" :min="-1" :max="999999999" style="width:220px" />
              <small class="muted" style="margin-left:6px">-1=随机</small>
            </div>
          </div>
        </div>

        <div class="generate-actions">
          <button class="generate-btn" :disabled="onlineGenerating" @click="generateOnline">
            <span class="generate-icon">
              <svg v-if="!onlineGenerating" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
              <span v-else class="spinner" />
            </span>
            <span class="generate-label">{{ onlineGenerating ? '正在生成…' : '开始生成' }}</span>
          </button>
        </div>
      </div>
</template>

<style scoped>
.online-size-wrap { width: 280px; }
.online-size-inputs { display: flex; align-items: center; flex-wrap: wrap; row-gap: 6px; }
.online-size-inputs .el-input-number { flex: none; }
.snap-btn { margin-left: 8px; padding: 4px 8px; font-size: 12px; }
.size-hint { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.size-tag { font-weight: 700; color: var(--txt); }
.ratio-text { color: var(--sub); font-size: 12px; }
.size-badge { font-size: 11px; padding: 2px 7px; border-radius: 10px; font-weight: 600; }
.size-badge.ok { color: #34d399; background: rgba(52, 211, 153, 0.12); }
.size-badge.warn { color: #fbbf24; background: rgba(251, 191, 36, 0.12); }
</style>

<script setup>
import { computed } from 'vue'
import { useT2i } from '../composables/useT2i.js'
import PromptTextarea from '../../shared/components/PromptTextarea.vue'
import SizePresetPicker from '../../shared/components/SizePresetPicker.vue'
import {
  divDetail, warnText, alignLabel, formatSizeTag, ratioLabel, snapTo, useAlignStep,
} from '../../shared/composables/useSizePresets.js'
const t2i = useT2i()
const { applyOnlinePreset, applyOnlineSize, currentResults, formatOnlineElapsed, generateOnline, loadOnlineModels, mode, onlineApplyRatio, onlineElapsed, onlineGenerating, onlineImgModels, onlineModelGroups, onlineModelUsed, onlineModelsLoading, onlineModelsNote, onlinePresets, onlineProviders, onlineRatios, onlineSizes, onlineState, recordRecentOnlineModel, toggleOnlineOpts } = t2i

const alignStore = useAlignStep()
const sizeInfo = computed(() => {
  const w = Number(onlineState.width) || 0
  const h = Number(onlineState.height) || 0
  const step = alignStore.step || 64
  return {
    w, h, step,
    tag: formatSizeTag(w, h),
    ratioText: ratioLabel(w, h),
    ok: divDetail(w, h, step).ok,
    warn: warnText(w, h, step),
    align: alignLabel(w, h),
  }
})
function applyPreset(p) {
  onlineState.width = p.w
  onlineState.height = p.h
  onlineState.sizePreset = ''
}
function snapOnlineSize() {
  const step = alignStore.step || 64
  onlineState.width = snapTo(onlineState.width, step)
  onlineState.height = snapTo(onlineState.height, step)
}
</script>
