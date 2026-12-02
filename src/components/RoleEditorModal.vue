<script setup>
import { ref, reactive, computed, watch, onMounted, nextTick } from 'vue'
import {
  getIdentityCard, patchIdentityCard, getReferenceSet, regenerateReference,
  updateAsset, uploadImage, uploadAssetVoice, clearAssetVoice,
} from '../api'
import { toast } from '../store'
import { usePersistedState } from '../composables/usePersist'
const settings = usePersistedState('wn_settings', {})
import { splitVoice, joinVoice } from '../assetMeta'
import { useConfirm } from '../composables/useConfirm'
import { useAutoSave } from '../composables/useAutoSave'
import ReferenceGenPanel from './ReferenceGenPanel.vue'
import ImageLightbox from './ImageLightbox.vue'
// ElMessageBox 在 build 后不渲染（铁律）；关闭/删除确认改用自研 useConfirm()
import { ASSET_ROLE_TYPE_OPTIONS } from '../mock'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  role: { type: Object, default: null },
  projectId: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'saved', 'preview'])


const PLACEHOLDER = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'><defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'><stop offset='0%25' stop-color='%2320242e'/><stop offset='100%25' stop-color='%233a3f4d'/></linearGradient></defs><rect width='200' height='200' fill='url(%23g)'/><text x='50%25' y='55%25' dominant-baseline='middle' text-anchor='middle' fill='%236b7283' font-size='70'>🖼️</text></svg>"

// 图片加载失败（如 URL 失效/跨域被拦）时回退到占位图，避免破图图标
const imgError = (e) => {
  const t = e && e.target
  if (t && t.src !== PLACEHOLDER) { t.onerror = null; t.src = PLACEHOLDER }
}

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})

const busy = ref(false)
const dirty = ref(false)
let suppressDirty = true
const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true'

// 弹窗内部 Tab：可视化设定（编辑） / 生图参数（查看与重新生成）
const reTab = ref('visual')

// P1 M1 角色身份系统（身份卡）：7 字段 + 音色
const identityCard = reactive({
  loaded: false,
  faceVector: false,
  outfit: '',
  hairstyle: '',
  bodyType: '',
  consistencySentence: '',
  age: '',
  gender: '',
  faceFeatures: '',
  voiceUrl: '',
})
const busyIdentity = ref(false)

const form = reactive({
  id: '',
  name: '',
  roleType: 'protagonist',
  description: '',
  voice: '',
  coverUrl: '',
})

// 图片预览（受控，仿文生图弹窗）：封面单图 / 参考图集多图切换
const previewOpen = ref(false)
const previewImages = ref([])
const previewIndex = ref(0)
const openLightbox = (url, images = null, index = 0) => {
  if (images && images.length) {
    previewImages.value = images
    previewIndex.value = Math.max(0, Math.min(images.length - 1, index))
  } else {
    previewImages.value = [{ url, label: '' }]
    previewIndex.value = 0
  }
  previewOpen.value = true
}

// 音色试听状态
const voiceSample = ref('')
const isSpeaking = ref(false)
const currentAudio = ref(null)
const audioFileUrl = ref('')
const audioInputKey = ref(0)
const voiceBusy = ref(false)

// 预设音色标签：点击快捷填入音色描述（用户可继续改）
const VOICE_PRESETS = [
  { label: '温柔女声', text: '温柔女声，语速舒缓，语调轻柔，情绪细腻，适合讲述与抒情' },
  { label: '清冷少女', text: '清冷少女音，语速偏慢，语调平淡带疏离感，情绪内敛' },
  { label: '活力少女', text: '活力少女音，语速轻快，语调上扬，情绪饱满爱笑' },
  { label: '知性御姐', text: '知性御姐音，语速从容，语调沉稳清晰，有说服力' },
  { label: '青年男声', text: '青年男声，语速适中，语调明朗，情绪积极' },
  { label: '沉稳男声', text: '沉稳男声，语速偏慢，语调低沉有力，情绪克制' },
  { label: '磁性大叔', text: '磁性大叔音，语速缓慢，嗓音沙哑有颗粒感，情绪厚重' },
  { label: '少年音', text: '少年音，语速轻快，嗓音清亮，情绪鲜活' },
  { label: '元气小正太', text: '元气小正太音，语速快，语调跳跃，情绪外放' },
  { label: '反派阴冷', text: '反派阴冷音，语速极慢，语调低沉拖尾，情绪压迫' },
]

const resetForm = () => {
  form.id = ''
  form.name = ''
  form.roleType = 'protagonist'
  form.description = ''
  form.voice = ''
  form.coverUrl = ''
  resetVoicePreview()
}

const resetVoicePreview = () => {
  if (audioFileUrl.value) {
    URL.revokeObjectURL(audioFileUrl.value)
    audioFileUrl.value = ''
  }
  if (currentAudio.value) {
    currentAudio.value.pause()
    currentAudio.value = null
  }
  if (window.speechSynthesis) window.speechSynthesis.cancel()
  isSpeaking.value = false
  audioInputKey.value++
}

