<template>
  <div class="asw u2-root">
    <header class="asw__top">
      <a class="asw__brand" href="/v2"><b>万能短剧</b><span class="u2-mono">UI v2</span></a>
      <div class="asw__crumb">
        <em>项目</em><em>/</em><strong>{{ projLabel }}</strong><em>/</em><span>资产</span>
      </div>
      <div class="u2-grow" />
      <div class="asw__phase">
        <a :href="scriptHref">01 剧本</a>
        <span class="is-on">02 资产</span>
        <a :href="boardHref">03 分镜</a>
        <span>04 生成</span>
        <span>05 音频</span>
        <a :href="tlHref">06 后期</a>
      </div>
      <div class="u2-grow" />
      <span class="u2-tag">{{ assets.length }} 项</span>
      <a class="u2-btn u2-btn--ghost u2-btn--sm" href="/v2">返回</a>
    </header>

    <div class="asw__body">
      <nav class="asw__nav">
        <div class="asw__sec">
          <div class="asw__hd"><span>类型</span></div>
          <div
            v-for="t in TYPES"
            :key="t.value"
            class="asw__row"
            :class="{ 'is-on': type === t.value }"
            @click="pickType(t.value)"
          >
            <span class="asw__ttl">{{ t.label }}</span>
            <span class="u2-mono u2-tiny u2-dim">{{ countOf(t.value) }}</span>
          </div>
        </div>
        <div class="asw__sec">
          <div class="asw__hd"><span>状态</span></div>
          <div
            v-for="s in FILTERS"
            :key="s.value"
            class="asw__row"
            :class="{ 'is-on': filter === s.value }"
            @click="filter = s.value"
          >
            <span class="asw__ttl">{{ s.label }}</span>
            <span class="u2-mono u2-tiny u2-dim">{{ countByState(s.value) }}</span>
          </div>
        </div>
        <div class="u2-grow" />
        <div class="asw__foot">
          <div class="u2-tiny u2-dim" style="line-height: 1.8">
            参考图 6/6 才建议直接生成<br />
            低于 4/6 会在分镜预检里报缺口
          </div>
        </div>
      </nav>

      <main class="asw__stage">
        <div class="asw__head">
          <h1>资产中心</h1>
          <span class="u2-mono u2-tiny u2-dim">{{ visible.length }} 项</span>
          <div class="u2-grow" />
          <input v-model="q" class="u2-input" style="width: 160px" placeholder="搜索名称" />
          <button class="u2-btn u2-btn--sm u2-btn--solid" @click="startCreate">新建资产</button>
        </div>

        <div class="asw__scroll">
          <div v-if="loading" class="asw__hint">正在读资产…</div>
          <div v-else-if="error" class="asw__hint is-err">
            {{ error }}<button class="u2-btn u2-btn--sm" style="margin-left: 10px" @click="load">重试</button>
          </div>

          <div v-else class="asw__grid">
            <!-- 新建卡：不弹窗，直接在网格里开一格 -->
            <div v-if="creating" class="asw__new">
              <input
                ref="newName"
                v-model="newNameVal"
                class="u2-input"
                placeholder="资产名，如 云淮"
                @keydown.enter.prevent="commitCreate"
                @keydown.esc.prevent="creating = false"
              />
              <div class="u2-row" style="gap: 4px; margin-top: 6px">
                <select v-model="newType" class="u2-select" style="flex: 1">
                  <option v-for="t in TYPES" :key="t.value" :value="t.value">{{ t.label }}</option>
                </select>
                <button class="u2-btn u2-btn--sm u2-btn--solid" @click="commitCreate">建</button>
              </div>
            </div>

            <article
              v-for="a in visible"
              :key="a.asset_id"
              class="asw__card"
              :class="{ 'is-on': a.asset_id === curId }"
              @click="select(a.asset_id)"
            >
              <div class="asw__thumb">
                <span class="asw__ratio" :class="'p' + (a.progress?.have || 0)">{{ a.progress?.have || 0 }}/6</span>
                <div class="asw__face" v-if="a.type === 'role'" />
                <div class="asw__prop" v-else />
              </div>
              <div class="asw__info">
                <b>{{ a.name }}</b>
                <span>{{ a.look_count }} 造型 · {{ ratingLabel(a.rating) }}</span>
              </div>
            </article>

            <div v-if="!visible.length && !creating" class="asw__empty">
              这个筛选下没有资产。换一个类型，或新建一个。
            </div>
          </div>
        </div>
      </main>

      <aside class="asw__insp">
        <div class="asw__insp-hd">
          <h5>{{ detail?.name || '资产详情' }}</h5>
          <div class="u2-grow" />
          <UiStatus v-if="detail" :state="statusTone" :label="statusLabel" />
        </div>

        <template v-if="detail">
          <!-- 场景资产：检查器换成俯视图编辑器（C1/C3），角色资产走下面的造型/参考图 -->
          <div v-if="detail.type === 'scene'" class="asw__sec2">
            <SceneLayoutEditor :key="curId" :asset-id="curId" @changed="load" />
          </div>

          <template v-else>
          <div class="asw__sec2">
            <h4><span class="asw__i">01</span>造型集 <span class="u2-tag">{{ detail.look_count }}</span></h4>
            <div class="asw__looks">
              <div
                v-for="l in detail.looks"
                :key="l.look_id"
                class="asw__look"
                :class="{ 'is-on': l.look_id === curLookId }"
                @click="curLookId = l.look_id"
              >
                <span class="asw__look-n">{{ l.name }}</span>
                <span v-if="l.is_default" class="u2-tag u2-tag--pk">默认</span>
                <span class="asw__look-p" :class="'p' + (l.progress?.have || 0)">{{ l.progress?.have || 0 }}/6</span>
              </div>
            </div>
            <div class="u2-row" style="gap: 5px; margin-top: 8px">
              <input
                v-model="newLookName"
                class="u2-input"
                placeholder="新造型名，如 夜行衣"
                @keydown.enter.prevent="addLook"
              />
              <button class="u2-btn u2-btn--sm" :disabled="!newLookName.trim()" @click="addLook">加</button>
            </div>
          </div>

          <div class="asw__sec2" v-if="curLook">
            <h4>
              <span class="asw__i">02</span>参考图 · {{ curLook.name }}
              <span class="u2-tag" :class="(curLook.progress?.have || 0) >= 4 ? 'u2-tag--pk' : 'u2-tag--warn'">
                {{ curLook.progress?.have || 0 }}/6
              </span>
            </h4>
            <div class="asw__refs">
              <button
                v-for="k in CORE_KINDS"
                :key="k.value"
                class="asw__ref"
                :class="{ 'has': hasRef(k.value) }"
                @click="markRef(k.value)"
              >
                <span class="asw__ref-k">{{ k.label }}</span>
                <span class="asw__ref-s">{{ hasRef(k.value) ? '已就位' : '标记' }}</span>
              </button>
            </div>
            <p class="u2-tiny u2-dim" style="margin-top: 8px; line-height: 1.7">
              这里登记「这一类的图已经有了」。真正的图片上传与重生成在后续版本接入，
              现在点一下只是把这一类标成就位。
            </p>
          </div>

          <div class="asw__sec2">
            <h4><span class="asw__i">03</span>一致性</h4>
            <div class="asw__kv"><span>评级</span><b>{{ ratingLabel(detail.rating) }}</b></div>
            <div class="asw__kv"><span>造型</span><b>{{ detail.look_count }} 套</b></div>
            <div class="asw__kv">
              <span>绑定剧本角色</span>
              <b>{{ detail.bound_characters.length ? detail.bound_characters.map((c) => c.name).join('、') : '未绑定' }}</b>
            </div>
            <button
              v-if="detail.type === 'role' && !detail.bound_characters.length"
              class="u2-btn u2-btn--sm"
              style="width: 100%; margin-top: 8px"
              @click="bindCharacter"
            >挂到剧本角色</button>
            <p class="u2-tiny u2-dim" style="margin-top: 6px; line-height: 1.7">
              {{ detail.bound_characters.length
                ? '已绑定，分镜里可以选到这个人。'
                : '未绑定的资产在分镜「加出场角色」里选不到。' }}
            </p>
          </div>

          <!-- B2/B3/B4 一致性设定：默认收起，三个区块共用一套「加/删/改标记」交互 -->
          <div class="asw__sec2" v-if="detail.type === 'role'">
            <button class="asw__fold" @click="openSets = !openSets">
              <span>一致性设定</span>
              <span class="u2-mono u2-tiny u2-dim">
                表情 {{ detail.expressions?.length || 0 }} ·
                姿态 {{ detail.poses?.length || 0 }} ·
                必检 {{ detail.signatures?.filter((s) => s.required).length || 0 }}
              </span>
              <span class="asw__chev">{{ openSets ? '−' : '+' }}</span>
            </button>

            <template v-if="openSets">
              <!-- B2 表情 -->
              <div class="asw__sub">
                <div class="asw__sub-h">表情 <span class="u2-tiny u2-dim">给生成端的强度锚点</span></div>
                <div class="asw__tags">
                  <span v-for="e in detail.expressions" :key="e.expr_id" class="asw__tag">
                    {{ e.name }}<em v-if="e.intensity">·{{ e.intensity }}</em>
                    <i @click="removeSub('expressions', e.expr_id)">×</i>
                  </span>
                  <span v-if="!detail.expressions?.length" class="u2-tiny u2-dim">还没有表情项</span>
                </div>
                <div class="asw__sub-add">
                  <input v-model="newExpr" class="u2-input" placeholder="如 压抑" @keydown.enter.prevent="addSub('expressions')" />
                  <select v-model="newExprLevel" class="u2-select" style="width: 62px">
                    <option value="">强度</option><option>强</option><option>中</option><option>弱</option>
                  </select>
                  <button class="u2-btn u2-btn--sm" :disabled="!newExpr.trim()" @click="addSub('expressions')">加</button>
                </div>
              </div>

              <!-- B3 姿态 -->
              <div class="asw__sub">
                <div class="asw__sub-h">姿态 <span class="u2-tiny u2-dim">适用景别用真实列存</span></div>
                <div class="asw__tags">
                  <span v-for="p in detail.poses" :key="p.pose_id" class="asw__tag">
                    {{ p.name }}
                    <em v-if="!p.fit_wide || !p.fit_medium || !p.fit_close">
                      {{ [p.fit_wide && '远', p.fit_medium && '中', p.fit_close && '近'].filter(Boolean).join('/') }}
                    </em>
                    <i @click="removeSub('poses', p.pose_id)">×</i>
                  </span>
                  <span v-if="!detail.poses?.length" class="u2-tiny u2-dim">还没有姿态项</span>
                </div>
                <div class="asw__sub-add">
                  <input v-model="newPose" class="u2-input" placeholder="如 倚门" @keydown.enter.prevent="addSub('poses')" />
                  <input v-model="newPoseRig" class="u2-input" style="width: 78px" placeholder="idle" />
                  <button class="u2-btn u2-btn--sm" :disabled="!newPose.trim()" @click="addSub('poses')">加</button>
                </div>
              </div>

              <!-- B4 签名特征：必检项是分镜预检的依据 -->
              <div class="asw__sub">
                <div class="asw__sub-h">签名特征 <span class="u2-tiny u2-dim">必检项逐镜核对</span></div>
                <div class="asw__tags">
                  <span v-for="s in detail.signatures" :key="s.sig_id" class="asw__tag"
                        :class="{ 'is-required': s.required }"
                        @click="toggleRequired(s)">
                    {{ s.name }}<em v-if="s.location">·{{ s.location }}</em>
                    <b>{{ s.required ? '必检' : '可选' }}</b>
                    <i @click.stop="removeSub('signatures', s.sig_id)">×</i>
                  </span>
                  <span v-if="!detail.signatures?.length" class="u2-tiny u2-dim">还没有签名特征</span>
                </div>
                <div class="asw__sub-add">
                  <input v-model="newSig" class="u2-input" placeholder="如 左眉断口" @keydown.enter.prevent="addSub('signatures')" />
                  <input v-model="newSigLoc" class="u2-input" style="width: 78px" placeholder="位置" />
                  <button class="u2-btn u2-btn--sm" :disabled="!newSig.trim()" @click="addSub('signatures')">加</button>
                </div>
              </div>
            </template>
          </div>

          </template>

          <div class="asw__sec2 asw__last">
            <button class="u2-btn" style="width: 100%" @click="toggleArchive">
              {{ detail.status === 'archived' ? '恢复这个资产' : '归档这个资产' }}
            </button>
          </div>
        </template>

        <div v-else class="asw__sec2 u2-tiny u2-dim">选一个资产看详情。</div>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import UiStatus from '../components/ui/UiStatus.vue'
