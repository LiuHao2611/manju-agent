<script setup>
import { ref, computed, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI2i } from '../composables/useI2i.js'
import { t2iOpenLocal, t2iEditSource } from '../../../api.js'
import ImageCompare from '../../../components/ImageCompare.vue'
import ImageStage from '../../../components/ImageStage.vue'

const {
  previewVisible, previewImages, previewIndex, previewItem, previewSource,
  previewFullItem, previewGenInfo, previewPrev, previewNext,
  imgLoadLog, formatMs, mode,
  sourceUrl,
} = useI2i()

const compareMode = ref(false)
const srcInputRef = ref(null)   // 「未保留源图」时点对比按钮触发隐藏的文件选择
const bindPicking = ref(false)  // 用户主动上传原图时防止重复触发

// 原图 / 新图实际尺寸（部分结果项未带 width/height，需加载图片读取）
const oldDim = ref({ w: 0, h: 0 })
const newDim = ref({ w: 0, h: 0 })

const genInfo = computed(() => previewGenInfo.value || {})
const params = computed(() => genInfo.value.params || {})
const fullItem = computed(() => previewFullItem.value || {})

const newW = computed(() => previewItem.value?.width || newDim.value.w || 0)
const newH = computed(() => previewItem.value?.height || newDim.value.h || 0)
const oldW = computed(() => oldDim.value.w || 0)
const oldH = computed(() => oldDim.value.h || 0)

const hasSource = computed(() => !!previewSource.value)

const scaleText = computed(() => {
  if (newW.value && oldW.value) return (Math.round((newW.value / oldW.value) * 100) / 100) + '×'
  return '—'
})

function gcd(a, b) { a = Math.round(a); b = Math.round(b); while (b) { const t = a % b; a = b; b = t } return a || 1 }
function ratioLabel(w, h) {
  if (!w || !h) return '—'
  const d = gcd(w, h)
  let a = w / d, b = h / d
  const COMMON = [[16, 9], [9, 16], [1, 1], [4, 3], [3, 4], [21, 9], [3, 2], [2, 3]]
  for (const [cw, ch] of COMMON) if (Math.abs(a / b - cw / ch) < 0.01) return `${cw}:${ch}`
  return `${Math.round(a)}:${Math.round(b)}`
}
const newRatioText = computed(() => newW.value ? `${ratioLabel(newW.value, newH.value)} · ${newW.value}×${newH.value}` : '—')
const oldRatioText = computed(() => oldW.value ? `${ratioLabel(oldW.value, oldH.value)} · ${oldW.value}×${oldH.value}` : '—')

