<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { updateAsset, deleteAsset, importScene, importProp, getReferenceSet } from '../api'
import { toast } from '../store'
import { useConfirm } from '../composables/useConfirm'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  asset: { type: Object, default: null },
  projectId: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'saved', 'preview'])

const confirm = useConfirm().open
const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v),
})
const PLACEHOLDER = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'><defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'><stop offset='0%25' stop-color='%2320242e'/><stop offset='100%25' stop-color='%233a3f4d'/></linearGradient></defs><rect width='200' height='200' fill='url(%23g)'/><text x='50%25' y='55%25' dominant-baseline='middle' text-anchor='middle' fill='%236b7283' font-size='70'>🖼️</text></svg>"
const TYPE_LABEL = { scene: '场景', prop: '道具' }

const busy = ref(false)
const form = reactive({ id: '', name: '', prompt: '', type: '', isGlobal: false, url: '', tags: [] })

// ── 参考图提示词（英/中对照 · 仅阅读，2026-09-18：提示词已全英文化，此处给用户中文对照）──
const prevOpen = ref(false)
const prevLoading = ref(false)
const prevError = ref('')
const prevItems = ref({})
const prevZh = ref('')
const prevNeg = ref('')
const SCENE_KIND_LABELS = {
  standard_portrait: '基础全景', styling: '中全景', front_half: '中景·重点元素',
  front_full: '全景全貌', side_full: '侧面机位', back_full: '背面机位', overview: '总览图',
}
const PROP_KIND_LABELS = {
  standard_portrait: '正面主图', styling: '3/4 视角', front_half: '正面细节特写',
  front_full: '正面全貌', side_full: '侧面', back_full: '背面', overview: '总览图',
}
const labelOf = (k) => (form.type === 'scene' ? SCENE_KIND_LABELS : PROP_KIND_LABELS)[k] || k
const refItems = ref([])
const refLoading = ref(false)
const refImages = computed(() => refItems.value.map((it) => ({
  url: it.image_url,
  label: labelOf(it.ref_kind),
  meta: prevItems.value[it.ref_kind] || null,
})))
const previewPayload = (url, index = 0) => ({
  url,
  images: refImages.value.length ? refImages.value : [url],
  index: refImages.value.length ? index : 0,
})

const loadPreview = async () => {
  if (!form.id || form.type === 'role') return
  prevLoading.value = true
  prevError.value = ''
  try {
    const r = await getReferenceSet(form.id)
    const p = (r && r.prompt_preview) || {}
    prevItems.value = p
    refItems.value = (r && Array.isArray(r.items)) ? r.items : []
    refLoading.value = false
    const first = p && Object.values(p)[0]
    prevZh.value = (first && first.zh) || ''
    prevNeg.value = (first && first.negative) || ''
  } catch (e) {
    prevError.value = '提示词加载失败：' + e.message
  } finally {
    prevLoading.value = false
  }
}

const copyText = async (txt) => {
  try { await navigator.clipboard.writeText(txt); toast('已复制') }
  catch (e) { toast('复制失败: ' + e.message) }
}

watch(() => props.modelValue, (v) => {
  if (v && props.asset) {
    form.id = props.asset.id
    form.name = props.asset.name
    form.prompt = props.asset.prompt || ''
    form.type = props.asset.type
    form.isGlobal = props.asset.isGlobal
    form.url = props.asset.url
    form.tags = props.asset.tags || []
    prevOpen.value = false
    refItems.value = []
    loadPreview()
  }
})

const imgError = (e) => {
  const t = e && e.target
  if (t && t.src !== PLACEHOLDER) { t.onerror = null; t.src = PLACEHOLDER }
}

const save = async () => {
  if (form.isGlobal) { toast('全集资产请切到「本集」后编辑'); return }
  if (!form.name.trim()) { toast('名称不可为空'); return }
  if (!(form.prompt || '').trim()) toast.warn('未填写提示词/描述，卡片将显示「提示词缺失」；建议补齐后再保存')
  busy.value = true
  try {
    const r = await updateAsset(form.id, { name: form.name.trim(), description: form.prompt })
    toast('已保存')
    const updated = (r && r.asset) ? r.asset : { id: form.id, name: form.name, description: form.prompt }
    emit('saved', updated)
  } catch (e) {
    toast('保存失败: ' + e.message)
  } finally {
    busy.value = false
  }
}

