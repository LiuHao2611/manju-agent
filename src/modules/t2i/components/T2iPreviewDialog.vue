<script setup>
import { computed, ref, watch, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import { useT2i } from '../composables/useT2i.js'
import { t2iOpenLocal, t2iEditSource } from '../../../api.js'
import ImageCompare from '../../../components/ImageCompare.vue'
import ImageStage from '../../../components/ImageStage.vue'
const {
  previewVisible, previewImages, previewIndex, previewItem, previewSource,
  previewPanel, previewGenInfo, previewPrev, previewNext,
  previewSummary, formatBytes, formatTs, copyPreviewInfo,
  imgLoadLog, formatMs, mode,
  openPreview, previewRail, previewRailIndex, gotoRail,
} = useT2i()

// ---- 缩略图（服务端 /file?thumb=512 生成 512px WebP）----
// 本组件里所有「列表型」图片（胶片条、任务内缩略图）一律改走缩略图。
// 【2026-09-26 卡顿根因修复】此前这些位置直接用原图 URL：胶片条是「已加载历史 × 每张任务图」
// 的扁平列表，弹窗挂载瞬间 loading="lazy" 判定视口附近，实测点开一次预览就并发请求
// 28 张 8MB 原图（约 238MB / 6.6s），主线程与带宽全被吃满 —— 这就是「点开预览卡死」的真凶。
// 缩略图只有原图的 1/400 体积，而显示尺寸由 CSS 决定（rail 64px / thumbs 46px），不会降质。
// 注意：历史/结果的图片 URL 是**根相对路径**（形如 /file?name=xxx.png），不是绝对 http URL，
// 所以判据不能用 ^https?:（用 ^https?: 会把全部历史图跳过缩略图，等于没改）。
// 只有 blob:/data: 要放过——那是用户刚选的文件，服务端无从生成缩略图。
const THUMB_SIZE = 512
function thumbUrl (u) {
  if (!u || /^(blob|data):/i.test(u)) return u
  return u + (u.includes('?') ? '&' : '?') + 'thumb=' + THUMB_SIZE
}

// ---- 左侧「全部图片」胶片条（Filmstrip）----
// 底部缩略图只含当前任务的几张图，无法切换到其他任务的图片；
// 这里把已加载历史里每个任务的全部图片拍平成一条竖向列表，点击即切换。
// 数据与跳转逻辑统一在 useT2i（previewRail / previewPrev / previewNext），
// 保证按钮与键盘方向键行为完全一致。
const railPics = previewRail
const railIndex = previewRailIndex
const railActiveUrl = computed(() => previewItem.value?.url || '')
// 胶片条窗口化：railPics 是「全部已加载历史 × 每张任务图」，历史翻几页就是几百上千条。
// 全量渲染 = 上千个 <img> 同时进渲染树，即使带 lazy 也会在挂载时并发拉取视口附近整批原图。
// 只渲染当前位置前后 RAIL_WINDOW 条，跳转时窗口跟随移动，可见范围内的观感与全量渲染一致。
const RAIL_WINDOW = 16
const railWindow = computed(() => {
  const list = railPics.value
  const n = list.length
  if (n <= RAIL_WINDOW * 2 + 1) return list.map((e, i) => ({ e, i }))
  const c = railIndex.value < 0 ? 0 : railIndex.value
  const from = Math.max(0, c - RAIL_WINDOW)
  const to = Math.min(n, from + RAIL_WINDOW * 2 + 1)
  const out = []
  for (let i = from; i < to; i++) out.push({ e: list[i], i })
  return out
})
function onRailClick(entry) {
  // 与历史卡片点击同一语义：切换整个任务的图片集 + 元数据（右侧信息栏随之更新）
  openPreview(entry.task.images, entry.imgIdx, entry.task)
}
// 前 / 后快捷跳转：跨全部图片（跨任务），不再局限当前任务的几张
function railGo(delta) {
  const list = railPics.value
  if (list.length < 2) { delta < 0 ? previewPrev() : previewNext(); return } // 单图场景回退任务内切换
  const cur = railIndex.value < 0 ? 0 : railIndex.value
  const n = Math.max(0, Math.min(list.length - 1, cur + delta))
  if (n !== cur) gotoRail(n)
}
const railAtStart = computed(() => railPics.value.length > 1 && railIndex.value <= 0)
const railAtEnd = computed(() => railPics.value.length > 1 && railIndex.value >= railPics.value.length - 1)
// 舞台左右大箭头：有胶片条时按「全部图片」跳转，否则退回任务内切图
const navEnabled = computed(() => railPics.value.length > 1 || previewImages.value.length > 1)
const navAtStart = computed(() => railPics.value.length > 1 ? railAtStart.value : previewIndex.value <= 0)
const navAtEnd = computed(() => railPics.value.length > 1 ? railAtEnd.value : previewIndex.value >= previewImages.value.length - 1)
const railRef = ref(null)
watch(railActiveUrl, async () => {
  await nextTick()
  const el = railRef.value?.querySelector('.rail-thumb.active')
  el?.scrollIntoView({ block: 'nearest' })
})

const compareMode = ref(false)
const oldDim = ref({ w: 0, h: 0 })
const newDim = ref({ w: 0, h: 0 })
const hasSource = computed(() => !!previewSource.value)
const srcInputRef = ref(null)
const bindPicking = ref(false)

const newW = computed(() => previewItem.value?.width || newDim.value.w || 0)
const newH = computed(() => previewItem.value?.height || newDim.value.h || 0)
const oldW = computed(() => oldDim.value.w || 0)
const oldH = computed(() => oldDim.value.h || 0)
const scaleText = computed(() => (newW.value && oldW.value) ? (Math.round((newW.value / oldW.value) * 100) / 100) + '×' : '—')
function gcd(a, b) { a = Math.round(a); b = Math.round(b); while (b) { const t = a % b; a = b; b = t } return a || 1 }
function ratioLabel(w, h) {
  if (!w || !h) return '—'
  const d = gcd(w, h); let a = w / d, b = h / d
  const COMMON = [[16, 9], [9, 16], [1, 1], [4, 3], [3, 4], [21, 9], [3, 2], [2, 3]]
  for (const [cw, ch] of COMMON) if (Math.abs(a / b - cw / ch) < 0.01) return `${cw}:${ch}`
  return `${Math.round(a)}:${Math.round(b)}`
}
const oldRatioText = computed(() => oldW.value ? `${ratioLabel(oldW.value, oldH.value)} · ${oldW.value}×${oldH.value}` : '—')

// 量取图片真实像素尺寸，供「放大倍数 / 原图比例」展示。
// 【2026-09-26 卡顿根因修复】此前直接 new Image() 加载**原图**只为取 naturalWidth/naturalHeight，
// 等于把整张 8MB 大图额外下载 + 解码一遍（预览主图已经载过一次，这里等于两份）。
// 服务端生成的缩略图是等比缩放的，按「已知真实宽度 / 缩略图宽度」还原即可，
// 显示出的尺寸、比例、放大倍数与改前完全一致。
// knownW 缺失时（如刚上传的 blob 原图）不省这次下载，宁可慢也不能显示错尺寸。
function loadDim(url, target, knownW = 0) {
  if (!url) { target.value = { w: 0, h: 0 }; return }
  const im = new Image()
  im.onload = () => {
    const tw = im.naturalWidth || 0
    const th = im.naturalHeight || 0
    if (tw && th && knownW) {
      const k = knownW / tw
      target.value = { w: Math.round(tw * k), h: Math.round(th * k) }
    } else {
      target.value = { w: tw, h: th }
    }
  }
  im.onerror = () => { target.value = { w: 0, h: 0 } }
  im.src = knownW ? thumbUrl(url) : url
}
watch([previewItem, previewSource], () => {
  compareMode.value = false
  loadDim(previewItem.value?.url, newDim, previewItem.value?.width || 0)
  loadDim(previewSource.value, oldDim)
}, { immediate: true })

// 实际生成提示词（SD 英文）：漫画模式用分镜 final_prompt，文生图用 prompt_used
const genPrompt = computed(() =>
  previewSummary.value.prompt_used ||
  previewPanel.value?.final_prompt ||
  previewItem.value?.final_prompt || ''
)
// 创作脚本（漫画结构化描述）折叠展示
const scriptParts = computed(() => {
  const p = previewPanel.value
  if (!p) return []
  const arr = []
  if (p.caption) arr.push({ k: '画面说明', v: p.caption })
  if (p.characters) arr.push({ k: '角色', v: p.characters })
  if (p.action) arr.push({ k: '动作', v: p.action })
  if (p.scene) arr.push({ k: '场景', v: p.scene })
  if (p.prompt) arr.push({ k: '原始描述', v: p.prompt })
  return arr
})
const fname = computed(() => {
  const lp = previewItem.value?.local_path
  if (lp) return lp.split(/[\\/]/).pop()
  const u = previewItem.value?.url
  if (u) return decodeURIComponent(u.split(/[\\/?#]/).pop() || 'image')
  return 'image'
})

const showGen = ref(false)
const showGenN = ref(false)
const showScript = ref(false)

function copyPrompt(text) {
  if (!text) return
  navigator.clipboard.writeText(text).then(() => {
    ElMessage.success('已复制提示词')
  }).catch(() => {
    ElMessage.error('复制失败，请手动选择复制')
  })
}
function copyPath(p) {
  if (!p) return
  navigator.clipboard.writeText(p).then(() => {
    ElMessage.success('已复制本地路径')
  }).catch(() => {
    ElMessage.error('复制失败，请手动选择复制')
  })
}
function openLocal(p) {
  if (!p) return
  const name = p.split(/[\\/]/).pop()
  t2iOpenLocal(name).then(() => {
    ElMessage.success('已在文件管理器中打开')
  }).catch((e) => {
    ElMessage.error('打开失败：' + (e?.message || e))
  })
}

// 「原图对比」按钮：已有原图 → 切换对比模式；没有 → 唤起文件选择（用户可事后补传原图）。
function onCompareClick() {
  if (hasSource.value) { compareMode.value = !compareMode.value; return }
  if (bindPicking.value) return
  bindPicking.value = true
  srcInputRef.value?.click()
}
// 用户补传原图：本地立即生效，持久化到后端（若有 task_id），并自动进入对比视图。
async function onSrcPicked(e) {
  bindPicking.value = false
  const f = e.target.files && e.target.files[0]
  if (e.target) e.target.value = ''
  if (!f || !f.type.startsWith('image/')) { ElMessage.warning('请选择图片文件'); return }
  previewSource.value = URL.createObjectURL(f)
  compareMode.value = true
  const tid = previewSummary.value && previewSummary.value.task_id
  if (tid) {
    t2iEditSource(tid, f).then((r) => {
      if (r && r.source_url && previewSummary.value) previewSummary.value.source_url = r.source_url
    })
    ElMessage.success('已绑定原图，可滑动对比；并已写入历史记录')
  } else {
    ElMessage.success('已绑定原图，可滑动对比（本次结果未持久化，刷新后失效）')
  }
}
</script>

<template>
  <el-dialog v-model="previewVisible" width="92%" top="4vh" align-center destroy-on-close class="t2i-preview-dlg">
    <div class="pv">
      <!-- 左：图片舞台 -->
      <div class="pv-stage">
        <button
          v-if="navEnabled"
          class="pv-nav prev"
          :disabled="navAtStart"
          title="上一张（跨全部图片）"
          @click="railGo(-1)"
        >❮</button>
        <ImageCompare v-if="compareMode && hasSource" :before-url="previewSource" :after-url="previewItem?.url" />
        <ImageStage
          v-else-if="previewItem"
          :src="previewItem.url"
          :alt="'预览'"
          :has-prev="!navAtStart"
          :has-next="!navAtEnd"
          @prev="railGo(-1)"
          @next="railGo(1)"
        />
        <button
          v-if="navEnabled"
          class="pv-nav next"
          :disabled="navAtEnd"
          title="下一张（跨全部图片）"
          @click="railGo(1)"
        >❯</button>
        <span v-if="previewItem" class="pv-count">{{ previewIndex + 1 }} / {{ previewImages.length }} · {{ previewItem?.width }}×{{ previewItem?.height }} · {{ previewSummary.ratio }}</span>
        <!-- 2026-09-26 卡顿修复：任务内缩略图走 thumb=512，不再直接拉高清原图 -->
        <div v-if="previewImages.length > 1" class="pv-thumbs">
          <img v-for="(it, idx) in previewImages" :key="idx"
            :src="thumbUrl(it.url)" :class="{ active: idx === previewIndex }"
            @click="previewIndex = idx" />
        </div>
      </div>

      <!-- 左：全部图片胶片条（跨任务切换） -->
      <div v-if="railPics.length > 1" ref="railRef" class="pv-rail">
        <div class="rail-title">全部图片（{{ railPics.length }}）</div>
        <!-- 前后快捷跳转按钮（跨全部图片） -->
        <div class="rail-nav">
          <button class="rn" :disabled="railAtStart" title="上一张（跨全部图片）" @click="railGo(-1)">❮</button>
          <span class="rn-pos">{{ railIndex >= 0 ? railIndex + 1 : '—' }} / {{ railPics.length }}</span>
          <button class="rn" :disabled="railAtEnd" title="下一张（跨全部图片）" @click="railGo(1)">❯</button>
        </div>
        <div class="rail-list">
          <!-- 2026-09-26 卡顿修复：① 只渲染 railWindow 窗口（避免上千个 <img> 同时进渲染树）
               ② src 改走 thumb=512，避免挂载瞬间并发拉取几十张 8MB 原图 -->
          <button
            v-for="w in railWindow"
            :key="w.i"
            class="rail-thumb"
            :class="{ active: w.i === railIndex }"
            :title="w.e.task?.prompt ? String(w.e.task.prompt).slice(0, 60) : '切换查看'"
            @click="onRailClick(w.e)"
          >
            <img :src="thumbUrl(w.e.url)" loading="lazy" decoding="async" draggable="false" />
          </button>
        </div>
      </div>

      <!-- 右：信息栏 -->
      <aside class="pv-side">
        <header class="pv-head">
          <div class="pv-fname" :title="previewItem?.local_path">{{ fname }}</div>
          <div class="pv-actions">
            <button class="pv-ico" title="复制本地路径" @click="copyPath(previewItem?.local_path)">路径</button>
            <button class="pv-ico" title="在文件管理器中打开" @click="openLocal(previewItem?.local_path)">打开</button>
            <button class="pv-ico" title="复制全部信息" @click="copyPreviewInfo">复制全部</button>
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
        <div class="pv-chips" v-if="previewSummary.width">
          <span class="chip" v-if="previewSummary.model"><b>模型</b>{{ previewSummary.model }}</span>
          <span class="chip"><b>比例</b>{{ previewSummary.ratio }}</span>
          <span class="chip"><b>尺寸</b>{{ previewSummary.width }}×{{ previewSummary.height }}</span>
          <span class="chip" v-if="previewSummary.steps"><b>步数</b>{{ previewSummary.steps }}</span>
          <span class="chip" v-if="previewSummary.cfg"><b>CFG</b>{{ previewSummary.cfg }}</span>
          <span class="chip" v-if="previewSummary.sampler"><b>采样</b>{{ previewSummary.sampler }}</span>
          <span class="chip" v-if="previewSummary.seed"><b>种子</b>{{ previewSummary.seed }}</span>
        </div>

        <div class="pv-scroll">
          <!-- 用户输入提示词（原文） -->
          <section class="pv-block" v-if="previewSummary.prompt">
            <div class="pv-bt">正向提示词
              <button class="pv-copy" @click="copyPrompt(previewSummary.prompt)">复制</button>
            </div>
            <div class="pv-txt pre">{{ previewSummary.prompt }}</div>
          </section>
          <section class="pv-block" v-if="previewSummary.negative">
            <div class="pv-bt">负向提示词
              <button class="pv-copy" @click="copyPrompt(previewSummary.negative)">复制</button>
            </div>
            <div class="pv-txt pre">{{ previewSummary.negative }}</div>
          </section>

          <!-- 实际生成提示词（SD 英文）：默认折叠 -->
          <section class="pv-block" v-if="genPrompt">
            <div class="pv-bt click" @click="showGen = !showGen">实际生成提示词（SD）
              <span class="pv-fold">{{ showGen ? '收起 ▲' : '展开 ▼' }}</span>
            </div>
            <div class="pv-txt pre" v-show="showGen">{{ genPrompt }}</div>
          </section>
          <section class="pv-block" v-if="previewSummary.negative_used">
            <div class="pv-bt click" @click="showGenN = !showGenN">实际生成负向（SD）
              <span class="pv-fold">{{ showGenN ? '收起 ▲' : '展开 ▼' }}</span>
            </div>
            <div class="pv-txt pre" v-show="showGenN">{{ previewSummary.negative_used }}</div>
          </section>

          <!-- 创作脚本（漫画模式结构化描述）：默认折叠 -->
          <section class="pv-block" v-if="scriptParts.length">
            <div class="pv-bt click" @click="showScript = !showScript">创作脚本
              <span class="pv-fold">{{ showScript ? '收起 ▲' : '展开 ▼' }}</span>
            </div>
            <div v-show="showScript">
              <div class="pv-field" v-for="s in scriptParts" :key="s.k">
                <b>{{ s.k }}</b>{{ s.v }}
              </div>
            </div>
          </section>

          <!-- 完整生成参数 -->
          <section class="pv-block" v-if="previewSummary.width">
            <div class="pv-bt">生成参数</div>
            <div class="pv-grid">
              <div class="pv-gc" v-if="previewSummary.scheduler"><span>调度器</span>{{ previewSummary.scheduler }}</div>
              <div class="pv-gc" v-if="previewSummary.count"><span>张数</span>{{ previewSummary.count }}</div>
              <div class="pv-gc" v-if="previewSummary.style"><span>风格</span>{{ previewSummary.style }}</div>
              <div class="pv-gc" v-if="previewSummary.enhance !== undefined || previewSummary.orchestrator">
                <span>润色</span>{{ previewSummary.enhance === true ? '开' : (previewSummary.enhance === false ? '关' : '-') }}{{ previewSummary.orchestrator ? ' · ' + previewSummary.orchestrator : '' }}
              </div>
              <div class="pv-gc" v-if="previewSummary.template"><span>模板</span>{{ previewSummary.template }}</div>
              <div class="pv-gc" v-if="previewSummary.node_total"><span>节点</span>{{ previewSummary.node_done }}/{{ previewSummary.node_total }}</div>
              <div class="pv-gc"><span>耗时</span>{{ previewSummary.elapsed_ms ? formatMs(previewSummary.elapsed_ms) : '-' }}</div>
              <div class="pv-gc"><span>生成时间</span>{{ formatTs(previewSummary.created_at) }}</div>
              <div class="pv-gc" v-if="hasSource"><span>放大倍数</span>{{ scaleText }}</div>
              <div class="pv-gc" v-if="hasSource"><span>原图比例</span>{{ oldRatioText }}</div>
              <div class="pv-gc"><span>文件大小</span>{{ formatBytes(previewSummary.size_bytes) }}</div>
              <div class="pv-gc"><span>文件日期</span>{{ formatTs(previewSummary.mtime || previewSummary.created_at) }}</div>
              <div class="pv-gc full" v-if="previewSummary.task_id"><span>任务 ID</span>{{ previewSummary.task_id }}</div>
            </div>
          </section>
        </div>
      </aside>
    </div>
  </el-dialog>
</template>

<style scoped>
.t2i-preview-dlg :deep(.el-dialog) {
  max-width: 1180px;
  background: #14141c;
  border: 1px solid rgba(255, 255, 255, .09);
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 24px 80px rgba(0, 0, 0, .5);
}
.t2i-preview-dlg :deep(.el-dialog__header) {
  padding: 10px 16px;
  margin: 0;
  border-bottom: 1px solid rgba(255, 255, 255, .07);
  background: rgba(255, 255, 255, .02);
}
.t2i-preview-dlg :deep(.el-dialog__title) {
  font-size: 13px;
  font-weight: 700;
  color: var(--txt);
}
.t2i-preview-dlg :deep(.el-dialog__body) { padding: 0; }
.t2i-preview-dlg :deep(.el-dialog__close) { color: var(--sub); }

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
/* ImageStage 直接作为舞台，撑满 .pv-stage 的剩余空间 */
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

/* 左侧「全部图片」胶片条：列出已加载历史所有图片，点击跨任务切换 */
.pv-rail {
  width: 96px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  border-right: 1px solid rgba(255, 255, 255, .08);
  background: rgba(0, 0, 0, .18);
}
.rail-title {
  padding: 10px 8px 6px;
  font-size: 10px;
  font-weight: 700;
  color: var(--sub);
  text-align: center;
  letter-spacing: .04em;
  border-bottom: 1px solid rgba(255, 255, 255, .05);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* 前后快捷跳转（跨全部图片）：两颗按钮 + 位置计数 */
.rail-nav {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 8px;
  border-bottom: 1px solid rgba(255, 255, 255, .05);
}
.rail-nav .rn {
  flex: 1;
  height: 24px;
  border-radius: 6px;
  border: 1px solid rgba(255, 255, 255, .12);
  background: rgba(255, 255, 255, .04);
  color: var(--sub);
  font-size: 12px;
  line-height: 1;
  cursor: pointer;
  transition: .15s;
}
.rail-nav .rn:hover:not(:disabled) { color: var(--txt); border-color: var(--pur); background: rgba(139, 126, 216, .14); }
.rail-nav .rn:disabled { opacity: .3; cursor: not-allowed; }
.rail-nav .rn-pos {
  font-size: 10px;
  color: var(--sub);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  padding: 0 2px;
}

.rail-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 7px;
  scrollbar-width: thin;
  scrollbar-color: rgba(255, 255, 255, .16) transparent;
}
.rail-list::-webkit-scrollbar { width: 6px; }
.rail-list::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, .16); border-radius: 6px; }
.rail-thumb {
  padding: 0;
  border: 2px solid transparent;
  border-radius: 8px;
  background: none;
  cursor: pointer;
  opacity: .55;
  transition: .15s;
  flex-shrink: 0;
  overflow: hidden;
}
.rail-thumb img {
  display: block;
  width: 100%;
  height: 64px;
  object-fit: cover;
  border-radius: 6px;
  -webkit-user-drag: none;
}
.rail-thumb:hover { opacity: 1; }
.rail-thumb.active {
  opacity: 1;
  border-color: var(--pur);
  box-shadow: 0 0 0 1px rgba(139, 126, 216, .35), 0 4px 14px rgba(0, 0, 0, .4);
}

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

.pv-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 12px 14px;
  border-bottom: 1px solid rgba(255, 255, 255, .06);
}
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

.pv-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 14px;
  scrollbar-width: thin;
  scrollbar-color: rgba(255, 255, 255, .16) transparent;
}
.pv-scroll::-webkit-scrollbar { width: 8px; }
.pv-scroll::-webkit-scrollbar-track { background: transparent; }
.pv-scroll::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, .16);
  border-radius: 8px;
  border: 2px solid transparent;
  background-clip: content-box;
}
.pv-scroll::-webkit-scrollbar-thumb:hover {
  background: rgba(255, 255, 255, .3);
  background-clip: content-box;
}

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
.pv-field { font-size: 12px; color: var(--sub); line-height: 1.6; margin-bottom: 8px; }
.pv-field b { display: block; color: var(--txt); font-size: 11px; margin-bottom: 2px; }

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
