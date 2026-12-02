<template>
  <transition name="slide">
    <div
      v-if="visible"
      class="re-mask"
      @click.self="close"
      @keydown.esc="close"
    >
      <div class="re-dialog">
        <div class="re-head">
          <h3>{{ isNew ? '🎭 新建角色' : ('🎭 编辑角色' + (form.avatar ? ' ' + form.avatar : '') + ' ' + (form.name || '')) }}</h3>
          <button class="wb-btn tiny" @click="close">✕</button>
        </div>

        <div class="re-split">
          <!-- 左：编辑区 -->
          <div class="re-left">
            <label class="fl">
              <span class="fl-label">角色名称</span>
              <input v-model="form.name" class="wb-input" :disabled="isBuiltin" placeholder="例如：画面企划官" />
            </label>
            <div class="fl-row">
              <label class="fl fl-avatar">
                <span class="fl-label">图标</span>
                <input v-model="form.avatar" class="wb-input" maxlength="2" placeholder="🎭" />
              </label>
              <label class="fl fl-scope">
                <span class="fl-label">领域</span>
                <select v-model="form.scope" class="wb-select" :disabled="isBuiltin">
                  <option value="image">画面企划</option>
                  <option value="script">剧本创作</option>
                  <option value="plan">企划 / 分镜</option>
                  <option value="custom">自定义</option>
                </select>
              </label>
            </div>
            <label class="fl">
              <span class="fl-label">系统提示词（角色定位）</span>
              <textarea
                v-model="form.system_prompt"
                class="wb-input re-sp"
                rows="9"
                placeholder="描述这个角色是谁、负责什么、怎么思考、给出建议时应遵循的风格…"
              ></textarea>
            </label>
            <div class="fl">
              <span class="fl-label">工作准则</span>
              <ul class="rule-list">
                <li v-for="(r, i) in form.rules" :key="i">
                  <span class="rl-text">{{ r }}</span>
                  <button class="wb-btn tiny danger" @click="removeRule(i)">移除</button>
                </li>
                <li v-if="!form.rules.length" class="rl-empty">暂无准则，可在下方添加</li>
              </ul>
              <div class="rule-add">
                <input
                  v-model="ruleDraft"
                  class="wb-input"
                  placeholder="新增一条准则，例如：优先使用词库标准词"
                  @keyup.enter="addRule"
                />
                <button class="wb-btn tiny" @click="addRule">添加</button>
              </div>
            </div>
            <div class="fl">
              <span class="fl-label">技能 Skills（角色可调用的能力）
                <button class="wb-btn tiny mcp-add" @click="showSkillImport = !showSkillImport">
                  {{ showSkillImport ? '收起' : '＋ 导入' }}
                </button>
              </span>
              <div class="skill-grid">
                <div
                  v-for="s in visibleSkills"
                  :key="s.skill_id"
                  class="skill-card"
                  :class="{ on: form.skills.includes(s.skill_id) }"
                  @click="toggleSkill(s.skill_id)"
                >
                  <div class="sc-name">{{ s.name }}</div>
                  <div class="sc-desc">{{ s.desc }}</div>
                  <div class="sc-tools" v-if="(s.tools_json || []).length">🔧 {{ (s.tools_json || []).join('、') }}</div>
                </div>
              </div>
            </div>
            <!-- M3：MCP 服务（角色可挂的外部工具协议）-->
            <div class="fl">
              <span class="fl-label">
                MCP 服务（角色可调用的外部工具协议）
                <button class="wb-btn tiny mcp-add" @click="showMcpAdd = !showMcpAdd">
                  {{ showMcpAdd ? '收起' : '＋ 注册' }}
                </button>
              </span>
              <div v-if="showMcpAdd" class="mcp-form">
                <input v-model="mcpDraft.name" class="wb-input" placeholder="名称，如：剧作知识库" />
                <select v-model="mcpDraft.transport" class="wb-input">
                  <option value="stdio">stdio（本地命令）</option>
                  <option value="http">http（服务地址）</option>
                </select>
                <input
                  v-if="mcpDraft.transport === 'http'"
                  v-model="mcpDraft.endpoint"
                  class="wb-input"
                  placeholder="MCP 服务地址，如 http://127.0.0.1:8000/mcp"
                />
                <div v-else class="mcp-else">
                  <input v-model="mcpDraft.command" class="wb-input" placeholder="启动命令，如：python" />
                  <input v-model="mcpDraft.argsText" class="wb-input" placeholder="参数（空格分隔），如：mock_mcp_server.py" />
                </div>
                <button class="wb-btn primary tiny" :disabled="mcpSaving" @click="addMcpServer">
                  {{ mcpSaving ? '注册中…' : '注册' }}
                </button>
              </div>
              <div class="mcp-grid">
                <div v-if="!visibleMcp.length" class="mcp-empty">暂无 MCP 服务，点「＋ 注册」添加一个。</div>
                <div
                  v-for="m in visibleMcp"
                  :key="m.server_id"
                  class="mcp-card"
                  :class="{ on: form.mcp.includes(m.server_id) }"
                  @click="toggleMcp(m.server_id)"
                >
                  <div class="mc-head">
                    <span class="mc-name">{{ m.name }}</span>
                    <span class="mc-status" :class="'mst-' + (m.status || 'unknown')">{{ m.status || 'unknown' }}</span>
                  </div>
                  <div class="mc-meta">{{ m.transport }} · 工具 {{ (m.tools_json || []).length }}</div>
                  <div class="mc-tools" v-if="(m.tools_json || []).length">
                    🔌 {{ (m.tools_json || []).map((t) => t.name).join('、') }}
                  </div>
                  <button class="mc-probe" :disabled="probingId === m.server_id" @click.stop="probeMcp(m.server_id)">
                    {{ probingId === m.server_id ? '探活中…' : '探活' }}
                  </button>
                </div>
              </div>
            </div>
            <div v-if="isBuiltin" class="dlg-tip">内置角色可修改提示词与准则，但不能改名 / 改领域 / 删除。</div>
          </div>

          <!-- 右：试运行（验证角色定位是否到位）-->
          <div class="re-right">
            <div class="re-tip">🧪 试运行：用该角色的提示词模拟它，看回复是否符合角色定位。</div>
            <label class="fl">
              <span class="fl-label">测试主题</span>
              <textarea
                v-model="topic"
                class="wb-input"
                rows="3"
                placeholder="给角色一个测试主题，例如：一对情侣在雨中分手"
              ></textarea>
            </label>
            <button class="wb-btn primary" :disabled="previewing" @click="runPreview">
              {{ previewing ? '运行中…' : '▶ 试运行' }}
            </button>
            <div v-if="previewResult !== null" class="re-result">
              <div class="rr-head">角色回复</div>
              <pre class="rr-body">{{ previewResult }}</pre>
            </div>
            <div v-else class="re-result-empty">点击「试运行」后，这里显示角色基于当前提示词的模拟回复。</div>
          </div>
        </div>

        <div class="re-foot">
          <button
            v-if="!isNew && !isBuiltin"
            class="wb-btn danger"
            :disabled="removing"
            @click="removeRole"
          >删除角色</button>
          <span class="re-spacer"></span>
          <button class="wb-btn" @click="close">取消</button>
          <button class="wb-btn primary" :disabled="saving" @click="save">
            {{ saving ? '保存中…' : '保存' }}
          </button>
        </div>
      </div>
    </div>
  </transition>

  <!-- 导入技能（参考 WorkBuddy「上传技能」：上传 SKILL.md / .skill.json / .zip 或粘贴全文，解析预览后导入） -->
  <transition name="fade">
    <div v-if="showSkillImport" class="si-mask" @click.self="closeSkillImport">
      <div class="si-dialog">
        <div class="si-head">
          <h3>导入技能</h3>
          <button class="wb-btn ghost" @click="closeSkillImport">✕</button>
        </div>
        <div class="si-body">
          <div class="si-tabs">
            <button :class="{ on: importTab === 'file' }" @click="importTab = 'file'">上传文件</button>
            <button :class="{ on: importTab === 'paste' }" @click="importTab = 'paste'">粘贴全文</button>
          </div>

          <!-- 上传：拖拽 / 点击选择（.md / .json / .zip 技能包） -->
          <div
            v-if="importTab === 'file'"
            class="si-drop"
            :class="{ over: dragOver }"
            @dragover.prevent="dragOver = true"
            @dragleave.prevent="dragOver = false"
            @drop.prevent="onDropFile"
          >
            <input ref="fileInput" type="file" class="si-file" accept=".md,.markdown,.txt,.json,.skill,.zip" @change="onPickFile" />
            <div class="si-drop-ico">⬆</div>
            <div>拖拽技能包到此处，或 <span class="si-link" @click="fileInput && fileInput.click()">点击选择文件</span></div>
            <div class="si-hint">支持 SKILL.md / .skill.json / .skill / .zip（含 SKILL.md 的技能包；md 名不同也会自动回退识别）</div>
          </div>

          <!-- 粘贴：直接贴 SKILL.md 或技能 JSON 全文 -->
          <div v-else class="si-paste">
            <textarea v-model="pasteText" class="si-textarea" placeholder="粘贴 SKILL.md 全文，或技能 JSON…"></textarea>
            <button class="wb-btn tiny primary" :disabled="!pasteText.trim()" @click="parsePaste">解析</button>
          </div>

          <div v-if="importing" class="si-loading">解析中…</div>

          <!-- 解析预览 + 编辑 -->
          <div v-if="draft" class="si-preview">
            <div v-if="draftErrors.length" class="si-box err">
              <div v-for="e in draftErrors" :key="e">⚠ {{ e }}</div>
            </div>
            <div v-if="draftWarnings.length" class="si-box warn">
              <div v-for="w in draftWarnings" :key="w">ⓘ {{ w }}</div>
            </div>
            <label class="si-fld">名称
              <input v-model="draft.name" class="wb-input" maxlength="64" />
            </label>
            <label class="si-fld">描述
              <textarea v-model="draft.desc" class="wb-input" maxlength="1024" rows="2"></textarea>
            </label>
            <div class="si-fld">领域
              <div class="si-scopes">
                <label><input type="checkbox" value="image" v-model="draft.scopes" /> 画面企划</label>
                <label><input type="checkbox" value="script" v-model="draft.scopes" /> 剧本创作</label>
                <span class="si-hint">都不选 = 全领域通用</span>
              </div>
            </div>
            <label class="si-fld">工具（逗号分隔，将写入 tools_json）
              <input v-model="toolsText" class="wb-input" placeholder="search_dictionary, web_search" />
            </label>
            <label class="si-fld">指令正文（system_extra）
              <textarea v-model="draft.systemExtra" class="wb-input si-extra" rows="9"></textarea>
            </label>
            <div v-if="draft.meta && (draft.meta.author || draft.meta.version || draft.meta.license)" class="si-meta">
              来源：{{ [draft.meta.author, draft.meta.version, draft.meta.license].filter(Boolean).join(' · ') }}
            </div>
          </div>
        </div>
        <div class="si-foot" v-if="draft">
          <button class="wb-btn" @click="resetImport">重选</button>
          <button class="wb-btn primary" :disabled="draftErrors.length || importing" @click="doImport">
            {{ importing ? '导入中…' : '导入技能' }}
          </button>
        </div>
      </div>
    </div>
  </transition>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick } from 'vue'
