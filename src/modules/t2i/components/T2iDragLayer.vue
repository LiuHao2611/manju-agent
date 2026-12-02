<script setup>
import { computed } from 'vue'
import { useDragToI2i } from '../composables/useDragToI2i.js'

// 拖拽图层：从文生图页头下方拉出的「图生图子页签」投放抽屉 + 跟手幽灵图。
// 只依赖拖拽状态机，不触碰图生图业务状态（避免跨模块生命周期副作用）。
const {
  modes, settling, droppedKey, item, hoverKey,
  gx, gy, tilt, dockTop, showDock, reduced, registerTarget,
  pickingImages, selectedImageUrls, toggleImage, confirmPick, cancelPick,
} = useDragToI2i()

const targetLabel = computed(() => {
  const m = modes.find((x) => x.key === droppedKey.value)
  return m ? `「${m.label}」` : ''
})

const hovered = computed(() => modes.find((m) => m.key === hoverKey.value) || null)

// 幽灵图变换：拖拽中跟手无过渡；收尾时按「落入 / 回弹」切换不同曲线。
//  · 落入目标：缩小消失，用 Apple 惯用的 ease-out（.32,.72,0,1），不回弹
//  · 取消回弹：带 overshoot 的弹簧（.34,1.56,.64,1），回到原缩略图位置
const ghostStyle = computed(() => {
  const st = settling.value
    ? (droppedKey.value ? { sc: 0.62, op: 0 } : { sc: 1, op: 0 })
    : { sc: 1.06, op: 1 }
  let trans = 'none'
  if (settling.value && !reduced) {
    trans = droppedKey.value
      ? 'transform 260ms cubic-bezier(.32,.72,0,1), opacity 240ms ease-out'
      : 'transform 420ms cubic-bezier(.34,1.56,.64,1), opacity 360ms ease-out'
  }
  return {
    transform: `translate3d(${gx.value}px, ${gy.value}px, 0) translate(-50%, -50%) rotate(${tilt.value}deg) scale(${st.sc})`,
    opacity: String(st.op),
    transition: trans,
  }
})
</script>

<template>
  <Teleport to="body">
    <!-- 跟手幽灵图：脱离网格的缩略图副本 -->
    <div v-if="item" class="t2i-drag-ghost" :style="ghostStyle">
      <img :src="item.url" alt="" draggable="false" />
    </div>

    <!-- 投放抽屉：从页头下方 morphing 展开 -->
    <Transition name="dock">
      <div v-if="showDock" class="t2i-drop-dock" :style="{ top: dockTop + 'px' }">
        <div class="dock-head">
          <span class="dh-main">{{ hovered ? `投放到「${hovered.label}」` : '拖到图生图功能' }}</span>
          <span class="dh-tip">{{ hovered ? hovered.tip : '松手即跳转并自动填入源图，按 Esc 取消' }}</span>
        </div>
        <div class="dock-grid">
          <div
            v-for="(m, i) in modes"
            :key="m.key"
            class="drop-cell"
            :class="{ hot: hoverKey === m.key }"
            :style="{ animationDelay: (i * 18) + 'ms' }"
            :ref="(el) => registerTarget(m.key, el)"
          >
            <div class="ic">{{ m.icon }}</div>
            <div class="lb">{{ m.label }}</div>
          </div>
        </div>
      </div>
    </Transition>

    <!-- 多图任务：命中目标后弹出选择器，让用户挑选要投放的图片（允许多选） -->
    <Transition name="picker">
      <div v-if="pickingImages" class="t2i-pick-mask" @click="cancelPick">
        <div class="t2i-pick-box" @click.stop>
          <div class="tp-head">
            <div class="tp-title">选择要投放的图片</div>
            <div class="tp-sub">已选择 {{ selectedImageUrls.length }} 张 · 将投放到 {{ targetLabel }}</div>
          </div>
          <div class="tp-grid">
            <div
              v-for="img in (item && item.images) || []"
              :key="img.url"
              class="tp-cell"
              :class="{ sel: selectedImageUrls.includes(img.url) }"
              @click="toggleImage(img.url)"
            >
              <img :src="img.url" alt="" draggable="false" />
              <div v-if="selectedImageUrls.includes(img.url)" class="tp-check">✓</div>
            </div>
          </div>
          <div class="tp-actions">
            <button class="btn ghost" @click="cancelPick">取消</button>
            <button class="btn primary" :disabled="!selectedImageUrls.length" @click="confirmPick">确认投放</button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
