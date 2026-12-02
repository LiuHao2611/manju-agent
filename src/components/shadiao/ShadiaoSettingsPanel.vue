<script setup>
// 设置（设计文档 §3.6）：素材根目录（只读）、配音音色、语速、默认时长、前缀、AI 标识、数据导出/清空
import { ref } from 'vue'
import { useConfirm } from '../../composables/useConfirm'
import { shadiaoSettings, exportAllData, clearLocalData } from '../../composables/useShadiaoData'
import { SHADIAO_VOICES, SHADIAO_VOICE_FX } from '../../data/voiceOptions'

const confirm = useConfirm()
const busy = ref(false)

async function onExport() {
  busy.value = true
  try {
    exportAllData()
    await confirm.alertInfo({ title: '已导出', message: '本地数据已导出为 JSON 备份文件（含用户素材/分镜/设置/完成度/收藏/发布勾选）。' })
  } finally { busy.value = false }
}

async function onClear() {
  const ok = await confirm.open({ title: '清空本地数据', message: '将清空：用户素材、分镜草稿、设置、向导完成度、收藏、发布勾选。种子素材清单不受影响。确定清空？', danger: true })
  if (!ok) return
  clearLocalData()
  await confirm.alertInfo({ title: '已清空', message: '本地数据已清空（浏览器刷新后生效）。' })
}
</script>

<template>
  <div class="sd-settings">
    <div class="sd-set-grid">
      <section class="sd-panel">
        <h3>⚙️ 基础设置</h3>
        <div class="sd-set-row">
          <label>素材根目录</label>
          <el-input v-model="shadiaoSettings.rootDir" placeholder="V0.2 起用于本地素材扫描入库（当前只读登记）" disabled />
          <span class="sd-set-hint">V0.1 为只读展示；V0.2 素材清洗入库时开放</span>
        </div>
        <div class="sd-set-row">
          <label>默认配音音色</label>
          <el-select v-model="shadiaoSettings.defaultVoice" style="width:280px">
            <el-option v-for="v in SHADIAO_VOICES" :key="v.id" :value="v.id" :label="v.label" />
          </el-select>
        </div>
        <div class="sd-set-row">
          <label>TTS 估算语速（字/秒）</label>
          <el-input-number v-model="shadiaoSettings.cps" :min="1" :max="12" :step="0.5" />
        </div>
        <div class="sd-set-row">
          <label>默认镜头时长（秒）</label>
          <el-input-number v-model="shadiaoSettings.defaultDur" :min="0.5" :max="30" :step="0.5" />
        </div>
        <div class="sd-set-row">
          <label>文件名前缀</label>
          <el-input v-model="shadiaoSettings.prefix" style="width:160px" placeholder="sha_" />
        </div>
        <div class="sd-set-row">
          <label>简介标注 AI 生成</label>
          <el-switch v-model="shadiaoSettings.aiMark" />
          <span class="sd-set-hint">导出简介模板时自动附带「AI 生成/剪辑」标识（国内平台要求）</span>
        </div>
      </section>

      <section class="sd-panel">
        <h3>🗣 配音音色速查</h3>
        <div class="sd-voice-list">
          <div v-for="v in SHADIAO_VOICES" :key="v.id" class="sd-voice" :class="{ cur: v.id === shadiaoSettings.defaultVoice }">
            <b>{{ v.label }}</b><code>{{ v.id }}</code>
          </div>
        </div>
        <h3 class="sd-sub-h">🎤 变声套路（Audacity/FFmpeg）</h3>
        <div class="sd-voice-list">
          <div v-for="f in SHADIAO_VOICE_FX" :key="f.name" class="sd-voice small">
            <b>{{ f.name }}</b><code>{{ f.cmd }}</code>
          </div>
        </div>
      </section>
    </div>

    <section class="sd-panel">
      <h3>💾 数据管理</h3>
      <div class="sd-set-actions">
        <button class="sd-btn primary" :disabled="busy" @click="onExport">⬇ 导出全部本地数据（JSON 备份）</button>
        <button class="sd-btn danger" @click="onClear">🗑 清空本地数据</button>
        <span class="sd-set-hint">数据仅存本地浏览器 localStorage；种子素材清单为只读内置数据，不随导出/清空变动</span>
      </div>
    </section>
  </div>
</template>

<style scoped>
.sd-settings { display: flex; flex-direction: column; gap: 12px; }
.sd-set-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; align-items: start; }
@media (max-width: 1100px) { .sd-set-grid { grid-template-columns: 1fr; } }
.sd-panel { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 14px 16px; }
.sd-panel h3 { margin: 0 0 12px; font-size: 14px; }
.sd-sub-h { margin-top: 16px; }
.sd-set-row { display: flex; align-items: center; gap: 12px; margin-bottom: 12px; flex-wrap: wrap; }
.sd-set-row label { width: 140px; font-size: 12px; color: var(--sub); flex-shrink: 0; }
.sd-set-hint { font-size: 11px; color: var(--sub); opacity: .85; }
.sd-voice-list { display: flex; flex-direction: column; gap: 5px; max-height: 300px; overflow-y: auto; }
.sd-voice { display: flex; justify-content: space-between; gap: 10px; align-items: center; padding: 4px 8px; border-radius: 7px; font-size: 12px; }
.sd-voice:hover { background: rgba(138, 92, 255, .07); }
.sd-voice.cur { background: rgba(138, 92, 255, .12); border: 1px solid rgba(138, 92, 255, .3); }
.sd-voice.small { font-size: 11px; }
.sd-voice code { color: var(--green); font-size: 11px; overflow-wrap: anywhere; text-align: right; }
.sd-set-actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.sd-btn { border-radius: 8px; padding: 7px 15px; font-size: 12.5px; cursor: pointer; border: none; }
.sd-btn.primary { background: var(--grad); color: #fff; }
.sd-btn.danger { background: rgba(255, 77, 141, .12); color: var(--pink); border: 1px solid rgba(255, 77, 141, .4); }
</style>
