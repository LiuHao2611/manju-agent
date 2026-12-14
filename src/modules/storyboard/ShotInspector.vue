<template>
  <aside class="sbi">
    <div class="sbi__head">
      <h5>镜 {{ shot?.index ?? '—' }}</h5>
      <div class="u2-grow" />
      <UiStatus :state="tone" :label="statusLabel" />
    </div>

    <template v-if="shot">
      <div class="sbi__sec">
        <h4><span class="sbi__idx">01</span>叙事</h4>
        <div class="u2-field">
          <label class="u2-field__label">这一镜要完成什么</label>
          <textarea
            class="u2-textarea"
            rows="2"
            :value="shot.purpose || ''"
            placeholder="例：逼出玉佩来历，让老鸨露出破绽"
            @blur="save('purpose', $event)"
          />
        </div>
        <div class="sbi__row">
          <div class="u2-field">
            <label class="u2-field__label">时长（秒）</label>
            <input
              class="u2-input u2-input--num"
              :value="(shot.duration_ms / 1000).toFixed(1)"
              @blur="saveDuration"
            />
          </div>
          <div class="u2-field">
            <label class="u2-field__label">情绪</label>
            <input class="u2-input" :value="shot.mood || ''" placeholder="压抑 · 试探" @blur="save('mood', $event)" />
          </div>
        </div>
      </div>

      <div class="sbi__sec">
        <h4><span class="sbi__idx">02</span>画面</h4>
        <div class="sbi__chips">
          <button
            v-for="s in SHOT_SIZES"
            :key="s.value"
            class="u2-chip"
            :class="{ 'is-on': shot.shot_size === s.value }"
            :disabled="!!shot.locked"
            :title="shot.locked ? '这一镜已锁定，先解锁' : ''"
            @click="setField('shot_size', s.value)"
          >{{ s.label }}</button>
        </div>
        <div class="sbi__row" style="margin-top: 9px">
          <div class="u2-field">
            <label class="u2-field__label">焦段</label>
            <input class="u2-input u2-input--num" :value="shot.focal_length || ''" placeholder="35mm" @blur="save('focal_length', $event)" />
          </div>
          <div class="u2-field">
            <label class="u2-field__label">景深</label>
            <input class="u2-input" :value="shot.dof || ''" placeholder="浅 f/2.0" @blur="save('dof', $event)" />
          </div>
        </div>
      </div>

      <div class="sbi__sec">
        <h4><span class="sbi__idx">03</span>镜头</h4>
        <div class="sbi__chips">
          <button
            v-for="m in CAMERA_MOVES"
            :key="m.value"
            class="u2-chip"
            :class="{ 'is-on': shot.camera_move === m.value }"
            :disabled="!!shot.locked"
            :title="shot.locked ? '这一镜已锁定，先解锁' : ''"
            @click="setField('camera_move', m.value)"
          >{{ m.label }}</button>
        </div>
        <div class="sbi__row" style="margin-top: 9px">
          <div class="u2-field">
            <label class="u2-field__label">机位</label>
            <!-- 绑定了场景且布局里有真实机位时，只能从这里选：自由填名字会和场景布局对不上 -->
            <select
              v-if="sceneSpots.length"
              class="u2-select"
              :value="shot.camera_pos || ''"
              @change="setField('camera_pos', $event.target.value)"
            >
              <option value="">未选机位</option>
              <option v-for="sp in sceneSpots" :key="sp.spot_id" :value="sp.name">{{ sp.name }}</option>
            </select>
            <input v-else class="u2-input" :value="shot.camera_pos || ''" placeholder="C1 正门反打" @blur="save('camera_pos', $event)" />
          </div>
          <div class="u2-field">
            <label class="u2-field__label">方向</label>
            <input class="u2-input" :value="shot.move_dir || ''" placeholder="左 → 右" @blur="save('move_dir', $event)" />
          </div>
        </div>
      </div>

      <div class="sbi__sec">
        <h4><span class="sbi__idx">04</span>出场</h4>
        <div v-if="shot.characters?.length" class="sbi__cast">
          <span v-for="c in shot.characters" :key="c.character_id" class="sbi__cast-it">
            {{ c.character_name }}<em v-if="c.expression"> · {{ c.expression }}</em>
          </span>
        </div>
        <p v-else class="u2-tiny u2-dim">这一镜还没有出场角色。空镜也要在分镜表里标明「无人」。</p>
        <p v-if="!shot.characters?.length && !characters.length" class="u2-tiny u2-dim" style="line-height: 1.7; margin-bottom: 6px">
          项目里还没有剧本角色。先在资产中心建角色卡，再回剧本把角色挂到场上，这里才能选。
        </p>
        <div class="sbi__cast-add" v-if="available.length">
          <select class="u2-select" @change="addCharacter($event)">
            <option value="">＋ 加出场角色</option>
            <option v-for="c in available" :key="c.character_id" :value="c.character_id">{{ c.name }}</option>
          </select>
        </div>
      </div>

      <div class="sbi__sec">
        <h4>
          <span class="sbi__idx">05</span>配方
          <button class="sbi__toggle" @click="showAll = !showAll">{{ showAll ? '收起' : '全部参数' }}</button>
        </h4>
        <div class="sbi__kv"><span>模型</span><b>{{ shot.model_name || '未指定' }}</b></div>
        <div class="sbi__kv"><span>参考图</span><b>{{ shot.ref_count || 0 }} 张</b></div>
        <div class="sbi__kv"><span>预计成本</span><b style="color: var(--u2-amber)">￥{{ (shot.cost_est || 0).toFixed(2) }}</b></div>
        <template v-if="showAll">
          <div class="sbi__row" style="margin-top: 8px">
            <div class="u2-field">
              <label class="u2-field__label">模型</label>
              <input class="u2-input" :value="shot.model_name || ''" placeholder="WAN 2.2" @blur="save('model_name', $event)" />
            </div>
            <div class="u2-field">
              <label class="u2-field__label">种子</label>
              <input class="u2-input u2-input--num" :value="shot.seed || ''" placeholder="随机" @blur="save('seed', $event)" />
            </div>
          </div>
        </template>
      </div>

      <div class="sbi__foot">
        <button class="u2-btn" :class="shot.locked ? 'u2-btn--primary' : ''" style="width: 100%" @click="$emit('toggle-lock')">
          {{ shot.locked ? '解锁这一镜' : '锁定这一镜' }}
        </button>
        <p class="u2-tiny u2-dim" style="margin-top: 6px; line-height: 1.7">
          改动即时保存；锁定的镜只能解锁，不能被改。
        </p>
      </div>
    </template>

    <div v-else class="sbi__sec u2-tiny u2-dim">选中一镜后在这里调。</div>
  </aside>
