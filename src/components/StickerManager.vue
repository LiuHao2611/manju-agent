<script setup>
// 表情包管理弹窗（2026-11-30）
//
// 为什么单独成组件而不塞进 QQBridgePanel.vue：
//   那个文件已 141KB，仓库有 200KB 单文件硬闸；再往里怼 500 行模板+样式，
//   下一次改动就没法提交了。这里自包含（模板/逻辑/样式），面板只负责开关。
//
// 数据源：个人机器人 8082 的 /api/qq/stickers*（见 qq_bridge_snowluma/sticker_api.py）。
// 不读官方机器人 8081 —— 两套机器人各有各的 data/stickers，混了就会「删了还在发」。
import { ref, computed, watch, onUnmounted } from 'vue'
import { PERSONAL_BASE } from '../qqEndpoint.js'
import { toast } from '../store.js'
import { useConfirm } from '../composables/useConfirm.js'

const props = defineProps({
  open: { type: Boolean, default: false },
})
const emit = defineEmits(['update:open'])

const confirm = useConfirm().open

const loading = ref(false)
const busy = ref(false)
const err = ref('')
const items = ref([])
const cats = ref([])
const stat = ref({ total: 0, builtin: 0, collected: 0, max: 0, dir: '' })
const q = ref('')
const cat = ref('')
const fileEl = ref(null)

const catOptions = computed(() => [...cats.value, '待分类'])

// 每个分类的张数：chip 上直接显示，用户一眼知道哪类空了
const catCount = computed(() => {
  const m = {}
  for (const it of items.value) m[it.cat] = (m[it.cat] || 0) + 1
  return m
})

const chips = computed(() => {
  const out = [{ key: '', label: '全部', n: items.value.length }]
  for (const c of catOptions.value) {
    const n = catCount.value[c] || 0
    if (!n && c === '待分类') continue // 待分类没东西就不占位
    out.push({ key: c, label: c, n })
  }
  return out
})

const filtered = computed(() => {
  const kw = q.value.trim().toLowerCase()
  return items.value.filter((it) => {
    if (cat.value && it.cat !== cat.value) return false
    if (!kw) return true
    return (
      String(it.desc || '').toLowerCase().includes(kw) ||
      String(it.cat || '').toLowerCase().includes(kw) ||
      String(it.name || '').toLowerCase().includes(kw) ||
      String(it.src || '').toLowerCase().includes(kw)
    )
  })
})

function imgUrl(it) {
  // md5 是索引键，做 URL 编码防特殊字符；后端只用它查表，不拼路径
  return `${PERSONAL_BASE}/api/qq/stickers/file?md5=${encodeURIComponent(it.md5)}`
}