import { useConfirm } from '../../composables/useConfirm'
import * as API from '../../api'
import { parseSkillFile, parseSkillText, validateSkillDraft, toCreatePayload, readFileAsBase64, textToBase64 } from '../../modules/creative/skillImport'

const props = defineProps({
  visible: { type: Boolean, default: false },
  roleId: { type: String, default: '' },
})
const emit = defineEmits(['update:visible', 'saved', 'deleted'])

const confirm = useConfirm()

const form = reactive({
  name: '', avatar: '🎭', scope: 'custom', system_prompt: '', rules: [], skills: [], mcp: []
})
const allSkills = ref([])
// M3：MCP 服务注册表 + 注册草稿
const allMcp = ref([])
const showMcpAdd = ref(false)
const mcpSaving = ref(false)
const probingId = ref('')
const mcpDraft = reactive({ name: '', transport: 'stdio', endpoint: '', command: '', argsText: '' })
const ruleDraft = ref('')
const topic = ref('')
const saving = ref(false)
const removing = ref(false)
const previewing = ref(false)
const previewResult = ref(null)
const loadedBuiltin = ref(0)   // 1 = 内置角色（编辑时）

const isNew = computed(() => !props.roleId)
const isBuiltin = computed(() => loadedBuiltin.value === 1)