</template>

<script setup>
import { computed, ref } from 'vue'
import UiStatus from '../../components/ui/UiStatus.vue'
import { CAMERA_MOVES, SHOT_SIZES, SHOT_STATUS } from './api.js'

const props = defineProps({
  shot: { type: Object, default: null },
  characters: { type: Array, default: () => [] }, // 项目全部角色
  sceneSpots: { type: Array, default: () => [] }, // 当前场绑定场景的机位列表
})
const emit = defineEmits(['patch', 'toggle-lock'])

const showAll = ref(false)

const tone = computed(() => {
  if (!props.shot) return 'draft'
  if (props.shot.locked) return 'lock'
  return SHOT_STATUS.find((s) => s.value === props.shot.status)?.tone || 'draft'
})
const statusLabel = computed(() => {
  if (!props.shot) return '—'
  if (props.shot.locked) return '已锁定'
  return SHOT_STATUS.find((s) => s.value === props.shot.status)?.label || '草稿'
})

const available = computed(() => {
  const have = new Set((props.shot?.characters || []).map((c) => c.character_id))
  return props.characters.filter((c) => !have.has(c.character_id))
})

// 两个入口分开：input 用 DOM 事件取值，chip 直接用值。
// 合在一起会在 chip 上崩（字符串没有 .target）。
function save(key, e) {
  apply(key, e.target.value.trim())
}

function setField(key, value) {
  apply(key, value)
}

function apply(key, value) {
  if (value !== (props.shot?.[key] || '')) emit('patch', { [key]: value })
}

function saveDuration(e) {
  const secs = parseFloat(e.target.value)
  if (!Number.isFinite(secs) || secs <= 0) return
  const ms = Math.round(secs * 1000)
  if (ms !== props.shot.duration_ms) emit('patch', { duration_ms: ms })
}

function addCharacter(e) {
  const cid = e.target.value
  e.target.value = ''
  if (!cid) return
  const list = (props.shot.characters || []).map((c) => ({ character_id: c.character_id }))
  emit('patch', { characters: [...list, { character_id: cid }] })
}
</script>

<style scoped>
.sbi {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  overflow-y: auto;
  background: var(--u2-surface);
  border-left: 1px solid var(--u2-line);
}
.sbi__head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--u2-line);
  position: sticky;
  top: 0;
  background: var(--u2-surface);
  z-index: 2;
}
.sbi__head h5 {
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--u2-ink-3);
}
.sbi__sec { padding: 13px 14px; border-bottom: 1px solid var(--u2-line); }
.sbi__sec h4 {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 600;
  color: var(--u2-ink-2);
  margin-bottom: 9px;
}
.sbi__idx { font-family: var(--u2-f-mono); font-size: 9px; color: var(--u2-ink-4); }
.sbi__toggle {
  margin-left: auto;
  border: none;
  background: none;
  color: var(--u2-ink-4);
  font-size: 10px;
  cursor: pointer;
}
.sbi__toggle:hover { color: var(--u2-ink-2); }
.sbi__row { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.sbi__chips { display: flex; flex-wrap: wrap; gap: 5px; }
.sbi__cast { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.sbi__cast-it {
  font-size: 11.5px;
  padding: 2px 8px;
  border-radius: 2px;
  background: var(--u2-panel);
  border: 1px solid var(--u2-line);
}
.sbi__cast-it em { font-style: normal; color: var(--u2-ink-4); font-size: 10.5px; }
.sbi__cast-add { margin-top: 4px; }
.sbi__kv {
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--u2-ink-3);
  padding: 2px 0;
}
.sbi__kv b { font-family: var(--u2-f-mono); font-weight: 400; color: var(--u2-ink-2); }
.sbi__foot { padding: 14px; }
</style>
