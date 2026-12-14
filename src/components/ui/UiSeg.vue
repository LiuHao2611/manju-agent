<template>
  <div class="u2-seg" role="tablist">
    <button
      v-for="o in normalized"
      :key="o.value"
      class="u2-seg__btn"
      :class="{ 'is-on': o.value === modelValue }"
      role="tab"
      :aria-selected="o.value === modelValue"
      @click="pick(o.value)"
    >
      {{ o.label }}
    </button>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  modelValue: { type: [String, Number], default: '' },
  /** [{value,label}] 或 ['表','宫格','导演台']（此时 value=label） */
  options: { type: Array, default: () => [] },
})

const emit = defineEmits(['update:modelValue'])

const normalized = computed(() =>
  props.options.map((o) => (typeof o === 'object' ? o : { value: o, label: o }))
)

function pick(v) {
  if (v !== props.modelValue) emit('update:modelValue', v)
}
</script>
