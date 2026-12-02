<script setup>
/**
 * HistoryListRow —— 历史/回收站「列表模式」一行（文生图 / 图生图共用，单一实现）。
 *
 * 设计目标（用户诉求：既然是列表就尽可能展示多一点图片信息）：
 *   左：缩略图（含张数 / 模式角标）→ 右：完整提示词（最多 3 行，不再 JS 截断 14 字）
 *   + 负向提示词（有则一行 muted）+ 参数 chips（步数/CFG/采样器/调度/种子/风格/强度…）
 *   + 元信息 chips（尺寸+比例 / 模型 / 张数 / 大小 / 耗时 / 平台 / 任务号）
 *   最右：常显操作按钮（不再依赖 hover 浮层，列表模式本来就"宽"，不需要省这点空间）
 *
 * 元数据抽取全部委托给 historyMeta()（纯函数，node 可测），本组件只负责排版与事件。
 */
import { computed } from 'vue'
import { historyMeta } from '../composables/historyMeta.js'

const props = defineProps({
  item: { type: Object, required: true },
  /** 't2i' | 'i2i'：决定参数 chips 取法 */
  scene: { type: String, default: 't2i' },
  /** 图生图模式中文名（如「高清放大」），有则显示角标 */
  modeLabel: { type: String, default: '' },
  /** 平台名（本地 ComfyUI / 在线平台） */
  platform: { type: String, default: '' },
  /** 状态中文（排队中/生成中/重试中…），空则显示原始 status */
  statusText: { type: String, default: '' },
  /** 任务进行中（呼吸高亮） */
  active: { type: Boolean, default: false },
  batchMode: { type: Boolean, default: false },
  selected: { type: Boolean, default: false },
  /** [{ key, label, tone?: 'danger' }] */
  actions: { type: Array, default: () => [] },
  /** 额外元信息 chips（如回收站的「删除于 2026-09-13 22:06」），[{ k, v }] */
  extraChips: { type: Array, default: () => [] },
})

const emit = defineEmits(['open', 'select', 'action'])

const meta = computed(() => historyMeta(props.item, props.scene))

// 元信息 chips：尺寸/模型/张数/大小/耗时/类型 + 平台 + 任务号
const metaChips = computed(() => {
  const out = [...meta.value.meta]
  if (props.platform) out.unshift({ k: '平台', v: props.platform })
  if (meta.value.taskShort) out.push({ k: '任务', v: meta.value.taskShort })
  return out.concat(props.extraChips)
})
</script>

<template>
  <div class="lrow" :class="{ active, sel: selected }" @click="emit('open')">
    <div v-if="batchMode" class="lrow-check" :class="{ on: selected }" @click.stop="emit('select')"></div>

    <div class="lrow-thumb">
      <img v-if="meta.url" :src="meta.url" alt="历史图" loading="lazy" draggable="false" />
      <div v-else class="lrow-ph">{{ statusText || '无预览图' }}</div>
      <span v-if="meta.count > 1" class="lrow-badge">{{ meta.count }} 张</span>
      <span v-if="modeLabel" class="lrow-mode">{{ modeLabel }}</span>
    </div>

    <div class="lrow-info">
      <div class="lrow-head">
        <span class="lrow-st" :class="'st-' + meta.status">{{ statusText || meta.status || '未知' }}</span>
        <span class="lrow-time">{{ meta.time }}</span>
      </div>
      <div class="lrow-prompt" :title="meta.prompt">{{ meta.prompt || '（无提示词）' }}</div>
      <div v-if="meta.negative" class="lrow-neg" :title="meta.negative">负面：{{ meta.negative }}</div>
      <div class="lrow-chips">
        <span v-for="(c, i) in meta.params" :key="'p' + i" class="lc"><i>{{ c.k }}</i>{{ c.v }}</span>
        <span v-for="(c, i) in metaChips" :key="'m' + i" class="lc dim"><i>{{ c.k }}</i>{{ c.v }}</span>
      </div>
    </div>

    <div v-if="!batchMode && actions.length" class="lrow-acts" @click.stop>
      <button
        v-for="a in actions"
        :key="a.key"
        class="lrow-btn"
        :class="{ danger: a.tone === 'danger' }"
        @click.stop="emit('action', a.key)"
      >{{ a.label }}</button>
    </div>
  </div>
</template>