function matchesScope(item, scope) {
  const scopes = item && item.scopes
  // 无领域标记 = 全领域通用；自定义（custom）角色不限领域，可挂任意技能
  if (!Array.isArray(scopes) || scopes.length === 0) return true
  if (scope === 'custom') return true
  return scopes.includes(scope)
}
const visibleSkills = computed(() => allSkills.value.filter((s) => matchesScope(s, form.scope)))
const visibleMcp = computed(() => allMcp.value.filter((m) => matchesScope(m, form.scope)))

// 切换领域时，自动移除非当前领域的技能 / MCP 绑定
watch(
  () => form.scope,
  () => {
    const allowedSkillIds = new Set(visibleSkills.value.map((s) => s.skill_id))
    form.skills = form.skills.filter((id) => allowedSkillIds.has(id))
    const allowedMcpIds = new Set(visibleMcp.value.map((m) => m.server_id))
    form.mcp = form.mcp.filter((id) => allowedMcpIds.has(id))
  }
)

function resetForm() {
  form.name = ''
  form.avatar = '🎭'
  form.scope = 'custom'
  form.system_prompt = ''
  form.rules = []
  form.skills = []
  form.mcp = []
  ruleDraft.value = ''
  topic.value = ''
  previewResult.value = null
  loadedBuiltin.value = 0
}

watch(() => props.visible, async (v) => {
  if (v) {
    try {
      const sk = await API.creativeSkillsList()
      allSkills.value = (sk.items || []).slice()
    } catch (e) {
      allSkills.value = []
    }
    try {
      const mc = await API.creativeMcpList()
      allMcp.value = (mc.items || []).slice()
    } catch (e) {
      allMcp.value = []
    }
    if (props.roleId) {
      try {
        const r = await API.creativeRoleGet(props.roleId)
        const role = r.role || {}
        form.name = role.name || ''
        form.avatar = role.avatar || '🎭'
        form.scope = role.scope || 'custom'
        form.system_prompt = role.system_prompt || ''
        form.rules = Array.isArray(role.rules_json) ? [...role.rules_json] : []
        form.skills = Array.isArray(role.skills_json) ? [...role.skills_json] : []
        form.mcp = Array.isArray(role.mcp_json) ? [...role.mcp_json] : []
        loadedBuiltin.value = role.builtin ? 1 : 0
      } catch (e) {
        confirm.alertError({ title: '读取角色失败', message: String(e?.message || e) })
        close()
      }
    } else {
      resetForm()
    }
  }
})

