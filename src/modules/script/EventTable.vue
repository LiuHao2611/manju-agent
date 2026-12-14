<template>
  <section class="et">
    <div class="et__head">
      <div class="et__crumb u2-tiny u2-dim">章节事件表 · 由事件派生大纲与剧本</div>
      <div class="u2-grow" />
      <span class="u2-mono u2-tiny u2-dim">{{ events.length }} 条事件</span>
    </div>

    <div class="et__body">
      <div class="et__filters">
        <button
          v-for="f in FILTERS" :key="f.value"
          class="et__chip" :class="{ 'is-on': filter === f.value }"
          @click="filter = f.value"
        >{{ f.label }}</button>
      </div>

      <!-- 表格：章节 / 事件 / 结果 / 涉及角色 / 情绪 / 时长 / 改编状态 -->
      <div class="et__table">
        <div class="et__row et__row--hd">
          <span>章</span><span>事件</span><span>结果</span><span>人物</span><span>情绪</span><span>时长</span><span>改编</span>
        </div>
        <div v-for="e in visible" :key="e.event_id" class="et__row" :class="{ 'is-adapted': e.adapt_status === 'adapted' }">
          <span class="u2-mono u2-tiny">{{ e.chapter_no }}</span>
          <span class="et__desc" :title="e.chapter_ref ? '原文：' + e.chapter_ref : ''">
            {{ e.event_desc }}
            <i v-if="e.chapter_ref" class="et__ref">原文定位</i>
          </span>
          <span class="et__cell">{{ e.consequence || '—' }}</span>
          <span class="et__cell">{{ (e.characters || []).join('、') || '—' }}</span>
          <span class="et__cell">{{ e.emotion || '—' }}</span>
          <span class="u2-mono u2-tiny">{{ (e.est_secs || 0).toFixed(0) }}s</span>
          <select class="et__status" :value="e.adapt_status" @change="$emit('patch', e.event_id, { adapt_status: $event.target.value })">
            <option value="unadapted">未改编</option>
            <option value="partial">部分</option>
            <option value="adapted">已改编</option>
            <option value="dropped">弃用</option>
          </select>
        </div>
        <p v-if="!visible.length" class="u2-tiny u2-dim et__empty">
          {{ filter === 'all' ? '还没有事件。长文改编时先抽事件表，再由事件派生大纲。' : '这个状态下没有事件。' }}
        </p>
      </div>

      <!-- 加事件 -->
      <div class="et__form">
        <div class="et__form-row">
          <input class="u2-input et__chapter" v-model="form.chapter_no" type="number" min="1" placeholder="章" />
          <input class="u2-input et__ref-input" v-model="form.chapter_ref" placeholder="原文定位（章/段）" />
          <input class="u2-input et__secs" v-model="form.est_secs" type="number" min="0" placeholder="秒" />
        </div>
        <input class="u2-input" v-model="form.event_desc" placeholder="谁做了什么" />
        <input class="u2-input" v-model="form.consequence" placeholder="造成什么结果" />
        <button class="u2-btn u2-btn--sm" style="width: 100%; margin-top: 6px"
                :disabled="!form.event_desc.trim()" @click="add">＋ 加一条事件</button>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'

const props = defineProps({ events: { type: Array, default: () => [] } })
const emit = defineEmits(['add', 'patch'])

const FILTERS = [
  { value: 'all', label: '全部' },
  { value: 'unadapted', label: '未改编' },
  { value: 'partial', label: '部分' },
  { value: 'adapted', label: '已改编' },
]
const filter = ref('all')
const visible = computed(() =>
  filter.value === 'all' ? props.events : props.events.filter((e) => e.adapt_status === filter.value)
)

const form = reactive({ chapter_no: 1, chapter_ref: '', event_desc: '', consequence: '', est_secs: 18 })
function add() {
  emit('add', {
    chapter_no: Number(form.chapter_no) || 1,
    chapter_ref: form.chapter_ref.trim(),
    event_desc: form.event_desc.trim(),
    consequence: form.consequence.trim(),
    est_secs: Number(form.est_secs) || 0,
  })
  form.event_desc = ''
  form.consequence = ''
  form.chapter_ref = ''
}
</script>

<style scoped>
.et { display: flex; flex-direction: column; min-height: 0; height: 100%; overflow: hidden; }
.et__head { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-bottom: 1px solid var(--u2-line); }
.et__body { flex: 1; overflow-y: auto; padding: 12px; }
.et__filters { display: flex; gap: 4px; margin-bottom: 10px; }
.et__chip {
  border: 1px solid var(--u2-line); border-radius: 2px; background: var(--u2-void);
  color: var(--u2-ink-3); font-family: var(--u2-f-ui); font-size: 10px; padding: 3px 8px; cursor: pointer;
}
.et__chip.is-on { border-color: var(--u2-primary); color: var(--u2-primary); }
.et__table { border: 1px solid var(--u2-line); border-radius: 2px; }
.et__row {
  display: grid;
  grid-template-columns: 26px minmax(90px, 1.5fr) minmax(70px, 1fr) 70px 44px 34px 68px;
  gap: 5px; align-items: center;
  padding: 6px 7px; border-bottom: 1px solid var(--u2-line); font-size: 11px; color: var(--u2-ink-2);
}
.et__row:last-child { border-bottom: none; }
.et__row--hd { background: var(--u2-raise); color: var(--u2-ink-4); font-size: 10px; }
.et__row.is-adapted { opacity: 0.72; }
.et__desc { color: var(--u2-ink); line-height: 1.5; }
.et__ref {
  font-style: normal; font-size: 9px; color: var(--u2-primary);
  border: 1px solid var(--u2-primary-dim); border-radius: 2px; padding: 0 3px; margin-left: 3px;
}
.et__cell { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.et__status {
  border: 1px solid var(--u2-line); border-radius: 2px; background: var(--u2-void);
  color: var(--u2-ink-2); font-family: var(--u2-f-ui); font-size: 10px; padding: 2px;
}
.et__empty { padding: 12px; }
.et__form { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--u2-line); display: flex; flex-direction: column; gap: 5px; }
.et__form-row { display: flex; gap: 5px; }
.et__form-row .u2-input { font-size: 10px; }
.et__chapter { width: 52px; }
.et__ref-input { flex: 1; min-width: 0; }
.et__secs { width: 52px; }
</style>
