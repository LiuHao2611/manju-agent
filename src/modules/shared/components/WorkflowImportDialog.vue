<template>
  <el-dialog v-model="importVisible" :title="title" width="720px" align-center append-to-body destroy-on-close
    class="wfi-dialog" :close-on-click-modal="false">
    <div class="wfi-body">
      <!-- 顶部说明：精简，不再堆占位符列表 -->
      <div class="wfi-tip">
        <el-icon><InfoFilled /></el-icon>
        <span>{{ shortTip }}</span>
      </div>

      <!-- 文件拖拽区：参考 Element Plus Upload 拖拽风格 -->
      <div class="wfi-dropzone" :class="{ 'dragover': wfDragOver, 'filled': importForm.workflowText }"
        @dragover.prevent="wfDragOver = true"
        @dragleave.prevent="wfDragOver = false"
        @drop.prevent="onWfDrop"
        @click="!importForm.workflowText && pickWfFile()">
        <template v-if="!importForm.workflowText">
          <el-icon class="wfi-dz-ico" :size="36"><UploadFilled /></el-icon>
          <div class="wfi-dz-title">拖入 ComfyUI 工作流 JSON，或 <em>点击选择文件</em></div>
          <div class="wfi-dz-sub">支持 API Export（Workflow → Export API Format）与 UI Save（Save 按钮保存的 .json）</div>
          <input ref="wfFileInput" type="file" accept=".json,application/json" hidden @change="onWfFileSelect" />
        </template>
        <template v-else>
          <div class="wfi-file-chip">
            <el-icon><Document /></el-icon>
            <span class="wfi-file-name">{{ wfFileName || '工作流.json' }}</span>
            <button class="wfi-file-clear" title="移除" @click.stop="clearWfFile">×</button>
          </div>
          <div class="wfi-dz-sub">已载入工作流。点击下方「查看原始 JSON」可检查或编辑节点参数。</div>
        </template>
      </div>

      <!-- 基础信息：只留名称 + 分类 -->
      <div class="wfi-meta-row">
        <div class="wfi-field">
          <label>模板名称 <span class="req">*</span></label>
          <el-input v-model="importForm.name" placeholder="如：我的动漫模型" />
        </div>
        <div class="wfi-field">
          <label>分类</label>
          <el-input v-model="importForm.category" placeholder="如：动漫" />
        </div>
      </div>

      <!-- 核心参数摘要：只读卡片 -->
      <div v-if="wfSummary" class="wfi-summary">
        <div class="wfi-sec-title">工作流核心参数<span class="sub">（只读，来自工作流节点）</span></div>
        <div class="wfi-summary-grid">
          <div class="wfi-card">
            <div class="wfi-card-label">尺寸</div>
            <div class="wfi-card-value">{{ dimText }}</div>
          </div>
          <div class="wfi-card">
            <div class="wfi-card-label">步数 / CFG</div>
            <div class="wfi-card-value">{{ stepsCfgText }}</div>
          </div>
          <div class="wfi-card">
            <div class="wfi-card-label">采样器 / 调度</div>
            <div class="wfi-card-value">{{ samplerText }}</div>
          </div>
          <div v-if="scene === 'i2i'" class="wfi-card">
            <div class="wfi-card-label">去噪</div>
            <div class="wfi-card-value">{{ denoiseText }}</div>
          </div>
          <div class="wfi-card wide">
            <div class="wfi-card-label">底模</div>
            <div class="wfi-card-value">{{ checkpointText }}</div>
          </div>
        </div>

        <!-- LoRA -->
        <div v-if="wfSummary.loras && wfSummary.loras.length" class="wfi-loras">
          <div class="wfi-card-label">LoRA</div>
          <div class="wfi-lora-list">
            <span v-for="lo in wfSummary.loras" :key="lo.id" class="wfi-lora-chip">
              {{ lo.name }}<small v-if="lo.strength != null">×{{ lo.strength }}</small>
            </span>
          </div>
        </div>

        <!-- 节点清单 -->
        <div class="wfi-nodes">
          <div class="wfi-card-label">节点清单 <span class="count">{{ wfSummary.nodeCount }} 个</span></div>
          <div class="wfi-node-list">
            <span v-for="n in visibleKeyNodes" :key="n.id" class="wfi-node-chip" :title="'#' + n.id + ' ' + n.class_type">
              {{ nodeLabel(n.class_type) }}
            </span>
          </div>
        </div>
      </div>

      <!-- 用户可编辑的覆盖项：否定词、风格后缀 -->
      <div class="wfi-overrides">
        <div class="wfi-sec-title">导入覆盖项<span class="sub">（可选，会写入模板默认值）</span></div>
        <div class="wfi-field">
          <label>默认否定词</label>
          <el-input v-model="importForm.negative" type="textarea" :rows="1" placeholder="不希望出现的内容" />
        </div>
        <div class="wfi-field">
          <label>默认风格后缀</label>
          <el-input v-model="importForm.style_suffix" type="textarea" :rows="1" placeholder="追加到正提示词的画风词，如：anime style, vibrant colors" />
        </div>
      </div>

      <!-- 工作流 JSON：默认折叠，展开后同时显示编辑框 + 树形预览 -->
      <div class="wfi-json-panel" :class="{ collapsed: !showJsonEditor }">
        <div class="wfi-json-bar primary" @click="showJsonEditor = !showJsonEditor">
          <el-icon class="wfi-json-arrow" :class="{ open: showJsonEditor }"><ArrowRightBold /></el-icon>
          <span>工作流 JSON</span>
          <span class="wfi-json-hint">{{ showJsonEditor ? '点击折叠' : '可直接粘贴、编辑或查看树形预览' }}</span>
        </div>
        <div v-show="showJsonEditor">
          <el-input v-model="importForm.workflowText" type="textarea" :rows="2" class="wfi-json-editor"
            placeholder='{"prompt": {...}} 或节点字典 {...}' />
          <div v-if="parsedJson" class="wfi-json-tree-wrap">
            <div class="wfi-json-tree">
              <WfJsonTree :data="parsedJson" />
            </div>
          </div>
        </div>
      </div>
    </div>

    <template #footer>
      <button class="wfi-btn-cancel" @click="importVisible = false">取消</button>
      <button class="wfi-btn-submit" :disabled="importSubmitting" @click="submitImport">
        {{ importSubmitting ? '导入中…' : '导入并选用' }}
      </button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref } from 'vue'