function addRule() {
  const v = ruleDraft.value.trim()
  if (!v) return
  form.rules.push(v)
  ruleDraft.value = ''
}
function removeRule(i) {
  form.rules.splice(i, 1)
}
function toggleSkill(id) {
  const i = form.skills.indexOf(id)
  if (i >= 0) form.skills.splice(i, 1)
  else form.skills.push(id)
}

// ---- M3：MCP 服务 ----
function toggleMcp(id) {
  const i = form.mcp.indexOf(id)
  if (i >= 0) form.mcp.splice(i, 1)
  else form.mcp.push(id)
}

async function loadMcp() {
  try {
    const mc = await API.creativeMcpList()
    allMcp.value = (mc.items || []).slice()
  } catch (e) {
    allMcp.value = []
  }
}

async function loadSkills() {
  try {
    const sk = await API.creativeSkillsList()
    allSkills.value = (sk.items || []).slice()
  } catch (e) {
    allSkills.value = []
  }
}

// ---- 导入技能（参考 WorkBuddy「上传技能」标准流程）----
const showSkillImport = ref(false)
const importTab = ref('file')
const dragOver = ref(false)
const importing = ref(false)
const draft = ref(null)
const draftErrors = ref([])
const draftWarnings = ref([])
const pasteText = ref('')
const fileInput = ref(null)
const lastFile = ref(null)        // 最近导入的原始文件（用于整包落盘）
const importFromPaste = ref(false) // 是否来自「粘贴全文」
const toolsText = computed({
  get: () => (draft.value ? (draft.value.tools || []).join(', ') : ''),
  set: (v) => {
    if (draft.value) draft.value.tools = String(v).split(/[,\n]/).map((s) => s.trim()).filter(Boolean)
  },
})

function closeSkillImport() {
  showSkillImport.value = false
  resetImport()
}
function resetImport() {
  draft.value = null
  draftErrors.value = []
  draftWarnings.value = []
  pasteText.value = ''
  importing.value = false
}
function applyDraft(d) {
  const v = validateSkillDraft(d)
  draft.value = d
  draftErrors.value = v.errors
  draftWarnings.value = v.warnings
}
async function handleFile(f) {
  importing.value = true
  try {
    const d = await parseSkillFile(f)
    applyDraft(d)
    lastFile.value = f
    importFromPaste.value = false
  } catch (err) {
    confirm.alertError({ title: '解析失败', message: String(err?.message || err) })
  } finally {
    importing.value = false
  }
}
async function onPickFile(e) {
  const f = e.target.files && e.target.files[0]
  if (f) await handleFile(f)
}
async function onDropFile(e) {
  dragOver.value = false
  const f = e.dataTransfer.files && e.dataTransfer.files[0]
  if (f) await handleFile(f)
}
function parsePaste() {
  if (!pasteText.value.trim()) return
  try {
    const d = parseSkillText(pasteText.value, 'pasted-skill')
    applyDraft(d)
    lastFile.value = null
    importFromPaste.value = true
  } catch (err) {
    confirm.alertError({ title: '解析失败', message: String(err?.message || err) })
  }
}
async function doImport() {
  if (!draft.value || draftErrors.value.length) return
  const payload = toCreatePayload(draft.value)
  if (!payload.name) {
    confirm.alertError({ title: '名称缺失', message: '请填写技能名称' })
    return
  }
  // 整包落盘：携带原始技能包（.zip / .md / .json，或粘贴全文的 SKILL.md）到后端
  try {
    if (lastFile.value) {
      payload.bundle_b64 = await readFileAsBase64(lastFile.value)
      payload.filename = lastFile.value.name
    } else if (importFromPaste.value && pasteText.value.trim()) {
      payload.bundle_b64 = textToBase64(pasteText.value)
      payload.filename = 'SKILL.md'
    }
  } catch (err) {
    confirm.alertError({ title: '读取失败', message: String(err?.message || err) })
    return
  }
  importing.value = true
  try {
    const r = await API.creativeSkillCreate(payload)
    const sk = r.skill || {}
    if (sk.skill_id) {
      await loadSkills()
      if (!form.skills.includes(sk.skill_id)) form.skills.push(sk.skill_id)
      confirm.ok({ title: '导入成功', message: '技能「' + payload.name + '」已加入注册表并勾选到当前角色' })
      closeSkillImport()
    }
  } catch (err) {
    confirm.alertError({ title: '导入失败', message: String(err?.message || err) })
  } finally {
    importing.value = false
  }
}