import SceneLayoutEditor from '../modules/storyboard/SceneLayoutEditor.vue'
import { get, post, patch } from '../api.js'

const route = useRoute()
const pid = computed(() => String(route.params.id || ''))
const scriptHref = computed(() => `/projects/${pid.value}/script`)
const boardHref = computed(() => `/projects/${pid.value}/storyboard`)
const tlHref = computed(() => `/projects/${pid.value}/timeline`)
const projLabel = ref('项目 ' + pid.value.slice(0, 8))

const TYPES = [
  { value: 'role', label: '角色' },
  { value: 'scene', label: '场景' },
  { value: 'prop', label: '道具' },
  { value: 'crowd', label: '群像' },
]
const FILTERS = [
  { value: 'all', label: '全部' },
  { value: 'ready', label: '参考齐全' },
  { value: 'gap', label: '缺参考' },
  { value: 'archived', label: '已归档' },
]
const CORE_KINDS = [
  { value: 'base', label: '基础' },
  { value: 'still', label: '定妆' },
  { value: 'front', label: '正面' },
  { value: 'side', label: '侧面' },
  { value: 'back', label: '背面' },
  { value: 'turnaround', label: '环绕' },
]

const assets = ref([])
const detail = ref(null)
const curId = ref('')
const curLookId = ref('')
const type = ref('role')
const filter = ref('all')
const q = ref('')
const loading = ref(true)
const error = ref('')
const creating = ref(false)
const newNameVal = ref('')
const newType = ref('role')
const newLookName = ref('')
const openSets = ref(false)
const newExpr = ref('')
const newExprLevel = ref('')
const newPose = ref('')
const newPoseRig = ref('')
const newSig = ref('')
const newSigLoc = ref('')
const newName = ref(null)

