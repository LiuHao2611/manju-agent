<template>
  <!-- 生图进度：折叠态内联于标题行（不挤占垂直空间），展开态为绝对定位浮层（均不改变页面布局） -->
  <div class="gen-progress" :class="{ open }" v-if="mode === 't2i' && (generating || task?.status === 'failed' || task?.status === 'cancelled')">
    <!-- 折叠态 v6（2026 真正 AI 范式，已彻底脱离 2008 音乐播放器）：
         · 3 个 Sparkle 四角星（gp-sparkles）= Apple Intelligence / ChatGPT / Claude / Notion AI 通用 AI 标志
         · Aurora 流光 pill 背景（紫/蓝/品红 12s 循环）= 2026 旗舰级光感
         · 微光状态文字（gp-status）= norainer 2026「Shimmer 是年度首要」
         · 节点数 chip 芯片（gp-chip）= 圆角浅紫框，替代裸文字
         · 极简 1px 边、40px 高度、彻底删掉底部进度条（2008 音乐播放器最经典元素）
         · ▾ 符号按钮
         折叠态只承载「AI 在跑 + 进度 + 节点数」三层抽象信息。 -->
    <button type="button" class="gp-collapsed" :class="{ open, err: isErr }" :aria-expanded="open" @click="open = !open">
      <!-- 3 个 sparkle 四角星（AI 标志）：错峰 scale+opacity 闪烁，仅生成中动画 -->
      <span class="gp-sparkles" :class="{ live: generating, err: isErr }">
        <svg viewBox="0 0 12 12" class="sp sp-1" aria-hidden="true"><path d="M6 0 L7.2 4.5 L12 6 L7.2 7.5 L6 12 L4.8 7.5 L0 6 L4.8 4.5 Z"/></svg>
        <svg viewBox="0 0 12 12" class="sp sp-2" aria-hidden="true"><path d="M6 0 L7.2 4.5 L12 6 L7.2 7.5 L6 12 L4.8 7.5 L0 6 L4.8 4.5 Z"/></svg>
        <svg viewBox="0 0 12 12" class="sp sp-3" aria-hidden="true"><path d="M6 0 L7.2 4.5 L12 6 L7.2 7.5 L6 12 L4.8 7.5 L0 6 L4.8 4.5 Z"/></svg>
      </span>
      <span class="gp-meta">
        <b class="gp-status">{{ statusLabel }}</b>
        <span class="gp-pct">{{ overallPercent }}%</span>
      </span>
      <span v-if="wfNodeTotal > 0" class="gp-chip" :title="`工作流节点 ${wfDoneCount}/${wfNodeTotal}`">
        <span class="gp-chip-dot" :class="{ live: generating }" />
        {{ wfDoneCount }}/{{ wfNodeTotal }}
      </span>
      <span class="gp-toggle" :class="{ open }" aria-label="展开/收起详情" />
    </button>

    <!-- 展开态：完整进度详情（绝对定位浮层，脱离文档流，不影响下方布局） -->
    <div class="gp-detail" v-if="open">
      <div class="lab">
        <span>{{ progressMsg || statusText }}</span>
        <span>{{ doneCount }}/{{ totalCount }} 张 · {{ overallPercent }}%</span>
      </div>
      <!-- 总体进度：aurora 流光条（与折叠态 pill 流光呼应，2026 范式；替换 el-progress 经典蓝条） -->
      <div class="gp-bar" :class="{ err: isErr }">
        <div class="gp-bar-track">
          <div class="gp-bar-fill" :style="{ width: clampPct + '%' }">
            <span class="gp-bar-shine" />
          </div>
        </div>
        <span class="gp-bar-pct">{{ overallPercent }}%</span>
      </div>
      <!-- 步骤级进度：当前步高亮 + 已完成打勾（附件 §4.2 步骤列表规范） -->
      <div v-if="stageNow && stageNow.stage" class="stage-steps">
        <div v-for="(key, i) in STAGE_ORDER" :key="key" class="stage-step"
          :class="{ done: i < stageIndex, active: i === stageIndex }">
          <span class="step-mark">{{ i < stageIndex ? '✓' : (i + 1) }}</span>
          <span class="step-label">{{ STAGE_LABELS[key] }}</span>
        </div>
      </div>
      <!-- 节点级进度：像地铁/公交线路图，实时区分 已完成/正在执行/未执行 -->
      <div v-if="wfStops.length" class="wf-line">
        <div class="wf-line-head">
          <span class="wf-line-title">工作流节点</span>
          <span class="wf-count">{{ wfDoneCount }}/{{ wfNodeTotal }}</span>
        </div>
        <div class="wf-track">
          <template v-for="(stop, i) in wfStops" :key="i">
            <div class="wf-stop" :class="stop.state">
              <span class="wf-dot">
                <span v-if="stop.state === 'done'" class="wf-check">✓</span>
              </span>
              <span class="wf-name" :title="stop.label">{{ stop.label }}</span>
            </div>
            <div v-if="i < wfStops.length - 1" class="wf-rail" :class="{ passed: stop.state === 'done' }"></div>
          </template>
        </div>
      </div>
      <!-- 实时阶段面板：节点 / 模型 / 显存 / 耗时 -->
      <div v-if="stageNow && stageNow.stage" class="stage-panel">
        <div class="stage-head">
          <span class="stage-dot" :class="{ live: generating && stageNow.stage === 'generating' }" />
          <span class="stage-name">{{ stageName }}</span>
          <span v-if="stageNow.stage === 'generating' && stagePercent !== null" class="stage-pct">{{ stagePercent }}%</span>
          <span v-if="stageElapsedText" class="stage-elapsed">已用 {{ stageElapsedText }}</span>
        </div>
        <div class="stage-grid">
          <div v-if="stageNode" class="stage-cell"><span class="k">当前节点</span><span class="v">{{ stageNode }}</span></div>
          <div v-if="stageModelText" class="stage-cell"><span class="k">模型</span><span class="v">{{ stageModelText }}</span></div>
          <div v-if="stageImageIndex" class="stage-cell"><span class="k">图像</span><span class="v">{{ stageImageIndex }}</span></div>
          <div v-if="stageVramText" class="stage-cell"><span class="k">显存</span><span class="v">{{ stageVramText }}</span></div>
          <div v-if="stageNow.stage === 'resource' && stageNow.message" class="stage-cell stage-full"><span class="k">资源独占</span><span class="v">{{ stageNow.message }}</span></div>
          <div v-if="stageNow.stage === 'prompt'" class="stage-cell stage-full"><span class="k">提示词</span><span class="v">{{ stageNow.polish ? '已启用词典润色' : '未启用润色（原文本直出）' }}</span></div>
          <div v-if="stageNow.stage === 'generating' && stageNow.sampler" class="stage-cell"><span class="k">采样器</span><span class="v">{{ stageNow.sampler }} / {{ stageNow.scheduler }}</span></div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useT2i } from '../composables/useT2i.js'
const t2i = useT2i()
const { STAGE_LABELS, STAGE_ORDER, generating, mode, progressMsg, statusText, task, doneCount, totalCount, overallPercent, stageNow, stageIndex, wfStops, wfDoneCount, wfNodeTotal, stageName, stagePercent, stageElapsedText, stageNode, stageModelText, stageImageIndex, stageVramText } = t2i
const open = ref(false)
const isErr = computed(() => task.value?.status === 'failed' || task.value?.status === 'cancelled')
const clampPct = computed(() => Math.max(0, Math.min(100, overallPercent.value || 0)))
const statusLabel = computed(() => {
  if (isErr.value) return task.value?.status === 'cancelled' ? '已取消' : '失败'
  return '生成中'
})
</script>