async function addMcpServer() {
  const name = (mcpDraft.name || '').trim()
  if (!name) {
    confirm.alertError({ title: '注册失败', message: '请填写 MCP 服务名称' })
    return
  }
  const body = { name, transport: mcpDraft.transport }
  if (mcpDraft.transport === 'http') {
    if (!(mcpDraft.endpoint || '').trim()) {
      confirm.alertError({ title: '注册失败', message: 'http 传输需填写服务地址' })
      return
    }
    body.endpoint = mcpDraft.endpoint.trim()
  } else {
    if (!(mcpDraft.command || '').trim()) {
      confirm.alertError({ title: '注册失败', message: 'stdio 传输需填写启动命令' })
      return
    }
    body.command = mcpDraft.command.trim()
    body.args = (mcpDraft.argsText || '').trim().split(/\s+/).filter(Boolean)
  }
  mcpSaving.value = true
  try {
    const r = await API.creativeMcpCreate(body)
    const srv = r.server || {}
    if (srv.server_id) {
      await loadMcp()
      if (!form.mcp.includes(srv.server_id)) form.mcp.push(srv.server_id)
      mcpDraft.name = ''
      mcpDraft.endpoint = ''
      mcpDraft.command = ''
      mcpDraft.argsText = ''
      showMcpAdd.value = false
    }
  } catch (e) {
    confirm.alertError({ title: '注册 MCP 服务失败', message: String(e?.message || e) })
  } finally {
    mcpSaving.value = false
  }
}

async function probeMcp(id) {
  const s = allMcp.value.find((x) => x.server_id === id)
  if (!s) return
  probingId.value = id
  try {
    const body = {
      transport: s.transport,
      endpoint: s.endpoint,
      command: s.command,
      args: s.args_json || [],
      server_id: id,
    }
    const r = await API.creativeMcpDiscover(body)
    const hit = allMcp.value.find((x) => x.server_id === id)
    if (hit) {
      hit.status = r.status || 'online'
      hit.tools_json = r.tools || []
    }
  } catch (e) {
    const hit = allMcp.value.find((x) => x.server_id === id)
    if (hit) hit.status = 'offline'
    // UI-04：失败必须显式弹窗，禁止静默吞（CLOSE-02）
    confirm.alertError({ title: 'MCP 探活失败', message: String(e?.message || e) })
  } finally {
    probingId.value = ''
  }
}

async function save() {
  if (!form.name.trim()) {
    confirm.alertError({ title: '请填写角色名称', message: '角色名称不能为空' })
    return
  }
  if (!form.system_prompt.trim()) {
    confirm.alertError({ title: '请填写系统提示词', message: '系统提示词（角色定位）不能为空' })
    return
  }
  saving.value = true
  const payload = {
    name: form.name.trim(),
    avatar: (form.avatar || '🎭').trim() || '🎭',
    scope: form.scope,
    system_prompt: form.system_prompt.trim(),
    rules: form.rules.filter((x) => String(x).trim()),
  }
  try {
    let role
    if (props.roleId) {
      const r = await API.creativeRoleUpdate(props.roleId, payload)
      role = r.role
      await API.creativeRoleSetSkills(props.roleId, { skills: form.skills })
      await API.creativeRoleSetMcp(props.roleId, { mcp: form.mcp })
    } else {
      const r = await API.creativeRoleCreate(payload)
      role = r.role
      if (role && role.role_id) {
        await API.creativeRoleSetSkills(role.role_id, { skills: form.skills })
        await API.creativeRoleSetMcp(role.role_id, { mcp: form.mcp })
      }
    }
    emit('saved', role || {})
    close()
  } catch (e) {
    confirm.alertError({ title: '保存失败', message: String(e?.message || e) })
  } finally {
    saving.value = false
  }
}

async function removeRole() {
  if (!props.roleId) return
  const ok = await confirm.open({
    title: '删除角色',
    message: '确定删除角色「' + (form.name || '') + '」？此操作不可撤销。',
    confirmText: '删除',
    danger: true,
  })
  if (!ok) return
  removing.value = true
  try {
    await API.creativeRoleDelete(props.roleId)
    emit('deleted', props.roleId)
    close()
  } catch (e) {
    confirm.alertError({ title: '删除失败', message: String(e?.message || e) })
  } finally {
    removing.value = false
  }
}

async function runPreview() {
  if (!form.system_prompt.trim()) {
    confirm.alertError({ title: '请先填写系统提示词', message: '没有提示词无法模拟角色' })
    return
  }
  if (!topic.value.trim()) {
    confirm.alertError({ title: '请填写测试主题', message: '给角色一个测试主题' })
    return
  }
  previewing.value = true
  previewResult.value = null
  try {
    let id = props.roleId
    if (!id) {
      // 新建未保存：先落库再预览
      const saved = await API.creativeRoleCreate({
        name: form.name.trim() || '未命名角色',
        avatar: (form.avatar || '🎭').trim() || '🎭',
        scope: form.scope,
        system_prompt: form.system_prompt.trim(),
        rules: form.rules.filter((x) => String(x).trim()),
      })
      id = saved.role?.role_id
      if (id) {
        await API.creativeRoleSetSkills(id, { skills: form.skills })
        await API.creativeRoleSetMcp(id, { mcp: form.mcp })
      }
    }
    const r = await API.creativeRolePreview(id, { topic: topic.value })
    previewResult.value = r.reply || '(空回复)'
  } catch (e) {
    confirm.alertError({ title: '试运行失败', message: String(e?.message || e) })
  } finally {
    previewing.value = false
  }
}

