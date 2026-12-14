<template>
  <div class="u2-field" :class="{ 'is-error': !!error, 'is-disabled': disabled }">
    <label v-if="label" class="u2-field__label" :for="inputId">{{ label }}</label>

    <textarea
      v-if="type === 'textarea'"
      :id="inputId"
      class="u2-textarea"
      :value="modelValue"
      :placeholder="placeholder"
      :disabled="disabled"
      :rows="rows"
      @input="onInput"
    />

    <select
      v-else-if="type === 'select'"
      :id="inputId"
      class="u2-select"
      :value="modelValue"
      :disabled="disabled"
      @change="onInput"
    >
      <option v-if="placeholder" value="">{{ placeholder }}</option>
      <option v-for="o in normalizedOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
    </select>

    <input
      v-else
      :id="inputId"
      class="u2-input"
      :class="{ 'u2-input--num': type === 'number' || mono }"
      :type="type === 'number' ? 'text' : type"
      :inputmode="type === 'number' ? 'decimal' : undefined"
      :value="modelValue"
      :placeholder="placeholder"
      :disabled="disabled"
      @input="onInput"
    />

    <!-- 错误优先于提示：同一位置只出现一条，避免两行说明互相稀释 -->
    <span v-if="error" class="u2-field__error">{{ error }}</span>
    <span v-else-if="hint" class="u2-field__hint">{{ hint }}</span>
  </div>
</template>

<script setup>
import { computed } from 'vue'

// 不用 useId：它要 Vue 3.5+，而 package.json 声明 ^3.4.21，回退安装会炸
let _seq = 0

const props = defineProps({
  modelValue: { type: [String, Number], default: '' },
  label: { type: String, default: '' },
  hint: { type: String, default: '' },
  error: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
  type: { type: String, default: 'text' }, // text | number | textarea | select
  placeholder: { type: String, default: '' },
  rows: { type: [Number, String], default: 3 },
  /** 时间码/成本/种子等数值：强制等宽，保证竖排对齐 */
  mono: { type: Boolean, default: false },
  /** select 用：[{value,label}] 或 ['a','b'] */
  options: { type: Array, default: () => [] },
})

const emit = defineEmits(['update:modelValue'])
const inputId = `u2f-${++_seq}`

const normalizedOptions = computed(() =>
  props.options.map((o) => (typeof o === 'object' ? o : { value: o, label: o }))
)

function onInput(e) {
  const v = e.target.value
  emit('update:modelValue', props.type === 'number' && v !== '' ? Number(v) : v)
}
</script>