const visible = computed(() => {
  // 「全部/齐全/缺参考」都不含已归档：归档是「不在一线」的语义，混在列表里会误点
  if (filter.value === 'archived') return assets.value.filter((a) => a.status === 'archived')
  let list = assets.value.filter((a) => a.type === type.value && a.status !== 'archived')
  if (filter.value === 'ready') list = list.filter((a) => (a.progress?.have || 0) >= 6)
  if (filter.value === 'gap') list = list.filter((a) => (a.progress?.have || 0) < 6)
  const k = q.value.trim().toLowerCase()
  if (k) list = list.filter((a) => (a.name || '').toLowerCase().includes(k))
  return list
})

const curLook = computed(() => detail.value?.looks?.find((l) => l.look_id === curLookId.value) || null)
const statusTone = computed(() => {
  if (!detail.value) return 'draft'
  if (detail.value.status === 'archived') return 'lock'
  const h = detail.value.progress?.have || 0
  return h >= 6 ? 'ready' : h >= 4 ? 'review' : 'fail'
})
const statusLabel = computed(() => {
  if (!detail.value) return '—'
  if (detail.value.status === 'archived') return '已归档'
  const h = detail.value.progress?.have || 0
  return h >= 6 ? '可生成' : h >= 4 ? '待补齐' : '缺参考'
})

