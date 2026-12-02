<script setup>
import { computed } from 'vue'
import { useT2i } from '../composables/useT2i.js'
import { useTheme } from '../../../composables/useTheme.js'
import PromptTextarea from '../../shared/components/PromptTextarea.vue'
import TemplateManagerModal from '../../shared/components/TemplateManagerModal.vue'
import SizePresetPicker from '../../shared/components/SizePresetPicker.vue'
import {
  computeSize, divDetail, warnText, alignLabel, formatSizeTag, ratioLabel, useAlignStep,
} from '../../shared/composables/useSizePresets.js'
const {
  state, resolutions, ratios, styles, orchestrators,
  services, difyReady, ollamaReady,
  showDify, difyForm, saveDify,
  generating, generate, cancelling, cancelGenerate,
  task, progressMsg, statusText, doneCount, totalCount,
  importVisible, templates, templatesLoading,
  templateGroups, recordRecentT2iTemplate, tplHasRS,
  templateManagerVisible, openTemplateManager,
  deleteT2iTemplate,
} = useT2i()
const { isDark } = useTheme()

const alignStore = useAlignStep()
const sizeInfo = computed(() => {
  const { w, h } = computeSize(state.resolution, state.ratio)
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
// ResolutionSelector 节点的可选比例（ComfyUI 节点 COMBO 全名，需原样回写）
const rsRatios = [
  '1:1 (Square)', '2:3 (Portrait Photo)', '3:2 (Photo)',
  '3:4 (Portrait Standard)', '4:3', '9:16 (Portrait Widescreen)',
  '16:9 (Widescreen)', '21:9 (Ultrawide)',
]
// 由 ResolutionSelector 公式（aspect_ratio × megapixels / multiple）实时估算输出尺寸，仅预览
const rsSize = computed(() => {
  const a = (state.resAspectRatio || '').split(' (')[0]
  const m = /^(\d+):(\d+)$/.exec(a)
  if (!m) return { w: 0, h: 0 }
  const rw = +m[1], rh = +m[2]
  const total = (state.resMegapixels || 1) * 1000000
  const w = Math.round(Math.sqrt(total * rw / rh) / state.resMultiple) * state.resMultiple
  const h = Math.round(Math.sqrt(total * rh / rw) / state.resMultiple) * state.resMultiple
  return { w, h }
})
function applyPreset(p) {
  state.resolution = `${p.w}x${p.h}`
  state.ratio = p.ratio
}
</script>

<template>
  <div class="panel">
    <div class="param-group">
      <div class="g-title">提示词</div>
      <PromptTextarea v-model="state.prompt" :min-rows="3" :max-rows="14"
        placeholder="描述你想要的画面，如：雨夜霓虹下的赛博朋克城市街景" />
      <div class="g-title" style="margin-top:12px">反向提示词</div>
      <PromptTextarea v-model="state.negative" :min-rows="2" :max-rows="8" compact
        placeholder="不希望出现的内容，如：low quality, blurry, watermark" />
    </div>

    <div class="param-group">
      <div class="g-title">
        生成参数
        <el-tooltip :effect="isDark ? 'dark' : 'light'" popper-class="t2i-tip" placement="top"
          content="模板为已导入的 ComfyUI 工作流，选中后按该模板出图；清空则用内置流程。">
          <span class="info-dot">ⓘ</span>
        </el-tooltip>
      </div>
      <div class="tpl-row">
        <el-select v-model="state.templateId" style="flex:1;min-width:0" placeholder="默认（内置流程）" clearable :loading="templatesLoading"
          @change="recordRecentT2iTemplate">
          <el-option value="" label="默认（内置流程）" />
          <el-option-group v-if="templateGroups.recent.length" label="最近使用">
            <el-option v-for="t in templateGroups.recent" :key="'r-' + t.id" :label="(t.category ? t.category + ' · ' : '') + t.name" :value="t.id" />
          </el-option-group>
          <el-option-group label="全部模板">
            <el-option v-for="t in templateGroups.all" :key="t.id" :label="(t.category ? t.category + ' · ' : '') + t.name" :value="t.id" />
          </el-option-group>
        </el-select>
      </div>
      <div class="tpl-acts">
        <button class="btn sm ghost" @click="openTemplateManager">管理</button>
        <button class="btn sm ghost" @click="importVisible = true">导入模板</button>
      </div>
      <div class="param-row" style="align-items:flex-start">
        <span class="lab" style="margin-top:4px">尺寸</span>
        <div style="width:240px">
          <!-- 标准分辨率：长边 × 比例 -->
          <template v-if="!tplHasRS">
            <div style="display:flex;gap:8px">
              <el-select v-model="state.resolution" style="flex:1" placeholder="长边">
                <el-option v-for="r in resolutions" :key="r" :label="r" :value="r" />
              </el-select>
              <el-select v-model="state.ratio" style="flex:1" placeholder="比例">
                <el-option v-for="r in ratios" :key="r" :label="r" :value="r" />
              </el-select>
            </div>
            <div class="size-hint" style="margin-top:6px">
              <span class="size-tag">{{ sizeInfo.tag }}</span>
              <span class="ratio-text">{{ sizeInfo.ratioText }}</span>
              <span v-if="sizeInfo.ok" class="size-badge ok" :title="`宽高均为 ${sizeInfo.step} 的整数倍（满足 ${sizeInfo.align} 对齐）`">✓ {{ sizeInfo.step }}对齐</span>
              <span v-else class="size-badge warn" :title="`${sizeInfo.warn}；该尺寸实际满足 ${sizeInfo.align} 对齐，可切换上方对齐档位`">⚠ {{ sizeInfo.warn }}</span>
            </div>
            <SizePresetPicker :w="sizeInfo.w" :h="sizeInfo.h" style="margin-top:6px" @apply="applyPreset" />
          </template>
          <!-- ResolutionSelector 节点：比例(COMBO 全名) + 百万像素 + 对齐倍数，由 ComfyUI 自行算宽高 -->
          <template v-else>
            <el-select v-model="state.resAspectRatio" style="width:100%" placeholder="比例">
              <el-option v-for="r in rsRatios" :key="r" :label="r" :value="r" />
            </el-select>
            <div style="display:flex;align-items:center;gap:8px;margin-top:6px">
              <el-slider v-model="state.resMegapixels" :min="0.1" :max="16" :step="0.1" show-input style="flex:1" />
              <span class="muted">百万像素</span>
            </div>
            <div style="display:flex;align-items:center;gap:8px;margin-top:6px">
              <el-slider v-model="state.resMultiple" :min="8" :max="128" :step="4" show-input style="flex:1" />
              <span class="muted">对齐倍数</span>
            </div>
            <div class="size-hint" style="margin-top:6px">
              <span class="size-tag">约 {{ rsSize.w }} × {{ rsSize.h }}</span>
              <span class="ratio-text">{{ (state.resAspectRatio || '').split(' (')[0] }}</span>
            </div>
          </template>
        </div>
      </div>
      <div class="param-row">
        <span class="lab">风格</span>
        <el-select v-model="state.style" style="width:240px">
          <el-option v-for="s in styles" :key="s" :label="s" :value="s" />
        </el-select>
      </div>
      <div class="param-row" style="align-items:flex-start">
        <span class="lab" style="margin-top:6px">采样步数</span>
        <div style="width:240px"><el-slider v-model="state.steps" :min="1" :max="50" show-input /></div>
      </div>
      <div class="param-row" style="align-items:flex-start">
        <span class="lab" style="margin-top:6px">张数</span>
        <div style="width:240px"><el-slider v-model="state.count" :min="1" :max="9" show-input /></div>
      </div>
      <div class="param-row">
        <span class="lab">种子</span>
        <el-input-number v-model="state.seed" :min="-1" :max="999999999" style="width:240px" />
      </div>
    </div>

    <div class="param-group">
      <div class="g-title">提示词编排</div>
      <div class="param-row">
        <span class="lab">智能润色</span>
        <el-switch v-model="state.enhance" :disabled="state.orchestrator === 'dify'" />
        <small class="muted" style="margin-left:8px">Ollama 中文→英文 SD 提示词</small>
      </div>
      <div class="param-row">
        <span class="lab">编排方</span>
        <el-select v-model="state.orchestrator" style="width:240px">
          <el-option v-for="o in orchestrators" :key="o.id" :label="o.label" :value="o.id" />
        </el-select>
      </div>
      <div v-if="state.orchestrator === 'dify' && !difyReady" class="hint warn">
        <template v-if="!services.dify?.reachable">
          Dify 未启动：需先启动 Docker Desktop，再点击上方「启动 Dify」。
        </template>
        <template v-else-if="!services.dify?.configured">
          Dify 服务已启动，但尚未配置 API Key：请在下方「高级」中填写 API Key 后保存。
        </template>
        <template v-else-if="!services.dify?.key_valid">
          Dify 服务已启动，但 API Key 无效：请检查下方「高级」中的 API Key 是否与 Dify 应用一致。
        </template>
        <template v-else>
          Dify 未就绪，请检查配置。
        </template>
      </div>
      <div v-if="state.orchestrator === 'ollama' && !ollamaReady" class="hint warn">
        <template v-if="services.ollama?.reachable">
          Ollama 服务已运行，但目标模型未加载（或已被卸载）。请在 Ollama 中加载模型后再使用，本次生成将使用内置词典做基础中英翻译。
        </template>
        <template v-else>
          Ollama 未启动：本次生成将使用内置词典做基础中英翻译。
        </template>
      </div>
      <div class="adv-toggle" @click="showDify = !showDify">
        {{ showDify ? '▾' : '▸' }} 高级：Dify 编排配置
      </div>
      <div v-if="showDify" class="adv-box">
        <div class="param-row">
          <span class="lab">Base URL</span>
          <el-input v-model="difyForm.dify_base_url" style="width:240px" placeholder="http://127.0.0.1" />
        </div>
        <div class="param-row">
          <span class="lab">API Key</span>
          <el-input v-model="difyForm.dify_api_key" style="width:240px" placeholder="app-xxxx" show-password />
        </div>
        <div class="param-row">
          <span class="lab">App ID</span>
          <el-input v-model="difyForm.dify_app_id" style="width:240px" placeholder="可选" />
        </div>
        <button class="btn sm" @click="saveDify">保存配置</button>
      </div>
    </div>

    <div class="generate-actions">
      <button class="generate-btn" :disabled="generating" @click="generate">
        <span class="generate-icon">
          <svg v-if="!generating" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
          <span v-else class="spinner" />
        </span>
        <span class="generate-label">{{ generating ? '正在生成…' : '开始生成' }}</span>
      </button>
      <button v-if="generating" class="btn sm ghost cancel-btn"
        :disabled="cancelling" @click="cancelGenerate"
        style="min-width:100px;justify-content:center">
        {{ cancelling ? '取消中…' : '暂停' }}
      </button>
      <div class="progress" v-if="generating || task?.status === 'failed' || task?.status === 'cancelled'">
        <div class="lab">
          <span>{{ progressMsg || statusText }}</span>
          <span>{{ doneCount }}/{{ totalCount }}</span>
        </div>
        <el-progress :percentage="totalCount ? Math.round(doneCount / totalCount * 100) : (task?.status==='succeeded'?100:0)"
          :stroke-width="8" :color="['#8B7ED8', '#5A96E3']"
          :status="task?.status==='failed' ? 'exception' : (task?.status==='cancelled' ? 'exception' : undefined)" />
      </div>
    </div>

    <TemplateManagerModal
      v-model:visible="templateManagerVisible"
      scene="t2i"
      :templates="templates"
      @delete="deleteT2iTemplate"
      @import="importVisible = true"
    />
  </div>
</template>

<style scoped>
.info-dot {
  margin-left: 6px;
  font-size: 13px;
  line-height: 1;
  cursor: help;
  color: var(--sub, #909399);
  user-select: none;
}
.info-dot:hover { color: var(--txt, #303133); }
.tpl-row { display: flex; align-items: center; }
.tpl-acts { display: flex; gap: 8px; margin-top: 6px; }
.size-hint-row { align-items: center; }
.size-hint { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; width: 240px; }
.size-tag { font-weight: 700; color: var(--txt); }
.ratio-text { color: var(--sub); font-size: 12px; }
.size-badge { font-size: 11px; padding: 2px 7px; border-radius: 10px; font-weight: 600; }
.size-badge.ok { color: #34d399; background: rgba(52, 211, 153, 0.12); }
.size-badge.warn { color: #fbbf24; background: rgba(251, 191, 36, 0.12); }
</style>

<style>
/* 非 scoped：el-tooltip 的 popper 挂在 body，需全局约束其宽度与换行 */
.t2i-tip.el-popper {
  max-width: 260px;
  white-space: normal;
  word-break: break-word;
  line-height: 1.6;
  font-size: 12px;
}
</style>