function kb(n) {
  const b = Number(n) || 0
  if (b < 1024) return `${b} B`
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`
  return `${(b / 1024 / 1024).toFixed(2)} MB`
}

function close() {
  emit('update:open', false)
}

async function load() {
  loading.value = true
  err.value = ''
  try {
    const r = await fetch(`${PERSONAL_BASE}/api/qq/stickers`, { headers: { Accept: 'application/json' } })
    const j = await r.json().catch(() => ({}))
    if (!r.ok || !j.ok) throw new Error(j.error || `HTTP ${r.status}`)
    items.value = j.items || []
    cats.value = j.cats || []
    stat.value = {
      total: j.total || 0,
      builtin: j.builtin || 0,
      collected: j.collected || 0,
      max: j.max || 0,
      dir: j.dir || '',
    }
  } catch (e) {
    err.value = `读不到表情库：${e.message}（个人机器人 8082 可能没在跑）`
    items.value = []
  } finally {
    loading.value = false
  }
}

// ---------------- 上传 ----------------
function pickFile() {
  if (fileEl.value) fileEl.value.click()
}

async function onFiles(ev) {
  const files = Array.from(ev.target.files || [])
  ev.target.value = '' // 允许连续选同一个文件
  if (!files.length) return
  busy.value = true
  let ok = 0
  const fails = []
  for (const f of files) {
    try {
      // 裸字节上传：后端按 StickerLib 的同一套体积/尺寸窗校验，不合格会回 400 + 人话
      const r = await fetch(`${PERSONAL_BASE}/api/qq/stickers/upload`, {
        method: 'POST',
        body: f,
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok || !j.ok) throw new Error(j.error || `HTTP ${r.status}`)
      ok += 1
    } catch (e) {
      fails.push(`${f.name}：${e.message}`)
    }
  }
  busy.value = false
  if (ok) toast.success(`已添加 ${ok} 张表情`)
  if (fails.length) toast.error(`有 ${fails.length} 张没加进去 —— ${fails[0]}`)
  await load()
}

// ---------------- 改情绪 / 备注 ----------------
async function patch(it, body) {
  const r = await fetch(`${PERSONAL_BASE}/api/qq/stickers/update`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ md5: it.md5, ...body }),
  })
  const j = await r.json().catch(() => ({}))
  if (!r.ok || !j.ok) throw new Error(j.error || `HTTP ${r.status}`)
}

async function setCat(it, next) {
  const prev = it.cat
  if (next === prev) return
  it.cat = next // 先乐观改，失败再回滚 —— 下拉不能卡住等网络
  try {
    await patch(it, { cat: next })
    toast.success(`已标为「${next}」`)
  } catch (e) {
    it.cat = prev
    toast.error(`改情绪失败：${e.message}`)
  }
}

async function setDesc(it, next) {
  const val = String(next || '').slice(0, 200)
  const prev = it.desc
  if (val === prev) return
  it.desc = val
  try {
    await patch(it, { desc: val })
  } catch (e) {
    it.desc = prev
    toast.error(`保存备注失败：${e.message}`)
  }
}

// ---------------- 删除 ----------------
async function del(it) {
  const label = it.desc || it.cat || it.name
  const ok = await confirm({
    title: '删除这张表情？',
    message:
      `${label}\n\n` +
      (it.builtin ? '这是内置库里的图，删掉会把文件也一起删。\n' : '') +
      '文件会被物理删除，删了找不回来。',
    danger: true,
    confirmText: '删除',
  })
  if (!ok) return
  busy.value = true
  try {
    const r = await fetch(`${PERSONAL_BASE}/api/qq/stickers/delete`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ md5: it.md5 }),
    })
    const j = await r.json().catch(() => ({}))
    if (!r.ok || !j.ok) throw new Error(j.error || `HTTP ${r.status}`)
    toast.success('已删除')
    await load()
  } catch (e) {
    toast.error(`删除失败：${e.message}`)
  } finally {
    busy.value = false
  }
}

// ---------------- 开关 / 快捷键 ----------------
function onKey(e) {
  if (e.key === 'Escape') close()
}

watch(
  () => props.open,
  (v) => {
    if (v) {
      load()
      window.addEventListener('keydown', onKey)
    } else {
      window.removeEventListener('keydown', onKey)
    }
  },
)

onUnmounted(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="sm-mask" @click.self="close">
      <div class="sm-dlg" role="dialog" aria-modal="true" aria-label="机器人表情包管理">
        <header class="sm-head">
          <span class="sm-title">表情包</span>
          <span class="sm-stat">
            共 {{ stat.total }} 张 · 收集 {{ stat.collected }} · 内置 {{ stat.builtin }}
            <template v-if="stat.max"> · 上限 {{ stat.max }}</template>
          </span>
          <span class="sm-grow"></span>
          <input v-model="q" class="sm-input sm-search" placeholder="搜索备注 / 情绪 / 文件名…" />
          <button class="sm-btn primary" :disabled="busy" @click="pickFile">
            {{ busy ? '处理中…' : '＋ 上传表情' }}
          </button>
          <input ref="fileEl" class="sm-file" type="file" accept="image/*" multiple @change="onFiles" />
          <button class="sm-x" type="button" title="关闭（Esc）" @click="close">✕</button>
        </header>

        <div class="sm-chips">
          <button
            v-for="c in chips"
            :key="c.key || 'all'"
            class="sm-chip"
            :class="{ on: cat === c.key }"
            type="button"
            @click="cat = c.key"
          >
            {{ c.label }}<span class="sm-chip-n">{{ c.n }}</span>
          </button>
        </div>

        <div class="sm-body">
          <div v-if="loading" class="sm-hint">加载中…</div>
          <div v-else-if="err" class="sm-hint bad">{{ err }}</div>
          <div v-else-if="!filtered.length" class="sm-hint">
            <template v-if="items.length">没有符合筛选的表情，换个情绪或清空搜索试试。</template>
            <template v-else>
              还没有表情包。点右上角「＋ 上传表情」加几张，或者让机器人在群里待着 ——
              群里有人发表情包它会自己捡（只入库，不回复、不发群）。
            </template>
          </div>
          <div v-else class="sm-grid">
            <div v-for="it in filtered" :key="it.md5" class="sm-card" :class="{ builtin: it.builtin }">
              <div class="sm-thumb">
                <img :src="imgUrl(it)" :alt="it.desc || it.cat" loading="lazy" />
              </div>
              <div class="sm-row">
                <select
                  class="sm-sel"
                  :class="{ pending: it.cat === '待分类' }"
                  :value="it.cat"
                  :title="'情绪分类：决定什么语境下发它'"
                  @change="setCat(it, $event.target.value)"
                >
                  <option v-for="c in catOptions" :key="c" :value="c">{{ c }}</option>
                </select>
                <span class="sm-uses" :title="'被用了 ' + it.uses + ' 次'">×{{ it.uses }}</span>
                <button class="sm-del" type="button" title="删除" @click="del(it)">✕</button>
              </div>
              <input
                class="sm-input sm-desc"
                :value="it.desc"
                placeholder="备注：什么梗 / 什么场景发"
                maxlength="200"
                @change="setDesc(it, $event.target.value)"
                @keyup.enter="$event.target.blur()"
              />
              <div class="sm-foot">
                <span class="sm-tag" :class="it.builtin ? 'b' : 'c'">{{ it.builtin ? '内置' : '收集' }}</span>
                <span class="sm-dim">{{ kb(it.bytes) }}</span>
                <span v-if="it.w && it.h" class="sm-dim">{{ it.w }}×{{ it.h }}</span>
                <span v-if="it.src" class="sm-dim" :title="it.src">{{ it.src }}</span>
              </div>
            </div>
          </div>
        </div>

        <footer class="sm-footbar">
          <span class="sm-dim" :title="stat.dir">目录：{{ stat.dir || '—' }}</span>
          <span class="sm-grow"></span>
          <span class="sm-dim">改动即时生效，机器人下一轮选表情就会用上</span>
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.sm-mask {
  position: fixed; inset: 0; z-index: 3000;
  background: rgba(0, 0, 0, .58);
  display: flex; align-items: center; justify-content: center;
  padding: 24px;
}
.sm-dlg {
  width: min(1180px, 96vw);
  /* 用 max-height 而不是固定 height：库里只有两三张时弹窗跟着内容收缩，
     否则会撑出一个大片空白的 880px 大盒子（首版就是这样，很难看） */
  max-height: min(88vh, 880px);
  display: flex; flex-direction: column;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 16px;
  box-shadow: 0 24px 64px rgba(0, 0, 0, .45);
  overflow: hidden;
}

.sm-head {
  display: flex; align-items: center; gap: 10px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--line);
  flex-shrink: 0;
}
.sm-title { font-size: 15px; font-weight: 800; letter-spacing: .5px; color: var(--txt); }
.sm-stat { font-size: 12px; color: var(--sub); white-space: nowrap; }
.sm-grow { flex: 1; }
.sm-x {
  width: 28px; height: 28px; border-radius: 8px; cursor: pointer;
  border: 1px solid var(--line); background: var(--card-2); color: var(--sub);
  font-size: 13px; line-height: 1;
}
.sm-x:hover { color: var(--txt); border-color: var(--pur); }

.sm-input {
  background: var(--card-2); color: var(--txt);
  border: 1px solid var(--line); border-radius: 8px;
  padding: 7px 10px; font-size: 12px; outline: none;
}
.sm-input:focus { border-color: var(--pur); }
.sm-search { width: 250px; }
.sm-file { display: none; }

.sm-btn {
  padding: 7px 14px; border-radius: 8px; font-size: 12px; font-weight: 700;
  cursor: pointer; border: 1px solid var(--line);
  background: var(--card-2); color: var(--txt); white-space: nowrap;
}
.sm-btn:hover:not(:disabled) { border-color: var(--pur); }
.sm-btn.primary {
  border-color: transparent;
  background: var(--grad); color: #fff;
}
.sm-btn:disabled { opacity: .55; cursor: not-allowed; }

.sm-chips {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 10px 18px; border-bottom: 1px solid var(--line);
  flex-shrink: 0;
}
.sm-chip {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 4px 10px; border-radius: 999px; cursor: pointer;
  font-size: 12px; border: 1px solid var(--line);
  background: var(--card-2); color: var(--sub);
}
.sm-chip:hover { color: var(--txt); }
.sm-chip.on { color: var(--txt); border-color: var(--pur); background: rgba(138, 92, 255, .16); }
.sm-chip-n { font-size: 11px; opacity: .7; font-variant-numeric: tabular-nums; }

.sm-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding: 16px 18px; }
.sm-body::-webkit-scrollbar { width: 8px; }
.sm-body::-webkit-scrollbar-thumb { background: var(--line); border-radius: 4px; }

.sm-hint {
  padding: 40px 20px; text-align: center; font-size: 13px;
  color: var(--sub); line-height: 1.8; max-width: 640px; margin: 0 auto;
}
.sm-hint.bad { color: var(--warn, #ffb020); }

.sm-grid {
  display: grid;
  /* auto-fit 而不是 auto-fill：空轨道会塌缩，只有 4 张时卡片铺满整行，
     否则右边留一条空白列（首版就是这个观感，像加载失败留的空位） */
  grid-template-columns: repeat(auto-fit, minmax(158px, 1fr));
  gap: 12px;
  align-items: start;
}

.sm-card {
  display: flex; flex-direction: column; gap: 7px;
  padding: 8px; border-radius: 11px;
  background: var(--card); border: 1px solid var(--line);
}
.sm-card.builtin { border-color: rgba(77, 159, 255, .35); }

.sm-thumb {
  width: 100%; aspect-ratio: 1 / 1;
  display: flex; align-items: center; justify-content: center;
  background: var(--bg-2); border-radius: 8px; overflow: hidden;
}
.sm-thumb img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; }

.sm-row { display: flex; align-items: center; gap: 6px; }
.sm-sel {
  flex: 1; min-width: 0;
  padding: 4px 6px; border-radius: 6px; font-size: 12px; cursor: pointer;
  background: var(--card-2); color: var(--txt);
  border: 1px solid var(--line); outline: none;
}
.sm-sel:focus { border-color: var(--pur); }
.sm-sel.pending { color: var(--warn, #ffb020); border-color: rgba(255, 176, 32, .45); }

.sm-uses {
  font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.sm-del {
  /* 和左边「×N 次使用」显式拉开 5px，并给一点底色让它读起来是「按钮」而不是
     紧接着的第 2 个数字（首版只有 1px 淡边框，肉眼看成「×0 ✕」） */
  margin-left: 5px;
  width: 22px; height: 22px; border-radius: 6px; cursor: pointer;
  font-size: 11px; line-height: 1; padding: 0;
  border: 1px solid var(--line); background: var(--card-2); color: var(--sub);
}
.sm-del:hover { color: #fff; background: var(--pink); border-color: var(--pink); }

.sm-desc { width: 100%; font-size: 12px; }
.sm-desc::placeholder { color: var(--sub); opacity: .75; }

.sm-foot { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.sm-tag {
  font-size: 10px; padding: 1px 6px; border-radius: 5px; font-weight: 700;
  border: 1px solid var(--line);
}
.sm-tag.c { color: var(--green); border-color: rgba(61, 220, 132, .4); }
.sm-tag.b { color: var(--blue); border-color: rgba(77, 159, 255, .4); }
.sm-dim {
  font-size: 10px; color: var(--sub);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%;
}

.sm-footbar {
  display: flex; align-items: center; gap: 10px;
  padding: 9px 18px; border-top: 1px solid var(--line);
  flex-shrink: 0;
  font-size: 11px;
}
</style>