/* ---------------- 跟手幽灵图 ---------------- */
.t2i-drag-ghost {
  position: fixed;
  left: 0;
  top: 0;
  z-index: 3100;
  width: 128px;
  height: 128px;
  border-radius: 18px;
  overflow: hidden;
  pointer-events: none;
  will-change: transform, opacity;
  box-shadow:
    0 18px 44px rgba(0, 0, 0, 0.55),
    0 4px 12px rgba(0, 0, 0, 0.4),
    0 0 0 1px rgba(255, 255, 255, 0.16),
    inset 0 1px 0 rgba(255, 255, 255, 0.25);
}
.t2i-drag-ghost img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  -webkit-user-drag: none;
  user-select: none;
}

/* ---------------- 投放抽屉（Liquid Glass） ----------------
   参考 iOS Liquid Glass 暗色态 + 本项目既有「黑水晶」页签语言：
   半透明玻璃底 + 顶部镜面高光 + 底部折射暗线 + 冷色外发光。
   注意：玻璃只用于这层「导航/控件」，不覆盖内容主体。 */
.t2i-drop-dock {
  position: fixed;
  left: 50%;
  z-index: 3050;
  transform: translateX(-50%);
  padding: 12px 14px 14px;
  border-radius: 24px;
  background: linear-gradient(180deg, rgba(32, 34, 44, 0.78) 0%, rgba(14, 15, 20, 0.82) 100%);
  -webkit-backdrop-filter: blur(30px) saturate(180%);
  backdrop-filter: blur(30px) saturate(180%);
  border: 1px solid rgba(255, 255, 255, 0.14);
  box-shadow:
    0 26px 64px rgba(0, 0, 0, 0.6),
    inset 0 1px 0 rgba(255, 255, 255, 0.18),
    inset 0 -1px 0 rgba(0, 0, 0, 0.55),
    0 0 30px rgba(120, 140, 220, 0.1);
  pointer-events: none;
  text-align: center;
}
/* 顶部镜面高光（specular highlight） */
.t2i-drop-dock::before {
  content: '';
  position: absolute;
  top: 1px;
  left: 18px;
  right: 18px;
  height: 1px;
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.5), transparent);
  pointer-events: none;
}

/* 抽屉进出场 */
.dock-enter-active { transition: opacity 0.26s ease, transform 0.42s cubic-bezier(0.32, 0.72, 0, 1); }
.dock-leave-active { transition: opacity 0.2s ease, transform 0.26s cubic-bezier(0.32, 0.72, 0, 1); }
.dock-enter-from,
.dock-leave-to { opacity: 0; transform: translateX(-50%) translateY(-20px) scale(0.95); }
.dock-enter-to,
.dock-leave-from { opacity: 1; transform: translateX(-50%) translateY(0) scale(1); }

.dock-head { padding: 2px 4px 10px; }
.dh-main { display: block; font-size: 13px; font-weight: 700; color: var(--txt); }
.dh-tip {
  display: block;
  margin-top: 3px;
  font-size: 11px;
  color: var(--sub);
  max-width: 460px;
}

/* ---------------- 投放格 ---------------- */
.dock-grid { display: grid; grid-template-columns: repeat(4, 104px); gap: 9px; }
.drop-cell {
  width: 104px;
  padding: 11px 6px 10px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.1);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.1);
  transition:
    transform 0.22s cubic-bezier(0.32, 0.72, 0, 1),
    background 0.22s ease,
    border-color 0.22s ease,
    box-shadow 0.22s ease;
  /* backwards（而非 both）：动画结束后不保留 fill，
     否则 keyframes 的 transform:none 会以动画优先级压过 .hot 的 scale，导致悬停放大失效 */
  animation: cellIn 0.42s cubic-bezier(0.32, 0.72, 0, 1) backwards;
}
@keyframes cellIn {
  from { opacity: 0; transform: translateY(-12px) scale(0.94); }
  to { opacity: 1; transform: none; }
}
.drop-cell .ic { font-size: 22px; line-height: 1; }
.drop-cell .lb { margin-top: 6px; font-size: 12px; font-weight: 600; color: var(--txt); }
.drop-cell.hot {
  transform: scale(1.07);
  background: rgba(255, 255, 255, 0.16);
  border-color: rgba(255, 255, 255, 0.42);
  box-shadow:
    0 12px 30px rgba(0, 0, 0, 0.5),
    inset 0 1px 0 rgba(255, 255, 255, 0.34),
    0 0 0 1px rgba(255, 255, 255, 0.12);
}