// P1 M1 角色身份卡：读取 7 字段 + 音色 URL
const loadIdentityCard = async (assetId) => {
  if (!assetId) return
  try {
    const card = await getIdentityCard(assetId)
    identityCard.loaded = true
    identityCard.faceVector = !!card.has_face_vector
    identityCard.outfit = card.outfit || ''
    identityCard.hairstyle = card.hairstyle || ''
    identityCard.bodyType = card.body_type || ''
    identityCard.consistencySentence = card.consistency_sentence || ''
    identityCard.age = card.age || ''
    identityCard.gender = card.gender || ''
    identityCard.faceFeatures = card.face_features || ''
    identityCard.voiceUrl = card.voice_url || ''
  } catch (e) {
    console.warn('load identity card failed', e)
  }
}
// 参考图集只读展示（定妆照 + 四视图；生成仍收敛在右侧「一键生成参考图」面板，此处仅查看）
const REF_KIND_LABELS = {
  standard_portrait: '基础设定图',
  styling: '定妆照',
  front_half: '正面半身',
  front_full: '正面全身',
  side_full: '侧面全身',
  back_full: '背面全身',
  overview: '总览图',
}
const refSetItems = ref([])
const refKindLabel = (k) => REF_KIND_LABELS[k] || k
const regenBusyKind = ref('')
const loadReferenceSet = async (assetId) => {
  if (!assetId) return
  try {
    const r = await getReferenceSet(assetId)
    refSetItems.value = (r && r.items) || []
  } catch (err) {
    console.warn('load reference set failed', err)
    refSetItems.value = []
  }
}

// ── 单段重生成（2026-09-18 用户指令）：参考图集每张可单独重跑；基础设定图是后续图生图链的
//    核心基准，重生成后定妆照/四视图仍基于旧基准，提示用户手动级联重跑（红线：禁自动调模型）。
const refKindHint = (k) => {
  if (k === 'standard_portrait') return '基础设定图（文生图，以当前身份卡为输入）——后续定妆照与四视图都以此为核心基准'
  if (k === 'styling') return '定妆照（图生图，以基础设定图为参考）'
  if (['front_half', 'front_full', 'side_full', 'back_full'].includes(k)) return '四视图（图生图，以定妆照为参考）'
  return ''
}
const regenRefKind = async (it) => {
  const kind = it.ref_kind
  const label = refKindLabel(kind)
  const confirm = useConfirm().open
  const alertError = useConfirm().alertError
  if (regenBusyKind.value) return
  const msg = '将重新调用' + (kind === 'standard_portrait' ? '文生图' : '图生图') + '模型生成【' + label + '】并覆盖原图。\n\n'
    + refKindHint(kind) + '。\n\n'
    + (kind === 'standard_portrait'
       ? '⚠️ 基础设定图更新后，定妆照/四视图仍基于旧基准，请随后手动重生成定妆照并依次重跑四视图。'
       : '本次生成由你手动触发（平台禁止自动调用模型）。')
  if (!await confirm({ title: '重生成「' + label + '」', message: msg, danger: false })) return
  regenBusyKind.value = kind
  // 跟随顶部创作模型条选定的生图平台/模型（与一键生成一致；避免回退旧键导致模型未开通 404）
  const t2i = settings?.modelSettings?.create?.online?.t2i || {}
  const imgCfg = t2i.provider || t2i.model
    ? { provider: t2i.provider || '', model: t2i.model || '' }
    : undefined
  try {
    await regenerateReference(props.role.id, kind, imgCfg ? { img_cfg: imgCfg } : {})
    toast('「' + label + '」已重新生成')
    if (kind === 'standard_portrait') {
      toast('基础设定图已更新——定妆照与四视图仍基于旧基准，建议重生成定妆照后依次重跑四视图')
    }
    await loadReferenceSet(props.role.id)
  } catch (e) {
    alertError({ title: '重生成失败', message: (e && e.message) || String(e) })
  } finally {
    regenBusyKind.value = ''
  }
}

// ── 参考图提示词（英/中对照 · 仅阅读，2026-09-18：提示词已全英文化）──
const prevOpen = ref(false)
const prevLoading = ref(false)
const prevError = ref('')
const prevItems = ref({})
const prevZh = ref('')
const prevNeg = ref('')
const loadPromptPreview = async (assetId) => {
  if (!assetId) return
  prevLoading.value = true
  prevError.value = ''
  try {
    const r = await getReferenceSet(assetId)
    const p = (r && r.prompt_preview) || {}
    prevItems.value = p
    const first = p && Object.values(p)[0]
    prevZh.value = (first && first.zh) || ''
    prevNeg.value = (first && first.negative) || ''
  } catch (e) {
    prevError.value = '提示词加载失败：' + e.message
  } finally {
    prevLoading.value = false
  }
}
const copyPromptText = async (txt) => {
  try { await navigator.clipboard.writeText(txt); toast('已复制') }
  catch (e) { toast('复制失败: ' + e.message) }
}