function close() {
  emit('update:visible', false)
}
</script>

<style scoped>
.re-mask {
  position: fixed; inset: 0; z-index: 200;
  background: rgba(5, 5, 9, 0.62);
  backdrop-filter: blur(4px);
  display: flex; align-items: center; justify-content: center;
  /* 局部调色板（深色默认）：浅色经 html.light .re-mask 重映射 */
  --re-bg: #14141c;
  --re-sunken: #101018;
  --re-ink: #0e0e15;
  --re-raised: #181822;
  --re-raise-2: #1d1d28;
  --re-chip: #1a1a24;
  --re-foot: #12121a;
  --re-border: #2b2b38;
  --re-border-2: #23232e;
  --re-txt: #e8e6f2;
  --re-txt-2: #d6d2e6;
  --re-accent-text: #efeaff;
  --re-muted: #8d89a3;
  --re-label: #a49fc0;
  --re-subtle: #5d5a70;
  --re-danger: #ff8a8a;
  --re-danger-bg: #241722;
  --re-danger-border: #4a2530;
  --re-soft: rgba(255, 255, 255, .06);
}
.re-dialog {
  width: min(1000px, 94vw); max-height: 88vh; overflow: hidden;
  background: var(--re-bg); border: 1px solid var(--re-border); border-radius: 14px;
  display: flex; flex-direction: column;
  box-shadow: 0 24px 70px rgba(0, 0, 0, 0.55);
  color: var(--re-txt);
}
.re-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 14px 18px; border-bottom: 1px solid var(--re-border-2);
}
.re-head h3 { margin: 0; font-size: 15px; font-weight: 600; color: var(--re-txt); letter-spacing: .3px; }
.re-split { display: flex; gap: 0; flex: 1; min-height: 0; }
.re-left, .re-right { flex: 1; padding: 18px; overflow: auto; }
.re-left { border-right: 1px solid var(--re-border-2); }
.re-right { background: var(--re-sunken); display: flex; flex-direction: column; }
/* —— 弹窗内表单控件统一为深色（覆盖全局浅色默认，避免白底深控件打架）—— */
.re-dialog .wb-input,
.re-dialog .wb-select {
  width: 100%; box-sizing: border-box;
  background: var(--re-ink); color: var(--re-txt);
  border: 1px solid var(--re-border); border-radius: 8px;
  padding: 8px 10px; font-size: 13px; line-height: 1.5;
  transition: border-color .15s, box-shadow .15s;
}
.re-dialog .wb-input::placeholder { color: var(--re-subtle); }
.re-dialog .wb-input:focus, .re-dialog .wb-select:focus {
  outline: none; border-color: #8a5cff; box-shadow: 0 0 0 3px rgba(138, 92, 255, .15);
}
.re-dialog .wb-input:disabled, .re-dialog .wb-select:disabled { opacity: .55; cursor: not-allowed; }
.re-dialog .wb-btn {
  border: 1px solid var(--re-border); background: var(--re-raise-2); color: var(--re-txt-2);
  border-radius: 8px; cursor: pointer; transition: all .15s; white-space: nowrap;
}
.re-dialog .wb-btn:hover { border-color: #8a5cff; color: var(--re-accent-text); }
.re-dialog .wb-btn.primary {
  background: linear-gradient(135deg, #8a5cff, #6a82ff);
  border-color: transparent; color: #fff; font-weight: 600;
}
.re-dialog .wb-btn.primary:hover { filter: brightness(1.1); color: #fff; }
.re-dialog .wb-btn.danger { color: var(--re-danger); border-color: var(--re-danger-border); background: var(--re-danger-bg); }
.re-dialog .wb-btn.danger:hover { border-color: var(--re-danger); }
.fl { display: block; margin-bottom: 16px; }
.fl-label {
  display: flex; align-items: center; gap: 8px;
  font-size: 12px; font-weight: 600; color: var(--re-label);
  letter-spacing: .5px; margin-bottom: 8px;
}
.fl-row { display: flex; gap: 12px; }
.fl-row .fl { flex: 1; }
.fl-avatar { max-width: 96px; }
.re-sp { font-family: inherit; min-height: 170px; resize: vertical; }
.rule-list { list-style: none; margin: 0 0 10px; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.rule-list li {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  background: var(--re-chip); border: 1px solid var(--re-border-2); border-radius: 8px;
  padding: 7px 10px; font-size: 13px; color: var(--re-txt-2); line-height: 1.5;
}
.rl-text { flex: 1; word-break: break-word; }
.rl-empty { color: var(--re-subtle); background: transparent; border: 1px dashed var(--re-border); justify-content: center; }
.rule-add { display: flex; gap: 8px; }
.rule-add .wb-input { flex: 1; }
.re-tip {
  font-size: 12px; color: var(--re-muted); line-height: 1.7; margin-bottom: 14px;
  background: var(--re-raised); border: 1px solid var(--re-border-2); border-radius: 8px; padding: 8px 10px;
}
.re-result {
  margin-top: 14px; flex: 1; min-height: 0; display: flex; flex-direction: column;
}
.rr-head { font-size: 12px; font-weight: 600; letter-spacing: .5px; color: var(--re-label); margin-bottom: 6px; }
.rr-body {
  flex: 1; overflow: auto; white-space: pre-wrap; word-break: break-word;
  background: var(--re-ink); border: 1px solid var(--re-border); border-radius: 8px; padding: 12px;
  font-family: inherit; font-size: 13px; line-height: 1.7; margin: 0; color: var(--re-txt-2);
}
.re-result-empty { margin-top: 14px; color: var(--re-subtle); font-size: 13px; }
.re-foot {
  display: flex; align-items: center; gap: 10px;
  padding: 12px 18px; border-top: 1px solid var(--re-border-2); background: var(--re-foot);
}
.re-spacer { flex: 1; }
.dlg-tip { font-size: 12px; color: var(--re-muted); line-height: 1.6; margin-top: 4px; }
.skill-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
.skill-card {
  border: 1px solid var(--re-border); border-radius: 10px; padding: 9px 11px; cursor: pointer;
  background: var(--re-raised); transition: all .15s;
}
.skill-card:hover { border-color: #8a5cff; }
.skill-card.on { border-color: #8a5cff; background: rgba(138, 92, 255, .12); }
.sc-name { font-size: 13px; font-weight: 600; color: var(--re-txt); margin-bottom: 3px; }
.sc-desc { font-size: 12px; color: var(--re-muted); line-height: 1.5; }
.sc-tools { font-size: 11px; color: var(--re-subtle); margin-top: 5px; }
/* M3：MCP 服务卡片（与技能卡片同构，增状态徽标 + 探活） */
.mcp-add { margin-left: auto; font-size: 11px; padding: 2px 9px; }
.mcp-form {
  display: flex; flex-wrap: wrap; gap: 8px;
  background: var(--re-raised); border: 1px solid var(--re-border-2); border-radius: 10px; padding: 10px;
}
.mcp-form .wb-input, .mcp-form .wb-select { flex: 1 1 150px; width: auto; }
.mcp-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 8px; }
.mcp-empty {
  grid-column: 1 / -1; font-size: 12px; color: var(--re-subtle); padding: 10px; text-align: center;
  border: 1px dashed var(--re-border); border-radius: 10px;
}
.mcp-card {
  border: 1px solid var(--re-border); border-radius: 10px; padding: 9px 11px; cursor: pointer;
  background: var(--re-raised); transition: all .15s;
}
.mcp-card:hover { border-color: #8a5cff; }
.mcp-card.on { border-color: #8a5cff; background: rgba(138, 92, 255, .12); }
.mc-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.mc-name { font-size: 13px; font-weight: 600; color: var(--re-txt); }
.mc-status { font-size: 10px; padding: 1px 7px; border-radius: 8px; white-space: nowrap; }
.mst-online { background: rgba(59, 217, 127, .12); color: #7ee3a8; }
.mst-offline { background: rgba(255, 90, 90, .12); color: var(--re-danger); }
.mst-unknown { background: var(--re-soft); color: var(--re-muted); }
.mc-meta { font-size: 11px; color: var(--re-subtle); margin-top: 3px; }
.mc-tools { font-size: 11px; color: var(--re-muted); margin-top: 5px; line-height: 1.5; }
.mc-probe {
  margin-top: 7px; font-size: 11px; padding: 3px 10px; border-radius: 6px;
  border: 1px solid var(--re-border); background: var(--re-raise-2); color: var(--re-txt-2); cursor: pointer; transition: all .15s;
}
.mc-probe:hover { border-color: #8a5cff; color: var(--re-accent-text); }
.mc-probe:disabled { opacity: .55; cursor: not-allowed; }

/* ---------- 浅色主题（html.light）：重映射局部调色板 ---------- */
html.light .re-mask {
  --re-bg: #ffffff;
  --re-sunken: #f6f7fa;
  --re-ink: #f2f3f6;
  --re-raised: #f2f3f6;
  --re-raise-2: #eceef3;
  --re-chip: #f2f3f6;
  --re-foot: #fafbfc;
  --re-border: #d8dbe2;
  --re-border-2: #e6e8ee;
  --re-txt: #1d2129;
  --re-txt-2: #3a3f4b;
  --re-accent-text: #5b3fd6;
  --re-muted: #6b7280;
  --re-label: #565d6b;
  --re-subtle: #98a0ad;
  --re-danger: #d64545;
  --re-danger-bg: #fdeef0;
  --re-danger-border: #f2c6cc;
  --re-soft: rgba(0, 0, 0, .06);
}
html.light .si-mask {
  --re-bg: #ffffff;
  --re-sunken: #f6f7fa;
  --re-ink: #f2f3f6;
  --re-raised: #f2f3f6;
  --re-raise-2: #eceef3;
  --re-chip: #f2f3f6;
  --re-foot: #fafbfc;
  --re-border: #d8dbe2;
  --re-border-2: #e6e8ee;
  --re-txt: #1d2129;
  --re-txt-2: #3a3f4b;
  --re-accent-text: #5b3fd6;
  --re-muted: #6b7280;
  --re-label: #565d6b;
  --re-subtle: #98a0ad;
  --re-danger: #d64545;
  --re-danger-bg: #fdeef0;
  --re-danger-border: #f2c6cc;
  --re-soft: rgba(0, 0, 0, .06);
}

/* ---------- 导入技能弹窗（参考 WorkBuddy「上传技能」）---------- */
.si-mask {
  position: fixed; inset: 0; z-index: 400;
  background: rgba(0, 0, 0, .55);
  display: flex; align-items: center; justify-content: center;
  /* 局部调色板（深色默认）：浅色经 html.light .si-mask 重映射 */
  --re-bg: #14141c;
  --re-sunken: #101018;
  --re-ink: #0e0e15;
  --re-raised: #181822;
  --re-raise-2: #1d1d28;
  --re-chip: #1a1a24;
  --re-foot: #12121a;
  --re-border: #2b2b38;
  --re-border-2: #23232e;
  --re-txt: #e8e6f2;
  --re-txt-2: #d6d2e6;
  --re-accent-text: #efeaff;
  --re-muted: #8d89a3;
  --re-label: #a49fc0;
  --re-subtle: #5d5a70;
  --re-danger: #ff8a8a;
  --re-danger-bg: #241722;
  --re-danger-border: #4a2530;
  --re-soft: rgba(255, 255, 255, .06);
}
.si-dialog {
  width: min(620px, 94vw); max-height: 90vh; display: flex; flex-direction: column;
  background: var(--re-bg); border: 1px solid var(--re-border); border-radius: 14px;
  box-shadow: 0 18px 60px rgba(0, 0, 0, .5); overflow: hidden;
}
.si-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 14px 16px; border-bottom: 1px solid var(--re-border-2);
}
.si-head h3 { margin: 0; font-size: 15px; color: var(--re-txt); }
.si-body { padding: 14px 16px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
.si-foot {
  display: flex; justify-content: flex-end; gap: 8px;
  padding: 12px 16px; border-top: 1px solid var(--re-border-2); background: var(--re-foot);
}
.si-tabs { display: flex; gap: 8px; }
.si-tabs button {
  border: 1px solid var(--re-border); background: var(--re-raise-2); color: var(--re-muted);
  font-size: 13px; padding: 6px 14px; border-radius: 8px; cursor: pointer; transition: all .15s;
}
.si-tabs button.on { border-color: #8a5cff; color: var(--re-accent-text); background: rgba(138, 92, 255, .12); }
/* 上传拖拽区 */
.si-drop {
  position: relative; border: 1.5px dashed var(--re-border); border-radius: 12px;
  padding: 22px 14px; text-align: center; color: var(--re-muted); font-size: 13px; line-height: 1.7;
  transition: border-color .15s, background .15s; cursor: pointer;
}
.si-drop.over { border-color: #8a5cff; background: rgba(138, 92, 255, .1); }
.si-file { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.si-drop-ico { font-size: 26px; color: #8a5cff; margin-bottom: 6px; }
.si-link { color: var(--re-accent-text); text-decoration: underline; }
.si-hint { font-size: 11px; color: var(--re-subtle); margin-top: 6px; }
.si-paste { display: flex; flex-direction: column; gap: 8px; }
.si-textarea {
  width: 100%; min-height: 180px; resize: vertical; box-sizing: border-box;
  background: var(--re-ink); border: 1px solid var(--re-border); border-radius: 10px; padding: 10px;
  color: var(--re-txt-2); font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace; font-size: 12px; line-height: 1.6;
}
.si-loading { font-size: 13px; color: var(--re-accent-text); text-align: center; padding: 6px; }
/* 预览可编辑 */
.si-preview { display: flex; flex-direction: column; gap: 10px; border-top: 1px solid var(--re-border-2); padding-top: 12px; }
.si-box { font-size: 12px; line-height: 1.6; border-radius: 8px; padding: 8px 10px; }
.si-box.err { background: rgba(255, 90, 90, .12); color: var(--re-danger); }
.si-box.warn { background: rgba(245, 166, 35, .12); color: #e0a85a; }
.si-fld { display: flex; flex-direction: column; gap: 5px; font-size: 12px; color: var(--re-muted); }
.si-fld .wb-input { width: 100%; }
.si-scopes { display: flex; align-items: center; gap: 14px; font-size: 13px; color: var(--re-txt-2); }
.si-scopes label { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; }
.si-extra { font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace; min-height: 180px; }
.si-meta { font-size: 11px; color: var(--re-subtle); }
.fade-enter-active, .fade-leave-active { transition: opacity .18s; }
.fade-enter-from, .fade-leave-to { opacity: 0; }
</style>