<style scoped>
.lrow {
  display: flex;
  align-items: stretch;
  gap: 14px;
  padding: 12px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.03);
  cursor: pointer;
  transition: border-color 0.18s ease, transform 0.18s ease, box-shadow 0.18s ease;
}
.lrow:hover {
  border-color: rgba(139, 126, 216, 0.32);
  transform: translateY(-1px);
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.20);
}
.lrow.active { border-color: var(--blue); box-shadow: 0 0 0 2px color-mix(in srgb, var(--blue) 15%, transparent); }
.lrow.sel { border-color: rgba(139, 126, 216, 0.55); background: rgba(139, 126, 216, 0.08); }

/* 批量选择框 */
.lrow-check {
  width: 18px; height: 18px; flex: none; align-self: center;
  border-radius: 5px; border: 1.5px solid rgba(255, 255, 255, 0.30);
  background: rgba(0, 0, 0, 0.25); position: relative;
}
.lrow-check.on { background: #8B7ED8; border-color: #8B7ED8; }
.lrow-check.on::after {
  content: ''; position: absolute; left: 5px; top: 1.5px; width: 5px; height: 9px;
  border: solid #fff; border-width: 0 2px 2px 0; transform: rotate(45deg);
}

/* 缩略图 */
.lrow-thumb {
  position: relative; flex: none;
  width: 168px; height: 118px;
  border-radius: 10px; overflow: hidden;
  background: var(--card-2, rgba(255, 255, 255, 0.04));
}
.lrow-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; -webkit-user-drag: none; }
.lrow-ph { display: flex; align-items: center; justify-content: center; height: 100%; font-size: 12px; color: var(--sub); }
.lrow-badge, .lrow-mode {
  position: absolute; z-index: 2; font-size: 11px; font-weight: 600; color: #fff;
  padding: 2px 8px; border-radius: 999px;
  background: rgba(20, 20, 30, 0.62);
  backdrop-filter: blur(4px); -webkit-backdrop-filter: blur(4px);
  border: 1px solid rgba(255, 255, 255, 0.14);
  pointer-events: none;
}
.lrow-badge { top: 6px; right: 6px; }
.lrow-mode { top: 6px; left: 6px; }

/* 信息区 */
.lrow-info { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 6px; justify-content: center; }
.lrow-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.lrow-st {
  font-size: 11px; font-weight: 600; padding: 1px 8px; border-radius: 999px;
  background: rgba(255, 255, 255, 0.08); color: var(--sub);
}
.lrow-st.st-succeeded { background: rgba(80, 200, 140, 0.16); color: #52c68c; }
.lrow-st.st-failed { background: rgba(240, 90, 90, 0.16); color: #f06a6a; }
.lrow-st.st-running, .lrow-st.st-processing, .lrow-st.st-queued, .lrow-st.st-retrying {
  background: color-mix(in srgb, var(--blue) 20%, transparent); color: var(--blue);
  animation: lrowBlink 1.4s infinite;
}
@keyframes lrowBlink { 0%, 100% { opacity: 1; } 50% { opacity: 0.45; } }
.lrow-time { font-size: 11.5px; color: var(--sub); font-variant-numeric: tabular-nums; }

.lrow-prompt {
  font-size: 13px; font-weight: 600; color: var(--txt); line-height: 1.5;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
  word-break: break-word;
}
.lrow-neg {
  font-size: 11.5px; color: var(--sub); line-height: 1.45;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; opacity: 0.85;
}

/* chips：参数（亮） + 元信息（暗） */
.lrow-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.lc {
  font-size: 11px; line-height: 1.6; padding: 1px 8px; border-radius: 6px;
  background: rgba(139, 126, 216, 0.14); color: var(--txt);
  white-space: nowrap; font-variant-numeric: tabular-nums;
}
.lc i { font-style: normal; color: var(--sub); margin-right: 4px; }
.lc.dim { background: rgba(255, 255, 255, 0.05); color: var(--sub); }

/* 操作区：列表模式常显 */
.lrow-acts { flex: none; display: flex; flex-direction: column; justify-content: center; gap: 6px; }
.lrow-btn {
  min-width: 84px; padding: 5px 12px; font-size: 12px; font-weight: 600;
  border-radius: 8px; cursor: pointer;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(255, 255, 255, 0.05); color: var(--txt);
  transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
  white-space: nowrap;
}
.lrow-btn:hover { background: rgba(139, 126, 216, 0.18); border-color: rgba(139, 126, 216, 0.4); }
.lrow-btn.danger:hover { background: rgba(240, 90, 90, 0.16); border-color: rgba(240, 90, 90, 0.45); color: #f08a8a; }

/* 窄屏：缩略图变小、操作按钮移到右侧竖排收窄 */
@media (max-width: 900px) {
  .lrow-thumb { width: 120px; height: 92px; }
  .lrow-btn { min-width: 68px; padding: 5px 8px; font-size: 11.5px; }
}
</style>
