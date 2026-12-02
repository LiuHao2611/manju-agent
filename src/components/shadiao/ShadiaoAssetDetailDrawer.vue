<script setup>
// 素材详情抽屉（设计文档 §3.2 / §8.1 / §8.5）：
// 元信息 + 部件清单（role） + 换装槽位（wardrobe） + FX 套件（fx-打斗）+ 复制素材名
import { computed } from 'vue'
import { useConfirm } from '../../composables/useConfirm'
import { copyText } from '../../composables/useShadiaoData'
import ShadiaoLicenseBadge from './ShadiaoLicenseBadge.vue'

const props = defineProps({ asset: { type: Object, default: null } })
const emit = defineEmits(['close'])
const confirm = useConfirm()

const PART_ICONS = { body: '🩹', head: '🙂', arm_l: '💪', arm_r: '💪', leg_l: '🦵', leg_r: '🦵' }
const SLOT_ICONS = { hair: '💇', coat: '👕', pants: '👖', shoes: '👟', accessory: '🧢' }

const hasParts = computed(() => Array.isArray(props.asset?.parts) && props.asset.parts.length)
const hasWardrobe = computed(() => Array.isArray(props.asset?.wardrobe) && props.asset.wardrobe.length)
const hasFx = computed(() => Array.isArray(props.asset?.fxKit?.parts))

async function onCopyName() {
  if (!props.asset) return
  const ok = await copyText('@' + props.asset.name)
  if (ok) await confirm.alertInfo({ title: '已复制', message: `已复制素材引用名：@${props.asset.name}，可粘贴到分镜表格的「角色/画面描述/音效」等列` })
  else await confirm.alertError({ title: '复制失败', message: '浏览器剪贴板不可用，请手动复制。' })
}
</script>

<template>
  <el-drawer :model-value="!!asset" title="素材详情" size="520px" @close="emit('close')" class="sd-drawer">
    <template v-if="asset">
      <div class="sd-hero">
        <img v-if="asset.file" :src="asset.file" :alt="asset.name" class="sd-hero-img" />
        <div v-else class="sd-hero-fallback">🧃</div>
        <div class="sd-hero-info">
          <div class="sd-h-name">{{ asset.name }}</div>
          <ShadiaoLicenseBadge :license="asset.license" :note="asset.licenseNote" />
          <div class="sd-h-tags"><span v-for="t in (asset.tags || [])" :key="t" class="sd-tag">{{ t }}</span></div>
        </div>
      </div>

      <div class="sd-detail-grid">
        <div class="sd-cell"><label>ID</label><span>{{ asset.id }}</span></div>
        <div class="sd-cell"><label>分类</label><span>{{ asset.category }}</span></div>
        <div class="sd-cell"><label>尺寸</label><span>{{ asset.width }}×{{ asset.height }}</span></div>
        <div class="sd-cell"><label>时长</label><span>{{ asset.duration ? asset.duration + 's' : '—' }}</span></div>
        <div class="sd-cell" style="grid-column: span 2"><label>来源/备注</label><span>{{ asset.source || asset.licenseNote || '—' }}</span></div>
      </div>

      <!-- 部件清单：人物如何由素材拼接（设计文档 §8.1） -->
      <section v-if="hasParts" class="sd-sec">
        <h4>🧩 部件清单（拼装层级）</h4>
        <p class="sd-hint">图层自下而上：底盘 → 腿 → 身体 → 臂 → 头；锚点对齐后即可做摆动动画。</p>
        <div class="sd-parts">
          <div v-for="p in asset.parts" :key="p.part" class="sd-part">
            <span class="sd-part-ic">{{ PART_ICONS[p.part] || '🔲' }}</span>
            <div class="sd-part-t"><b>{{ p.name }}</b><small>{{ p.part }}</small></div>
            <img v-if="p.file" :src="p.file" class="sd-part-img" alt="" />
          </div>
        </div>
      </section>

      <!-- 换装槽位：如何换衣服换发型（设计文档 §8.4） -->
      <section v-if="hasWardrobe" class="sd-sec">
        <h4>👔 换装槽位（换发型/换衣服）</h4>
        <div v-for="slot in asset.wardrobe" :key="slot.slot" class="sd-slot">
          <div class="sd-slot-name">{{ SLOT_ICONS[slot.slot] || '🧷' }} {{ slot.slot }}</div>
          <div class="sd-slot-items">
            <span v-for="it in slot.items" :key="it.name" class="sd-slot-item" :title="'替换 ' + slot.slot + ' 为 ' + it.name">{{ it.name }}</span>
          </div>
        </div>
      </section>

      <!-- FX 打斗特效套件（设计文档 §8.5） -->
      <section v-if="hasFx" class="sd-sec">
        <h4>⚔ 特效套件「{{ asset.fxKit.name }}」</h4>
        <ul class="sd-fx-list">
          <li v-for="(p, i) in asset.fxKit.parts" :key="i">{{ p }}</li>
        </ul>
      </section>

      <div class="sd-actions">
        <button class="sd-btn" @click="onCopyName">📋 复制引用名 @{{ asset.name }}</button>
      </div>
    </template>
  </el-drawer>
</template>

<style scoped>
.sd-hero { display: flex; gap: 12px; }
.sd-hero-img { width: 132px; height: 132px; object-fit: cover; border-radius: 10px; background: var(--panel); border: 1px solid var(--line); }
.sd-hero-fallback { width: 132px; height: 132px; display: flex; align-items: center; justify-content: center; font-size: 40px; background: var(--panel); border-radius: 10px; }
.sd-hero-info { flex: 1; min-width: 0; }
.sd-h-name { font-size: 16px; font-weight: 600; margin-bottom: 6px; }
.sd-h-tags { margin-top: 8px; display: flex; flex-wrap: wrap; gap: 5px; }
.sd-tag { background: var(--panel); border: 1px solid var(--line); color: var(--sub); font-size: 11px; padding: 1px 7px; border-radius: 8px; }
.sd-detail-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 14px; }
.sd-cell { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 6px 9px; font-size: 12px; }
.sd-cell label { display: block; color: var(--sub); font-size: 11px; margin-bottom: 2px; }
.sd-sec { margin-top: 18px; border-top: 1px dashed var(--line); padding-top: 14px; }
.sd-sec h4 { margin: 0 0 6px; font-size: 13px; }
.sd-hint { color: var(--sub); font-size: 12px; margin: 0 0 10px; }
.sd-parts { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
.sd-part { display: flex; align-items: center; gap: 6px; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 5px 7px; }
.sd-part-ic { font-size: 16px; }
.sd-part-t { flex: 1; min-width: 0; }
.sd-part-t b { display: block; font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sd-part-t small { color: var(--sub); font-size: 10px; }
.sd-part-img { width: 26px; height: 26px; object-fit: contain; }
.sd-slot { margin-bottom: 8px; }
.sd-slot-name { font-size: 12px; color: var(--sub); margin-bottom: 4px; }
.sd-slot-items { display: flex; flex-wrap: wrap; gap: 5px; }
.sd-slot-item { background: rgba(138, 92, 255, .12); border: 1px solid rgba(138, 92, 255, .3); color: var(--txt); font-size: 11px; padding: 2px 8px; border-radius: 9px; }
.sd-fx-list { margin: 0; padding-left: 18px; font-size: 12px; color: var(--txt); }
.sd-fx-list li { margin: 3px 0; }
.sd-actions { margin-top: 20px; }
.sd-btn { background: var(--grad); color: #fff; border: none; border-radius: 8px; padding: 8px 16px; font-size: 13px; cursor: pointer; }
.sd-btn:hover { opacity: .88; }
</style>