const doReuse = async () => {
  if (!form.id) return
  busy.value = true
  try {
    const r = form.type === 'scene'
      ? await importScene(form.id, props.projectId)
      : await importProp(form.id, props.projectId)
    toast('已复用「' + (r?.name || form.name) + '」到本集')
    emit('saved', { _reused: true, id: form.id })
    visible.value = false
  } catch (e) {
    toast('复用失败: ' + e.message)
  } finally {
    busy.value = false
  }
}

const doDelete = async () => {
  if (!await confirm({ title: '删除资产', message: '确定删除「' + form.name + '」？\n关联的分镜 @引用 将失效。', danger: true })) return
  busy.value = true
  try {
    await deleteAsset(form.id)
    toast('已删除')
    emit('saved', { deleted: true, id: form.id })
    visible.value = false
  } catch (e) {
    toast('删除失败: ' + e.message)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="modal-mask" v-if="visible" @click="visible = false">
    <div class="modal-box wide ad-modal" @click.stop>
      <h3>{{ TYPE_LABEL[form.type] || '资产' }} · {{ form.name }}</h3>
      <div class="ad-body">
        <div class="ad-cover">
          <img :src="form.url || PLACEHOLDER" @error="imgError" @click="emit('preview', previewPayload(form.url))" />
        </div>
        <div class="ad-fields">
          <label class="lbl">名称（分镜 @引用 锚点）</label>
          <input class="input" v-model="form.name" :disabled="form.isGlobal" placeholder="资产名称" />
          <label class="lbl">提示词 / 描述（用于分镜生成）</label>
          <textarea class="input ad-text" v-model="form.prompt" :disabled="form.isGlobal" placeholder="提示词 / 描述…"></textarea>
          <div v-if="form.tags.length" class="ad-tags">
            <span v-for="t in form.tags" :key="t" class="asset-tag">{{ t }}</span>
          </div>
          <p v-if="form.isGlobal" class="muted ad-note">全集资产为跨项目共享，请切到「本集」后再编辑 / 删除。</p>
        </div>
      </div>

      <div class="ad-refs">
        <div class="ad-refs-head">🎞️ 参考图集（{{ refItems.length }} 张 · 点击查看大图）</div>
        <div v-if="refLoading" class="muted">参考图加载中…</div>
        <div v-else-if="!refItems.length" class="muted">暂无参考图（可在资产运营右侧面板一键生成）</div>
        <div v-else class="ad-refs-grid">
          <div v-for="(it, i) in refItems" :key="it.ref_kind" class="ad-ref-cell" @click="emit('preview', previewPayload(it.image_url, i))">
            <img :src="it.image_url" :alt="labelOf(it.ref_kind)" @error="imgError" />
            <span class="ad-ref-tag">{{ labelOf(it.ref_kind) }}</span>
          </div>
        </div>
      </div>

      <div class="ad-preview">
        <div class="ad-prev-head" @click="prevOpen = !prevOpen">
          <span>📋 参考图提示词（英 / 中对照 · 仅阅读）</span>
          <span class="ad-prev-caret">{{ prevOpen ? '▾' : '▸' }}</span>
        </div>
        <div v-if="prevOpen" class="ad-prev-body">
          <div v-if="prevLoading" class="muted">提示词加载中…</div>
          <div v-else-if="prevError" class="muted">{{ prevError }}</div>
          <template v-else>
            <div v-for="(it, k) in prevItems" :key="k" class="ad-prev-item">
              <div class="ad-prev-kind">{{ labelOf(k) }}</div>
              <div class="ad-prev-en">{{ it.prompt }}</div>
              <button class="ad-copy" title="复制英文提示词" @click="copyText(it.prompt)">⧉</button>
            </div>
            <div v-if="prevZh" class="ad-prev-block">
              <div class="ad-prev-kind">中文原材料（供阅读）</div>
              <pre class="ad-prev-zh">{{ prevZh }}</pre>
            </div>
            <div v-if="prevNeg" class="ad-prev-block">
              <div class="ad-prev-kind">负面提示词（所有段共用）</div>
              <div class="ad-prev-en">{{ prevNeg }}</div>
              <button class="ad-copy" title="复制负面提示词" @click="copyText(prevNeg)">⧉</button>
            </div>
          </template>
        </div>
      </div>

      <div class="modal-acts">
        <button class="btn sm" @click="emit('preview', previewPayload(form.url))">预览大图</button>
        <button v-if="form.isGlobal" class="btn sm" :disabled="busy" @click="doReuse">复用至本集</button>
        <button v-else class="btn sm ghost" :disabled="busy" @click="doDelete">删除</button>
        <button v-if="!form.isGlobal" class="btn sm" :disabled="busy" title="保存修改（提示词为空将红标提示词缺失）" @click="save">保存</button>
        <button class="btn sm ghost" @click="visible = false">关闭</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.modal-mask { position: fixed; inset: 0; background: rgba(0,0,0,.7); display: flex; align-items: center; justify-content: center; z-index: 60; }
.modal-box { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 20px; width: 360px; max-height: 88vh; overflow-y: auto; }
.modal-box.wide { width: 760px; }
.modal-box h3 { margin: 0 0 16px; font-size: 16px; }
.ad-body { display: flex; gap: 18px; }
.ad-cover { width: 260px; flex: 0 0 260px; aspect-ratio: 1; background: var(--bg-2); border-radius: 12px; overflow: hidden; }
.ad-cover img { width: 100%; height: 100%; object-fit: cover; cursor: zoom-in; }
.ad-fields { flex: 1; display: flex; flex-direction: column; }
.lbl { display: block; font-size: 12px; color: var(--sub); margin: 10px 0 4px; }
.lbl:first-child { margin-top: 0; }
.input { width: 100%; background: var(--bg-2); color: var(--txt); border: 1px solid var(--line); border-radius: 6px; padding: 6px 8px; font-size: 13px; margin-bottom: 4px; outline: none; }
.input:focus { border-color: var(--pur); }
.ad-text { min-height: 110px; resize: vertical; line-height: 1.5; }
.ad-tags { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
.asset-tag { font-size: 10px; padding: 2px 8px; border-radius: 10px; background: var(--bg-2); color: var(--sub); border: 1px solid var(--line); }
.muted { color: var(--sub); font-size: 13px; }
.ad-note { margin-top: 12px; }
.ad-refs { margin-top: 14px; }
.ad-refs-head { font-size: 13px; font-weight: 600; margin-bottom: 8px; }
.ad-refs-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.ad-ref-cell { position: relative; aspect-ratio: 16/9; border-radius: 8px; overflow: hidden; background: var(--bg-2); cursor: zoom-in; border: 1px solid var(--line); }
.ad-ref-cell img { width: 100%; height: 100%; object-fit: cover; display: block; }
.ad-ref-cell:hover { border-color: var(--pur); }
.ad-ref-tag { position: absolute; left: 4px; bottom: 4px; font-size: 10px; background: rgba(0,0,0,.55); color: #fff; padding: 1px 6px; border-radius: 6px; }
.ad-preview { margin-top: 14px; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.ad-prev-head { display: flex; justify-content: space-between; align-items: center; padding: 9px 12px; font-size: 13px; font-weight: 600; background: var(--bg-2); cursor: pointer; user-select: none; }
.ad-prev-caret { color: var(--sub); }
.ad-prev-body { padding: 12px; max-height: 300px; overflow-y: auto; }
.ad-prev-item { position: relative; padding: 7px 26px 7px 0; border-bottom: 1px dashed var(--line); }
.ad-prev-item:last-of-type { border-bottom: 0; }
.ad-prev-kind { font-size: 11px; color: var(--pur); font-weight: 700; margin-bottom: 3px; }
.ad-prev-en { font-size: 12px; line-height: 1.55; color: var(--txt); word-break: break-word; }
.ad-copy { position: absolute; right: 0; top: 6px; background: transparent; border: 1px solid var(--line); color: var(--sub); border-radius: 6px; font-size: 11px; padding: 2px 6px; cursor: pointer; }
.ad-copy:hover { border-color: var(--pur); color: var(--pur); }
.ad-prev-block { margin-top: 10px; }
.ad-prev-block .ad-prev-kind { color: var(--green); }
.ad-prev-block .ad-copy { top: 0; }
.ad-prev-zh { font-size: 12px; line-height: 1.6; color: var(--sub); white-space: pre-wrap; word-break: break-word; margin: 4px 0 0; font-family: inherit; }
.modal-acts { display: flex; justify-content: flex-end; gap: 10px; margin-top: 16px; }
.btn { border: 0; border-radius: 10px; padding: 6px 12px; font-size: 12px; cursor: pointer; }
.btn.sm { font-size: 12px; padding: 5px 10px; }
.btn:not(.ghost) { background: var(--grad); color: #fff; font-weight: 700; }
.btn.ghost { background: transparent; border: 1px solid var(--line); color: var(--sub); }
.btn.ghost:hover { border-color: var(--pink); color: var(--pink); }
</style>