function countOf(t) { return assets.value.filter((a) => a.type === t).length }
function countByState(s) {
  if (s === 'archive' || s === 'archived') return assets.value.filter((a) => a.status === 'archived').length
  if (s === 'ready') return assets.value.filter((a) => a.status !== 'archived' && (a.progress?.have || 0) >= 6).length
  if (s === 'gap') return assets.value.filter((a) => a.status !== 'archived' && (a.progress?.have || 0) < 6).length
  return assets.value.filter((a) => a.status !== 'archived').length
}
function ratingLabel(r) { return { S: 'S 级', A: 'A 级', B: 'B 级', C: 'C 级' }[r] || r }

function pickType(t) {
  type.value = t
  filter.value = 'all'
  // 切类型后必须重选：否则检查器仍绑着上一个类型的资产
  // （表现为「点了场景，右栏还是角色云淮，布局编辑器不出现」）
  nextTick(() => {
    const first = visible.value[0]
    if (first) select(first.asset_id)
    else { curId.value = ''; detail.value = null }
  })
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    assets.value = await get(`/projects/${pid.value}/asset-v2`)
    if (assets.value.length && !curId.value) await select(assets.value[0].asset_id)
  } catch (e) {
    error.value = e?.message || '读不到资产'
  } finally {
    loading.value = false
  }
}