import WfJsonTree from './WfJsonTree.vue'

const props = defineProps({
  wf: { type: Object, required: true },
  scene: { type: String, default: 't2i' },
})

const {
  importVisible, importSubmitting, wfDragOver, wfFileInput, wfFileName,
  importForm, clearWfFile, onWfFileSelect, onWfDrop, pickWfFile, submitImport,
  wfSummary,
} = props.wf

const showJsonEditor = ref(false)

const title = computed(() => (props.scene === 'i2i' ? '导入自定义图生图工作流' : '导入自定义文生图模板'))
const shortTip = computed(() => (
  props.scene === 'i2i'
    ? '拖入从 ComfyUI 导出的 JSON。工作流里调好参数会原样执行；只有用了 {{prompt}} 等占位符的参数才会被界面覆盖。图生图必须包含 LoadImage 节点。'
    : '拖入从 ComfyUI 导出的 JSON。工作流里调好参数会原样执行；只有用了 {{prompt}} 等占位符的参数才会被界面覆盖。'
))

const nodeLabelMap = {
  KSampler: '采样器',
  KSamplerAdvanced: '高级采样器',
  SamplerCustom: '自定义采样',
  SamplerCustomAdvanced: '自定义采样',
  CheckpointLoaderSimple: '加载底模',
  CheckpointLoader: '加载底模',
  CLIPTextEncode: '提示词编码',
  CLIPTextEncodeSDXL: '提示词编码',
  EmptyLatentImage: '创建潜空间',
  EmptyFlux2LatentImage: '创建潜空间',
  SaveImage: '保存图像',
  PreviewImage: '预览图像',
  LoadImage: '加载图像',
  LoraLoader: 'LoRA',
  LoraLoaderModelOnly: 'LoRA',
  VAELoader: '加载 VAE',
  VAEDecode: 'VAE 解码',
  VAEEncode: 'VAE 编码',
  LatentUpscale: '潜空间放大',
  ImageScale: '图像缩放',
  ImageScaleBy: '图像缩放',
  UltimateSDUpscale: '高清放大',
  UltimateSDUpscaleNoUpscale: '高清放大',
  ImageUpscaleWithModel: '模型超分放大',
  UpscaleModelLoader: '加载超分模型',
  // SeedVR2 视频超分放大链（无 KSampler 的纯放大工作流）
  SeedVR2VideoUpscaler: '视频超分放大',
  SeedVR2LoadDiTModel: '加载 DiT 模型',
  SeedVR2LoadVAEModel: '加载 VAE 模型',
}
function nodeLabel(classType) {
  return nodeLabelMap[classType] || classType
}

