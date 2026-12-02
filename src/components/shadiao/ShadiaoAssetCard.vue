<script setup>
// 素材卡片（设计文档 §3.2）：缩略图 + 名称 + 授权角标 + hover 操作条 + 音频试听/GIF动画
import { ref, computed, onBeforeUnmount } from 'vue'
import ShadiaoLicenseBadge from './ShadiaoLicenseBadge.vue'

const props = defineProps({
  asset: { type: Object, required: true },
  fav: { type: Boolean, default: false },
})
const emit = defineEmits(['preview', 'copy', 'fav'])

const RATIO = { role: '3/4', expression: '1/1', scene: '3/4', prop: '1/1', text: '2/1', sfx: '1/1', bgm: '1/1', transition: '1/1', cover: '16/9', font: '1/1', intro: '16/9' }
const ratio = computed(() => RATIO[props.asset.category] || '1/1')
const isFx = computed(() => (Array.isArray(props.asset.tags) ? props.asset.tags : []).includes('fx-打斗'))
const isAudio = computed(() => { const f = String(props.asset.file || '').toLowerCase(); return /\.(wav|mp3|ogg|m4a|aac)$/.test(f) || ['sfx', 'bgm'].includes(props.asset.category) })
const AUDIO_ICON = { sfx: '🔊', bgm: '🎵' }
const audioIcon = computed(() => AUDIO_ICON[props.asset.category] || '🔊')

// ---- 音频试听（点击播放/停止） ----
const playing = ref(false)
let audioEl = null
function togglePlay(e) {
  e.stopPropagation()
  if (!props.asset.file) return
  if (playing.value) {
    if (audioEl) { audioEl.pause(); audioEl = null }
    playing.value = false
    return
  }
  const a = new Audio(props.asset.file)
  a.onended = () => { playing.value = false; audioEl = null }
  a.onerror = () => { playing.value = false; audioEl = null }
  a.play().then(() => { playing.value = true; audioEl = a }).catch(() => { playing.value = false })
}
onBeforeUnmount(() => { if (audioEl) { audioEl.pause(); audioEl = null } })
</script>

<template>
  <div class="sd-card" @dblclick="emit('preview')">
    <div class="sd-thumb" :style="{ aspectRatio: ratio }">
      <img v-if="asset.file && !isAudio" :src="asset.file" :alt="asset.name" loading="lazy" @error="$event.target.style.display = 'none'" />
      <div v-else-if="isAudio" class="sd-wave" :class="props.asset.category">
        <i v-for="n in 14" :key="n" :style="{ animationDelay: (n % 7) * 0.12 + 's' }"></i>
        <span class="sd-wave-tag">{{ playing ? '播放中…' : '点击试听' }}</span>
      </div>
      <div v-else class="sd-fallback">{{ audioIcon }}</div>
      <span v-if="isFx" class="sd-fx-tag">⚔ 特效套件</span>
      <div class="sd-hover">
        <button v-if="isAudio" :title="playing ? '停止试听' : '试听'" @click="togglePlay">{{ playing ? '⏹' : '🔊' }}</button>
        <button title="预览/详情" @click="emit('preview')">👁</button>
        <button title="复制素材名" @click="emit('copy')">📋</button>
        <button title="收藏" @click="emit('fav')">{{ fav ? '⭐' : '☆' }}</button>
      </div>
    </div>
    <div class="sd-meta">
      <div class="sd-name" :title="asset.name">{{ asset.name }}</div>
      <div class="sd-sub">
        <ShadiaoLicenseBadge :license="asset.license" :note="asset.licenseNote" />
        <span v-if="asset.duration" class="sd-dur">⏱{{ asset.duration }}s</span>
        <span v-if="asset.usedCount" class="sd-used">×{{ asset.usedCount }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.sd-card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; overflow: hidden; cursor: pointer; transition: .15s; }
.sd-card:hover { border-color: var(--pink); transform: translateY(-2px); box-shadow: 0 6px 16px rgba(0, 0, 0, .18); }
.sd-thumb { position: relative; background: var(--panel); display: flex; align-items: center; justify-content: center; }
.sd-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.sd-fallback { font-size: 40px; opacity: .5; }
/* §3.2 sfx/bgm 波形占位 + 试听 */
.sd-wave { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 5px; height: 100%; padding: 0 10px; opacity: .55; }
.sd-wave .sd-wave-bars { display: flex; align-items: center; gap: 3px; }
.sd-wave i { width: 3px; border-radius: 2px; background: var(--pink); animation: sd-wave-bounce 1s ease-in-out infinite; }
.sd-wave.bgm i { background: var(--pur); }
.sd-wave i:nth-child(3n) { height: 30%; }
.sd-wave i:nth-child(3n+1) { height: 65%; }
.sd-wave i:nth-child(3n+2) { height: 45%; }
.sd-wave-tag { font-size: 11px; color: var(--sub); }
@keyframes sd-wave-bounce { 0%, 100% { transform: scaleY(.6); } 50% { transform: scaleY(1.15); } }
.sd-fx-tag { position: absolute; top: 6px; left: 6px; background: rgba(255, 77, 141, .85); color: #fff; font-size: 10px; padding: 1px 7px; border-radius: 8px; }
.sd-hover { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; gap: 8px; background: rgba(0, 0, 0, .38); opacity: 0; transition: .15s; }
.sd-card:hover .sd-hover { opacity: 1; }
.sd-hover button { width: 34px; height: 34px; border-radius: 50%; border: none; background: var(--card); color: var(--txt); font-size: 15px; cursor: pointer; }
.sd-hover button:hover { background: var(--pink); color: #fff; }
.sd-hover button.sd-playing { background: var(--warn); color: #fff; }
.sd-meta { padding: 8px 10px 9px; }
.sd-name { font-size: 13px; color: var(--txt); line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; min-height: 35px; }
.sd-sub { display: flex; align-items: center; gap: 6px; margin-top: 5px; flex-wrap: wrap; }
.sd-dur, .sd-used { font-size: 11px; color: var(--sub); }
</style>