/* ---------------- 浅色主题（白瓷对应） ---------------- */
html.light .t2i-drop-dock {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.82) 0%, rgba(240, 242, 246, 0.86) 100%);
  border-color: rgba(0, 0, 0, 0.08);
  box-shadow:
    0 22px 54px rgba(20, 25, 40, 0.18),
    inset 0 1px 0 rgba(255, 255, 255, 0.9),
    inset 0 -1px 0 rgba(0, 0, 0, 0.04);
}
html.light .t2i-drop-dock::before {
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.9), transparent);
}
html.light .drop-cell {
  background: rgba(0, 0, 0, 0.03);
  border-color: rgba(0, 0, 0, 0.07);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.8);
}
html.light .drop-cell.hot {
  background: rgba(0, 0, 0, 0.07);
  border-color: rgba(0, 0, 0, 0.18);
  box-shadow:
    0 10px 24px rgba(20, 25, 40, 0.14),
    inset 0 1px 0 rgba(255, 255, 255, 0.9);
}

/* ---------------- 多图选择弹窗 ---------------- */
.t2i-pick-mask {
  position: fixed;
  inset: 0;
  z-index: 3200;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.55);
  -webkit-backdrop-filter: blur(6px);
  backdrop-filter: blur(6px);
}
.t2i-pick-box {
  width: min(92vw, 760px);
  max-height: min(86vh, 640px);
  display: flex;
  flex-direction: column;
  padding: 18px 20px 20px;
  border-radius: 22px;
  background: linear-gradient(180deg, rgba(32, 34, 44, 0.92) 0%, rgba(18, 19, 26, 0.95) 100%);
  border: 1px solid rgba(255, 255, 255, 0.12);
  box-shadow:
    0 34px 80px rgba(0, 0, 0, 0.65),
    inset 0 1px 0 rgba(255, 255, 255, 0.14);
}
.tp-head { margin-bottom: 14px; }
.tp-title { font-size: 15px; font-weight: 700; color: var(--txt); }
.tp-sub {
  margin-top: 4px;
  font-size: 12px;
  color: var(--sub);
}
.tp-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
  gap: 12px;
  overflow-y: auto;
  padding: 4px 2px 14px;
}
.tp-cell {
  position: relative;
  aspect-ratio: 1;
  border-radius: 14px;
  overflow: hidden;
  cursor: pointer;
  border: 2px solid transparent;
  background: rgba(255, 255, 255, 0.04);
  transition: transform 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}
.tp-cell:hover { transform: translateY(-2px); }
.tp-cell.sel {
  border-color: rgba(124, 108, 255, 0.9);
  box-shadow: 0 0 0 4px rgba(124, 108, 255, 0.18);
}
.tp-cell img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  -webkit-user-drag: none;
  user-select: none;
}
.tp-check {
  position: absolute;
  top: 6px;
  right: 6px;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 700;
  color: #fff;
  background: linear-gradient(135deg, var(--pur), #b06bff);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
}
.tp-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.picker-enter-active,
.picker-leave-active { transition: opacity 0.22s ease, transform 0.28s cubic-bezier(0.32, 0.72, 0, 1); }
.picker-enter-from,
.picker-leave-to { opacity: 0; }
.picker-enter-from .t2i-pick-box,
.picker-leave-to .t2i-pick-box { transform: translateY(16px) scale(0.96); }

/* ---------------- 浅色主题对应 ---------------- */
html.light .t2i-pick-box {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.92) 0%, rgba(242, 244, 248, 0.95) 100%);
  border-color: rgba(0, 0, 0, 0.08);
  box-shadow:
    0 26px 64px rgba(20, 25, 40, 0.22),
    inset 0 1px 0 rgba(255, 255, 255, 0.9);
}
html.light .tp-cell { background: rgba(0, 0, 0, 0.03); }
html.light .tp-actions { border-top-color: rgba(0, 0, 0, 0.06); }

/* ---------------- 无障碍：减弱动态效果 ---------------- */
@media (prefers-reduced-motion: reduce) {
  .drop-cell { animation: none !important; }
  .t2i-drop-dock,
  .drop-cell,
  .picker-enter-active,
  .picker-leave-active,
  .t2i-pick-box { transition-duration: 0.01ms !important; }
}
</style>