async function select(aid) {
  curId.value = aid
  try {
    detail.value = await get(`/asset-v2/${aid}`)
    const def = detail.value.looks.find((l) => l.is_default) || detail.value.looks[0]
    curLookId.value = def?.look_id || ''
  } catch (e) {
    error.value = e?.message || '读不到详情'
  }
}

function startCreate() {
  creating.value = true
  newNameVal.value = ''
  newType.value = type.value
  nextTick(() => newName.value?.focus())
}

async function commitCreate() {
  const name = newNameVal.value.trim()
  if (!name) { creating.value = false; return }
  try {
    const a = await post(`/projects/${pid.value}/asset-v2`, { name, type: newType.value })
    creating.value = false
    await load()
    await select(a.asset_id)
    type.value = a.type
  } catch (e) {
    error.value = e?.message || '建不了'
  }
}

async function addLook() {
  const name = newLookName.value.trim()
  if (!name || !detail.value) return
  try {
    const l = await post(`/asset-v2/${detail.value.asset_id}/looks`, { name })
    newLookName.value = ''
    await select(detail.value.asset_id)
    curLookId.value = l.look_id
    await load()
  } catch (e) {
    error.value = e?.message || '加不了造型'
  }
}

async function addSub(kind) {
  if (!detail.value) return
  let payload = {}
  if (kind === 'expressions') {
    payload = { name: newExpr.value.trim(), intensity: newExprLevel.value || null }
    if (!payload.name) return
  } else if (kind === 'poses') {
    payload = { name: newPose.value.trim(), rig_preset: newPoseRig.value.trim() || null }
    if (!payload.name) return
  } else {
    payload = { name: newSig.value.trim(), location: newSigLoc.value.trim() || null, required: 1 }
    if (!payload.name) return
  }
  try {
    await post(`/asset-v2/${detail.value.asset_id}/sub/${kind}`, payload)
    newExpr.value = ''; newExprLevel.value = ''
    newPose.value = ''; newPoseRig.value = ''
    newSig.value = ''; newSigLoc.value = ''
    const lid = curLookId.value
    await select(detail.value.asset_id)
    curLookId.value = lid
    await load()
  } catch (e) {
    error.value = e?.message || '加不了'
  }
}

async function removeSub(kind, id) {
  try {
    await fetch(`/api/v1/asset-v2/sub/${id}/${kind}`, { method: 'DELETE' })
    const lid = curLookId.value
    await select(detail.value.asset_id)
    curLookId.value = lid
    await load()
  } catch (e) {
    error.value = '删不了'
  }
}