// 身份卡编辑 → 标记 dirty（自动保存/手动保存统一落库，不再有独立保存按钮）
watch(identityCard, () => { if (!suppressDirty) dirty.value = true }, { deep: true })


// 把 role 映射进表单（打开/切换角色时调用）
const loadRoleIntoForm = (r) => {
  if (!r) return
  form.id = r.id
  form.name = r.name || ''
  form.roleType = r.roleType || 'protagonist'
  const fullDesc = r.raw?.description ?? r.description ?? r.prompt ?? ''
  const parsed = splitVoice(fullDesc)
  form.description = parsed.desc
  form.voice = r.voice ?? parsed.voice ?? ''
  form.coverUrl = r.url || r.raw?.cover_url || PLACEHOLDER
  voiceSample.value = `你好，我是${form.name || '该角色'}，这是我的音色参考。`
  loadIdentityCard(r.id)
  loadReferenceSet(r.id)
  loadPromptPreview(r.id)
  prevOpen.value = false
}

watch(() => props.role, (r) => {
  suppressDirty = true
  if (r) loadRoleIntoForm(r)
  else resetForm()
  nextTick(() => { suppressDirty = false; dirty.value = false })
}, { immediate: true })

// 打开弹窗时始终用最新 role 刷新，避免残留上次编辑
watch(visible, (v) => {
  if (v) {
    suppressDirty = true
    reTab.value = 'visual'
    if (props.role) loadRoleIntoForm(props.role)
    nextTick(() => { suppressDirty = false })
    dirty.value = false
  } else {
    dirty.value = false
    resetVoicePreview()
  }
})

// 表单变更 → 标记 dirty（自动保存据此触发）
watch(form, () => { if (!suppressDirty) dirty.value = true }, { deep: true })

const onCoverUpload = async (ev) => {
  const file = ev.target.files?.[0]
  if (!file) return
  if (!file.type.startsWith('image/')) { toast('请选择图片文件'); return }
  busy.value = true
  try {
    const r = await uploadImage(file)
    form.coverUrl = r.url
    toast('角色图已更新，保存后生效')
  } catch (e) {
    toast('上传失败: ' + e.message)
  } finally {
    busy.value = false
  }
}

// 上传音色参考音频（持久化到后端；替换旧音频）
const onAudioUpload = async (ev) => {
  const file = ev.target.files?.[0]
  if (!file) return
  if (!file.type.startsWith('audio/')) { toast('请选择音频文件'); return }
  if (!form.id) { toast('请先保存角色，再上传音色音频'); return }
  if (file.size > 30 * 1024 * 1024) { toast('音频过大（限 30MB）'); return }
  voiceBusy.value = true
  try {
    const r = await uploadAssetVoice(form.id, file)
    identityCard.voiceUrl = r.voice_url || ''
    if (audioFileUrl.value) URL.revokeObjectURL(audioFileUrl.value)
    audioFileUrl.value = URL.createObjectURL(file)
    toast('音色音频已上传并保存')
  } catch (e) {
    toast('音色上传失败: ' + (e.message || e))
  } finally {
    voiceBusy.value = false
  }
}

const clearAudio = async () => {
  const confirm = useConfirm().open
  if (identityCard.voiceUrl && !await confirm({ title: '清除音色', message: '将清除已上传的音色参考音频（不影响文本描述）。确定？', danger: true })) return
  if (audioFileUrl.value) { URL.revokeObjectURL(audioFileUrl.value); audioFileUrl.value = '' }
  audioInputKey.value++
  if (form.id && identityCard.voiceUrl) {
    try { await clearAssetVoice(form.id); identityCard.voiceUrl = '' } catch (e) { toast('清除失败: ' + e.message) }
  }
}

const pickVoicePreset = (p) => {
  form.voice = p.text
  voiceSample.value = `你好，我是${form.name || '该角色'}。${p.label}，请听我的声音。`
}

// 音色试听：优先播放上传的参考音频，否则用浏览器 TTS 朗读试听文本
const playVoicePreview = () => {
  const src = audioFileUrl.value || identityCard.voiceUrl || ''
  if (src) {
    if (currentAudio.value) { currentAudio.value.pause(); currentAudio.value = null }
    const audio = new Audio(src)
    currentAudio.value = audio
    audio.onended = () => { isSpeaking.value = false; currentAudio.value = null }
    audio.onerror = () => { isSpeaking.value = false; currentAudio.value = null; toast('音频播放失败') }
    isSpeaking.value = true
    audio.play().catch(() => { isSpeaking.value = false; currentAudio.value = null })
    return
  }
  if (!window.speechSynthesis) { toast('当前浏览器不支持语音试听'); return }
  const text = (voiceSample.value || `你好，我是${form.name || '该角色'}。`).trim()
  if (!text) { toast('请先输入试听文本'); return }
  const u = new SpeechSynthesisUtterance(text)
  u.lang = 'zh-CN'
  u.onend = () => { isSpeaking.value = false }
  u.onerror = () => { isSpeaking.value = false }
  isSpeaking.value = true
  window.speechSynthesis.speak(u)
}
const stopVoicePreview = () => {
  if (currentAudio.value) {
    currentAudio.value.pause()
    currentAudio.value.currentTime = 0
    currentAudio.value = null
  }
  if (window.speechSynthesis) window.speechSynthesis.cancel()
  isSpeaking.value = false
}

