<script setup>
// 分镜行编辑表格（设计文档 §3.3）：10 列行内编辑 + 行操作 + @素材引用（单元格内悬停预览 + 插入）+ 行校验
import { ref, computed } from 'vue'
import { SHOT_OPTIONS, EFFECT_OPTIONS, shadiaoAllAssets, parseRefs, findAssetByName } from '../../composables/useShadiaoData'
import ShadiaoAssetDetailDrawer from './ShadiaoAssetDetailDrawer.vue'

const props = defineProps({ rows: { type: Array, default: () => [] } })
const emit = defineEmits(['change'])

const detailAsset = ref(null)
const picker = ref({ open: false, row: null, field: '' })
const pickSel = ref('')

const assetOptions = computed(() => shadiaoAllAssets.value.map((a) => ({ value: a.name, label: `${a.icon || '🧃'} ${a.name}` })))

// 某字段引用的素材（悬停浮层数据源）
function rowRefs(row, field) {
  const text = { desc: row.desc, chars: (row.chars || []).join(' '), sfx: (row.sfx || []).join(' '), bgm: row.bgm }[field]
  if (!text) return []
  return parseRefs(text).map((n) => ({ name: n, asset: findAssetByName(n) })).filter((x) => x.asset)
}

function openPicker(row, field) {
  picker.value = { open: true, row, field }
  pickSel.value = ''
}
function confirmPick() {
  if (!pickSel.value || !picker.value.row) return
  const { row, field } = picker.value
  if (field === 'chars') row.chars.push(pickSel.value)
  else if (field === 'sfx') row.sfx.push(pickSel.value)
  else row[field] = (String(row[field] || '') + (row[field] ? ' ' : '') + '@' + pickSel.value).trim()
  emit('change')
  picker.value.open = false
}

function isInvalid(row) {
  const d = Number(row.dur)
  return (!String(row.desc || '').trim() && !String(row.lines || '').trim()) || !(Number.isFinite(d) && d > 0)
}

// 数组字段 ↔ 文本桥接：chars/sfx/expressions 在数据层保持数组（CSV 导出/引用解析依赖），
// 输入框只读写字符串视图，避免 v-model 直接把数组覆盖成字符串（数据模型被破坏的根治）。
function tagsToText(tags, sep = ' ') {
  return (tags || []).join(sep)
}
function textToTags(text, sep = ' ') {
  const re = sep === '|' ? /[|，,]+/ : /[\s|，,]+/
  return String(text || '').split(re).map((s) => s.trim()).filter(Boolean)
}

function move(idx, dir) {
  const r = props.rows
  const j = idx + dir
  if (j < 0 || j >= r.length) return
  const t = r[idx]
  r[idx] = r[j]
  r[j] = t
  emit('change')
}
function del(idx) {
  props.rows.splice(idx, 1)
  emit('change')
}
function dup(idx) {
  props.rows.splice(idx + 1, 0, JSON.parse(JSON.stringify(props.rows[idx])))
  emit('change')
}
</script>

<template>
  <div class="sd-table-wrap">
    <table class="sd-table">
      <thead>
        <tr>
          <th class="c-no">镜号</th>
          <th class="c-shot">景别</th>
          <th class="c-desc">画面描述</th>
          <th class="c-chars">角色</th>
          <th class="c-expr">表情动作</th>
          <th class="c-lines">台词</th>
          <th class="c-sfx">音效</th>
          <th class="c-bgm">BGM</th>
          <th class="c-dur">时长(s)</th>
          <th class="c-effect">转场</th>
          <th class="c-ops">操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, i) in rows" :key="i" :class="{ invalid: isInvalid(row) }">
          <td class="c-no">{{ row.shotNo || i + 1 }}</td>
          <td class="c-shot">
            <select v-model="row.shot" class="sd-inp">
              <option v-for="o in SHOT_OPTIONS" :key="o" :value="o">{{ o }}</option>
            </select>
          </td>
          <td class="c-desc">
            <div class="sd-cell">
              <textarea v-model="row.desc" rows="2" class="sd-inp" placeholder="画面内容（可用 @素材名 引用）"></textarea>
              <button class="sd-ref-btn" title="插入素材引用" @click="openPicker(row, 'desc')">@</button>
              <div v-if="rowRefs(row, 'desc').length" class="sd-hint">
                <div v-for="r in rowRefs(row, 'desc')" :key="r.name" class="sd-hint-line" @click.stop="detailAsset = r.asset">
                  <span class="sd-hint-name">@{{ r.name }}</span><span class="sd-hint-meta">{{ r.asset.category }}</span>
                </div>
              </div>
            </div>
          </td>
          <td class="c-chars">
            <div class="sd-cell">
              <input :value="tagsToText(row.chars)" class="sd-inp sd-chars-inp" placeholder="多个用空格分隔" @input="row.chars = textToTags($event.target.value)" />
              <button class="sd-ref-btn" title="插入素材引用" @click="openPicker(row, 'chars')">@</button>
              <div v-if="rowRefs(row, 'chars').length" class="sd-hint">
                <div v-for="r in rowRefs(row, 'chars')" :key="r.name" class="sd-hint-line" @click.stop="detailAsset = r.asset">
                  <span class="sd-hint-name">@{{ r.name }}</span><span class="sd-hint-meta">{{ r.asset.category }}</span>
                </div>
              </div>
            </div>
          </td>
          <td class="c-expr"><input :value="tagsToText(row.expressions)" class="sd-inp" placeholder="表情/动作" @input="row.expressions = textToTags($event.target.value)" /></td>
          <td class="c-lines"><textarea v-model="row.lines" rows="2" class="sd-inp" placeholder="台词（≤30 字更自然）"></textarea></td>
          <td class="c-sfx">
            <div class="sd-cell">
              <input :value="tagsToText(row.sfx, '|')" class="sd-inp sd-sfx-inp" placeholder="音效用 | 分隔" @input="row.sfx = textToTags($event.target.value, '|')" />
              <button class="sd-ref-btn" title="插入素材引用" @click="openPicker(row, 'sfx')">@</button>
              <div v-if="rowRefs(row, 'sfx').length" class="sd-hint">
                <div v-for="r in rowRefs(row, 'sfx')" :key="r.name" class="sd-hint-line" @click.stop="detailAsset = r.asset">
                  <span class="sd-hint-name">@{{ r.name }}</span><span class="sd-hint-meta">{{ r.asset.category }}</span>
                </div>
              </div>
            </div>
          </td>
          <td class="c-bgm"><input v-model="row.bgm" class="sd-inp" placeholder="BGM 素材名" /></td>
          <td class="c-dur"><input v-model.number="row.dur" type="number" min="0.5" step="0.5" class="sd-inp" /></td>
          <td class="c-effect">
            <select v-model="row.effect" class="sd-inp">
              <option v-for="o in EFFECT_OPTIONS" :key="o" :value="o">{{ o }}</option>
            </select>
          </td>
          <td class="c-ops">
            <div class="sd-ops">
              <button title="上移" @click="move(i, -1)">↑</button>
              <button title="下移" @click="move(i, 1)">↓</button>
              <button title="复制本行" @click="dup(i)">⧉</button>
              <button title="删除本行" class="del" @click="del(i)">✕</button>
            </div>
          </td>
        </tr>
      </tbody>
    </table>

    <el-dialog :model-value="picker.open" title="插入素材引用" width="360px" @close="picker.open = false">
      <el-select v-model="pickSel" filterable placeholder="搜索素材名称" style="width:100%">
        <el-option v-for="o in assetOptions" :key="o.value" :value="o.value" :label="o.label" />
      </el-select>
      <template #footer>
        <button class="sd-dlg-btn ghost" @click="picker.open = false">取消</button>
        <button class="sd-dlg-btn primary" @click="confirmPick">插入 @引用</button>
      </template>
    </el-dialog>

    <ShadiaoAssetDetailDrawer :asset="detailAsset" @close="detailAsset = null" />
  </div>