async function toggleRequired(s) {
  try {
    await patch(`/asset-v2/sub/${s.sig_id}/signatures`, { required: s.required ? 0 : 1 })
    const lid = curLookId.value
    await select(detail.value.asset_id)
    curLookId.value = lid
  } catch (e) {
    error.value = '改不了'
  }
}

function hasRef(kind) {
  return !!curLook.value?.refs?.some((r) => r.kind === kind)
}

async function markRef(kind) {
  if (!curLook.value) return
  if (hasRef(kind)) return   // 已就位不重复登记；重生成在后续版本
  try {
    await post(`/asset-v2/looks/${curLook.value.look_id}/refs`, { kind, file_path: '（待接入）' })
    const lid = curLook.value.look_id
    await select(detail.value.asset_id)
    curLookId.value = lid
    await load()
  } catch (e) {
    error.value = e?.message || '登记失败'
  }
}

async function bindCharacter() {
  if (!detail.value) return
  try {
    await post(`/asset-v2/${detail.value.asset_id}/bind-character`, {})
    await load()
    await select(detail.value.asset_id)
  } catch (e) {
    error.value = e?.message || '绑定失败'
  }
}

async function toggleArchive() {
  if (!detail.value) return
  const next = detail.value.status === 'archived' ? 'draft' : 'archived'
  try {
    await patch(`/asset-v2/${detail.value.asset_id}`, { status: next })
    await load()
    await select(detail.value.asset_id)
  } catch (e) {
    error.value = e?.message || '改不了状态'
  }
}

onMounted(load)
</script>

<style scoped>
.asw {
  position: fixed; inset: 0; z-index: 3300;
  display: flex; flex-direction: column;
  background: var(--u2-void); color: var(--u2-ink);
  font-family: var(--u2-f-ui);
}
.asw__top {
  display: flex; align-items: center; gap: 14px;
  height: 46px; flex: none; padding: 0 14px;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.asw__brand { display: flex; align-items: baseline; gap: 8px; }
.asw__brand b { font-size: 13px; font-weight: 600; }
.asw__brand span { font-size: 9px; color: var(--u2-ink-4); }
.asw__crumb { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--u2-ink-2); }
.asw__crumb em { font-style: normal; color: var(--u2-ink-4); }
.asw__crumb strong { color: var(--u2-ink); font-weight: 500; }
.asw__phase { display: flex; height: 26px; border: 1px solid var(--u2-line); border-radius: 2px; overflow: hidden; background: var(--u2-void); }
.asw__phase > * {
  display: flex; align-items: center; padding: 0 9px;
  font-size: 11px; color: var(--u2-ink-3);
  border-right: 1px solid var(--u2-line); white-space: nowrap;
}
.asw__phase > *:last-child { border-right: none; }
.asw__phase .is-on { background: var(--u2-raise); color: var(--u2-ink); }

.asw__body { flex: 1; min-height: 0; display: grid; grid-template-columns: 190px 1fr 336px; }
.asw__nav { display: flex; flex-direction: column; background: var(--u2-surface); border-right: 1px solid var(--u2-line); }
.asw__sec { padding: 12px 8px 4px; }
.asw__hd { padding: 0 8px 6px; font-size: 10px; letter-spacing: 0.1em; color: var(--u2-ink-4); text-transform: uppercase; }
.asw__row {
  display: flex; align-items: center; gap: 7px;
  height: 30px; padding: 0 8px; border-radius: 2px;
  color: var(--u2-ink-2); font-size: 12.5px; cursor: pointer;
}
.asw__row:hover { background: var(--u2-panel); color: var(--u2-ink); }
.asw__row.is-on { background: var(--u2-raise); color: var(--u2-ink); }
.asw__row.is-on::before {
  content: ""; width: 2px; height: 14px; margin-left: -8px; margin-right: 6px;
  background: var(--u2-primary); border-radius: 2px;
}
.asw__ttl { flex: 1; }
.asw__foot { padding: 10px 14px; border-top: 1px solid var(--u2-line); }

