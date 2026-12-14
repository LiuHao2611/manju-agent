<template>
  <section class="rg">
    <div class="rg__head">
      <div class="rg__crumb u2-tiny u2-dim">人物关系图谱 · 点击节点看相关场次</div>
      <div class="u2-grow" />
      <span class="u2-mono u2-tiny u2-dim">{{ visible.length }} 条关系</span>
    </div>

    <!-- 关系类型筛选（文档 §4.2） -->
    <div class="rg__filters">
      <button
        class="rg__chip"
        :class="{ 'is-off': !enabled[t.value] }"
        v-for="t in TYPES"
        :key="t.value"
        :title="t.label"
        @click="toggle(t.value)"
      >
        <i :style="{ background: t.color }" />{{ t.label }}
      </button>
    </div>

    <svg class="rg__svg" :viewBox="`0 0 ${W} ${H}`" preserveAspectRatio="xMidYMid meet">
      <!-- 边 -->
      <g v-for="(r, i) in visible" :key="r.relation_id || i">
        <line
          :x1="pos(r.from_char)?.x" :y1="pos(r.from_char)?.y"
          :x2="pos(r.to_char)?.x" :y2="pos(r.to_char)?.y"
          :stroke="colorOf(r.rel_type)"
          :stroke-width="r.visibility === 'secret' ? 1 : 1.6"
          :stroke-dasharray="r.visibility === 'secret' ? '3 2' : ''"
          class="rg__edge"
        />
        <text
          :x="(pos(r.from_char)?.x + pos(r.to_char)?.x) / 2"
          :y="(pos(r.from_char)?.y + pos(r.to_char)?.y) / 2 - 3"
          class="rg__edge-label"
          text-anchor="middle"
        >{{ labelOf(r.rel_type) }}</text>
      </g>

      <!-- 节点 -->
      <g
        v-for="(c, i) in nodes"
        :key="c.character_id"
        class="rg__node"
        :class="{ 'is-on': c.character_id === selectedId }"
        @click="$emit('select-node', c.character_id)"
      >
        <circle :cx="c.x" :cy="c.y" :r="c.character_id === selectedId ? 17 : 14" />
        <text :x="c.x" :y="c.y + 3" text-anchor="middle">{{ (c.name || '?').slice(0, 2) }}</text>
        <text :x="c.x" :y="c.y + 28" class="rg__node-name" text-anchor="middle">{{ c.name }}</text>
      </g>
    </svg>

    <!-- 点击节点列出相关场次（A3 要求） -->
    <div class="rg__scenes">
      <div class="rg__scenes-h">
        <span>{{ selectedName ? selectedName + ' 的相关场次' : '点一个人物看相关场次' }}</span>
        <span class="u2-mono u2-tiny u2-dim">{{ scenes.length }}</span>
      </div>
      <div v-for="s in scenes" :key="s.scene_id" class="rg__scene">
        <span class="u2-mono u2-tiny u2-dim">{{ s.episode_index }}-{{ s.index }}</span>
        <span class="rg__scene-loc">{{ s.location || '未标地点' }}</span>
        <span class="u2-tiny u2-dim">{{ (s.beat || '').slice(0, 18) }}</span>
      </div>
      <p v-if="selectedId && !scenes.length" class="u2-tiny u2-dim">这个人物还没有出现在台词里。</p>
    </div>

    <!-- 新增关系（用户手动操作，不调模型） -->
    <div class="rg__form" v-if="characters.length >= 2">
      <div class="rg__form-row">
        <select class="u2-select" v-model="fromId"><option value="">人物甲</option><option v-for="c in characters" :key="c.character_id" :value="c.character_id">{{ c.name }}</option></select>
        <select class="u2-select" v-model="relType"><option v-for="t in TYPES" :key="t.value" :value="t.value">{{ t.label }}</option></select>
        <select class="u2-select" v-model="toId"><option value="">人物乙</option><option v-for="c in characters" :key="c.character_id" :value="c.character_id">{{ c.name }}</option></select>
      </div>
      <button class="u2-btn u2-btn--sm" style="width: 100%; margin-top: 6px" :disabled="!fromId || !toId || fromId === toId" @click="add">＋ 加一条关系</button>
    </div>
  </section>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'

const props = defineProps({
  characters: { type: Array, default: () => [] },
  relations: { type: Array, default: () => [] },
  scenes: { type: Array, default: () => [] },
  selectedId: { type: String, default: '' },
})
const emit = defineEmits(['select-node', 'add-relation'])

