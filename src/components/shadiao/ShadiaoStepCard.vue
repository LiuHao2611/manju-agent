<script setup>
// 向导步骤卡（设计文档 §3.4）：目标/工具/操作/命令/完成勾选
import ShadiaoCommandBlock from './ShadiaoCommandBlock.vue'

const props = defineProps({ step: { type: Object, required: true } })
const emit = defineEmits(['toggle'])
</script>

<template>
  <div class="sd-step" :class="{ done: step.done }">
    <div class="sd-step-head">
      <span class="sd-step-no">{{ step.step }}</span>
      <span class="sd-step-ic">{{ step.icon }}</span>
      <div class="sd-step-t">
        <b>{{ step.title }}</b>
        <p>{{ step.goal }}</p>
      </div>
      <button class="sd-step-done" :class="{ on: step.done }" @click="emit('toggle', step.step)" :title="step.done ? '标记为未完成' : '标记为已完成'">
        {{ step.done ? '✓ 已完成' : '○ 未完成' }}
      </button>
    </div>
    <div class="sd-step-body">
      <div class="sd-step-col">
        <h5>🛠 工具</h5>
        <ul><li v-for="t in step.tools" :key="t">{{ t }}</li></ul>
      </div>
      <div class="sd-step-col">
        <h5>📋 操作</h5>
        <ul><li v-for="a in step.actions" :key="a">{{ a }}</li></ul>
      </div>
      <div v-if="step.commands && step.commands.length" class="sd-step-col wide">
        <h5>⌨️ 命令模板（复制后替换 {占位}）</h5>
        <ShadiaoCommandBlock :commands="step.commands" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.sd-step { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px; }
.sd-step.done { border-color: rgba(61, 220, 132, .5); background: rgba(61, 220, 132, .05); }
.sd-step-head { display: flex; align-items: flex-start; gap: 10px; }
.sd-step-no { width: 26px; height: 26px; border-radius: 50%; background: var(--grad); color: #fff; display: flex; align-items: center; justify-content: center; font-size: 13px; font-weight: 700; flex-shrink: 0; }
.sd-step-ic { font-size: 20px; }
.sd-step-t { flex: 1; min-width: 0; }
.sd-step-t b { font-size: 15px; }
.sd-step-t p { margin: 3px 0 0; font-size: 12px; color: var(--sub); }
.sd-step-done { border: 1px solid var(--line); background: transparent; color: var(--sub); font-size: 11px; border-radius: 8px; padding: 3px 10px; cursor: pointer; flex-shrink: 0; }
.sd-step-done.on { border-color: var(--green); color: var(--green); background: rgba(61, 220, 132, .1); }
.sd-step-body { display: flex; gap: 18px; margin-top: 12px; flex-wrap: wrap; }
.sd-step-col { min-width: 180px; flex: 1; }
.sd-step-col.wide { flex: 2; min-width: 260px; }
.sd-step-col h5 { margin: 0 0 6px; font-size: 12px; color: var(--pur); }
.sd-step-col ul { margin: 0; padding-left: 18px; font-size: 12px; color: var(--txt); }
.sd-step-col li { margin: 3px 0; }
</style>