// 真实持久化（不关闭弹窗，供自动保存与手动保存共用）：主表单 + 身份卡 7 字段
const persist = async () => {
  if (!form.name.trim()) { toast('角色名称不能为空'); return false }
  busy.value = true
  try {
    const fullDesc = joinVoice(form.description, form.voice)
    const body = {
      name: form.name.trim(),
      description: fullDesc,
      role_type: form.roleType,
      cover_url: form.coverUrl,
    }
    const r = await updateAsset(form.id, body)
    // 身份卡一并保存（7 字段；失败不阻断主保存，但显式提示）
    try {
      await patchIdentityCard(form.id, {
        outfit: identityCard.outfit,
        hairstyle: identityCard.hairstyle,
        body_type: identityCard.bodyType,
        consistency_sentence: identityCard.consistencySentence,
        age: identityCard.age,
        gender: identityCard.gender,
        face_features: identityCard.faceFeatures,
      })
    } catch (e) {
      toast('身份卡保存失败: ' + (e.message || e))
    }
    emit('saved', { ...props.role, name: form.name.trim(), prompt: form.description, voice: form.voice, roleType: form.roleType, url: form.coverUrl, raw: r })
    return true
  } catch (e) {
    toast('保存失败: ' + e.message)
    return false
  } finally {
    busy.value = false
  }
}
const save = async () => {
  const ok = await persist()
  if (ok) { visible.value = false; toast('角色已保存') }
}
// 自动保存：内容变更防抖落库，状态可见、失败显式提示
const { status: saveStatus } = useAutoSave({ dirty, save: persist, enabled: ref(!USE_MOCK), delay: 1500 })
// 点遮罩/ESC/× 关闭：有未保存修改则二次确认（防误关丢稿）
const beforeClose = async (done) => {
  const confirm = useConfirm().open
  if (dirty.value) {
    if (!await confirm({ title: '放弃修改', message: '角色有未保存的修改，关闭后将丢失。确定关闭？（点「取消」可继续编辑）', danger: true })) return
  }
  done()
}

const roleTypeLabel = computed(() => ASSET_ROLE_TYPE_OPTIONS.find((o) => o.value === form.roleType)?.label || form.roleType)

// 设定描述字数提示：少于 10 字提示不足以出图（基础校验）
const descLen = computed(() => (form.description || '').trim().length)
const descOk = computed(() => descLen.value >= 10)

</script>

