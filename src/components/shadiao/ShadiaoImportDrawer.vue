<script setup>
// 素材导入登记（设计文档 §3.2）：拖拽/选择图片 → 填元信息 → 登记进用户素材（仅本地，零后端）
import { reactive, ref, computed } from 'vue'
import { useConfirm } from '../../composables/useConfirm'
import { addUserAsset, LICENSE_OPTIONS } from '../../composables/useShadiaoData'
import { SHADIAO_CATEGORIES } from '../../data/shadiaoAssets'

const props = defineProps({ modelValue: { type: Boolean, default: false } })
const emit = defineEmits(['update:modelValue', 'added'])

const confirm = useConfirm()
const fileInput = ref(null)
const previewUrl = ref('')
const fileSize = ref(0)

const form = reactive({ name: '', category: 'role', license: 'cc0', licenseNote: '', source: '', tagsText: '', emoji: '🧃' })

const catOptions = computed(() => SHADIAO_CATEGORIES.map((c) => ({ value: c.key, label: `${c.icon} ${c.label}` })))

function onFile(e) {
  const f = e.target.files && e.target.files[0]
  if (!f) return
  fileSize.value = Math.round(f.size / 1024)
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = URL.createObjectURL(f)
  if (!form.name) form.name = f.name.replace(/\.[^.]+$/, '')
}

async function onSave() {
  if (!form.name.trim()) return confirm.alertError({ title: '登记失败', message: '请填写素材名称。' })
  if (!form.category) return confirm.alertError({ title: '登记失败', message: '请选择分类。' })
  if (form.license === 'learning-only') {
    const ok = await confirm.open({ title: '仅学习素材', message: '「仅学习」素材默认在素材库隐藏（避免误用商用），确定登记吗？', danger: false })
    if (!ok) return
  }
  const asset = addUserAsset({
    name: form.name.trim(), category: form.category, license: form.license,
    licenseNote: form.licenseNote || (form.license === 'self-made' ? '自制' : ''),
    source: form.source || '', tags: form.tagsText.split(/[\s,，]+/).filter(Boolean),
    emoji: form.emoji || '🧃', file: previewUrl.value ? previewUrl.value : '',
  })
  if (!asset) return confirm.alertError({ title: '登记失败', message: '登记失败：请检查名称/分类/授权类型。' })
  await confirm.alertInfo({ title: '已登记', message: `素材「${asset.name}」已加入用户素材库（仅保存在本地浏览器）。` })
  form.name = ''; form.source = ''; form.tagsText = ''; form.licenseNote = ''
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  emit('added', asset)
  emit('update:modelValue', false)
}
</script>

<template>
  <el-drawer :model-value="modelValue" title="登记新素材" size="480px" @close="emit('update:modelValue', false)" class="sd-drawer">
    <div class="sd-drop" @click="fileInput.click()" @dragover.prevent @drop.prevent="onFile($event)">
      <input ref="fileInput" type="file" accept="image/*,audio/*" style="display:none" @change="onFile" />
      <img v-if="previewUrl" :src="previewUrl" class="sd-preview" alt="preview" />
      <div v-else class="sd-drop-txt">
        <div class="sd-drop-ic">🖼</div>
        <div>点击或拖入素材图片 / 音频</div>
        <div class="sd-drop-sub">登记仅保存引用与元信息到本地；后续替换为素材库目录文件</div>
      </div>
    </div>

    <div class="sd-form">
      <label>名称 *</label>
      <input v-model="form.name" class="sd-input" placeholder="如：Q版保安·圆帽" />

      <label>分类 *</label>
      <el-select v-model="form.category" style="width:100%">
        <el-option v-for="o in catOptions" :key="o.value" :value="o.value" :label="o.label" />
      </el-select>

      <label>授权类型 *</label>
      <el-select v-model="form.license" style="width:100%">
        <el-option v-for="o in LICENSE_OPTIONS" :key="o.value" :value="o.value" :label="o.label" />
      </el-select>
      <input v-if="form.license !== 'self-made'" v-model="form.licenseNote" class="sd-input" placeholder="授权备注/来源协议（如 Openclipart CC0）" />

      <label>来源（URL / 出处）</label>
      <input v-model="form.source" class="sd-input" placeholder="https://…" />

      <label>标签（空格/逗号分隔）</label>
      <input v-model="form.tagsText" class="sd-input" placeholder="如：打斗 fx-打斗 道具" />

      <label>无图占位表情</label>
      <input v-model="form.emoji" class="sd-input" maxlength="4" placeholder="🧃" />
    </div>

    <div class="sd-actions">
      <button class="sd-btn primary" @click="onSave">✅ 登记入库</button>
      <button class="sd-btn ghost" @click="emit('update:modelValue', false)">取消</button>
    </div>
  </el-drawer>
</template>

<style scoped>
.sd-drop { border: 1.5px dashed var(--line); border-radius: 10px; min-height: 150px; display: flex; align-items: center; justify-content: center; cursor: pointer; background: var(--panel); }
.sd-drop:hover { border-color: var(--pink); }
.sd-preview { max-width: 100%; max-height: 220px; object-fit: contain; }
.sd-drop-txt { text-align: center; color: var(--sub); font-size: 13px; }
.sd-drop-ic { font-size: 34px; margin-bottom: 4px; }
.sd-drop-sub { font-size: 11px; margin-top: 6px; opacity: .8; }
.sd-form { margin-top: 16px; display: flex; flex-direction: column; gap: 8px; }
.sd-form label { font-size: 12px; color: var(--sub); margin-top: 6px; }
.sd-input { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; color: var(--txt); padding: 8px 10px; font-size: 13px; }
.sd-input:focus { outline: none; border-color: var(--pink); }
.sd-actions { margin-top: 20px; display: flex; gap: 10px; }
.sd-btn { border-radius: 8px; padding: 8px 16px; font-size: 13px; cursor: pointer; border: none; }
.sd-btn.primary { background: var(--grad); color: #fff; }
.sd-btn.ghost { background: transparent; color: var(--sub); border: 1px solid var(--line); }
</style>
