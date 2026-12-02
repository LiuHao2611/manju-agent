<template>
  <teleport to="body">
    <transition name="cd-fade">
      <div v-if="state.visible" class="cd-mask" @mousedown.self="onMask" @keydown.esc="onEsc" tabindex="-1">
        <div class="cd-box" :class="{ 'is-alert': state.alertOnly }" role="dialog" aria-modal="true">
          <div class="cd-title">{{ state.title }}</div>
          <div class="cd-msg" v-html="state.message"></div>
          <!-- 输入模式（替代 window.prompt）：回车=确定，Esc=取消 -->
          <input
            v-if="state.inputMode"
            ref="inputEl"
            v-model="state.inputValue"
            class="cd-input"
            type="text"
            :placeholder="state.inputPlaceholder"
            @keydown.enter.prevent="ok"
            @keydown.esc.prevent="cancel"
          />
          <div class="cd-actions">
            <!-- 告警模式（alertError）隐藏取消：必须点确定才关闭；
                 成功提示（alertInfo）cancelText 为空字符串 → 同样不渲染取消按钮 -->
            <button v-if="!state.alertOnly && state.cancelText" class="btn ghost" @click="cancel">{{ state.cancelText }}</button>
            <button class="btn solid" :class="{ danger: state.danger }" @click="ok">{{ state.confirmText }}</button>
          </div>
        </div>
      </div>
    </transition>
  </teleport>
</template>

<script setup>
import { ref, watch, nextTick } from 'vue'
import { useConfirm } from '../composables/useConfirm'
const { state, ok, cancel, onMask, onEsc } = useConfirm()

const inputEl = ref(null)
// 输入模式打开时自动聚焦 + 全选，省去用户再点一次
watch(() => [state.visible, state.inputMode], async ([visible, inputMode]) => {
  if (!visible || !inputMode) return
  await nextTick()
  try { inputEl.value && inputEl.value.focus() && inputEl.value.select() } catch (e) {}
})
</script>

<style scoped>
.cd-mask {
  position: fixed; inset: 0;
  background: rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(2px);
  display: flex; align-items: center; justify-content: center;
  z-index: 10000;
}
.cd-box {
  background: var(--card-2, #1c1f29);
  border: 1px solid var(--line, rgba(255,255,255,0.1));
  border-radius: 12px;
  padding: 18px 20px 14px;
  max-width: 480px; min-width: 320px;
  box-shadow: 0 16px 40px rgba(0, 0, 0, 0.5);
}
.cd-title {
  font-weight: 700; font-size: 15px;
  margin-bottom: 10px;
  color: var(--txt, #e8eaf0);
}
.cd-msg {
  font-size: 13px; line-height: 1.6;
  color: var(--fg, #cbd1d9);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 60vh; overflow: auto;
  /* 报错文案需可选中复制（如 ComfyUI 400 的 node_errors） */
  user-select: text;
  -webkit-user-select: text;
}
/* 告警模式：加宽以便长报错（含 JSON/堆栈）少折行、便于阅读与复制 */
.cd-box.is-alert { max-width: 640px; }
.cd-box.is-alert .cd-title { color: #ff6b6b; }
/* 输入模式输入框（替代 window.prompt） */
.cd-input {
  width: 100%; margin-top: 10px;
  padding: 8px 10px;
  background: var(--bg, #12141c);
  border: 1px solid var(--line, rgba(255,255,255,0.15));
  border-radius: 8px;
  color: var(--txt, #e8eaf0);
  font-size: 13px; outline: none;
}
.cd-input:focus { border-color: var(--accent, #5b8cff); }
.cd-actions {
  display: flex; justify-content: flex-end;
  gap: 8px; margin-top: 16px;
}
.btn {
  padding: 6px 16px; border-radius: 8px;
  font-size: 13px; cursor: pointer;
  transition: opacity .15s;
}
.btn:hover { opacity: .85; }
.btn.ghost {
  background: transparent;
  border: 1px solid var(--line, rgba(255,255,255,0.15));
  color: var(--fg, #cbd1d9);
}
.btn.solid {
  background: var(--accent, #5b8cff);
  color: #fff; border: 0;
}
.btn.solid.danger { background: #ef4444; }

.cd-fade-enter-active, .cd-fade-leave-active { transition: opacity .15s ease; }
.cd-fade-enter-from, .cd-fade-leave-to { opacity: 0; }
</style>