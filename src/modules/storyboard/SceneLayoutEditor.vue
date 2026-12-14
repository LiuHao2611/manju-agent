<template>
  <div class="sld">
    <div class="sld__head">
      <h5>场景布局</h5>
      <div class="u2-grow" />
      <span class="u2-tag" v-if="layout?.layout_id">{{ layout.spots.length }} 机位</span>
    </div>

    <div class="sld__body">
      <div v-if="loading" class="u2-tiny u2-dim">读布局中…</div>
      <template v-else>
        <SpaceCanvas
          :marks="layout?.marks || []"
          :spots="layout?.spots || []"
          :editable="true"
          :selected-id="sel?.id || ''"
          @select="sel = $event"
          @add-at="addAt"
          @move="onMove"
        />

        <!-- 选中项的编辑条 -->
        <div v-if="sel" class="sld__edit">
          <div class="u2-row" style="margin-bottom: 6px">
            <b class="u2-tiny">{{ selectedItem?.name }}</b>
            <div class="u2-grow" />
            <button class="u2-btn u2-btn--sm u2-btn--danger" @click="removeSel">删除</button>
          </div>
          <div class="sld__fields">
            <div class="u2-field">
              <label class="u2-field__label">名称</label>
              <input class="u2-input" :value="selectedItem?.name" @blur="patchSel('name', $event)" />
            </div>
            <div class="u2-field" v-if="sel.type === 'spots'">
              <label class="u2-field__label">朝向 (°)</label>
              <input class="u2-input u2-input--num" type="number"
                     :value="selectedItem?.angle" @blur="patchAngle" />
            </div>
            <div class="u2-field" v-if="sel.type === 'spots'">
              <label class="u2-field__label">建议景别</label>
              <select class="u2-select" :value="selectedItem?.shot_size" @change="patchSel('shot_size', $event)">
                <option value="">未定</option>
                <option v-for="s in SIZES" :key="s.value" :value="s.value">{{ s.label }}</option>
              </select>
            </div>
          </div>
          <div class="u2-tiny u2-dim" style="margin-top: 6px">
            x {{ selectedItem?.x?.toFixed(3) }} · y {{ selectedItem?.y?.toFixed(3) }}
            <template v-if="sel.type === 'marks' && selectedItem?.immutable"> · 固定元素</template>
          </div>
        </div>

        <!-- 添加条 -->
        <div class="sld__add">
          <div class="u2-row" style="margin-bottom: 6px">
            <span class="u2-tiny u2-dim">加标记</span>
            <div class="u2-grow" />
            <span class="u2-tiny u2-dim">也可直接点画布空白处</span>
          </div>
          <div class="sld__chips">
            <button v-for="k in MARK_KINDS" :key="k.value" class="u2-chip"
                    @click="newKind = k.value; pendingSpot = false">{{ k.label }}</button>
          </div>
          <div class="u2-row" style="margin-top: 8px">
            <input v-model="newName" class="u2-input" placeholder="名称，如 正门" />
            <button class="u2-btn u2-btn--sm" :disabled="!newName.trim()" @click="addMark">加</button>
          </div>
          <div class="u2-hr" />
          <div class="u2-row">
            <input v-model="newSpotName" class="u2-input" placeholder="机位名，如 正门反打" />
            <button class="u2-btn u2-btn--sm u2-btn--primary" :disabled="!newSpotName.trim()" @click="addSpot">加机位</button>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import SpaceCanvas from '../storyboard/SpaceCanvas.vue'
import { get, post, patch, del } from '../../api.js'
import { SHOT_SIZES } from '../storyboard/api.js'

const props = defineProps({ assetId: { type: String, required: true } })
const emit = defineEmits(['changed'])

const SIZES = SHOT_SIZES
const MARK_KINDS = [
  { value: 'door', label: '门' },
  { value: 'window', label: '窗' },
  { value: 'furniture', label: '家具' },
  { value: 'prop', label: '道具位' },
  { value: 'stand', label: '站位' },
  { value: 'wall', label: '墙' },
]

const layout = ref(null)
const loading = ref(true)
const sel = ref(null)
const newKind = ref('furniture')
const newName = ref('')
const newSpotName = ref('')
const pendingSpot = ref(false)
const pendingAt = ref(null)

const selectedItem = computed(() => {
  if (!sel.value || !layout.value) return null
  return (layout.value[sel.value.type] || []).find((x) =>
    (sel.value.type === 'marks' ? x.mark_id : x.spot_id) === sel.value.id)
})

async function load() {
  loading.value = true
  try {
    layout.value = await get(`/asset-v2/${props.assetId}/layout`)
  } finally {
    loading.value = false
  }
}

const url = (id) => `/asset-v2/${props.assetId}/layout`

async function addMark() {
  const name = newName.value.trim()
  if (!name) return
  const at = pendingAt.value || { x: 0.5, y: 0.5 }
  layout.value = await post(`${url()}/marks`, { kind: newKind.value, name, ...at })
  newName.value = ''
  pendingAt.value = null
  emit('changed')
}

async function addSpot() {
  const name = newSpotName.value.trim()
  if (!name) return
  const at = pendingAt.value || { x: 0.5, y: 0.8 }
  layout.value = await post(`${url()}/spots`, {
    name, x: at.x, y: at.y, angle: 90, shot_size: 'medium',
  })
  newSpotName.value = ''
  pendingAt.value = null
  emit('changed')
}

function addAt({ x, y }) {
  pendingAt.value = { x, y }
  // 点空白画布：记住位置，让用户填名字；有名字时直接加到该点
  if (newSpotName.value.trim()) addSpot()
  else if (newName.value.trim()) addMark()
}

async function onMove({ type, id, x, y }) {
  const path = type === 'marks' ? 'marks' : 'spots'
  try {
    layout.value = await patch(`/asset-v2/${path}/${id}`, { x, y })
    emit('changed')
  } catch (e) { /* 拖拽失败不打断，下一次拖动重试 */ }
}

async function patchSel(key, e) {
  if (!sel.value) return
  const path = sel.value.type === 'marks' ? 'marks' : 'spots'
  const v = e.target.value
  layout.value = await patch(`/asset-v2/${path}/${sel.value.id}`, { [key]: v })
  emit('changed')
}

async function patchAngle(e) {
  const v = Number(e.target.value)
  if (!Number.isFinite(v)) return
  await patchSel('angle', { target: { value: v } })
}

async function removeSel() {
  if (!sel.value) return
  const path = sel.value.type === 'marks' ? 'marks' : 'spots'
  try {
    layout.value = await del(`/asset-v2/${path}/${sel.value.id}`)
    sel.value = null
    emit('changed')
  } catch (e) {
    // 固定元素删除被拒：界面上明确说为什么，不静默
    window.alert(e?.message || '这个元素删不了')
  }
}

onMounted(load)
</script>

<style scoped>
.sld { display: flex; flex-direction: column; }
.sld__head {
  display: flex; align-items: center; gap: 8px;
  margin-bottom: 10px;
}
.sld__head h5 {
  font-size: 11px; font-weight: 600; letter-spacing: 0.06em;
  color: var(--u2-ink-2);
}
.sld__edit {
  margin-top: 10px; padding: 9px;
  border: 1px solid var(--u2-line); border-radius: 4px;
  background: var(--u2-void);
}
.sld__fields { display: flex; flex-direction: column; gap: 7px; }
.sld__add { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--u2-line); }
.sld__chips { display: flex; flex-wrap: wrap; gap: 5px; }
</style>