.asw__stage { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.asw__head {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 16px; flex: none;
  background: var(--u2-surface); border-bottom: 1px solid var(--u2-line);
}
.asw__head h1 { font-size: 14px; font-weight: 600; }
.asw__scroll { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; }
.asw__hint { padding: 40px 20px; font-size: 12px; color: var(--u2-ink-3); }
.asw__hint.is-err { color: var(--u2-rose); }

.asw__grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 12px; padding: 16px;
}
.asw__card {
  border: 1px solid var(--u2-line); border-radius: 8px; overflow: hidden;
  background: var(--u2-panel); cursor: pointer;
}
.asw__card:hover { border-color: var(--u2-line-2); }
.asw__card.is-on { border-color: var(--u2-primary-dim); box-shadow: 0 0 0 1px var(--u2-primary-dim); }
.asw__thumb {
  aspect-ratio: 3 / 4; position: relative;
  background: repeating-linear-gradient(135deg, #221c17 0 6px, #1d1814 6px 12px);
  display: grid; place-items: center;
}
.asw__face {
  width: 40%; aspect-ratio: 1 / 1.12;
  border-radius: 50% 50% 44% 44% / 58% 58% 42% 42%;
  background: radial-gradient(circle at 38% 28%, #4e4036, #2a2220 72%);
  border: 1px solid #3b322b;
  box-shadow: 0 15px 0 -3px #372d26, 0 15px 0 -2px #463a30;
}
.asw__prop {
  width: 34%; height: 44%;
  border-radius: 3px;
  background: linear-gradient(145deg, #5a4a36, #332a20);
  border: 1px solid #6b5844;
}
.asw__ratio {
  position: absolute; top: 6px; right: 6px;
  font-family: var(--u2-f-mono); font-size: 9px;
  padding: 1px 5px; border-radius: 2px;
  background: rgba(18, 16, 14, 0.85); color: var(--u2-ink-3);
}
.asw__ratio.p6 { color: var(--u2-primary); }
.asw__ratio.p4, .asw__ratio.p5 { color: var(--u2-amber); }
.asw__ratio.p0, .asw__ratio.p1, .asw__ratio.p2, .asw__ratio.p3 { color: var(--u2-rose); }
.asw__info { padding: 8px 9px 9px; }
.asw__info b { display: block; font-size: 12px; font-weight: 500; }
.asw__info span { font-size: 10px; color: var(--u2-ink-3); }

.asw__new {
  border: 1px dashed var(--u2-line-2); border-radius: 8px;
  padding: 10px; min-height: 150px;
  display: flex; flex-direction: column; justify-content: center;
}
.asw__empty { grid-column: 1 / -1; padding: 40px 0; font-size: 11.5px; color: var(--u2-ink-4); }

.asw__insp {
  display: flex; flex-direction: column; min-height: 0; overflow-y: auto;
  background: var(--u2-surface); border-left: 1px solid var(--u2-line);
}
.asw__insp-hd {
  display: flex; align-items: center; gap: 8px;
  padding: 10px 14px; border-bottom: 1px solid var(--u2-line);
  position: sticky; top: 0; background: var(--u2-surface); z-index: 2;
}
.asw__insp-hd h5 {
  font-size: 11px; font-weight: 500; letter-spacing: 0.08em;
  text-transform: uppercase; color: var(--u2-ink-3);
}
.asw__sec2 { padding: 13px 14px; border-bottom: 1px solid var(--u2-line); }
.asw__last { border-bottom: none; }
.asw__sec2 h4 {
  display: flex; align-items: center; gap: 6px;
  font-size: 11px; font-weight: 600; color: var(--u2-ink-2); margin-bottom: 9px;
}
.asw__i { font-family: var(--u2-f-mono); font-size: 9px; color: var(--u2-ink-4); }

.asw__looks { display: flex; flex-direction: column; gap: 5px; }
.asw__look {
  display: flex; align-items: center; gap: 6px;
  padding: 6px 8px; border: 1px solid var(--u2-line); border-radius: 3px;
  font-size: 11.5px; cursor: pointer;
}
.asw__look:hover { border-color: var(--u2-line-2); }
.asw__look.is-on { border-color: var(--u2-primary-dim); background: var(--u2-primary-soft); }
.asw__look-n { flex: 1; }
.asw__look-p { font-family: var(--u2-f-mono); font-size: 10px; color: var(--u2-ink-3); }
.asw__look-p.p6 { color: var(--u2-primary); }
.asw__look-p.p4, .asw__look-p.p5 { color: var(--u2-amber); }
.asw__look-p.p0, .asw__look-p.p1, .asw__look-p.p2, .asw__look-p.p3 { color: var(--u2-rose); }

.asw__refs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
.asw__ref {
  display: flex; flex-direction: column; align-items: center; gap: 2px;
  padding: 10px 4px;
  border: 1px dashed var(--u2-line-2); border-radius: 4px;
  background: transparent; cursor: pointer;
}
.asw__ref:hover { border-color: var(--u2-primary-dim); }
.asw__ref.has { border-style: solid; border-color: var(--u2-primary-dim); background: var(--u2-primary-soft); }
.asw__ref-k { font-size: 10.5px; color: var(--u2-ink-2); }
.asw__ref-s { font-family: var(--u2-f-mono); font-size: 9px; color: var(--u2-ink-4); }
.asw__ref.has .asw__ref-s { color: var(--u2-primary); }

.asw__kv { display: flex; justify-content: space-between; font-size: 11.5px; color: var(--u2-ink-3); padding: 2px 0; }
.asw__kv b { font-family: var(--u2-f-mono); font-weight: 400; color: var(--u2-ink-2); }

@media (max-width: 1200px) {
  .asw__body { grid-template-columns: 170px 1fr 300px; }
  .asw__phase > *:nth-child(n + 5) { display: none; }
}
@media (max-width: 980px) {
  .asw__body { grid-template-columns: 1fr; }
  .asw__body > :first-child, .asw__body > :last-child { display: none; }
}

.asw__fold {
  display: flex; align-items: center; gap: 8px;
  width: 100%; padding: 0; border: none; background: none;
  color: var(--u2-ink-2); font: inherit; font-size: 11px; font-weight: 600;
  cursor: pointer;
}
.asw__fold:hover { color: var(--u2-ink); }
.asw__fold > span:first-child { flex: 1; text-align: left; }
.asw__chev { font-family: var(--u2-f-mono); font-size: 14px; color: var(--u2-ink-4); }

.asw__sub { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--u2-line); }
.asw__sub-h {
  display: flex; align-items: baseline; gap: 8px;
  font-size: 11.5px; color: var(--u2-ink-2); margin-bottom: 6px;
}
.asw__tags { display: flex; flex-wrap: wrap; gap: 5px; }
.asw__tag {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 3px 7px; border-radius: 2px;
  border: 1px solid var(--u2-line); background: var(--u2-panel);
  font-size: 11px; color: var(--u2-ink-2); cursor: default;
}
.asw__tag.is-required { border-color: var(--u2-primary-dim); cursor: pointer; }
.asw__tag em { font-style: normal; color: var(--u2-ink-4); font-size: 10px; }
.asw__tag b { font-size: 9px; font-weight: 400; color: var(--u2-ink-4); }
.asw__tag.is-required b { color: var(--u2-primary); }
.asw__tag i {
  font-style: normal; color: var(--u2-ink-4); cursor: pointer;
  padding: 0 1px; margin-left: 1px;
}
.asw__tag i:hover { color: var(--u2-rose); }
.asw__sub-add { display: flex; gap: 5px; margin-top: 7px; }
.asw__sub-add .u2-input { flex: 1; min-width: 0; }
</style>