</template>

<style scoped>
.sd-table-wrap { position: relative; overflow-x: auto; }
.sd-table { width: 100%; border-collapse: collapse; min-width: 1180px; }
.sd-table th { position: sticky; top: 0; background: var(--panel); color: var(--sub); font-size: 11px; font-weight: 600; padding: 7px 8px; border-bottom: 1px solid var(--line); text-align: left; white-space: nowrap; z-index: 1; }
.sd-table td { border-bottom: 1px solid var(--line); padding: 5px 6px; vertical-align: top; }
.sd-table tr:hover td { background: rgba(138, 92, 255, .05); }
.sd-table tr.invalid td:first-child { border-left: 3px solid var(--warn); }
.c-no { width: 46px; text-align: center; font-size: 12px; color: var(--sub); }
.c-shot { width: 84px; }
.c-desc { width: 230px; }
.c-chars { width: 140px; }
.c-expr { width: 110px; }
.c-lines { width: 200px; }
.c-sfx { width: 140px; }
.c-bgm { width: 120px; }
.c-dur { width: 74px; }
.c-effect { width: 96px; }
.c-ops { width: 92px; }
.sd-cell { position: relative; }
.sd-inp { width: 100%; box-sizing: border-box; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; color: var(--txt); font-size: 12px; padding: 5px 7px; resize: vertical; }
.sd-inp:focus { outline: none; border-color: var(--pink); }
select.sd-inp { appearance: none; padding: 5px 6px; }
.sd-chars-inp, .sd-sfx-inp { padding-right: 26px; }
.sd-ref-btn { position: absolute; right: 9px; top: 8px; width: 18px; height: 18px; border-radius: 50%; border: none; background: rgba(138, 92, 255, .18); color: var(--pur); font-size: 12px; cursor: pointer; line-height: 18px; padding: 0; z-index: 2; }
.sd-ref-btn:hover { background: var(--pur); color: #fff; }
.sd-hint { display: none; position: absolute; z-index: 30; top: 100%; left: 0; background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 5px; box-shadow: 0 8px 24px rgba(0, 0, 0, .25); min-width: 150px; }
.sd-cell:hover .sd-hint { display: block; }
.sd-hint-line { display: flex; justify-content: space-between; gap: 10px; padding: 3px 6px; font-size: 12px; cursor: pointer; border-radius: 6px; }
.sd-hint-line:hover { background: rgba(138, 92, 255, .12); }
.sd-hint-name { color: var(--pur); }
.sd-hint-meta { color: var(--sub); font-size: 11px; }
.sd-ops { display: flex; gap: 3px; }
.sd-ops button { width: 22px; height: 22px; border-radius: 6px; border: 1px solid var(--line); background: var(--panel); color: var(--sub); font-size: 11px; cursor: pointer; }
.sd-ops button:hover { color: var(--txt); border-color: var(--pur); }
.sd-ops button.del:hover { color: var(--pink); border-color: var(--pink); }
.sd-dlg-btn { border-radius: 8px; padding: 6px 14px; font-size: 13px; cursor: pointer; border: none; }
.sd-dlg-btn.primary { background: var(--grad); color: #fff; }
.sd-dlg-btn.ghost { background: transparent; color: var(--sub); border: 1px solid var(--line); }
</style>
