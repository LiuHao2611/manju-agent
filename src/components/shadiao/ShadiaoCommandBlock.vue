<script setup>
// 命令块（设计文档 §3.4）：label + 复制按钮（Clipboard API + 降级）
import { ref } from 'vue'
import { copyText } from '../../composables/useShadiaoData'

const props = defineProps({ commands: { type: Array, default: () => [] } })
const copiedIdx = ref(-1)

async function onCopy(i) {
  const ok = await copyText(props.commands[i].cmd)
  if (ok) {
    copiedIdx.value = i
    setTimeout(() => { copiedIdx.value = -1 }, 1500)
  }
}
</script>

<template>
  <div v-if="commands.length" class="sd-cmds">
    <div v-for="(c, i) in commands" :key="i" class="sd-cmd">
      <div class="sd-cmd-head">
        <span class="sd-cmd-label">{{ c.label }}</span>
        <button class="sd-copy" @click="onCopy(i)">{{ copiedIdx === i ? '✓ 已复制' : '复制' }}</button>
      </div>
      <pre class="sd-cmd-code">{{ c.cmd }}</pre>
    </div>
  </div>
</template>

<style scoped>
.sd-cmds { display: flex; flex-direction: column; gap: 8px; }
.sd-cmd { border: 1px solid var(--line); border-radius: 10px; overflow: hidden; background: var(--panel); }
.sd-cmd-head { display: flex; justify-content: space-between; align-items: center; padding: 5px 10px; background: rgba(138, 92, 255, .08); }
.sd-cmd-label { font-size: 11px; color: var(--sub); }
.sd-copy { border: none; background: rgba(138, 92, 255, .18); color: var(--pur); font-size: 11px; border-radius: 6px; padding: 2px 9px; cursor: pointer; }
.sd-copy:hover { background: var(--pur); color: #fff; }
.sd-cmd-code { margin: 0; padding: 8px 10px; font-family: Consolas, 'Courier New', monospace; font-size: 12px; line-height: 1.55; white-space: pre-wrap; word-break: break-all; color: var(--green); max-height: 180px; overflow: auto; }
</style>