<template>
  <el-dialog v-model="visible" title="编辑角色" width="960px" top="5vh" class="role-editor-dialog" destroy-on-close :before-close="beforeClose">
    <div class="role-editor-body" v-loading="busy">
      <!-- Tab 切换：可视化设定 / 生图参数 -->
      <div class="re-tabs">
        <button type="button" class="re-tab" :class="{ on: reTab === 'visual' }" @click="reTab = 'visual'">🎨 可视化设定</button>
        <button type="button" class="re-tab" :class="{ on: reTab === 'params' }" @click="reTab = 'params'">⚙️ 生图参数</button>
        <span class="re-tab-hint" v-if="reTab === 'params'">出图统一走右侧「一键生成参考图」；此处可查看/调整引擎与参数并重生成当前角色</span>
      </div>

      <!-- ===== Tab 1 可视化设定 ===== -->
      <div v-show="reTab === 'visual'" class="re-pane-visual">
        <div class="re-top">
          <!-- 左侧：角色大图 + 参考图集只读 -->
          <div class="re-left">
            <div class="re-cover-wrap">
              <img :src="form.coverUrl || PLACEHOLDER" class="re-cover" @error="imgError" />
              <div class="re-cover-actions">
                <label class="re-cover-btn" title="替换角色图">
                  <el-icon><Upload /></el-icon>
                  <input type="file" accept="image/*" style="display:none" @change="onCoverUpload" />
                </label>
                <button class="re-cover-btn" title="预览大图" @click="openLightbox(form.coverUrl || PLACEHOLDER)">
                  <el-icon><ZoomIn /></el-icon>
                </button>
              </div>
            </div>
            <!-- 参考图集（只读 + 单段重生成）：基础设定图/定妆照/四视图；批量生成走右侧「一键生成参考图」 -->
            <div class="re-refread" v-if="refSetItems.length">
              <div class="re-refread-title">参考图集 · {{ refSetItems.length }} 张（点击放大 · 每张可单独重生成）</div>
              <div class="re-refread-grid">
                <div class="re-refread-item" :class="{ 'is-core': it.ref_kind === 'standard_portrait' }" v-for="(it, i) in refSetItems" :key="it.ref_id || it.ref_kind" @click="openLightbox(it.image_url, refSetItems.map((x) => ({ url: x.image_url, label: refKindLabel(x.ref_kind), meta: prevItems[x.ref_kind] || null })), i)" :title="refKindLabel(it.ref_kind)">
                  <img :src="it.image_url || PLACEHOLDER" @error="imgError" />
                  <span class="re-refread-tag">{{ refKindLabel(it.ref_kind) }}</span>
                  <span class="re-refread-core" v-if="it.ref_kind === 'standard_portrait'">核心基准</span>
                  <button class="re-refread-regen" :class="{ busy: regenBusyKind === it.ref_kind }" :disabled="!!regenBusyKind" title="重生成该张（手动触发模型）" @click.stop="regenRefKind(it)">{{ regenBusyKind === it.ref_kind ? '重生成中…' : '🔁 重生成' }}</button>
                </div>
              </div>
            </div>
            <div v-else class="re-refread re-refread-empty">
              <div class="re-refread-title">参考图集 · 未生成</div>
              <p class="re-refread-tip">切到「⚙️ 生图参数」可查看/调整参数并生成当前角色的参考图。</p>
            </div>
          </div>

          <!-- 右侧：表单 + 音色 + 身份卡 -->
          <div class="re-right">
            <!-- 角色基础信息 -->
            <div class="re-base">
              <div class="re-row re-row-inline">
                <div class="re-field" style="flex:1">
                  <label class="re-label">角色名称</label>
                  <el-input v-model="form.name" placeholder="输入角色名称" clearable />
                </div>
                <div class="re-field" style="width:150px">
                  <label class="re-label">角色定位</label>
                  <el-select v-model="form.roleType" placeholder="定位" style="width:100%">
                    <el-option v-for="o in ASSET_ROLE_TYPE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                  </el-select>
                </div>
              </div>

              <div class="re-row">
                <div class="re-field-head">
                  <label class="re-label">角色设定</label>
                  <span class="re-field-hint" :class="{ bad: descLen > 0 && !descOk }">
                    {{ descLen }} 字{{ descLen > 0 && !descOk ? '（≥10 字才可稳定出图）' : '' }}
                  </span>
                </div>
                <el-input v-model="form.description" type="textarea" :rows="3" placeholder="描述角色外貌、性格、语气、背景等（≥10 字），AI 生成与分镜引用时作为提示词基础" />
              </div>

              <!-- 音色（重设计）：预设标签 + 描述 + 试听 + 持久化音频 -->
              <div class="re-voice">
                <div class="re-voice-head">
                  <label class="re-label">角色音色</label>
                  <div class="re-voice-actions">
                    <label class="re-btn-text" :key="audioInputKey">
                      <el-icon><Microphone /></el-icon> {{ identityCard.voiceUrl ? '更换音频' : '上传音频' }}
                      <input type="file" accept="audio/*" style="display:none" @change="onAudioUpload" />
                    </label>
                    <button v-if="identityCard.voiceUrl || audioFileUrl" class="re-btn-text re-btn-text-danger" @click="clearAudio">
                      <el-icon><Close /></el-icon> 清除音频
                    </button>
                    <button v-if="!isSpeaking" class="re-btn-text" @click="playVoicePreview">
                      <el-icon><VideoPlay /></el-icon> 试听
                    </button>
                    <button v-else class="re-btn-text re-btn-text-active" @click="stopVoicePreview">
                      <el-icon><VideoPause /></el-icon> 停止
                    </button>
                  </div>
                </div>
                <div class="re-voice-presets">
                  <span class="re-voice-preset" v-for="p in VOICE_PRESETS" :key="p.label" :class="{ on: form.voice === p.text }" @click="pickVoicePreset(p)">{{ p.label }}</span>
                </div>
                <el-input v-model="form.voice" type="textarea" :rows="2" placeholder="描述角色配音音色：音色定位（如温柔青年男声）、语速、语调、情绪表达、口头禅等，供 AI 配音/口播参考" />
                <div class="re-voice-sample">
                  <span class="re-voice-sample-label">试听文本</span>
                  <input v-model="voiceSample" class="re-voice-sample-input" placeholder="输入用于试听的样本文本" />
                  <span v-if="identityCard.voiceUrl" class="re-voice-hint re-voice-hint-ok">已保存参考音频（上传即持久化）</span>
                  <span v-else-if="audioFileUrl" class="re-voice-hint">本地音频已加载，保存上传后持久化</span>
                  <span v-else class="re-voice-hint">未上传音频时将使用浏览器语音合成试听</span>
                </div>
              </div>

              <!-- 身份卡（重设计）：7 字段分组 -->
              <div class="re-idcard">
                <div class="re-idcard-head">
                  <span class="re-idcard-title">角色身份卡</span>
                  <span class="re-idcard-sub" :class="{ ok: identityCard.faceVector }">{{ identityCard.faceVector ? '✓ 已锁定 512 维人脸向量' : '未提取人脸向量' }}</span>
                </div>
                <div class="re-idcard-group">
                  <div class="re-idcard-group-title">形象硬属性（出图一致性锚点）</div>
                  <div class="re-idcard-grid">
                    <div class="re-idcard-field">
                      <label class="re-label">年龄</label>
                      <el-input v-model="identityCard.age" placeholder="如：17 岁" clearable />
                    </div>
                    <div class="re-idcard-field">
                      <label class="re-label">性别</label>
                      <el-select v-model="identityCard.gender" placeholder="选择性别" style="width:100%">
                        <el-option label="女" value="女" />
                        <el-option label="男" value="男" />
                      </el-select>
                    </div>
                    <div class="re-idcard-field re-idcard-field-wide">
                      <label class="re-label">面部特征</label>
                      <el-input v-model="identityCard.faceFeatures" placeholder="如：清秀淡颜、杏眼、薄唇、灰白肤色" clearable />
                    </div>
                  </div>
                </div>
                <div class="re-idcard-group">
                  <div class="re-idcard-group-title">外观锁定</div>
                  <div class="re-idcard-grid">
                    <div class="re-idcard-field">
                      <label class="re-label">服装</label>
                      <el-input v-model="identityCard.outfit" placeholder="如：黑色校服外套，白色衬衫" clearable />
                    </div>
                    <div class="re-idcard-field">
                      <label class="re-label">发型</label>
                      <el-input v-model="identityCard.hairstyle" placeholder="如：齐肩短发，黑色" clearable />
                    </div>
                    <div class="re-idcard-field">
                      <label class="re-label">体型</label>
                      <el-input v-model="identityCard.bodyType" placeholder="如：瘦削，170cm" clearable />
                    </div>
                  </div>
                </div>
                <div class="re-idcard-group">
                  <div class="re-idcard-group-title">一致性锚点</div>
                  <div class="re-idcard-grid">
                    <div class="re-idcard-field re-idcard-field-wide">
                      <label class="re-label">一致句（默认生成，可改）</label>
                      <el-input v-model="identityCard.consistencySentence" type="textarea" :rows="2" placeholder="跨镜头一致性锚定句，链式出图会逐字写入提示词" />
                    </div>
                  </div>
                </div>
                <div class="re-idcard-tip">身份卡随「保存」一并落库；链式生成第 1 段（基础设定图）以此为准。</div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- ===== Tab 2 生图参数（查看 + 调整 + 重生成当前角色） ===== -->
      <div v-show="reTab === 'params'" class="re-pane-params">
        <div class="re-prev">
          <div class="re-prev-head" @click="prevOpen = !prevOpen">
            <span>📋 参考图提示词（英 / 中对照 · 仅阅读）</span>
            <span class="re-prev-caret">{{ prevOpen ? '▾' : '▸' }}</span>
          </div>
          <div v-if="prevOpen" class="re-prev-body">
            <div v-if="prevLoading" class="re-prev-muted">提示词加载中…</div>
            <div v-else-if="prevError" class="re-prev-muted">{{ prevError }}</div>
            <template v-else>
              <div v-for="(it, k) in prevItems" :key="k" class="re-prev-item">
                <div class="re-prev-kind">{{ refKindLabel(k) }}</div>
                <div class="re-prev-en">{{ it.prompt }}</div>
                <button class="re-prev-copy" title="复制英文提示词" @click="copyPromptText(it.prompt)">⧉</button>
              </div>
              <div v-if="prevZh" class="re-prev-block">
                <div class="re-prev-kind">中文原材料（供阅读）</div>
                <pre class="re-prev-zh">{{ prevZh }}</pre>
              </div>
              <div v-if="prevNeg" class="re-prev-block">
                <div class="re-prev-kind">负面提示词（所有段共用）</div>
                <div class="re-prev-en">{{ prevNeg }}</div>
                <button class="re-prev-copy" title="复制负面提示词" @click="copyPromptText(prevNeg)">⧉</button>
              </div>
            </template>
          </div>
        </div>
        <ReferenceGenPanel
          v-if="form.id"
          :pid="projectId"
          :asset-ids="[form.id]"
          :assets-meta="[{ id: form.id, promptLen: descLen }]"
          compact
          hide-queue
          @generated="loadReferenceSet(form.id)"
        />
        <div v-else class="re-params-empty">请先保存角色，再生成参考图。</div>
      </div>
    </div>

    <template #footer>
      <div class="re-footer">
        <div class="re-footer-right">
          <span class="re-autosave" :class="saveStatus">{{ { saving: '保存中…', saved: '已自动保存', error: '保存失败' }[saveStatus] || '自动保存开启' }}</span>
          <el-button @click="visible = false">取消</el-button>
          <el-button type="primary" :loading="busy" @click="save">保存</el-button>
        </div>
      </div>
    </template>
  </el-dialog>

  <Teleport to="body">

  <!-- 受控图片预览（仿文生图弹窗） -->
  <ImageLightbox v-model="previewOpen" :images="previewImages" :start-index="previewIndex" />
