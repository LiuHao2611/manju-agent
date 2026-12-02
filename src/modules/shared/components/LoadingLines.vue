<script setup>
/**
 * LoadingLines —— 极简「几条线」加载动画（文生图 / 图生图通用）。
 *
 * 为什么不用 el-skeleton / 转圈：本项目历史列表是「浏览/发现」场景，
 * 3~4 条带流光扫过的线条既能表达「正在加载」，又不会像骨架屏那样
 * 在列表模式下产生整块跳动的视觉噪音（用户诉求原文：「简单几个线条的加载动画」）。
 *
 * 无障碍：容器 role="status" + aria-live="polite"，读屏可感知加载中；
 * 尊重 prefers-reduced-motion（项目规范：动效必须可被系统降级）。
 */
import { computed } from 'vue'

const props = defineProps({
  /** 显示文案，传空字符串则只显示线条 */
  text: { type: String, default: '加载中…' },
  /** 线条数量 */
  lines: { type: Number, default: 3 },
  /** 紧凑模式（列表底部加载更多时用，高度更小） */
  compact: { type: Boolean, default: false },
})

// 宽度交替，避免机械感；与 lines 数量对齐
const WIDTHS = ['82%', '96%', '58%', '88%', '70%']
const widths = computed(() => {
  const n = Math.max(1, Math.min(props.lines, WIDTHS.length))
  return WIDTHS.slice(0, n)
})
</script>

<template>
  <div class="ll-wrap" :class="{ compact }" role="status" aria-live="polite">
    <span v-if="text" class="ll-text">{{ text }}</span>
    <span class="ll-lines" aria-hidden="true">
      <span v-for="(w, i) in widths" :key="i" class="ll-line" :style="{ width: w }"></span>
    </span>
  </div>
</template>

<style scoped>
.ll-wrap {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 18px 4px 8px;
  align-items: center;
}
.ll-wrap.compact { padding: 10px 4px 6px; gap: 7px; }

.ll-text {
  font-size: 12.5px;
  color: var(--sub);
  letter-spacing: 0.3px;
}

.ll-lines {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
  max-width: 420px;
  align-items: center;
}
.ll-wrap.compact .ll-lines { max-width: 220px; gap: 6px; }

.ll-line {
  height: 8px;
  border-radius: 999px;
  background: linear-gradient(
    90deg,
    rgba(255, 255, 255, 0.05) 0%,
    rgba(255, 255, 255, 0.16) 40%,
    rgba(139, 126, 216, 0.35) 50%,
    rgba(255, 255, 255, 0.16) 60%,
    rgba(255, 255, 255, 0.05) 100%
  );
  background-size: 220% 100%;
  animation: llSweep 1.4s ease-in-out infinite;
}
.ll-wrap.compact .ll-line { height: 6px; }
/* 错峰：让线条依次亮起，形成"流动"感 */
.ll-line:nth-child(2) { animation-delay: 0.12s; }
.ll-line:nth-child(3) { animation-delay: 0.24s; }
.ll-line:nth-child(4) { animation-delay: 0.36s; }
.ll-line:nth-child(5) { animation-delay: 0.48s; }

@keyframes llSweep {
  0% { background-position: 140% 0; }
  100% { background-position: -40% 0; }
}

/* 系统级降级：不做扫光，仅做轻微呼吸 */
@media (prefers-reduced-motion: reduce) {
  .ll-line { animation: llPulse 1.6s ease-in-out infinite; background: rgba(255, 255, 255, 0.10); }
  @keyframes llPulse { 0%, 100% { opacity: 0.45; } 50% { opacity: 0.9; } }
}
</style>