const W = 300
const H = 200
const TYPES = [
  { value: 'kin', label: '亲属', color: '#7fa8c9' },
  { value: 'mentor', label: '师徒', color: '#b08cd6' },
  { value: 'enemy', label: '敌对', color: '#c96a5c' },
  { value: 'love', label: '爱慕', color: '#d18aa8' },
  { value: 'interest', label: '利益', color: '#c9a85f' },
  { value: 'secret', label: '隐瞒', color: '#8a8fa0' },
]
const enabled = reactive(Object.fromEntries(TYPES.map((t) => [t.value, true])))
function toggle(t) { enabled[t] = !enabled[t] }

const visible = computed(() => props.relations.filter((r) => enabled[r.rel_type]))
const labelOf = (t) => TYPES.find((x) => x.value === t)?.label || t
const colorOf = (t) => TYPES.find((x) => x.value === t)?.color || 'var(--u2-ink-3)'

// 一期静态布局：按角色数圆周分布（开发文档「一期静态力导向 SVG」）
const nodes = computed(() => {
  const list = props.characters
  const n = list.length
  if (!n) return []
  const cx = W / 2, cy = H / 2 - 16
  // 两个角色时水平分布并拉开，避免上下节点挤成一团、关系标签叠在中间
  const rx = n === 2 ? W / 2 - 58 : Math.min(W / 2 - 46, 30 + n * 12)
  const ry = n === 2 ? 0 : Math.min(H / 2 - 40, 20 + n * 8)
  return list.map((c, i) => {
    const a = n === 2 ? (i === 0 ? Math.PI : 0) : (i / n) * Math.PI * 2 - Math.PI / 2
    return { ...c, x: cx + rx * Math.cos(a), y: cy + ry * Math.sin(a) }
  })
})
const pos = (id) => nodes.value.find((n) => n.character_id === id)
const selectedName = computed(() => props.characters.find((c) => c.character_id === props.selectedId)?.name || '')
const scenes = computed(() => props.scenes || [])

const fromId = ref('')
const toId = ref('')
const relType = ref('enemy')
function add() {
  emit('add-relation', { from_char: fromId.value, to_char: toId.value, rel_type: relType.value })
  toId.value = ''
}
</script>

<style scoped>
.rg { display: flex; flex-direction: column; min-height: 0; height: 100%; overflow: hidden; }
.rg__head { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-bottom: 1px solid var(--u2-line); }
.rg__filters { display: flex; flex-wrap: wrap; gap: 4px; padding: 8px 14px 0; }
.rg__chip {
  display: inline-flex; align-items: center; gap: 4px;
  border: 1px solid var(--u2-line); border-radius: 2px; background: var(--u2-void);
  color: var(--u2-ink-3); font-family: var(--u2-f-ui); font-size: 10px; padding: 3px 6px; cursor: pointer;
}
.rg__chip i { width: 6px; height: 6px; border-radius: 50%; }
.rg__chip.is-off { opacity: 0.35; }
.rg__svg { display: block; width: 100%; height: 210px; }
.rg__edge { opacity: 0.75; }
.rg__edge-label { fill: var(--u2-ink-3); font-size: 8px; font-family: var(--u2-f-ui); }
.rg__node { cursor: pointer; }
.rg__node circle { fill: var(--u2-raise); stroke: var(--u2-primary); stroke-width: 1.2; }
.rg__node.is-on circle { fill: var(--u2-primary-soft); stroke-width: 2; }
.rg__node text { fill: var(--u2-ink); font-size: 10px; font-family: var(--u2-f-ui); pointer-events: none; }
.rg__node .rg__node-name { fill: var(--u2-ink-2); font-size: 9px; }
.rg__scenes { flex: 1; overflow-y: auto; padding: 8px 14px; border-top: 1px solid var(--u2-line); }
.rg__scenes-h { display: flex; justify-content: space-between; font-size: 11px; color: var(--u2-ink-2); margin-bottom: 6px; }
.rg__scene { display: flex; align-items: center; gap: 7px; padding: 4px 0; border-bottom: 1px dashed var(--u2-line); font-size: 11px; }
.rg__scene-loc { color: var(--u2-ink); flex: 1; }
.rg__form { padding: 10px 14px; border-top: 1px solid var(--u2-line); max-width: 420px; }
.rg__form-row { display: flex; gap: 5px; }
.rg__form-row .u2-select { flex: 1; min-width: 0; font-size: 10px; }
</style>