const visibleKeyNodes = computed(() => {
  if (!wfSummary.value) return []
  // 去重：同类型节点只展示一个标签，避免芯片过多
  const seen = new Set()
  const out = []
  for (const n of wfSummary.value.keyNodes) {
    if (!n.class_type || seen.has(n.class_type)) continue
    seen.add(n.class_type)
    out.push(n)
  }
  return out
})

const dimText = computed(() => {
  const s = wfSummary.value
  if (!s || (s.width == null && s.height == null)) return '—'
  return `${s.width ?? '?'} × ${s.height ?? '?'}`
})
const stepsCfgText = computed(() => {
  const s = wfSummary.value
  if (!s || (s.steps == null && s.cfg == null)) return '—'
  return `${s.steps ?? '?'} 步 / CFG ${s.cfg ?? '?'}`
})
const samplerText = computed(() => {
  const s = wfSummary.value
  if (!s || (!s.samplerName && !s.scheduler)) return '—'
  return [s.samplerName, s.scheduler].filter(Boolean).join(' / ')
})
const denoiseText = computed(() => {
  const s = wfSummary.value
  if (s?.denoise == null) return '—'
  return s.denoise
})
const checkpointText = computed(() => {
  const s = wfSummary.value
  if (!s?.checkpoint) return '未指定（使用设置默认底模）'
  return s.checkpoint
})

const parsedJson = computed(() => {
  if (!importForm.workflowText) return null
  try {
    return JSON.parse(importForm.workflowText)
  } catch {
    return null
  }
})
</script>

<style scoped>
.wfi-body { font-size: 13px; color: var(--txt); max-height: 62vh; overflow-y: auto; padding-right: 4px; }

