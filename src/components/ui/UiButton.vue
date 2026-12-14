<template>
  <button
    class="u2-btn"
    :class="classes"
    :type="nativeType"
    :disabled="disabled"
    :aria-disabled="disabled ? 'true' : undefined"
    @click="$emit('click', $event)"
  >
    <slot />
    <!-- 花钱的动作：金额与动作必须同时出现，不允许只写「生成」 -->
    <span v-if="cost !== null && cost !== undefined" class="u2-btn__cost">{{ costText }}</span>
  </button>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  /** default=次要 solid=主操作(米白实心) primary=确认采用 ghost=低干扰 danger=破坏性 */
  variant: { type: String, default: 'default' },
  size: { type: String, default: 'md' }, // md | sm | lg
  block: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
  nativeType: { type: String, default: 'button' },
  /** 传数字则格式化为 ￥x.xx；传字符串原样显示 */
  cost: { type: [Number, String], default: null },
})

defineEmits(['click'])

const classes = computed(() => [
  props.variant !== 'default' ? `u2-btn--${props.variant}` : '',
  props.size !== 'md' ? `u2-btn--${props.size}` : '',
  props.block ? 'u2-btn--block' : '',
])

const costText = computed(() => {
  if (typeof props.cost === 'number') return '￥' + props.cost.toFixed(2)
  return props.cost
})
</script>