const fileName = computed(() => {
  const lp = previewItem.value?.local_path
  if (lp) return lp.split(/[\\/]/).pop()
  const u = previewItem.value?.url
  if (u) return decodeURIComponent(u.split(/[\\/?#]/).pop() || 'image')
  return 'image'
})
function formatBytes(n) {
  const v = Number(n)
  if (!v || v <= 0) return '—'
  if (v < 1024) return v + ' B'
  if (v < 1024 * 1024) return (v / 1024).toFixed(1) + ' KB'
  return (v / 1024 / 1024).toFixed(2) + ' MB'
}
function formatTs(ts) {
  const v = Number(ts)
  if (!v) return '—'
  // created_at / mtime 为秒级时间戳；个别来源可能是毫秒级（> 1e12）
  const d = new Date(v > 1e12 ? v : v * 1000)
  if (isNaN(d.getTime())) return '—'
  const p = (x) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}
const fileSize = computed(() => formatBytes(previewItem.value?.size_bytes))

// 「实际生成提示词（SD）」折叠状态
const showGen = ref(false)
const showGenN = ref(false)

// 顶栏 chip：模式 + 模型 + 比例 + 尺寸 + 步数 + CFG + 采样 + 种子
// 注意：template 不是 checkpoint 名，chip「模型」只显示真实 checkpoint（避免显示模板名误导），
// template 字段在下方「生成参数」grid 里独立展示。
const modelLabel = computed(() => params.value.model || genInfo.value.model || null)

// 实际生成提示词（SD 英文）：i2i 也走 ComfyUI 时可能有 prompt_used
const usedPrompt = computed(() => genInfo.value.prompt_used || params.value.prompt_used || '')
const usedNegative = computed(() => genInfo.value.negative_used || params.value.negative_used || '')

function loadDim(url, target) {
  if (!url) { target.value = { w: 0, h: 0 }; return }
  const im = new Image()
  im.onload = () => { target.value = { w: im.naturalWidth, h: im.naturalHeight } }
  im.onerror = () => { target.value = { w: 0, h: 0 } }
  im.src = url
}
// 仅在打开不同预览项时重置对比态；用户补传原图（previewSource 变化）不应被重置。
watch(previewItem, () => {
  compareMode.value = false
  loadDim(previewItem.value?.url, newDim)
  loadDim(previewSource.value, oldDim)
}, { immediate: true })
watch(previewSource, (v) => { loadDim(v, oldDim) })

function copyPrompt(text) {
  if (!text) return
  navigator.clipboard.writeText(text).then(() => ElMessage.success('已复制提示词'))
    .catch(() => ElMessage.error('复制失败，请手动选择复制'))
}
function copyPath(p) {
  if (!p) return
  navigator.clipboard.writeText(p).then(() => ElMessage.success('已复制本地路径'))
    .catch(() => ElMessage.error('复制失败'))
}
function openLocal(p) {
  if (!p) return
  const name = p.split(/[\\/]/).pop()
  t2iOpenLocal(name).then(() => ElMessage.success('已在文件管理器中打开'))
    .catch((e) => ElMessage.error('打开失败：' + (e?.message || e)))
}

// 「复制全部」：拼接正向/负向/实际生成提示词/完整生成参数，便于贴到工单/笔记
function copyPreviewInfo() {
  const lines = [
    '【正向提示词】', fullItem.value.prompt || '—', '',
    '【负向提示词】', fullItem.value.negative_prompt || '—', '',
    usedPrompt.value ? '【实际生成提示词（SD 英文）】' : '',
    usedPrompt.value || '', '',
    usedNegative.value ? '【实际生成负向（SD）】' : '',
    usedNegative.value || '', '',
    '【生成参数】',
    '模式：' + (mode.value || '—'),
    modelLabel.value ? '模型：' + modelLabel.value : '',
    `比例：${newRatioText.value}`,
    params.value.steps != null ? `步数：${params.value.steps}` : '',
    params.value.cfg != null ? `CFG：${params.value.cfg}` : '',
    params.value.seed != null ? `种子：${params.value.seed}` : '',
    params.value.sampler ? `采样器：${params.value.sampler}` : '',
    params.value.scheduler ? `调度器：${params.value.scheduler}` : '',
    params.value.strength != null ? `强度：${params.value.strength}` : '',
    params.value.scale != null ? `放大倍率：${params.value.scale}×` : '',
    params.value.control_type ? `控制类型：${params.value.control_type}` : '',
    params.value.style ? `风格：${params.value.style}` : '',
    params.value.orchestrator || genInfo.value.orchestrator_used ? `润色：${(params.value.enhance === true ? '开' : (params.value.enhance === false ? '关' : '-'))} · ${params.value.orchestrator || genInfo.value.orchestrator_used}` : '',
    (typeof params.value.template === 'string' && !params.value.template.startsWith('custom(')) ? '模板：' + params.value.template : '',
    hasSource.value ? `放大倍数：${scaleText.value}` : '',
    hasSource.value ? `原图比例：${oldRatioText.value}` : '',
    hasSource.value ? `原图尺寸：${oldW.value}×${oldH.value}` : '',
    `文件大小：${fileSize.value}`,
    `文件日期：${formatTs(previewItem.value?.mtime)}`,
    `生成时间：${formatTs(fullItem.value.created_at)}`,
    `耗时：${formatMs(genInfo.value.result?.elapsed_ms) || '—'}`,
    fullItem.value.task_id ? `任务 ID：${fullItem.value.task_id}` : '',
    previewItem.value?.local_path ? `本地路径：${previewItem.value.local_path}` : '',
  ].filter((x) => x !== '')
  navigator.clipboard.writeText(lines.join('\n')).then(() => ElMessage.success('已复制完整生成信息'))
    .catch(() => ElMessage.error('复制失败，请手动选择复制'))
}

// 「原图对比」按钮：
// 1) 历史项已有原图（source_url） → 切换对比模式；
// 2) 历史项没原图但 i2i 页当前会话已上传源图 → 直接 fallback 进入对比（用户明确要求不再弹文件）；
// 3) 都没有 → 才唤起文件选择，让用户事后补传原图。
function onCompareClick() {
  if (hasSource.value) { compareMode.value = !compareMode.value; return }
  if (sourceUrl.value) {
    previewSource.value = sourceUrl.value
    compareMode.value = true
    ElMessage.info('该历史任务未保留原图，已用当前会话源图进行对比')
    return
  }
  if (bindPicking.value) return
  bindPicking.value = true
  srcInputRef.value?.click()
}
// 用户补传原图：本地立即生效，持久化到后端（若有 task_id），并自动进入对比视图。
async function onSrcPicked(e) {
  bindPicking.value = false
  const f = e.target.files && e.target.files[0]
  // 允许重复选同一文件也能触发，先 reset value
  if (e.target) e.target.value = ''
  if (!f || !f.type.startsWith('image/')) { ElMessage.warning('请选择图片文件'); return }
  previewSource.value = URL.createObjectURL(f)
  compareMode.value = true
  const tid = previewFullItem.value && previewFullItem.value.task_id
  if (tid) {
    // 持久化到后端，使该任务以后再次打开预览也能直接对比（fire-and-forget，失败静默）
    t2iEditSource(tid, f).then((r) => {
      if (r && r.source_url && previewFullItem.value) {
        previewFullItem.value.params = previewFullItem.value.params || {}
        previewFullItem.value.params.source_url = r.source_url
      }
    })
    ElMessage.success('已绑定原图，可滑动对比；并已写入历史记录')
  } else {
    ElMessage.success('已绑定原图，可滑动对比（本次结果未持久化，刷新后失效）')
  }
}
</script>

<template>
  <el-dialog v-model="previewVisible" width="92%" top="4vh" align-center destroy-on-close class="i2i-preview-dlg">
    <div class="pv">
      <!-- 左：图片舞台 -->
      <div class="pv-stage">
        <button v-if="previewImages.length > 1" class="pv-nav prev" :disabled="previewIndex <= 0" @click="previewPrev">❮</button>

        <ImageCompare v-if="compareMode && hasSource" :before-url="previewSource" :after-url="previewItem?.url" />
        <ImageStage
          v-else-if="previewItem"
          :src="previewItem.url"
          :alt="'预览'"
          :has-prev="previewIndex > 0"
          :has-next="previewIndex < previewImages.length - 1"
          @prev="previewPrev"
          @next="previewNext"
        />

        <button v-if="previewImages.length > 1" class="pv-nav next" :disabled="previewIndex >= previewImages.length - 1" @click="previewNext">❯</button>
        <span v-if="previewItem" class="pv-count">{{ previewIndex + 1 }} / {{ previewImages.length }} · {{ newW }}×{{ newH }} · {{ newRatioText }}</span>
        <div v-if="previewImages.length > 1" class="pv-thumbs">
          <img v-for="(it, idx) in previewImages" :key="idx" :src="it.url" :class="{ active: idx === previewIndex }" @click="previewIndex = idx" />
        </div>
      </div>

      <!-- 右：信息栏 -->
      <aside class="pv-side">
        <header class="pv-head">
          <div class="pv-fname" :title="previewItem?.local_path">{{ fileName }}</div>
          <div class="pv-actions">
            <button class="pv-ico" title="复制本地路径" @click="copyPath(previewItem?.local_path)">路径</button>
            <button class="pv-ico" title="在文件管理器中打开" @click="openLocal(previewItem?.local_path)">打开</button>
            <button class="pv-ico" title="复制全部生成信息" @click="copyPreviewInfo">复制全部</button>
            <button
              class="pv-ico"
              :class="{ on: compareMode, muted: !hasSource }"
              :title="hasSource ? '原图 / 新图 滑动对比（再次点击关闭）' : '该任务未保留源图，点击上传原图即可对比'"
              @click="onCompareClick"
            >
              {{ hasSource ? (compareMode ? '× 关闭对比' : '原图对比') : '原图对比' }}
            </button>
            <input ref="srcInputRef" type="file" accept="image/*" hidden @change="onSrcPicked" />
          </div>
        </header>

        <!-- 核心参数速览 -->
        <div class="pv-chips" v-if="params.mode || params.steps || newW">
          <span class="chip"><b>模式</b>{{ mode || '—' }}</span>
          <span class="chip" v-if="modelLabel"><b>模型</b>{{ modelLabel }}</span>
          <span class="chip"><b>比例</b>{{ newRatioText }}</span>
          <span class="chip"><b>尺寸</b>{{ newW }}×{{ newH }}</span>
          <span class="chip" v-if="params.steps != null"><b>步数</b>{{ params.steps }}</span>
          <span class="chip" v-if="params.cfg != null"><b>CFG</b>{{ params.cfg }}</span>
          <span class="chip" v-if="params.sampler"><b>采样</b>{{ params.sampler }}</span>
          <span class="chip" v-if="params.seed != null"><b>种子</b>{{ params.seed }}</span>
        </div>

        <div class="pv-scroll">
          <!-- 用户输入提示词（原文） -->
          <section class="pv-block" v-if="fullItem.prompt">
            <div class="pv-bt">正向提示词
              <button class="pv-copy" @click="copyPrompt(fullItem.prompt)">复制</button>
            </div>
            <div class="pv-txt pre">{{ fullItem.prompt }}</div>
          </section>
          <section class="pv-block" v-if="fullItem.negative_prompt">
            <div class="pv-bt">负向提示词
              <button class="pv-copy" @click="copyPrompt(fullItem.negative_prompt)">复制</button>
            </div>
            <div class="pv-txt pre">{{ fullItem.negative_prompt }}</div>
          </section>

          <!-- 实际生成提示词（SD 英文）：默认折叠 -->
          <section class="pv-block" v-if="usedPrompt">
            <div class="pv-bt click" @click="showGen = !showGen">实际生成提示词（SD）
              <span class="pv-fold">{{ showGen ? '收起 ▲' : '展开 ▼' }}</span>
            </div>
            <div class="pv-txt pre" v-show="showGen">{{ usedPrompt }}</div>
          </section>
          <section class="pv-block" v-if="usedNegative">
            <div class="pv-bt click" @click="showGenN = !showGenN">实际生成负向（SD）
              <span class="pv-fold">{{ showGenN ? '收起 ▲' : '展开 ▼' }}</span>
            </div>
            <div class="pv-txt pre" v-show="showGenN">{{ usedNegative }}</div>
          </section>

          <!-- 生成参数：通用 + i2i 特有 + 对比 -->
          <section class="pv-block" v-if="params.mode || newW">
            <div class="pv-bt">生成参数</div>
            <div class="pv-grid">
              <div class="pv-gc" v-if="mode"><span>模式</span>{{ mode }}</div>
              <div class="pv-gc" v-if="modelLabel"><span>模型</span>{{ modelLabel }}</div>
              <div class="pv-gc" v-if="typeof params.template === 'string' && !params.template.startsWith('custom(')"><span>模板</span>{{ params.template }}</div>
              <div class="pv-gc" v-if="params.scheduler"><span>调度器</span>{{ params.scheduler }}</div>
              <div class="pv-gc" v-if="params.count"><span>张数</span>{{ params.count }}</div>
              <div class="pv-gc" v-if="params.style"><span>风格</span>{{ params.style }}</div>
              <div class="pv-gc" v-if="params.enhance !== undefined || params.orchestrator">
                <span>润色</span>{{ params.enhance === true ? '开' : (params.enhance === false ? '关' : '-') }}{{ params.orchestrator ? ' · ' + params.orchestrator : '' }}
              </div>
              <!-- i2i 特有：仅在后端真正写入时显示（避免空字段） -->
              <div class="pv-gc" v-if="params.strength != null"><span>强度</span>{{ params.strength }}</div>
              <div class="pv-gc" v-if="params.scale != null"><span>放大倍率</span>{{ params.scale }}×</div>
              <div class="pv-gc" v-if="params.control_type"><span>控制类型</span>{{ params.control_type }}</div>
              <!-- 对比信息：有原图时显示 -->
              <div class="pv-gc" v-if="hasSource"><span>放大倍数</span>{{ scaleText }}</div>
              <div class="pv-gc" v-if="hasSource"><span>原图比例</span>{{ oldRatioText }}</div>
              <div class="pv-gc" v-if="hasSource"><span>原图尺寸</span>{{ oldW }}×{{ oldH }}</div>
              <!-- 元信息 -->
              <div class="pv-gc"><span>文件大小</span>{{ fileSize }}</div>
              <div class="pv-gc"><span>文件日期</span>{{ formatTs(previewItem?.mtime) }}</div>
              <div class="pv-gc"><span>耗时</span>{{ formatMs(genInfo.result?.elapsed_ms) }}</div>
              <div class="pv-gc"><span>生成时间</span>{{ formatTs(fullItem.created_at) }}</div>
              <div class="pv-gc full" v-if="fullItem.task_id"><span>任务 ID</span>{{ fullItem.task_id }}</div>
            </div>
          </section>
        </div>
      </aside>
    </div>
  </el-dialog>
</template>

<style scoped>
.i2i-preview-dlg :deep(.el-dialog) {
  max-width: 1180px;
  background: #14141c;
  border: 1px solid rgba(255, 255, 255, .09);
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 24px 80px rgba(0, 0, 0, .5);
}
.i2i-preview-dlg :deep(.el-dialog__header) {
  padding: 10px 16px;
  margin: 0;
  border-bottom: 1px solid rgba(255, 255, 255, .07);
  background: rgba(255, 255, 255, .02);
}
.i2i-preview-dlg :deep(.el-dialog__title) { font-size: 13px; font-weight: 700; color: var(--txt); }
.i2i-preview-dlg :deep(.el-dialog__body) { padding: 0; }
.i2i-preview-dlg :deep(.el-dialog__close) { color: var(--sub); }

.pv { display: flex; height: 82vh; }
.pv-stage {
  position: relative;
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
  background: radial-gradient(120% 120% at 50% 0%, #1a1a24 0%, #0c0c12 70%);
}
.pv-img { display: flex; align-items: center; justify-content: center; max-width: 100%; max-height: 100%; }
.pv-img img {
  max-width: 100%;
  max-height: calc(82vh - 130px);
  object-fit: contain;
  border-radius: 10px;
  box-shadow: 0 8px 40px rgba(0, 0, 0, .5);
}
.image-stage { border-radius: 10px; }

.pv-nav {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  width: 40px;
  height: 64px;
  border-radius: 12px;
  border: 1px solid rgba(255, 255, 255, .12);
  background: rgba(20, 20, 28, .6);
  color: #fff;
  font-size: 20px;
  cursor: pointer;
  backdrop-filter: blur(6px);
  transition: .15s;
  z-index: 2;
}
.pv-nav:hover:not(:disabled) { background: var(--pur); border-color: var(--pur); }
.pv-nav:disabled { opacity: .3; cursor: not-allowed; }
.pv-nav.prev { left: 14px; }
.pv-nav.next { right: 14px; }

.pv-count {
  position: absolute;
  left: 14px;
  top: 14px;
  background: rgba(0, 0, 0, .5);
  color: #fff;
  padding: 4px 10px;
  border-radius: 20px;
  font-size: 12px;
  font-weight: 600;
  backdrop-filter: blur(4px);
}
.pv-thumbs {
  position: absolute;
  left: 50%;
  bottom: 12px;
  transform: translateX(-50%);
  display: flex;
  gap: 6px;
  max-width: 90%;
  overflow-x: auto;
  padding: 6px;
  background: rgba(0, 0, 0, .35);
  border-radius: 12px;
  backdrop-filter: blur(6px);
}
.pv-thumbs img {
  width: 46px;
  height: 46px;
  object-fit: cover;
  border-radius: 7px;
  border: 2px solid transparent;
  opacity: .6;
  cursor: pointer;
  transition: .15s;
  flex-shrink: 0;
}
.pv-thumbs img.active { border-color: var(--pur); opacity: 1; }
.pv-thumbs img:hover { opacity: 1; }

.pv-side {
  width: 360px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  border-left: 1px solid rgba(255, 255, 255, .08);
  background: rgba(255, 255, 255, .02);
}
.pv-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 12px 14px;
  border-bottom: 1px solid rgba(255, 255, 255, .07);
}
.pv-fname {
  font-size: 12px;
  color: var(--sub);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.pv-actions { display: flex; gap: 6px; flex-shrink: 0; }
.pv-ico {
  border: 1px solid rgba(255, 255, 255, .12);
  background: rgba(255, 255, 255, .04);
  color: var(--sub);
  border-radius: 8px;
  padding: 4px 8px;
  font-size: 11px;
  cursor: pointer;
  transition: .15s;
  white-space: nowrap;
}
.pv-ico:hover { color: var(--txt); border-color: var(--pur); }
.pv-ico.on { color: #fff; background: var(--pur); border-color: var(--pur); }
.pv-ico.muted { color: var(--sub); border-style: dashed; }
.pv-ico.muted:hover { color: #fff; border-color: var(--pur); border-style: solid; background: rgba(139,126,216,.12); }

.pv-chips { display: flex; flex-wrap: wrap; gap: 6px; padding: 12px 14px; border-bottom: 1px solid rgba(255, 255, 255, .06); }
.chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: var(--txt);
  background: rgba(255, 255, 255, .05);
  border: 1px solid rgba(255, 255, 255, .08);
  border-radius: 999px;
  padding: 4px 9px;
}
.chip b { color: var(--sub); font-weight: 600; font-size: 10px; text-transform: uppercase; }

.pv-scroll { flex: 1; overflow-y: auto; padding: 14px; scrollbar-width: thin; scrollbar-color: rgba(255, 255, 255, .16) transparent; }
.pv-scroll::-webkit-scrollbar { width: 8px; }
.pv-scroll::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, .16); border-radius: 8px; border: 2px solid transparent; background-clip: content-box; }

.pv-block { margin-bottom: 16px; }
.pv-bt {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 700;
  color: var(--txt);
  margin-bottom: 7px;
  letter-spacing: .03em;
}
.pv-bt.click { cursor: pointer; }
.pv-bt.click:hover { color: var(--pur); }
.pv-fold { font-size: 11px; color: var(--pur); font-weight: 600; }
.pv-copy { border: none; background: none; color: var(--pur); font-size: 11px; cursor: pointer; font-weight: 600; padding: 0; }
.pv-copy:hover { text-decoration: underline; }
.pv-txt {
  font-size: 12px;
  line-height: 1.65;
  color: var(--sub);
  white-space: pre-wrap;
  word-break: break-word;
  background: rgba(0, 0, 0, .22);
  border-radius: 8px;
  padding: 10px;
  max-height: 200px;
  overflow: auto;
}

.pv-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.pv-gc {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  background: rgba(0, 0, 0, .22);
  border-radius: 8px;
  font-size: 13px;
  color: var(--txt);
  font-weight: 600;
  min-width: 0;
}
.pv-gc span { font-size: 10px; color: var(--sub); text-transform: uppercase; font-weight: 500; }
.pv-gc.full { grid-column: 1 / -1; }
</style>