.wfi-tip {
  display: flex; align-items: flex-start; gap: 8px;
  background: rgba(139,126,216,.10);
  border: 1px solid rgba(139,126,216,.22);
  border-radius: 10px;
  padding: 10px 12px;
  margin-bottom: 14px;
  line-height: 1.5;
}
.wfi-tip .el-icon { margin-top: 1px; color: #b39ddb; flex: none; }
.wfi-tip span { color: #d1c4e9; font-size: 12px; }

/* 拖拽区 */
.wfi-dropzone {
  border: 2px dashed rgba(255,255,255,.14);
  border-radius: 14px;
  padding: 22px 20px;
  text-align: center;
  cursor: pointer;
  transition: .18s;
  background: rgba(255,255,255,.02);
  margin-bottom: 14px;
}
.wfi-dropzone:hover { border-color: rgba(139,126,216,.55); background: rgba(139,126,216,.05); }
.wfi-dropzone.dragover { border-color: #8B7ED8; background: rgba(139,126,216,.10); }
.wfi-dropzone.filled { cursor: default; padding: 14px 20px; }
.wfi-dropzone.filled:hover { border-color: rgba(255,255,255,.14); background: rgba(255,255,255,.02); }
.wfi-dz-ico { color: rgba(139,126,216,.7); margin-bottom: 10px; }
.wfi-dz-title { font-size: 14px; font-weight: 600; color: var(--txt); margin-bottom: 6px; }
.wfi-dz-title em { color: #b39ddb; font-style: normal; }
.wfi-dz-sub { font-size: 12px; color: var(--sub); }

.wfi-file-chip {
  display: inline-flex; align-items: center; gap: 10px;
  padding: 10px 14px; border-radius: 10px;
  background: rgba(129,199,132,.10);
  border: 1px solid rgba(129,199,132,.35);
  margin-bottom: 8px;
}
.wfi-file-chip .el-icon { color: #a5d6a7; }
.wfi-file-name { font-size: 13px; font-weight: 600; color: #a5d6a7; word-break: break-all; }
.wfi-file-clear {
  flex: none; width: 22px; height: 22px; border-radius: 50%; border: none;
  background: rgba(0,0,0,.4); color: #fff; font-size: 14px; line-height: 1;
  cursor: pointer; transition: .15s;
}
.wfi-file-clear:hover { background: rgba(239,83,80,.7); }

/* 基础信息 */
.wfi-meta-row { display: grid; grid-template-columns: 1.6fr 1fr; gap: 14px; margin-bottom: 16px; }
.wfi-field { display: flex; flex-direction: column; gap: 6px; }
.wfi-field label { font-size: 12px; color: var(--sub); }
.wfi-field label .req { color: #ef5350; }

/* 分区标题 */
.wfi-sec-title {
  font-size: 13px; font-weight: 700; color: var(--txt);
  margin-bottom: 10px; display: flex; align-items: center; gap: 6px;
}
.wfi-sec-title .sub { font-size: 11px; color: var(--sub); font-weight: 400; }

/* 摘要卡片 */
.wfi-summary {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px;
  margin-bottom: 12px;
}
.wfi-summary-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}
.wfi-card {
  background: rgba(255,255,255,.03);
  border: 1px solid rgba(255,255,255,.06);
  border-radius: 10px;
  padding: 8px 10px;
}
.wfi-card.wide { grid-column: 1 / -1; }
.wfi-card-label { font-size: 11px; color: var(--sub); margin-bottom: 4px; }
.wfi-card-value { font-size: 13px; font-weight: 600; color: var(--txt); word-break: break-word; }

.wfi-loras { margin-top: 10px; }
.wfi-lora-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; max-height: 56px; overflow-y: auto; }
.wfi-lora-chip {
  display: inline-flex; align-items: center; gap: 4px;
  background: rgba(139,126,216,.12); border: 1px solid rgba(139,126,216,.25);
  border-radius: 6px; padding: 3px 7px; font-size: 12px; color: #d1c4e9;
}
.wfi-lora-chip small { color: var(--sub); }

.wfi-nodes { margin-top: 10px; }
.wfi-nodes .count { font-size: 11px; color: var(--sub); font-weight: 400; margin-left: 4px; }
.wfi-node-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; max-height: 58px; overflow-y: auto; }
.wfi-node-chip {
  font-size: 11px; color: #b39ddb;
  background: rgba(139,126,216,.10); border: 1px solid rgba(139,126,216,.2);
  border-radius: 5px; padding: 2px 7px;
}

/* 覆盖项 */
.wfi-overrides {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px;
  margin-bottom: 12px;
  display: flex; flex-direction: column; gap: 10px;
}

/* JSON 编辑 + 折叠树形预览 */
.wfi-json-panel {
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  padding: 12px;
  background: rgba(0,0,0,.10);
}
.wfi-json-panel.collapsed { padding: 8px 12px; }
.wfi-json-label {
  display: flex; align-items: center; gap: 8px;
  font-size: 13px; font-weight: 600; color: var(--txt);
  margin-bottom: 8px;
}
.wfi-json-editor { font-family: ui-monospace, Consolas, monospace; font-size: 12px; }
.wfi-json-editor :deep(.el-textarea__inner) { background: rgba(0,0,0,.18); border-color: rgba(255,255,255,.08); }
.wfi-json-tree-wrap { margin-top: 8px; border-top: 1px solid rgba(255,255,255,.06); padding-top: 6px; }
.wfi-json-bar {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 4px;
  cursor: pointer;
  font-size: 12px; font-weight: 600; color: var(--txt);
  transition: .15s;
  border-radius: 6px;
}
.wfi-json-bar.primary { padding: 4px 0; }
.wfi-json-bar:hover { background: rgba(255,255,255,.05); }
.wfi-json-arrow { transition: .2s; color: var(--sub); }
.wfi-json-arrow.open { transform: rotate(90deg); }
.wfi-json-hint { margin-left: auto; font-size: 11px; color: var(--sub); font-weight: 400; }
.wfi-json-tree { max-height: 260px; overflow: auto; padding: 8px; border-radius: 8px; background: rgba(0,0,0,.22); margin-top: 6px; }

/* 底部按钮 */
:deep(.el-dialog__footer) { padding-top: 10px; }
.wfi-btn-cancel {
  padding: 8px 18px; border-radius: 9px; border: 1px solid rgba(255,255,255,.14);
  background: transparent; color: var(--sub); font-size: 13px; cursor: pointer; transition: .15s;
  margin-right: 8px;
}
.wfi-btn-cancel:hover { border-color: rgba(255,255,255,.3); color: var(--txt); }
.wfi-btn-submit {
  padding: 8px 18px; border-radius: 9px; border: none;
  background: linear-gradient(90deg, #8B7ED8, #6a5acd); color: #fff;
  font-size: 13px; font-weight: 600; cursor: pointer; transition: .15s;
}
.wfi-btn-submit:hover { filter: brightness(1.1); }
.wfi-btn-submit:disabled { opacity: .6; cursor: not-allowed; }

@media (max-width: 640px) {
  .wfi-meta-row { grid-template-columns: 1fr; }
  .wfi-summary-grid { grid-template-columns: repeat(2, 1fr); }
}
</style>
