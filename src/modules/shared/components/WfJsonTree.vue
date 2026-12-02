<template>
  <span v-if="!isObject(data)" :class="['jval', valueClass]">{{ formatValue(data) }}</span>
  <span v-else class="jblock">
    <span class="jtoggle" @click.stop="open = !open">
      <span class="jarrow">{{ open ? '▼' : '▶' }}</span>
    </span>
    <span class="jbracket">{{ isArray(data) ? '[' : '{' }}</span>
    <span v-if="!open" class="jellipsis">{{ isArray(data) ? items.length + ' items' : Object.keys(data).length + ' keys' }}</span>
    <span v-if="!open" class="jbracket">{{ isArray(data) ? ']' : '}' }}</span>
    <div v-show="open" class="jchildren">
      <div v-for="(item, idx) in items" :key="idx" class="jline">
        <span v-if="!isArray(data)" class="jkey">{{ item.key }}</span>
        <span v-if="!isArray(data)" class="jcolon">:</span>
        <WfJsonTree :data="item.value" :depth="depth + 1" />
        <span v-if="idx < items.length - 1" class="jcomma">,</span>
      </div>
    </div>
    <span v-if="open" class="jbracket jclose">{{ isArray(data) ? ']' : '}' }}</span>
  </span>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  data: { type: null, required: true },
  depth: { type: Number, default: 0 },
})

const open = ref(props.depth < 2)

const isArray = Array.isArray
function isObject(v) {
  return v !== null && typeof v === 'object'
}

const items = computed(() => {
  if (isArray(props.data)) {
    return props.data.map((value, i) => ({ key: String(i), value }))
  }
  return Object.entries(props.data).map(([key, value]) => ({ key, value }))
})

const valueClass = computed(() => {
  const t = typeof props.data
  if (t === 'string') return 'jstring'
  if (t === 'number') return 'jnumber'
  if (t === 'boolean') return 'jbool'
  return 'jnull'
})

function formatValue(v) {
  if (v === null) return 'null'
  if (typeof v === 'string') return JSON.stringify(v)
  return String(v)
}
</script>

<style scoped>
.jblock { display: inline; }
.jtoggle {
  display: inline-flex; align-items: center; justify-content: center;
  width: 14px; height: 14px; margin-right: 2px;
  cursor: pointer; color: var(--sub); font-size: 10px;
  border-radius: 3px; transition: .15s;
}
.jtoggle:hover { background: rgba(255,255,255,.08); color: var(--txt); }
.jarrow { transform: translateY(-1px); }
.jbracket { color: var(--sub); }
.jellipsis { color: var(--sub); font-size: 11px; margin: 0 4px; }
.jchildren {
  padding-left: 16px;
  border-left: 1px solid rgba(255,255,255,.06);
  margin: 2px 0 2px 6px;
}
.jline { line-height: 1.6; font-size: 12px; }
.jkey { color: #9fa8da; margin-right: 2px; }
.jcolon { color: var(--sub); margin-right: 4px; }
.jcomma { color: var(--sub); }
.jval { word-break: break-word; }
.jstring { color: #a5d6a7; }
.jnumber { color: #ffcc80; }
.jbool { color: #82b1ff; }
.jnull { color: var(--sub); }
</style>
