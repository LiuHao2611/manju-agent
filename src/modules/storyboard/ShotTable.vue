<template>
  <div class="sbt">
    <table class="u2-table">
      <thead>
        <tr>
          <th style="width: 52px">镜号</th>
          <th style="width: 64px">画面</th>
          <th style="width: 88px">景别</th>
          <th style="width: 76px">运镜</th>
          <th style="width: 62px">时长</th>
          <th>出场</th>
          <th style="width: 84px">参考</th>
          <th style="width: 88px">状态</th>
          <th style="width: 70px">成本</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="s in shots"
          :key="s.shot_id"
          :class="{ 'is-sel': s.shot_id === currentId }"
          @click="$emit('select', s.shot_id)"
        >
          <td class="is-mono">{{ s.index }}</td>
          <td>
            <div class="sbt__th" :class="{ 'is-ready': s.status !== 'draft' }" />
          </td>
          <td :class="{ 'is-thin': !s.shot_size }">{{ sizeLabel(s.shot_size) }}</td>
          <td :class="{ 'is-thin': !s.camera_move }">{{ moveLabel(s.camera_move) }}</td>
          <td class="is-mono">{{ (s.duration_ms / 1000).toFixed(1) }}s</td>
          <td>
            <span v-if="!s.characters?.length" class="is-thin">—</span>
            <span v-for="c in s.characters" :key="c.character_id" class="sbt__who">
              {{ c.character_name }}<em v-if="c.expression">·{{ c.expression }}</em>
            </span>
          </td>
          <td class="is-mono" :class="{ 'is-thin': !s.ref_count }">{{ s.ref_count || 0 }} 张</td>
          <td>
            <UiStatus :state="statusTone(s.status)" :label="statusLabel(s.status)" />
          </td>
          <td class="is-mono">{{ (s.cost_est || 0).toFixed(2) }}</td>
        </tr>
        <tr v-if="!shots.length">
          <td colspan="9" class="sbt__empty">这一场还没有分镜。用右上角「宫格批产」一次排 8 镜，或逐镜检查器里新增。</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<script setup>
import UiStatus from '../../components/ui/UiStatus.vue'
import { SHOT_STATUS, moveLabel, sizeLabel } from './api.js'

defineProps({
  shots: { type: Array, default: () => [] },
  currentId: { type: String, default: '' },
})
defineEmits(['select'])

function statusTone(v) {
  return SHOT_STATUS.find((s) => s.value === v)?.tone || 'draft'
}
function statusLabel(v) {
  return SHOT_STATUS.find((s) => s.value === v)?.label || '草稿'
}
</script>

<style scoped>
.sbt { overflow: auto; }
.sbt__th {
  width: 56px;
  aspect-ratio: 16 / 9;
  border-radius: 2px;
  border: 1px solid var(--u2-line);
  background: linear-gradient(150deg, #2a231d, #1a1511);
  position: relative;
  overflow: hidden;
}
.sbt__th::before {
  content: "";
  position: absolute;
  left: 42%;
  top: 18%;
  width: 16%;
  aspect-ratio: 1;
  border-radius: 50%;
  background: radial-gradient(circle at 40% 34%, #5b4c3e, #33291f 80%);
}
.sbt__th::after {
  content: "";
  position: absolute;
  left: 31%;
  top: 50%;
  width: 38%;
  height: 44%;
  border-radius: 50% 50% 6% 6% / 76% 76% 6% 6%;
  background: linear-gradient(180deg, #3e332a, #241d18);
}
.sbt__th.is-ready { border-color: var(--u2-primary-dim); }

.sbt__who {
  display: inline-block;
  margin-right: 6px;
  font-size: 11.5px;
}
.sbt__who em { font-style: normal; color: var(--u2-ink-4); font-size: 10.5px; }
.sbt__empty {
  padding: 26px 12px;
  color: var(--u2-ink-4);
  font-size: 11.5px;
  text-align: center;
}
</style>