</Teleport>
</template>

<style scoped>
/* ===== 整体布局 ===== */
.role-editor-body { display: flex; flex-direction: column; height: 78vh; min-height: 520px; max-height: 860px; }

/* ===== Tab 切换 ===== */
.re-tabs { display: flex; align-items: center; gap: 6px; padding-bottom: 10px; border-bottom: 1px solid var(--line); margin-bottom: 12px; flex-shrink: 0; }
.re-tab { padding: 7px 18px; border-radius: 20px; border: 1px solid var(--line); background: transparent; color: var(--sub); font-size: 13px; cursor: pointer; transition: .15s; }
.re-tab:hover { border-color: var(--pur); color: var(--pur); }
.re-tab.on { background: var(--pur); border-color: var(--pur); color: #fff; font-weight: 600; }
.re-tab-hint { font-size: 12px; color: var(--sub); margin-left: 8px; }

/* ===== Tab1 可视化设定 ===== */
.re-pane-visual { flex: 1; min-height: 0; display: flex; }
.re-top { flex: 1; display: flex; gap: 20px; min-height: 0; overflow: hidden; }

/* ===== 左侧封面 ===== */
.re-left { flex: 0 0 260px; display: flex; flex-direction: column; min-height: 0; }
.re-cover-wrap { position: relative; width: 100%; flex: 0 0 300px; background: var(--bg-2); border-radius: 12px; overflow: hidden; border: 1px solid var(--line); }
.re-cover { width: 100%; height: 100%; object-fit: contain; background: var(--bg-2); }
.re-cover-actions { position: absolute; top: 10px; right: 10px; display: flex; gap: 8px; opacity: 0; transition: .15s; }
.re-cover-wrap:hover .re-cover-actions { opacity: 1; }
.re-cover-btn { width: 32px; height: 32px; border-radius: 8px; background: rgba(0,0,0,.55); color: #fff; border: 0; display: flex; align-items: center; justify-content: center; cursor: pointer; backdrop-filter: blur(4px); }
.re-cover-btn:hover { background: rgba(138,92,255,.9); }

/* ===== 右侧内容区（滚动） ===== */
.re-right { flex: 1; display: flex; flex-direction: column; min-width: 0; overflow-y: auto; padding-right: 4px; }
.re-base { flex-shrink: 0; }
.re-row { margin-bottom: 12px; }
.re-row-inline { display: flex; align-items: flex-end; gap: 12px; }
.re-field { display: flex; flex-direction: column; }
.re-label { display: block; font-size: 12px; color: var(--sub); margin-bottom: 6px; }
.re-field-head { display: flex; align-items: baseline; justify-content: space-between; }
.re-field-hint { font-size: 11px; color: var(--sub); }
.re-field-hint.bad { color: #ff7a7a; }

/* ===== 音色 ===== */
.re-voice { border-top: 1px dashed var(--line); padding-top: 12px; margin-bottom: 4px; }
.re-voice-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
.re-voice-actions { display: flex; align-items: center; gap: 8px; }
.re-btn-text { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--sub); background: transparent; border: 0; cursor: pointer; padding: 2px 4px; border-radius: 4px; }
.re-btn-text:hover { color: var(--pur); background: rgba(138,92,255,.1); }
.re-btn-text-active { color: #ff7a7a; }
.re-btn-text-active:hover { color: #ff4d4d; background: rgba(255,80,80,.1); }
.re-btn-text-danger:hover { color: #ff4d4d; background: rgba(255,80,80,.1); }
.re-voice-presets { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.re-voice-preset { font-size: 11.5px; padding: 3px 10px; border-radius: 12px; border: 1px solid var(--line); color: var(--sub); cursor: pointer; transition: .15s; }
.re-voice-preset:hover { border-color: var(--pur); color: var(--pur); }
.re-voice-preset.on { background: rgba(138,92,255,.16); border-color: var(--pur); color: var(--pur); }
.re-voice-sample { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
.re-voice-sample-label { font-size: 12px; color: var(--sub); white-space: nowrap; }
.re-voice-sample-input { flex: 1; background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 5px 10px; color: var(--text); font-size: 13px; }
.re-voice-sample-input:focus { outline: none; border-color: var(--pur); }
.re-voice-hint { font-size: 11px; color: var(--sub); white-space: nowrap; }
.re-voice-hint-ok { color: var(--green); }

/* ===== 身份卡（7 字段分组） ===== */
.re-idcard { margin-top: 12px; border-top: 1px dashed var(--line); padding-top: 12px; }
.re-idcard-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; }
.re-idcard-title { font-size: 14px; font-weight: 700; }
.re-idcard-sub { font-size: 11.5px; color: var(--sub); margin-left: auto; }
.re-idcard-sub.ok { color: var(--green); }
.re-idcard-group { margin-bottom: 10px; }
.re-idcard-group-title { font-size: 12px; color: var(--sub); margin-bottom: 6px; padding-left: 8px; border-left: 3px solid var(--pur); }
.re-idcard-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.re-idcard-field-wide { grid-column: 1 / -1; }
.re-idcard-tip { font-size: 11px; color: var(--sub); margin-top: 4px; }
@media (max-width: 640px) { .re-idcard-grid { grid-template-columns: 1fr; } }

/* ===== Tab2 生图参数 ===== */
.re-pane-params { flex: 1; min-height: 0; overflow-y: auto; padding-right: 4px; }
.re-params-empty { color: var(--sub); font-size: 13px; padding: 40px 0; text-align: center; }

/* ===== 提示词英/中对照（仅阅读） ===== */
.re-prev { margin-bottom: 12px; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.re-prev-head { display: flex; justify-content: space-between; align-items: center; padding: 9px 12px; font-size: 13px; font-weight: 600; background: var(--bg-2); cursor: pointer; user-select: none; }
.re-prev-caret { color: var(--sub); }
.re-prev-body { padding: 12px; max-height: 260px; overflow-y: auto; }
.re-prev-item { position: relative; padding: 7px 26px 7px 0; border-bottom: 1px dashed var(--line); }
.re-prev-item:last-of-type { border-bottom: 0; }
.re-prev-kind { font-size: 11px; color: var(--pur); font-weight: 700; margin-bottom: 3px; }
.re-prev-en { font-size: 12px; line-height: 1.55; color: var(--text); word-break: break-word; }
.re-prev-copy { position: absolute; right: 0; top: 6px; background: transparent; border: 1px solid var(--line); color: var(--sub); border-radius: 6px; font-size: 11px; padding: 2px 6px; cursor: pointer; }
.re-prev-copy:hover { border-color: var(--pur); color: var(--pur); }
.re-prev-block { margin-top: 10px; }
.re-prev-block .re-prev-kind { color: var(--green); }
.re-prev-block .re-prev-copy { top: 0; }
.re-prev-zh { font-size: 12px; line-height: 1.6; color: var(--sub); white-space: pre-wrap; word-break: break-word; margin: 4px 0 0; font-family: inherit; }
.re-prev-muted { color: var(--sub); font-size: 12px; }

/* ===== 弹窗 ===== */
.re-modal-mask { position: fixed; inset: 0; background: rgba(0,0,0,.7); display: flex; align-items: center; justify-content: center; z-index: 3000; }
.re-preview-box { display: flex; align-items: center; justify-content: center; max-width: 95vw; max-height: 95vh; }
.re-preview-box img { display: block; width: auto; height: auto; max-width: 95vw; max-height: 95vh; object-fit: contain; border-radius: 12px; }

/* ===== 底部操作栏 ===== */
.re-footer { display: flex; justify-content: space-between; align-items: center; width: 100%; }
.re-footer-right { display: flex; gap: 10px; align-items: center; }
.re-autosave { font-size: 12px; color: var(--sub); }
.re-autosave.saved { color: var(--green); }
.re-autosave.error { color: #ff7a7a; }

.re-refread { flex: 1; min-height: 0; margin-top: 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--bg-2); padding: 10px; overflow-y: auto; }
.re-refread-title { font-size: 12px; color: var(--sub); margin-bottom: 8px; }
.re-refread-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
.re-refread-item { position: relative; border-radius: 8px; overflow: hidden; cursor: zoom-in; border: 1px solid var(--line); background: var(--bg-2); }
.re-refread-item img { width: 100%; aspect-ratio: 3 / 4; object-fit: cover; display: block; }
.re-refread-item:hover { border-color: var(--pur); }
.re-refread-tag { position: absolute; left: 0; bottom: 0; right: 0; padding: 2px 6px; font-size: 11px; color: #fff; background: rgba(0,0,0,.55); text-align: center; }
.re-refread-item.is-core { border-color: var(--pur); box-shadow: 0 0 0 1px var(--pur) inset; }
.re-refread-core { position: absolute; top: 4px; left: 4px; padding: 1px 6px; font-size: 10px; color: #fff; background: var(--pur); border-radius: 6px; z-index: 2; }
.re-refread-regen { position: absolute; top: 4px; right: 4px; z-index: 2; padding: 3px 8px; font-size: 11px; color: #fff; background: rgba(0,0,0,.55); border: 1px solid rgba(255,255,255,.35); border-radius: 8px; cursor: pointer; opacity: 0; transition: opacity .15s; }
.re-refread-item:hover .re-refread-regen { opacity: 1; }
.re-refread-regen:hover { background: var(--pur); border-color: var(--pur); }
.re-refread-regen.busy { opacity: 1; cursor: wait; background: var(--pur); }
.re-refread-empty { display: flex; flex-direction: column; justify-content: center; align-items: center; }
.re-refread-tip { font-size: 12px; color: var(--sub); line-height: 1.6; text-align: center; padding: 4px 10px; }
</style>

<style>
.role-editor-dialog .el-dialog__body { padding-top: 6px; }
</style>
